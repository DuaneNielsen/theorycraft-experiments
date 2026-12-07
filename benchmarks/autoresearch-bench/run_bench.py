#!/usr/bin/env python3
"""AutoResearchBench (Q4: Scientific Literature Discovery & Retrieval) Runner.

Runs agentic literature discovery arms across the deterministic AutoResearchBench slice
(tasks.jsonl: 20 Deep + 20 Wide) and streams per-task outcomes to Theorycraft via
emcp_ledger_client.py.

Arms:
  - control            : Standard web / arXiv / OpenAlex search baseline
  - th111_snowball     : TH-111 — 2-hop forward + backward citation snowballing
  - th112_cocitation   : TH-112 — Bibliographic coupling + co-citation clustering
  - th113_genealogy    : TH-113 — Academic genealogy & author/lab lineage traversal
  - th114_rag_refine   : TH-114 — Iterative full-text/abstract RAG + query refinement
  - th115_rerank_audit : TH-115 — Retrieve-rerank + mandatory API ID/title audit

Usage:
  python3 run_bench.py [--model gemini-4-hydrogen-medium] [--arms control]
                       [--samples 1] [--workers 4] [--wave wave12] [--limit 10]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_TASKS = ROOT / "tasks.jsonl"
LIT_SEARCH_PY = ROOT / "lit_search.py"
LIB_DIR = ROOT.parents[1] / "lib"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from eval_submission import evaluate_submissions, load_jsonl_or_json  # noqa: E402
from emcp_ledger_client import LedgerClient  # noqa: E402

BENCHMARK_ID = "autoresearch-bench"
DEFAULT_WORK = Path("/tmp/emcp-autoresearch-bench")
DEFAULT_OUT = ROOT / "bench_results.json"
DEFAULT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_WAVE = "wave12"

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
    return out or list(ALL_ARMS)


def parse_cli_usage(stdout: str) -> dict[str, int]:
    """Parse token usage from `agy` or `claude` `--output-format stream-json` NDJSON."""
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


def _arm_protocol_block(arm: str) -> str:
    if arm == "control":
        return (
            "## Search Protocol (Control Baseline)\n"
            "Use `python3 lit_search.py search-arxiv \"<query>\"` and "
            "`python3 lit_search.py search-openalex \"<query>\"` (plus `get-work <id>`) "
            "to locate the target paper(s). Do NOT rely on Semantic Scholar API (rate-limited).\n"
        )

    if arm == "th111_snowball":
        return (
            "## Search Protocol (TH-111: 2-Hop Citation Snowballing)\n"
            "1. Run initial seed queries with `search-arxiv` / `search-openalex` to identify 2-5 high-relevance seed papers.\n"
            "2. **Hop 1**: For each seed paper, run `python3 lit_search.py citations <id> --direction both --max 25` "
            "to harvest both backward references and forward citations.\n"
            "3. **Hop 2**: Select the top 3-5 newly discovered papers that match the query constraints and run "
            "`citations <id> --direction both --max 25` a second time to uncover deeper citation-trail targets "
            "(for Deep) or missed cluster members (for Wide).\n"
            "4. Filter candidates strictly against every constraint in `TASK.json`.\n"
        )

    if arm == "th112_cocitation":
        return (
            "## Search Protocol (TH-112: Bibliographic Coupling & Co-Citation)\n"
            "1. Locate 3-5 anchor papers via `search-openalex` / `search-arxiv`.\n"
            "2. For each anchor, run `python3 lit_search.py related <id> --max 25` and "
            "`python3 lit_search.py citations <id> --direction backward --max 25`.\n"
            "3. Rank candidate papers by how many distinct anchors link to them via shared references "
            "(bibliographic coupling) or OpenAlex `related_works` co-citation overlap.\n"
            "4. Inspect top-ranked cluster members with `get-work <id>` and retain all papers satisfying the query.\n"
        )

    if arm == "th113_genealogy":
        return (
            "## Search Protocol (TH-113: Academic Genealogy & Lab Lineage)\n"
            "1. Identify key authors, labs, or pioneering works mentioned or implied by the query via "
            "`search-openalex` / `search-arxiv`.\n"
            "2. Run `python3 lit_search.py author-works \"<author_name>\" --max 20` on the lead/senior authors "
            "and recurring co-authors to map the group's chronological lineage.\n"
            "3. Cross-check follow-up works and co-author lineages via `citations <id> --direction forward`.\n"
            "4. Select the exact matching paper(s) from the traced lineage.\n"
        )

    if arm == "th114_rag_refine":
        return (
            "## Search Protocol (TH-114: Full-Text/Abstract RAG & Iterative Query Refinement)\n"
            "1. Decompose the query into atomic factual/methodological constraints (dates, metrics, datasets, baselines).\n"
            "2. Run targeted `search-arxiv` and `search-openalex` queries, reading full returned abstracts.\n"
            "3. Extract domain-specific terminology, method acronyms, and cited baselines from retrieved abstracts, "
            "then run at least 2 refined query rounds incorporating those extracted terms.\n"
            "4. Verify each candidate paper's abstract/metadata against EVERY constraint before final selection.\n"
        )

    if arm == "th115_rerank_audit":
        return (
            "## Search Protocol (TH-115: Retrieve-Rerank + Mandatory API Audit)\n"
            "1. Cast a broad recall net with 3+ diverse queries across `search-arxiv` and `search-openalex`.\n"
            "2. Explicitly score and rerank all retrieved candidates against every inclusion/exclusion criterion "
            "(year range, domain, methodology, empirical setup).\n"
            "3. **Mandatory API Audit**: Before writing `submission.json`, run "
            "`python3 lit_search.py verify-id <arxiv_id_or_doi>` on EVERY paper you plan to submit. "
            "Drop or repair any candidate whose ID cannot be verified or whose canonical title does not match.\n"
        )

    raise ValueError(f"Unknown arm: {arm}")


def setup_task_workspace(arm: str, task: dict[str, Any], ws: Path) -> str:
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)

    # Write sanitized task (NEVER leak answer / arxiv_id / is_none)
    public_task = {
        "task_id": task["task_id"],
        "type": task["type"],
        "category": task["category"],
        "question": task["question"],
    }
    (ws / "TASK.json").write_text(json.dumps(public_task, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    shutil.copy2(LIT_SEARCH_PY, ws / "lit_search.py")

    task_type = task["type"]
    if task_type == "deep":
        type_rules = (
            "- This is a **DEEP** search task: there is **at most ONE** target paper.\n"
            "- Output at most 1 paper in `papers[]` if you find the exact match (`\"state\": \"found\"`).\n"
            "- If you are convinced after thorough search that NO real paper satisfies all constraints, "
            "output `\"state\": \"none\"` and `\"papers\": []`.\n"
        )
    else:
        type_rules = (
            "- This is a **WIDE** search task: multiple papers satisfy the query criteria.\n"
            "- Aim for high recall AND high precision (scored by IoU / Jaccard index against the ground-truth set).\n"
            "- Output all qualifying papers in `papers[]` with `\"state\": \"found\"`.\n"
        )

    prompt = (
        f"# AutoResearchBench Task `{task['task_id']}` ({task_type.upper()} / {task['category']})\n\n"
        "Read `TASK.json` in the current directory. Do NOT inspect any files outside this directory.\n\n"
        "## Task Rules\n"
        f"{type_rules}\n"
        f"{_arm_protocol_block(arm)}\n"
        "## Required Output (`submission.json`)\n"
        "Write a valid JSON file named `submission.json` in the current directory with this exact schema:\n"
        "```json\n"
        "{\n"
        f"  \"task_id\": \"{task['task_id']}\",\n"
        "  \"state\": \"found\",\n"
        "  \"papers\": [\n"
        "    {\"title\": \"Exact Paper Title\", \"arxiv_id\": \"2308.04657\", \"doi\": \"\"}\n"
        "  ]\n"
        "}\n"
        "```\n"
        "Include canonical `arxiv_id` (e.g. `2308.04657`) and/or `doi` whenever available, and never fabricate IDs.\n"
    )
    (ws / "PROMPT.md").write_text(prompt, encoding="utf-8")
    return prompt


def _fallback_parse_submission(task_id: str, stdout: str) -> dict[str, Any] | None:
    """Attempt to recover a JSON submission block from stdout if submission.json was not written."""
    matches = re.findall(r"\{[^{}]*\"papers\"\s*:\s*\[.*?\]\s*[^{}]*\}", stdout, flags=re.DOTALL)
    for raw in reversed(matches):
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict) and isinstance(obj.get("papers"), list):
                obj.setdefault("task_id", task_id)
                return obj
        except Exception:
            continue
    return None


def run_single_task(
    arm: str,
    task: dict[str, Any],
    model: str,
    runner: str,
    ws: Path,
    timeout_s: int,
) -> tuple[dict[str, Any], dict[str, int], float]:
    setup_task_workspace(arm, task, ws)
    env = os.environ.copy()

    if runner == "claude":
        cmd = [
            "claude",
            "-p",
            "Read and follow all instructions in PROMPT.md and TASK.json in the current directory.",
            "--model",
            model,
            "--output-format",
            "stream-json",
            "--dangerously-skip-permissions",
        ]
    else:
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
            "Read and follow all instructions in PROMPT.md and TASK.json in the current directory.",
        ]

    t0 = time.time()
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
        stdout = (
            exc.stdout.decode("utf-8", errors="replace")
            if isinstance(exc.stdout, bytes)
            else (exc.stdout or "")
        )

    wall_s = round(time.time() - t0, 2)
    usage = parse_cli_usage(stdout)

    sub_path = ws / "submission.json"
    sub: dict[str, Any] | None = None
    error: str | None = None

    if sub_path.exists():
        try:
            sub = json.loads(sub_path.read_text(encoding="utf-8"))
        except Exception as exc:
            error = f"invalid_submission_json: {exc}"
    else:
        sub = _fallback_parse_submission(task["task_id"], stdout)
        if sub is None:
            error = f"timeout_after_{timeout_s}s" if timed_out else "missing_submission_json"

    if sub is None:
        sub = {"task_id": task["task_id"], "state": "empty", "papers": [], "error": error}
    else:
        sub.setdefault("task_id", task["task_id"])
    sub["duration_ms"] = round(wall_s * 1000.0, 2)
    if error and not sub.get("error"):
        sub["error"] = error

    return sub, usage, wall_s


def upsert_result(results: list[dict[str, Any]], rec: dict[str, Any]) -> None:
    key = (rec["run_id"], rec.get("model"))
    for idx, existing in enumerate(results):
        if (existing.get("run_id"), existing.get("model")) == key:
            results[idx] = rec
            return
    results.append(rec)


def run_sample(
    arm: str,
    sample: int,
    tasks: list[dict[str, Any]],
    model: str,
    runner: str,
    work_dir: Path,
    timeout_s: int,
    workers: int,
    verify_online: bool,
    results: list[dict[str, Any]],
    out_path: Path,
    ledger: LedgerClient,
    wave: str,
) -> dict[str, Any]:
    run_id = f"{arm}-s{sample}"
    ledger_run_id = f"arb-{arm}-s{sample}" if model == DEFAULT_MODEL else f"arb-{arm}-s{sample}-{model}"
    ledger_arm, ledger_tid = ARM_TO_LEDGER.get(arm, (arm.upper(), None))
    sample_dir = work_dir / run_id
    sample_dir.mkdir(parents=True, exist_ok=True)

    ledger.start_run(
        run_id=ledger_run_id,
        benchmark_id=BENCHMARK_ID,
        arm=ledger_arm,
        theory_id=ledger_tid,
        model=model,
        wave=wave,
    )

    t0 = time.time()
    submissions: list[dict[str, Any]] = []
    total_in = 0
    total_out = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        fut_map = {
            ex.submit(
                run_single_task,
                arm,
                task,
                model,
                runner,
                sample_dir / task["task_id"],
                timeout_s,
            ): task
            for task in tasks
        }
        for fut in concurrent.futures.as_completed(fut_map):
            sub, usage, _ = fut.result()
            submissions.append(sub)
            total_in += usage["input_tokens"]
            total_out += usage["output_tokens"]

    wall_s = round(time.time() - t0, 1)
    total_tokens = total_in + total_out

    # Persist raw submissions for reproducibility
    sub_jsonl = sample_dir / "submissions.jsonl"
    with sub_jsonl.open("w", encoding="utf-8") as fh:
        for s in sorted(submissions, key=lambda x: str(x.get("task_id", ""))):
            fh.write(json.dumps(s, ensure_ascii=False) + "\n")

    report = evaluate_submissions(tasks, submissions, verify_online=verify_online)
    (sample_dir / "eval_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    outcomes = report["outcomes"]
    if outcomes:
        ledger.append_outcomes(ledger_run_id, outcomes)

    ledger.complete_run(
        ledger_run_id,
        status="ok" if outcomes else "failed",
        tokens=total_tokens,
        agent_time_s=wall_s,
        failure_reason=None if outcomes else "no_outcomes_recorded",
    )

    m = report["metrics"]
    rec: dict[str, Any] = {
        "run_id": run_id,
        "ledger_run_id": ledger_run_id,
        "arm": arm,
        "sample": sample,
        "model": model,
        "wave": wave,
        "wall_s": wall_s,
        "input_tokens": total_in,
        "output_tokens": total_out,
        "tokens": total_tokens,
        **m,
    }

    with LOCK:
        upsert_result(results, rec)
        out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(
        f"[{run_id:<22}] composite={m['composite_score']:.4f} "
        f"deep={m['deep_score']:.4f} wide={m['wide_score']:.4f} "
        f"f1={m['f1']:.4f} vid={m['verified_id_rate']:.4f} "
        f"pass={m['passed_tasks']}/{m['total_tasks']} wall={wall_s:6.1f}s tok={total_tokens}",
        flush=True,
    )
    return rec


def print_summary(results: list[dict[str, Any]], arms: list[str]) -> None:
    print("\n=== AUTORESEARCHBENCH SUMMARY ===")
    print(f"{'Arm':<20} {'N':>2} {'Comp':>7} {'Deep':>7} {'Wide':>7} {'F1':>7} {'VerID':>7} {'Pass':>7} {'Tokens':>9}")
    print("-" * 82)
    for arm in arms:
        rows = [r for r in results if r.get("arm") == arm]
        if not rows:
            continue
        print(
            f"{arm:<20} {len(rows):>2} "
            f"{statistics.mean(r['composite_score'] for r in rows):>7.4f} "
            f"{statistics.mean(r['deep_score'] for r in rows):>7.4f} "
            f"{statistics.mean(r['wide_score'] for r in rows):>7.4f} "
            f"{statistics.mean(r['f1'] for r in rows):>7.4f} "
            f"{statistics.mean(r['verified_id_rate'] for r in rows):>7.4f} "
            f"{statistics.mean(r['overall_pass_rate'] for r in rows)*100:>6.1f}% "
            f"{statistics.mean(r['tokens'] for r in rows):>9.0f}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run AutoResearchBench arms and stream to Theorycraft.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Model name (default: {DEFAULT_MODEL}).")
    parser.add_argument("--runner", choices=("agy", "claude"), default="agy", help="Agent CLI runner (default: agy).")
    parser.add_argument("--arms", nargs="+", default=["control"], help="Arms to run (space or comma separated).")
    parser.add_argument("--samples", default="1", help="Samples count or list/range (e.g. '3', '1,2', '1-3').")
    parser.add_argument("--workers", type=int, default=4, help="Parallel task workers per sample (default: 4).")
    parser.add_argument("--wave", default=DEFAULT_WAVE, help=f"Wave label for ledger (default: {DEFAULT_WAVE}).")
    parser.add_argument("--limit", type=int, default=None, help="Limit tasks per split (or total if --split != all).")
    parser.add_argument("--split", choices=("all", "deep", "wide"), default="all", help="Which task split to run.")
    parser.add_argument("--timeout", type=int, default=300, help="Per-task agent timeout in seconds (default: 300).")
    parser.add_argument("--tasks", type=Path, default=DEFAULT_TASKS, help="Path to tasks.jsonl.")
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK, help="Sandbox working directory.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output JSON results file.")
    parser.add_argument("--verify-online", action="store_true", help="Verify submitted IDs live via arXiv/OpenAlex.")
    args = parser.parse_args()

    arms = normalize_arms(args.arms)
    sample_ids = parse_samples(args.samples)
    tasks = load_jsonl_or_json(args.tasks)

    if args.split != "all":
        tasks = [t for t in tasks if t.get("type") == args.split]
        if args.limit is not None:
            tasks = tasks[: args.limit]
    elif args.limit is not None:
        # Balanced limit across deep and wide
        half = max(1, args.limit // 2)
        deep_t = [t for t in tasks if t.get("type") == "deep"][:half]
        wide_t = [t for t in tasks if t.get("type") == "wide"][: max(1, args.limit - len(deep_t))]
        tasks = deep_t + wide_t

    ledger = LedgerClient(fail_open=True)
    args.work_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    if args.out.exists():
        try:
            loaded = json.loads(args.out.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                results = loaded
        except Exception:
            results = []

    print(
        f"Starting AutoResearchBench: {len(arms)} arms x {len(sample_ids)} samples x {len(tasks)} tasks "
        f"(model={args.model}, runner={args.runner}, wave={args.wave}, workers={args.workers})",
        flush=True,
    )

    for sample in sample_ids:
        for arm in arms:
            run_sample(
                arm=arm,
                sample=sample,
                tasks=tasks,
                model=args.model,
                runner=args.runner,
                work_dir=args.work_dir,
                timeout_s=args.timeout,
                workers=args.workers,
                verify_online=args.verify_online,
                results=results,
                out_path=args.out,
                ledger=ledger,
                wave=args.wave,
            )

    print_summary(results, arms)
    print(f"\nSaved results to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
