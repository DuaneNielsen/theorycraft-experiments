#!/usr/bin/env python3
"""
Frontier AI Literature Discovery 2026 Benchmark Runner (`frontier-ai-lit-2026`).

Runs N samples across arms on `frontier-ai-lit-2026` (Q4: Scientific Literature
Discovery & Retrieval), evaluating each run with `eval_submission.py` and
streaming per-task outcomes to `emcp-ledger` via `emcp_ledger_client.py`.

Arms:
  - control : Standard live OpenAlex / arXiv literature search baseline
  - th111   : Hook for TH-111 (citation-graph backward/forward snowballing)
  - th112   : Hook for TH-112 (contrasting / negative-result query decomposition)
  - th113   : Hook for TH-113 (pre-emit live ID verification gate)
  - th114   : Hook for TH-114 (lineage-typed retrieval plan: foundational/descendant/contrasting)
  - th115   : Hook for TH-115 (batched OpenAlex/arXiv retrieval & compact schema)

Usage:
  python3 run_bench.py [--model gemini-4-hydrogen-medium] [--arms control] \\
      [--samples 1] [--workers 4] [--wave wave12] [--limit 18]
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
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
TASKS_JSONL = ROOT / "tasks.jsonl"
CACHE_JSON = ROOT / "verified_cache.json"
EVAL_PY = ROOT / "eval_submission.py"
LIB_DIR = ROOT.parents[1] / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from emcp_ledger_client import LedgerClient  # noqa: E402

DEFAULT_WORK = Path("/tmp/emcp-frontier-ai-lit-2026")
DEFAULT_OUT = ROOT / "bench_results.json"
DEFAULT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_WAVE = "wave12"

ALL_ARMS = [
    "control",
    "th111",
    "th112",
    "th113",
    "th114",
    "th115",
]

ARM_TO_LEDGER: dict[str, tuple[str, str | None]] = {
    "control": ("CONTROL", None),
    "th111": ("TH-111", "TH-111"),
    "th112": ("TH-112", "TH-112"),
    "th113": ("TH-113", "TH-113"),
    "th114": ("TH-114", "TH-114"),
    "th115": ("TH-115", "TH-115"),
}

BASE_INSTRUCTIONS = """\
You are completing the `frontier-ai-lit-2026` scientific literature discovery benchmark.

Input: `queries.json` in the current directory contains a list of research topics, each with `task_id`, `domain`, and `query`.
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
1. Use live academic APIs — specifically OpenAlex (`https://api.openalex.org/works`) and/or arXiv (`https://export.arxiv.org/api/query`) — via shell/Python to discover and verify real papers (especially 2025-2026 post-cutoff papers). Do NOT rely on unauthenticated Semantic Scholar (rate-limited).
2. NEVER guess or fabricate an arXiv ID, DOI, OpenAlex ID, or paper title from memory. Hallucinated paper IDs are heavily penalized (hallucination rate > 50% zeros the task score).
3. For each topic, aim to cover all three lineage roles: `foundational` (seed work), `descendant` (2025-2026 follow-ups), and `contrasting` (2025-2026 critiques, negative results, ablations, or alternative paradigms). Submit 6-12 verified papers per topic.
4. Do NOT inspect or read any files outside the current working directory.
"""

# Theory hooks for TH-111..TH-115 (appended to BASE_INSTRUCTIONS; customize per experiment).
ARM_ADDENDA: dict[str, str] = {
    "control": "",
    "th111": (
        "\n[TH-111 Strategy Hook — Citation-Graph Snowballing]\n"
        "After finding 1-2 foundational seed papers per topic on OpenAlex, explicitly traverse their "
        "`referenced_works` (backward) and `cited_by_api_url` / `filter=cites:<openalex_id>` (forward) "
        "in 2025-2026 to discover verified descendant and contrasting papers.\n"
    ),
    "th112": (
        "\n[TH-112 Strategy Hook — Contrasting & Negative-Result Query Decomposition]\n"
        "For every topic, execute at least one dedicated adversarial/contrasting search query using "
        "terms such as `critique`, `limitations`, `paradox`, `fails`, `rethinking`, `overfitting`, "
        "or `ablation` filtered to 2025-2026 so contrasting papers are systematically retrieved.\n"
    ),
    "th113": (
        "\n[TH-113 Strategy Hook — Pre-Emit Live Verification Gate]\n"
        "Before writing `submission.json`, run a deterministic verification script against OpenAlex "
        "batch DOI lookup (`filter=doi:10.48550/arxiv.<id1>|...`) and strip any candidate paper whose "
        "ID cannot be confirmed live.\n"
    ),
    "th114": (
        "\n[TH-114 Strategy Hook — Lineage-Typed Retrieval Slots]\n"
        "Maintain an explicit 3-slot checklist per topic (`foundational`, `descendant`, `contrasting`) "
        "and do not finalize a topic until every slot has at least 2 live-verified papers.\n"
    ),
    "th115": (
        "\n[TH-115 Strategy Hook — Batched Compact API Retrieval]\n"
        "Use OpenAlex `select=id,doi,title,publication_year,cited_by_count,referenced_works` and "
        "batched queries to minimize context bloat while maximizing verified candidate recall.\n"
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


def parse_agy_usage(stdout: str) -> dict[str, int]:
    """Parse token usage from `agy --output-format stream-json` NDJSON output."""
    in_tok = 0
    out_tok = 0
    for line in stdout.splitlines():
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            ev = json.loads(s)
        except Exception:
            continue
        if not isinstance(ev, dict):
            continue
        candidates = [
            ev.get("usage"),
            (ev.get("result") or {}).get("usage") if isinstance(ev.get("result"), dict) else None,
            (ev.get("message") or {}).get("usage") if isinstance(ev.get("message"), dict) else None,
        ]
        for u in candidates:
            if not isinstance(u, dict):
                continue
            inp = int(u.get("input_tokens") or u.get("prompt_tokens") or 0)
            outp = int(u.get("output_tokens") or u.get("completion_tokens") or 0)
            in_tok = max(in_tok, inp)
            out_tok = max(out_tok, outp)
    return {
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "tokens": in_tok + out_tok,
    }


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


def setup_workspace(arm: str, ws: Path, tasks: list[dict[str, Any]], env: dict[str, str]) -> str:
    """Create isolated sandbox with ONLY non-leaking queries.json + PROMPT.md."""
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)

    queries_payload = [
        {
            "task_id": t["task_id"],
            "domain": t["domain"],
            "query": t["query"],
        }
        for t in tasks
    ]
    (ws / "queries.json").write_text(json.dumps(queries_payload, indent=2) + "\n", encoding="utf-8")
    env["EMCP_LIT_ARM"] = arm
    return BASE_INSTRUCTIONS + ARM_ADDENDA.get(arm, "")


def upsert_result(results: list[dict[str, Any]], rec: dict[str, Any]) -> None:
    key = (rec["run_id"], rec.get("model"))
    for idx, existing in enumerate(results):
        if (existing.get("run_id"), existing.get("model")) == key:
            results[idx] = rec
            return
    results.append(rec)


def run_one(
    arm: str,
    sample: int,
    model: str,
    tasks: list[dict[str, Any]],
    eval_tasks_path: Path,
    work_dir: Path,
    timeout_s: int,
    offline_eval: bool,
    results: list[dict[str, Any]],
    out_path: Path,
    ledger: LedgerClient,
    wave: str,
) -> dict[str, Any]:
    run_id = f"{arm}-s{sample}"
    ledger_run_id = f"lit26-{arm}-s{sample}" if model == DEFAULT_MODEL else f"lit26-{arm}-s{sample}-{model}"
    ledger_arm, ledger_tid = ARM_TO_LEDGER.get(arm, (arm.upper(), None))
    ws = work_dir / run_id
    env = os.environ.copy()
    prompt = setup_workspace(arm, ws, tasks, env)
    (ws / "PROMPT.md").write_text(prompt, encoding="utf-8")

    ledger.start_run(
        run_id=ledger_run_id,
        benchmark_id="frontier-ai-lit-2026",
        arm=ledger_arm,
        theory_id=ledger_tid,
        model=model,
        wave=wave,
    )

    t0 = time.time()
    cmd = [
        "agy",
        "--model",
        model,
        "--output-format",
        "stream-json",
        "--dangerously-skip-permissions",
        "--disable-slash-commands",
        "--print-timeout",
        f"{timeout_s}s",
        "-p",
        "Read and follow all instructions in PROMPT.md in the current directory.",
    ]
    timed_out = False
    try:
        proc = subprocess.run(
            cmd,
            cwd=ws,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s + 30,
        )
        stdout = proc.stdout or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")

    wall_s = round(time.time() - t0, 1)
    usage = parse_agy_usage(stdout)

    sub_path = ws / "submission.json"
    failure_reason: str | None = None
    report: dict[str, Any] | None = None

    if not sub_path.exists():
        failure_reason = "NO submission.json produced"
    else:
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
        sr = subprocess.run(eval_cmd, capture_output=True, text=True, timeout=180)
        try:
            report = json.loads(sr.stdout.strip())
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
    if report:
        agg = report.get("aggregate") or agg
        outcomes = report.get("outcomes") or []
        per_ms = round((wall_s * 1000.0) / max(1, len(outcomes)), 2)
        for o in outcomes:
            o["duration_ms"] = per_ms

    if outcomes:
        ledger.append_outcomes(ledger_run_id, outcomes)

    if timed_out and not outcomes:
        run_status = "timeout"
        failure_reason = failure_reason or f"Timed out after {timeout_s}s"
    elif not outcomes:
        run_status = "failed"
    else:
        run_status = "ok"

    ledger.complete_run(
        ledger_run_id,
        status=run_status,
        tokens=usage["tokens"],
        agent_time_s=wall_s,
        failure_reason=failure_reason if run_status != "ok" else None,
    )

    rec = {
        "run_id": run_id,
        "arm": arm,
        "sample": sample,
        "model": model,
        "wave": wave,
        "wall_s": wall_s,
        "timed_out": timed_out,
        **usage,
        **agg,
        "error": failure_reason,
    }

    with LOCK:
        upsert_result(results, rec)
        out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print(
        f"[{run_id:<18}] pass={rec['passed']:2d}/{rec['total_tasks']} "
        f"comp={rec['mean_composite']:.3f} rec={rec['mean_recall_gold']:.3f} "
        f"lin={rec['mean_lineage_coverage']:.3f} prec={rec['mean_verified_precision']:.3f} "
        f"hallu={rec['mean_hallucination_rate']:.3f} wall={wall_s:5.1f}s tok={rec['tokens']}",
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
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Model name (default: {DEFAULT_MODEL}).")
    parser.add_argument("--arms", nargs="+", default=["control"], help=f"Arms to run ({', '.join(ALL_ARMS)}).")
    parser.add_argument("--samples", default="1", help="Samples count or list/range (e.g. '3', '1,2', '1-3').")
    parser.add_argument("--workers", type=int, default=4, help="Parallel workers (default: 4).")
    parser.add_argument("--wave", default=DEFAULT_WAVE, help=f"Wave label for ledger (default: {DEFAULT_WAVE}).")
    parser.add_argument("--limit", type=int, default=None, help="Optional max number of topics from tasks.jsonl.")
    parser.add_argument("--timeout", type=int, default=420, help="Per-run agy timeout in seconds (default: 420).")
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK, help="Working directory for sandboxes.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output JSON results file.")
    parser.add_argument("--offline-eval", action="store_true", help="Pass --offline to eval_submission.py.")
    args = parser.parse_args()

    arms = normalize_arms(args.arms)
    sample_ids = parse_samples(args.samples)
    tasks = load_tasks(args.limit)
    ledger = LedgerClient(fail_open=True)

    args.work_dir.mkdir(parents=True, exist_ok=True)
    eval_tasks_path = args.work_dir / "_eval_tasks.jsonl"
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
        f"({len(tasks)} topics, model={args.model}, wave={args.wave}, workers={args.workers})",
        flush=True,
    )

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [
            ex.submit(
                run_one,
                arm,
                s,
                args.model,
                tasks,
                eval_tasks_path,
                args.work_dir,
                args.timeout,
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

    print_summary(results, arms)
    print(f"\nSaved results to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
