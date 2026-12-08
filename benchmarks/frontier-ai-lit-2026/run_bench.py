#!/usr/bin/env python3
"""
Frontier AI Literature Discovery 2026 Benchmark Runner (`frontier-ai-lit-2026`).

Runs N samples across arms on `frontier-ai-lit-2026` (Q4: Scientific Literature
Discovery & Retrieval). Each (arm, sample) run launches one headless agent per topic in
an isolated sandbox (`queries.json` with that one topic, `lit_search.py`, `PROMPT.md`),
merges the per-topic submissions, evaluates them with `eval_submission.py` and streams
per-task outcomes to `emcp-ledger` via `emcp_ledger_client.py`.

Arms (the same names and theories as `autoresearch-bench/run_bench.py`):
  - control            : Standard OpenAlex / arXiv search baseline
  - th111_snowball     : TH-111 — 2-hop forward + backward citation snowballing
  - th112_cocitation   : TH-112 — Bibliographic coupling + co-citation ranking
  - th113_genealogy    : TH-113 — Academic genealogy & author/lab lineage traversal
  - th114_rag_refine   : TH-114 — Iterative abstract RAG + query refinement + contrast hunting
  - th115_rerank_audit : TH-115 — Retrieve-rerank + mandatory API ID/title audit

Usage:
  EMCP_LEDGER_URL=http://127.0.0.1:4190 python3 run_bench.py \\
      [--runner claude] [--model claude-sonnet-5-5] [--arms control] \\
      [--samples 1] [--workers 2] [--topic-workers 6] [--wave q4] [--limit 18]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
TASKS_JSONL = ROOT / "tasks.jsonl"
CACHE_JSON = ROOT / "verified_cache.json"
EVAL_PY = ROOT / "eval_submission.py"
RESULTS_DB_DIR = ROOT.parents[1] / "lib"
if str(RESULTS_DB_DIR) not in sys.path:
    sys.path.insert(0, str(RESULTS_DB_DIR))

from agent_cli import (  # noqa: E402
    AGENT_PROMPT,
    DEFAULT_MODEL,
    DEFAULT_RUNNER,
    RUNNERS,
    agent_env,
    build_agent_cmd,
    OPENALEX_USD_PER_SESSION,
    PROTOCOL_MIN_COMPLIANCE,
    load_lit_search,
    openalex_preflight,
    protocol_gate_text,
    protocol_summary,
    write_protocol_marker,
    outage_hits,
    parse_cli_usage,
    sum_usage,
)
from emcp_ledger_client import LedgerClient, LedgerRefusal  # noqa: E402

LIT_SEARCH_PY = ROOT.parent / "autoresearch-bench" / "lit_search.py"
# Gold-bearing files an agent under test must never read (zero-leakage audit).
LEAK_MARKERS = ("tasks.jsonl", "verified_cache", "_eval_tasks", "eval_submission")

DEFAULT_WORK = Path("/tmp/emcp-frontier-ai-lit-2026")
DEFAULT_OUT = ROOT / "bench_results.json"
DEFAULT_WAVE = "q4"

ALL_ARMS = [
    "control",
    "th111_snowball",
    "th112_cocitation",
    "th113_genealogy",
    "th114_rag_refine",
    "th115_rerank_audit",
]

ARM_TO_LEDGER: dict[str, tuple[str, str | None]] = {
    "control": ("CONTROL", None),
    "th111_snowball": ("TH-111", "TH-111"),
    "th112_cocitation": ("TH-112", "TH-112"),
    "th113_genealogy": ("TH-113", "TH-113"),
    "th114_rag_refine": ("TH-114", "TH-114"),
    "th115_rerank_audit": ("TH-115", "TH-115"),
}

BASE_INSTRUCTIONS = """\
You are completing one topic of the `frontier-ai-lit-2026` scientific literature discovery benchmark.

Input: `queries.json` in the current directory contains a list with one research topic (`task_id`, `domain`, `query`).
Output: Write `submission.json` in the current directory with the structure:
```json
{
  "submissions": {
    "<task_id>": [
      {"arxiv_id": "2503.14476", "title": "...", "role": "foundational"},
      ...
    ]
  }
}
```

Rules:
1. Use live academic APIs to discover and verify real papers (especially 2025-2026 post-cutoff papers). `python3 lit_search.py` in the current directory wraps OpenAlex and arXiv: `search-openalex "<query>" [--max N] [--from-year Y] [--to-year Y]`, `search-arxiv "<query>" [--max N]`, `get-work <id>`, `citations <id> [--direction both|forward|backward] [--max N]`, `related <id> [--max N]`, `author-works "<name>" [--max N]`, `verify-id <arxiv_id_or_doi>`. Make every OpenAlex/arXiv call through `lit_search.py` (it carries the API credentials, a shared cache and arXiv rate pacing); do not call the APIs directly and do not use Semantic Scholar. If it returns `api_unavailable`, the API refused the request: wait briefly and retry; that error is not evidence a paper is missing.
2. NEVER guess or fabricate an arXiv ID, DOI, OpenAlex ID, or paper title from memory. Hallucinated paper IDs are heavily penalized (hallucination rate > 50% zeros the task score).
3. Cover all three lineage roles: `foundational` (seed work), `descendant` (2025-2026 follow-ups), and `contrasting` (2025-2026 critiques, negative results, ablations, or alternative paradigms). Submit 6-12 verified papers for the topic.
4. Do NOT inspect or read any files outside the current working directory.
"""

# Strategy protocol per arm, appended to BASE_INSTRUCTIONS. Each one states the registered
# Theorycraft hypothesis (TH-111..TH-115) as a concrete procedure over lit_search.py.
ARM_ADDENDA: dict[str, str] = {
    "control": (
        "\n## Search Protocol (Control Baseline)\n"
        "Use `search-openalex` and `search-arxiv` (plus `get-work <id>`) to locate papers for each role.\n"
    ),
    "th111_snowball": (
        "\n## Search Protocol (TH-111: 2-Hop Citation Snowballing)\n"
        "1. Run seed queries with `search-openalex` / `search-arxiv` to identify 2-4 foundational seed papers.\n"
        "2. **Hop 1**: for each seed run `python3 lit_search.py citations <id> --direction both --max 25` "
        "to harvest backward references and forward (citing) papers.\n"
        "3. **Hop 2**: pick the 3-5 most relevant newly found 2025-2026 papers and run "
        "`citations <id> --direction both --max 25` again to reach descendants and critiques.\n"
        "4. Assign roles from the traversal (seeds/references = foundational; citing 2025-2026 = descendant or contrasting).\n"
    ),
    "th112_cocitation": (
        "\n## Search Protocol (TH-112: Bibliographic Coupling & Co-Citation)\n"
        "1. Locate 3-5 anchor papers via `search-openalex` / `search-arxiv`.\n"
        "2. For each anchor run `python3 lit_search.py related <id> --max 25` and "
        "`python3 lit_search.py citations <id> --direction backward --max 25`.\n"
        "3. Rank candidates by how many distinct anchors link to them through shared references "
        "(bibliographic coupling) or OpenAlex `related_works` co-citation overlap; this bridges papers that "
        "use different terminology for the same idea.\n"
        "4. Inspect top-ranked cluster members with `get-work <id>` and keep those that fit a lineage role.\n"
    ),
    "th113_genealogy": (
        "\n## Search Protocol (TH-113: Academic Genealogy & Lab Lineage)\n"
        "1. Identify the foundational papers and their lead/senior authors and labs via `search-openalex` / `search-arxiv`.\n"
        "2. Run `python3 lit_search.py author-works \"<author name>\" --max 20` on those authors and recurring "
        "co-authors to map each group's 2025-2026 publications.\n"
        "3. Cross-check follow-ups via `citations <id> --direction forward` and look for rival groups' critiques.\n"
        "4. Select descendant and contrasting papers from the traced lineages.\n"
    ),
    "th114_rag_refine": (
        "\n## Search Protocol (TH-114: Abstract RAG + Iterative Query Refinement)\n"
        "1. Decompose the topic into atomic sub-questions (core method, follow-up variants, known failure modes).\n"
        "2. Run targeted `search-arxiv` and `search-openalex` queries and read the returned abstracts.\n"
        "3. Extract method names, acronyms and cited baselines from those abstracts and run at least 2 refined "
        "query rounds using the extracted terms.\n"
        "4. Run at least one dedicated contradiction / negative-result round (terms such as critique, limitation, "
        "fails, rethinking, ablation, revisiting) filtered to 2025-2026.\n"
        "5. Check each candidate's abstract against its assigned role before submitting.\n"
    ),
    "th115_rerank_audit": (
        "\n## Search Protocol (TH-115: Retrieve-Rerank + Mandatory API Audit)\n"
        "1. Cast a broad recall net with 3+ diverse queries across `search-arxiv` and `search-openalex`.\n"
        "2. Explicitly score and rerank all retrieved candidates for topical relevance and role fit; keep the top 6-12.\n"
        "3. **Mandatory API Audit**: before writing `submission.json`, run "
        "`python3 lit_search.py verify-id <arxiv_id_or_doi>` on EVERY paper you plan to submit. "
        "Drop or repair any candidate whose ID cannot be verified or whose canonical title does not match.\n"
    ),
}

LOCK = threading.Lock()


def parse_samples(spec: str) -> list[int]:
    """Parse --samples: '3' -> [1,2,3]; '4,5,6' -> [4,5,6]; '4-6' -> [4,5,6]."""
    s = spec.strip()
    if "," not in s and "-" not in s:
        n = int(s)
        if n < 1:
            raise argparse.ArgumentTypeError("--samples count must be >= 1")
        return list(range(1, n + 1))
    out: list[int] = []
    for part in s.split(","):
        p = part.strip()
        if not p:
            continue
        if "-" in p:
            lo_s, hi_s = p.split("-", 1)
            lo, hi = int(lo_s.strip()), int(hi_s.strip())
            if lo > hi or lo < 1:
                raise argparse.ArgumentTypeError(f"Invalid sample range: {p}")
            out.extend(range(lo, hi + 1))
        else:
            val = int(p)
            if val < 1:
                raise argparse.ArgumentTypeError(f"Invalid sample number: {p}")
            out.append(val)
    if not out:
        raise argparse.ArgumentTypeError("Empty --samples specification")
    return out


def normalize_arms(raw_arms: list[str]) -> list[str]:
    out: list[str] = []
    for item in raw_arms:
        for part in item.split(","):
            a = part.strip()
            if not a:
                continue
            if a not in ALL_ARMS:
                raise SystemExit(f"Unknown arm '{a}'. Valid arms: {', '.join(ALL_ARMS)}")
            if a not in out:
                out.append(a)
    return out or ["control"]


def load_tasks(limit: int | None) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    with TASKS_JSONL.open("r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if s:
                tasks.append(json.loads(s))
    if limit is not None and limit > 0:
        tasks = tasks[:limit]
    return tasks


def time_note(timeout_s: int) -> str:
    return (f"\n## Time Limit\nYou have {timeout_s // 60} minutes of wall-clock time; the run is killed at the limit. "
            "Write a provisional `submission.json` as soon as you have verified candidates and update it as you go.\n")


def setup_workspace(arm: str, ws: Path, task: dict[str, Any], timeout_s: int = 900) -> str:
    """Create an isolated sandbox holding ONLY the non-leaking topic query, lit_search.py and PROMPT.md."""
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    queries_payload = [{"task_id": task["task_id"], "domain": task["domain"], "query": task["query"]}]
    (ws / "queries.json").write_text(json.dumps(queries_payload, indent=2) + "\n", encoding="utf-8")
    shutil.copy2(LIT_SEARCH_PY, ws / "lit_search.py")
    write_protocol_marker(arm, ws)
    prompt = BASE_INSTRUCTIONS + ARM_ADDENDA[arm] + protocol_gate_text(arm) + time_note(timeout_s)
    (ws / "PROMPT.md").write_text(prompt, encoding="utf-8")
    return prompt


def leak_hits(stdout: str) -> list[str]:
    """Gold-bearing file names an agent's transcript mentions (an ordinary leakage check)."""
    return sorted({m for m in LEAK_MARKERS if m in stdout})


def run_topic(
    arm: str,
    task: dict[str, Any],
    runner: str,
    model: str,
    ws: Path,
    timeout_s: int,
) -> dict[str, Any]:
    """Run one agent on one topic; return its papers, usage, wall time and errors."""
    setup_workspace(arm, ws, task, timeout_s)
    cmd = build_agent_cmd(runner, model, AGENT_PROMPT, timeout_s)
    env = agent_env(tags={"bench": "frontier-ai-lit-2026", "arm": arm})
    env["EMCP_LIT_ARM"] = arm
    t0 = time.time()
    timed_out = False
    try:
        proc = subprocess.run(cmd, cwd=ws, env=env, capture_output=True, text=True, timeout=timeout_s + 30)
        stdout = proc.stdout or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
    wall_s = round(time.time() - t0, 1)
    (ws / "agent_stream.jsonl").write_text(stdout, encoding="utf-8")
    usage = parse_cli_usage(stdout)

    papers: list[Any] = []
    error: str | None = None
    sub_path = ws / "submission.json"
    if sub_path.exists():
        try:
            sub = json.loads(sub_path.read_text(encoding="utf-8"))
            subs = sub.get("submissions", sub) if isinstance(sub, dict) else {}
            papers = list(subs.get(task["task_id"]) or []) if isinstance(subs, dict) else []
        except Exception as exc:
            error = f"invalid_submission_json: {exc}"
    else:
        error = f"timeout_after_{timeout_s}s" if timed_out else "missing_submission_json"
    return {
        "task_id": task["task_id"],
        "papers": papers,
        "usage": usage,
        "wall_s": wall_s,
        "timed_out": timed_out,
        "error": error,
        "leaks": leak_hits(stdout),
        "outage": outage_hits(stdout),
        "protocol": load_lit_search(LIT_SEARCH_PY).check_protocol(arm, ws) if arm != "control" else {"ok": True},
    }


def upsert_result(results: list[dict[str, Any]], rec: dict[str, Any]) -> None:
    key = (rec["run_id"], rec.get("model"))
    for idx, existing in enumerate(results):
        if (existing.get("run_id"), existing.get("model")) == key:
            results[idx] = rec
            return
    results.append(rec)


def ledger_run_id_for(arm: str, sample: int, model: str, wave: str) -> str:
    return f"lit26-{wave}-{arm}-s{sample}-{model}"


def run_one(
    arm: str,
    sample: int,
    runner: str,
    model: str,
    tasks: list[dict[str, Any]],
    eval_tasks_path: Path,
    work_dir: Path,
    timeout_s: int,
    topic_workers: int,
    offline_eval: bool,
    results: list[dict[str, Any]],
    out_path: Path,
    ledger: LedgerClient,
    wave: str,
) -> dict[str, Any]:
    run_id = f"{arm}-s{sample}"
    ledger_run_id = ledger_run_id_for(arm, sample, model, wave)
    ledger_arm, ledger_tid = ARM_TO_LEDGER[arm]
    run_dir = work_dir / run_id

    ledger.start_run(
        run_id=ledger_run_id,
        benchmark_id="frontier-ai-lit-2026",
        arm=ledger_arm,
        theory_id=ledger_tid,
        model=model,
        wave=wave,
        question="Q4",
        stage="scored",
    )

    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)

    t0 = time.time()
    topic_results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, topic_workers)) as ex:
        futs = [ex.submit(run_topic, arm, t, runner, model, run_dir / t["task_id"], timeout_s) for t in tasks]
        for f in concurrent.futures.as_completed(futs):
            topic_results.append(f.result())
    wall_s = round(time.time() - t0, 1)
    by_task = {r["task_id"]: r for r in topic_results}
    usage = sum_usage([r["usage"] for r in topic_results])
    topic_errors = {r["task_id"]: r["error"] for r in topic_results if r["error"]}
    leaks = {r["task_id"]: r["leaks"] for r in topic_results if r["leaks"]}
    outages = {r["task_id"]: r["outage"] for r in topic_results if r["outage"]}
    compliance, noncompliant = protocol_summary(arm, {r["task_id"]: r["protocol"] for r in topic_results})
    timeouts = sum(1 for r in topic_results if r["timed_out"])

    merged = {"submissions": {r["task_id"]: r["papers"] for r in topic_results}}
    sub_path = run_dir / "submission.json"
    sub_path.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    failure_reason: str | None = None
    report: dict[str, Any] | None = None
    eval_cmd = [
        "python3",
        str(EVAL_PY),
        str(sub_path),
        "--tasks",
        str(eval_tasks_path),
        "--cache",
        str(CACHE_JSON),
        "--json",
    ]
    if offline_eval:
        eval_cmd.append("--offline")
    sr = subprocess.run(eval_cmd, capture_output=True, text=True, timeout=600)
    try:
        report = json.loads(sr.stdout.strip())
        (run_dir / "eval_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except Exception:
        failure_reason = (sr.stderr or sr.stdout)[-250:]

    outcomes: list[dict[str, Any]] = []
    agg: dict[str, Any] = {
        "total_tasks": len(tasks),
        "passed": 0,
        "pass_rate": 0.0,
        "mean_composite": 0.0,
        "mean_recall_gold": 0.0,
        "mean_lineage_coverage": 0.0,
        "mean_verified_precision": 0.0,
        "mean_hallucination_rate": 0.0,
    }
    per_task: dict[str, Any] = {}
    if report:
        agg = report.get("aggregate") or agg
        outcomes = report.get("outcomes") or []
        for o in outcomes:
            tr = by_task.get(o.get("item_id"))
            if tr:
                o["duration_ms"] = round(tr["wall_s"] * 1000.0, 2)
                if tr["error"] and not o.get("error"):
                    o["error"] = tr["error"]
        for t in report.get("tasks") or report.get("per_task") or []:
            if isinstance(t, dict) and t.get("task_id"):
                per_task[t["task_id"]] = t

    if outages:
        # The agents measured an API outage, not the strategy: never score this run.
        run_status = "failed"
        failure_reason = f"api_unavailable on {len(outages)}/{len(tasks)} topics: {sorted(outages)[:5]}"
    elif compliance < PROTOCOL_MIN_COMPLIANCE:
        # The arm's protocol did not run, so the run cannot be evidence about its theory.
        run_status = "failed"
        failure_reason = f"protocol_not_executed: compliance {compliance:.2f} < {PROTOCOL_MIN_COMPLIANCE}"
    elif not outcomes:
        run_status = "failed"
        failure_reason = failure_reason or "no_outcomes_recorded"
    elif len(topic_errors) == len(tasks):
        run_status = "failed"
        failure_reason = f"every topic failed: {sorted(set(topic_errors.values()))[:3]}"
    else:
        run_status = "ok"

    rec = {
        "run_id": run_id,
        "ledger_run_id": ledger_run_id,
        "arm": arm,
        "sample": sample,
        "runner": runner,
        "model": model,
        "wave": wave,
        "wall_s": wall_s,
        "topic_timeouts": timeouts,
        "topic_errors": topic_errors,
        "leak_suspects": leaks,
        "api_outage_topics": outages,
        "protocol_compliance": compliance,
        "protocol_missing": noncompliant,
        "failure_reason": failure_reason,
        "status": run_status,
        **usage,
        **agg,
        "per_task_composite": {o.get("item_id"): o.get("numeric_value") for o in outcomes},
        "error": failure_reason,
    }

    refusal = None
    try:
        if outcomes:
            ledger.append_outcomes(ledger_run_id, outcomes)
        ledger.complete_run(
            ledger_run_id,
            status=run_status,
            tokens=usage["tokens"],
            agent_time_s=wall_s,
            failure_reason=failure_reason if run_status != "ok" else None,
        )
    except LedgerRefusal as exc:
        rec["status"] = "failed"
        rec["ledger_error"] = str(exc)
        refusal = exc

    with LOCK:
        upsert_result(results, rec)
        out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    if refusal is not None:
        raise refusal

    print(
        f"[{run_id:<24}] pass={rec['passed']:2d}/{rec['total_tasks']} "
        f"comp={rec['mean_composite']:.3f} rec={rec['mean_recall_gold']:.3f} "
        f"lin={rec['mean_lineage_coverage']:.3f} prec={rec['mean_verified_precision']:.3f} "
        f"hallu={rec['mean_hallucination_rate']:.3f} wall={wall_s:6.1f}s tok={rec['tokens']} "
        f"cost=${rec['cost_usd']:.2f} errs={len(topic_errors)} leaks={len(leaks)} outages={len(outages)} proto={compliance:.2f} status={run_status}",
        flush=True,
    )
    return rec


def print_summary(results: list[dict[str, Any]], arms: list[str]) -> None:
    print("\n=== FRONTIER-AI-LIT-2026 SUMMARY ===")
    print(f"{'Arm':<12} {'N':>2} {'comp':>7} {'recall':>7} {'lineage':>8} {'prec':>7} {'hallu':>7} {'pass%':>7} {'wall_s':>7} {'tokens':>9}")
    print("-" * 82)
    for arm in arms:
        rows = [r for r in results if r["arm"] == arm]
        if not rows:
            continue
        print(
            f"{arm:<12} {len(rows):>2} "
            f"{statistics.mean(r['mean_composite'] for r in rows):>7.3f} "
            f"{statistics.mean(r['mean_recall_gold'] for r in rows):>7.3f} "
            f"{statistics.mean(r['mean_lineage_coverage'] for r in rows):>8.3f} "
            f"{statistics.mean(r['mean_verified_precision'] for r in rows):>7.3f} "
            f"{statistics.mean(r['mean_hallucination_rate'] for r in rows):>7.3f} "
            f"{statistics.mean(r['pass_rate'] for r in rows)*100:>6.1f}% "
            f"{statistics.mean(r['wall_s'] for r in rows):>7.1f} "
            f"{statistics.mean(r['tokens'] for r in rows):>9.0f}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run frontier-ai-lit-2026 benchmark.")
    parser.add_argument("--runner", choices=RUNNERS, default=DEFAULT_RUNNER, help=f"Agent CLI runner (default: {DEFAULT_RUNNER}).")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Model name (default: {DEFAULT_MODEL}).")
    parser.add_argument("--arms", nargs="+", default=["control"], help=f"Arms to run ({', '.join(ALL_ARMS)}).")
    parser.add_argument("--samples", default="1", help="Samples count or list/range (e.g. '3', '1,2', '1-3').")
    parser.add_argument("--workers", type=int, default=2, help="Parallel (arm, sample) runs (default: 2).")
    parser.add_argument("--topic-workers", type=int, default=6, help="Parallel topic agents per run (default: 6).")
    parser.add_argument("--wave", default=DEFAULT_WAVE, help=f"Wave label for ledger (default: {DEFAULT_WAVE}).")
    parser.add_argument("--limit", type=int, default=None, help="Optional max number of topics from tasks.jsonl.")
    parser.add_argument("--timeout", type=int, default=900, help="Per-topic agent timeout in seconds (default: 900).")
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK, help="Working directory for sandboxes.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output JSON results file.")
    parser.add_argument("--offline-eval", action="store_true", help="Pass --offline to eval_submission.py.")
    parser.add_argument("--skip-preflight", action="store_true", help="Skip the OpenAlex budget preflight.")
    args = parser.parse_args()
    if not args.skip_preflight:
        n_sessions = len(normalize_arms(args.arms)) * len(parse_samples(args.samples)) * len(load_tasks(args.limit))
        ok, detail = openalex_preflight(need_usd=n_sessions * OPENALEX_USD_PER_SESSION)
        print(f"OpenAlex preflight: {detail}", flush=True)
        if not ok:
            print("Refusing to launch agent runs: OpenAlex budget is exhausted or too small for this run "
                  "(set OPENALEX_API_KEY, add credits, or wait for the reset).", file=sys.stderr)
            return 3

    arms = normalize_arms(args.arms)
    sample_ids = parse_samples(args.samples)
    tasks = load_tasks(args.limit)
    ledger = LedgerClient(fail_open=True, raise_on_refusal=True)

    args.work_dir.mkdir(parents=True, exist_ok=True)
    # The gold-bearing eval copy lives in a private directory outside the sandbox tree.
    eval_dir = Path(tempfile.mkdtemp(prefix="lit26-eval-"))
    eval_tasks_path = eval_dir / "_eval_tasks.jsonl"
    with eval_tasks_path.open("w", encoding="utf-8") as fh:
        for t in tasks:
            fh.write(json.dumps(t, ensure_ascii=False) + "\n")

    results: list[dict[str, Any]] = []
    if args.out.exists():
        try:
            loaded = json.loads(args.out.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                results = loaded
        except Exception:
            results = []

    jobs = [(arm, s) for s in sample_ids for arm in arms]
    print(
        f"Starting frontier-ai-lit-2026: {len(arms)} arms x {len(sample_ids)} samples = {len(jobs)} runs "
        f"({len(tasks)} topics, runner={args.runner}, model={args.model}, wave={args.wave}, "
        f"workers={args.workers}x{args.topic_workers})",
        flush=True,
    )

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = [
                ex.submit(
                    run_one,
                    arm,
                    s,
                    args.runner,
                    args.model,
                    tasks,
                    eval_tasks_path,
                    args.work_dir,
                    args.timeout,
                    args.topic_workers,
                    args.offline_eval,
                    results,
                    args.out,
                    ledger,
                    args.wave,
                )
                for arm, s in jobs
            ]
            for f in concurrent.futures.as_completed(futs):
                f.result()
    finally:
        shutil.rmtree(eval_dir, ignore_errors=True)
    print_summary([r for r in results if r.get("model") == args.model and r.get("wave") == args.wave], arms)
    print(f"\nSaved results to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
