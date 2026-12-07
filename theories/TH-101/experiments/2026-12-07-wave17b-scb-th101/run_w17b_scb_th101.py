#!/usr/bin/env python3
"""Wave 17B TH-101 (Agent-Self-Compiled Typed TOML) Transfer on SlopCodeBench.

Evaluates:
  - TH-101: Stage 1 compiles prose checkpoint spec into `SPEC.toml`; Stage 2 implements
    from prose + `SPEC.toml` in a clean agent context, summing Stage 1 + Stage 2 tokens
    and wall time across all checkpoints.

across:
  - scb-file_backup   (4 checkpoints, checkpoint_4, PINNED_TOTAL=89, N=5)
  - scb-dag_execution (3 checkpoints, checkpoint_3, PINNED_TOTAL=51, N=4)

model="gemini-4-hydrogen-medium", wave="wave17b", reusing existing Hydrogen CONTROL
(n=20 / n=10) and TH-116 BoN-2 (n=4 / n=4) arms in Theorycraft.

Example usage (on ledger-host via reverse SSH tunnel):
  EMCP_LEDGER_URL=http://127.0.0.1:14194 \\
    python3 run_w17b_scb_th101.py --problems file_backup --samples 1 --workers 1
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import signal
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_LIB = _SCRIPT_DIR.parents[1] / "lib"
if _REPO_LIB.is_dir() and str(_REPO_LIB) not in sys.path:
    sys.path.insert(0, str(_REPO_LIB))
for _d in (_SCRIPT_DIR, Path("/tmp/emcp-w17b-scb-th101"), Path("/tmp/emcp-pilots")):
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from emcp_ledger_client import LedgerClient  # noqa: E402
import theories_catalog as tc  # noqa: E402

THEORY_ID = "TH-101"
WAVE = "wave17b"
BENCHMARK_REV = "v1"
DEFAULT_MODEL = "gemini-4-hydrogen-medium"

SCB_DIR = Path("/tmp/emcp-pilots/slop-code-bench")
SLOP_CODE_BIN = SCB_DIR / ".venv" / "bin" / "slop-code"
PROMPTS_ROOT = Path("/tmp/emcp-pilots/prompts")
SCBENCH_HOME = Path("/tmp/emcp-pilots/scbench_home")
DEFAULT_WORK_DIR = Path("/tmp/emcp-w17b-scb-th101")

PROBLEM_META: dict[str, dict[str, Any]] = {
    "file_backup": {
        "benchmark_id": "scb-file_backup",
        "checkpoints": 4,
        "checkpoint_name": "checkpoint_4",
        "pinned_total": 89,
        "default_reqs": "pyyaml\n",
        "default_samples": [1, 2, 3, 4, 5],
    },
    "dag_execution": {
        "benchmark_id": "scb-dag_execution",
        "checkpoints": 3,
        "checkpoint_name": "checkpoint_3",
        "pinned_total": 51,
        "default_reqs": "",
        "default_samples": [1, 2, 3, 4],
    },
}

PREGEN_TIMEOUT_S = 180
CP_TIMEOUT_S = 600
EVAL_TIMEOUT_S = 600

IGNORE_NAMES = {
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".git",
    ".coverage",
    "PROMPT.md",
    "SPEC.md",
    "SPEC.toml",
    "CHECKPOINT_SPEC.md",
    ".uv-cache",
    ".pipe-cache",
}

LOCK = threading.Lock()


def log(msg: str) -> None:
    with LOCK:
        print(msg, flush=True)


def parse_agy_usage(stdout: str) -> dict[str, Any]:
    result_ev: dict[str, Any] = {}
    fallback_in = 0
    fallback_out = 0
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
        if ev.get("event") == "result" and isinstance(ev.get("result"), dict):
            result_ev = ev["result"]
        u = ev.get("usage") or (ev.get("result") or {}).get("usage")
        if isinstance(u, dict):
            fallback_in = max(fallback_in, int(u.get("input_tokens", 0) or u.get("prompt_tokens", 0) or 0))
            fallback_out = max(fallback_out, int(u.get("output_tokens", 0) or u.get("completion_tokens", 0) or 0))

    usage = result_ev.get("usage") or {}
    in_tok = int(usage.get("input_tokens") or fallback_in or 0)
    out_tok = int(usage.get("output_tokens") or fallback_out or 0)
    tot_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
    return {
        "status": result_ev.get("status", "UNKNOWN"),
        "turns": int(result_ev.get("num_turns") or 0),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": tot_tok,
    }


def run_proc_with_pg_timeout(
    cmd: list[str], cwd: Path, env: dict[str, str], timeout_s: int
) -> tuple[int, str, str, float, bool]:
    t0 = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    timed_out = False
    try:
        stdout, stderr = proc.communicate(timeout=timeout_s)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            stdout, stderr = proc.communicate(timeout=15)
        except Exception:
            stdout, stderr = "", ""
        rc = -9
    wall_s = round(time.monotonic() - t0, 2)
    return rc, stdout or "", stderr or "", wall_s, timed_out


def run_agy_pass(
    *,
    ws: Path,
    prompt_text: str,
    prompt_filename: str,
    log_dir: Path,
    pass_name: str,
    model: str,
    timeout_s: int,
) -> dict[str, Any]:
    env = os.environ.copy()
    prompt_file = ws / prompt_filename
    rc, stdout, stderr, wall_s, timed_out = 0, "", "", 0.0, False
    usage: dict[str, Any] = {"turns": 0, "total_tokens": 0}
    try:
        prompt_file.write_text(prompt_text, encoding="utf-8")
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
            f"Read and follow all instructions in {prompt_filename} in the current directory.",
        ]
        for attempt in range(2):
            rc, stdout, stderr, wall_s, timed_out = run_proc_with_pg_timeout(cmd, ws, env, timeout_s + 30)
            usage = parse_agy_usage(stdout)
            if rc != 0 and not timed_out and usage["turns"] == 0 and usage["total_tokens"] == 0 and attempt == 0:
                log(f"RETRY {log_dir.parent.name}/{pass_name} rc={rc} turns=0 tok=0 after 15s")
                time.sleep(15)
                continue
            break
    finally:
        if prompt_file.exists():
            try:
                prompt_file.unlink()
            except OSError:
                pass

    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{pass_name}_stream.jsonl").write_text(stdout, encoding="utf-8")
    if stderr:
        (log_dir / f"{pass_name}_stderr.txt").write_text(stderr, encoding="utf-8")
    log(f"  [{log_dir.parent.name}] {pass_name} rc={rc} wall={wall_s}s tok={usage['total_tokens']} to={timed_out}")
    return {
        "pass_name": pass_name,
        "rc": rc,
        "timed_out": timed_out,
        "wall_s": wall_s,
        **usage,
    }


def load_prompts(problem: str, expected_n: int) -> list[str]:
    pdir = PROMPTS_ROOT / problem
    files = sorted(pdir.glob("part_*.md"))
    if len(files) != expected_n:
        raise FileNotFoundError(f"Expected {expected_n} prompt files in {pdir}, found {len(files)}")
    return [pf.read_text(encoding="utf-8") for pf in files]


def copy_snapshot(ws: Path, snap_dir: Path, default_reqs: str) -> None:
    if snap_dir.exists():
        shutil.rmtree(snap_dir)

    def ignore_fn(_directory: str, names: list[str]) -> set[str]:
        out = {n for n in names if n in IGNORE_NAMES}
        for n in names:
            if n.startswith("PROMPT_") and n.endswith(".md"):
                out.add(n)
        return out

    shutil.copytree(ws, snap_dir, ignore=ignore_fn, symlinks=True)
    if not (snap_dir / "requirements.txt").exists():
        (snap_dir / "requirements.txt").write_text(default_reqs, encoding="utf-8")


def extract_json_from_output(text: str) -> dict[str, Any] | None:
    if "{" not in text:
        return None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip().startswith("{"):
            candidate = "\n".join(lines[i:])
            try:
                return json.loads(candidate)
            except Exception:
                continue
    return None


def eval_heldout(ws: Path, eval_root: Path, problem: str, meta: dict[str, Any]) -> dict[str, Any]:
    snap_dir = eval_root / "snapshot"
    cp_name = meta["checkpoint_name"]
    pinned_total = int(meta["pinned_total"])
    eval_out = eval_root / f"eval_{cp_name}"
    copy_snapshot(ws, snap_dir, meta["default_reqs"])
    if eval_out.exists():
        shutil.rmtree(eval_out)
    eval_out.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["SCBENCH_HOME"] = str(SCBENCH_HOME)
    slop_cmd = [str(SLOP_CODE_BIN)] if SLOP_CODE_BIN.exists() else ["uv", "run", "--no-sync", "slop-code"]
    cmd = slop_cmd + [
        "eval-snapshot",
        str(snap_dir),
        "-o",
        str(eval_out),
        "-p",
        problem,
        "-c",
        cp_name,
        "-e",
        "configs/environments/local-py.yaml",
        "--json",
    ]
    rc, stdout, stderr, eval_wall_s, timed_out = run_proc_with_pg_timeout(cmd, SCB_DIR, env, EVAL_TIMEOUT_S)
    (eval_root / "eval_stdout.txt").write_text(stdout, encoding="utf-8")
    if stderr:
        (eval_root / "eval_stderr.txt").write_text(stderr, encoding="utf-8")

    parsed: dict[str, Any] | None = None
    eval_json = eval_out / "evaluation.json"
    if eval_json.exists():
        try:
            parsed = json.loads(eval_json.read_text(encoding="utf-8"))
        except Exception:
            pass
    if parsed is None:
        parsed = extract_json_from_output(stdout)

    pass_counts = (parsed or {}).get("pass_counts") or {}
    total_counts = (parsed or {}).get("total_counts") or {}
    passed = sum(int(v) for v in pass_counts.values())
    total = sum(int(v) for v in total_counts.values())
    infra_fail = bool((parsed or {}).get("infrastructure_failure", parsed is None)) or timed_out

    shutil.rmtree(snap_dir, ignore_errors=True)
    return {
        "eval_rc": rc,
        "eval_wall_s": eval_wall_s,
        "timed_out": timed_out,
        "passed": passed,
        "total": total or pinned_total,
        "pass_rate": round(passed / pinned_total, 4),
        "pass_counts": pass_counts,
        "total_counts": total_counts,
        "infrastructure_failure": infra_fail,
    }


def make_outcomes(benchmark_id: str, passed: int, pinned_total: int) -> list[dict[str, Any]]:
    passed_clamped = max(0, min(int(passed), pinned_total))
    return [
        {
            "item_id": f"{benchmark_id}_case_{idx:03d}",
            "split": "eval",
            "category": benchmark_id,
            "status": "passed" if idx < passed_clamped else "failed",
            "duration_ms": 1.0,
        }
        for idx in range(pinned_total)
    ]


def build_stage1_prompt(cp_idx: int, raw_spec: str) -> str:
    th101 = tc.THEORIES[THEORY_ID]
    pre_gen = th101["pre_gen_prompt"]
    prior_note = (
        "If `SPEC.toml` already exists from earlier checkpoints, preserve all earlier contracts and extend/update it "
        f"with Checkpoint {cp_idx}'s new requirements."
        if cp_idx > 1
        else "Create `SPEC.toml` in the current directory."
    )
    return (
        f"{pre_gen}\n\n"
        f"{prior_note}\n"
        "IMPORTANT: Read ONLY the prose specification below (and existing `SPEC.toml` if present). "
        "Do NOT read or edit any Python source files and do NOT run tests during Stage 1. "
        "Write/update `SPEC.toml` concisely in 1-2 tool calls and stop immediately.\n\n"
        f"---\n# Checkpoint {cp_idx} Prose Specification\n\n{raw_spec}"
    )


def build_stage2_prompt(raw_spec: str) -> str:
    th101 = tc.THEORIES[THEORY_ID]
    return f"{raw_spec}\n\n{th101['build_suffix']}"


def run_one(
    problem: str,
    sample: int,
    *,
    model: str,
    work_dir: Path,
    prompt_texts: list[str],
    ledger: LedgerClient,
    results: list[dict[str, Any]],
    results_path: Path,
) -> dict[str, Any]:
    meta = PROBLEM_META[problem]
    bench_id = meta["benchmark_id"]
    pinned_total = int(meta["pinned_total"])
    local_key = f"w17b-{THEORY_ID.lower()}-{bench_id}-s{sample}"

    start_resp = ledger.start_run(
        run_id="",
        benchmark_id=bench_id,
        benchmark_rev=BENCHMARK_REV,
        arm=THEORY_ID,
        theory_id=THEORY_ID,
        model=model,
        wave=WAVE,
    )
    run_id = (start_resp or {}).get("run_id") or local_key

    run_root = work_dir / "workspaces" / local_key
    if run_root.exists():
        shutil.rmtree(run_root)
    run_root.mkdir(parents=True, exist_ok=True)
    log_dir = run_root / "logs"
    ws = run_root / "workspace"
    ws.mkdir(parents=True, exist_ok=True)

    passes: list[dict[str, Any]] = []
    timed_out = False

    for cp_idx, raw_spec in enumerate(prompt_texts, start=1):
        # Stage 1: compile prose into SPEC.toml
        s1 = run_agy_pass(
            ws=ws,
            prompt_text=build_stage1_prompt(cp_idx, raw_spec),
            prompt_filename=f"PROMPT_TH101_S1_CP{cp_idx}.md",
            log_dir=log_dir,
            pass_name=f"cp{cp_idx}_s1_toml",
            model=model,
            timeout_s=PREGEN_TIMEOUT_S,
        )
        passes.append(s1)
        if s1["timed_out"]:
            timed_out = True
            break

        # Stage 2: clean build from prose + SPEC.toml
        s2 = run_agy_pass(
            ws=ws,
            prompt_text=build_stage2_prompt(raw_spec),
            prompt_filename=f"PROMPT_TH101_S2_CP{cp_idx}.md",
            log_dir=log_dir,
            pass_name=f"cp{cp_idx}_s2_build",
            model=model,
            timeout_s=CP_TIMEOUT_S,
        )
        passes.append(s2)
        if s2["timed_out"]:
            timed_out = True
            break

    eval_res = eval_heldout(ws, run_root / "eval", problem, meta)
    total_tokens = sum(int(p.get("total_tokens") or 0) for p in passes)
    stage1_tokens = sum(int(p.get("total_tokens") or 0) for p in passes if "_s1_" in p["pass_name"])
    stage2_tokens = sum(int(p.get("total_tokens") or 0) for p in passes if "_s2_" in p["pass_name"])
    total_wall = round(sum(float(p.get("wall_s") or 0.0) for p in passes), 1)
    infra_fail = bool(eval_res["infrastructure_failure"])
    run_status = "failed" if (infra_fail or timed_out) else "ok"
    fail_reason = None
    if timed_out:
        fail_reason = "agent_timeout"
    elif infra_fail:
        fail_reason = f"eval_infra_failure rc={eval_res['eval_rc']}"

    outcomes = make_outcomes(bench_id, eval_res["passed"], pinned_total)
    ledger.append_outcomes(run_id, outcomes)
    ledger.complete_run(
        run_id,
        status=run_status,
        tokens=total_tokens,
        agent_time_s=total_wall,
        failure_reason=fail_reason,
    )

    rec: dict[str, Any] = {
        "local_key": local_key,
        "run_id": run_id,
        "benchmark_id": bench_id,
        "problem": problem,
        "wave": WAVE,
        "model": model,
        "arm": THEORY_ID,
        "theory_id": THEORY_ID,
        "sample": sample,
        "passed": eval_res["passed"],
        "total": pinned_total,
        "pass_rate": eval_res["pass_rate"],
        "spec_toml_exists": (ws / "SPEC.toml").exists(),
        "spec_toml_bytes": (ws / "SPEC.toml").stat().st_size if (ws / "SPEC.toml").exists() else 0,
        "stage1_tokens": stage1_tokens,
        "stage2_tokens": stage2_tokens,
        "total_tokens": total_tokens,
        "total_wall_s": total_wall,
        "eval_wall_s": eval_res["eval_wall_s"],
        "status": run_status,
        "failure_reason": fail_reason,
        "passes": passes,
    }
    (run_root / "run_summary.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")

    with LOCK:
        results[:] = [r for r in results if r.get("local_key") != local_key]
        results.append(rec)
        results.sort(key=lambda r: (r["benchmark_id"], r["sample"]))
        results_path.parent.mkdir(parents=True, exist_ok=True)
        results_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    log(
        f"[{local_key} -> {run_id}] score={eval_res['passed']}/{pinned_total} ({eval_res['pass_rate']*100:.1f}%) "
        f"spec_toml={rec['spec_toml_bytes']}B s1_tok={stage1_tokens} s2_tok={stage2_tokens} "
        f"tot_tok={total_tokens} wall={total_wall:.1f}s status={run_status}"
    )
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description="Wave 17B TH-101 Self-Compiled Typed TOML on SlopCodeBench")
    ap.add_argument("--problems", nargs="+", default=["file_backup", "dag_execution"], choices=list(PROBLEM_META.keys()))
    ap.add_argument("--samples", nargs="+", type=int, default=None, help="Override sample indices for all selected problems")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:14194")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    results_path = args.results or (args.work_dir / "w17b_scb_th101_results.json")
    args.work_dir.mkdir(parents=True, exist_ok=True)

    ledger = LedgerClient(base_url=args.ledger_url, fail_open=True)
    log(f"Ledger {args.ledger_url} health: {ledger.health()}")

    results: list[dict[str, Any]] = []
    if results_path.exists() and not args.force:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    done_keys = {r["local_key"] for r in results if r.get("status") == "ok"}

    prompts_by_problem = {p: load_prompts(p, PROBLEM_META[p]["checkpoints"]) for p in args.problems}

    jobs: list[tuple[str, int]] = []
    for p in args.problems:
        samples = args.samples if args.samples is not None else PROBLEM_META[p]["default_samples"]
        bench_id = PROBLEM_META[p]["benchmark_id"]
        for s in samples:
            lkey = f"w17b-{THEORY_ID.lower()}-{bench_id}-s{s}"
            if lkey in done_keys:
                log(f"[SKIP] {lkey} already completed in {results_path}")
                continue
            jobs.append((p, s))

    log(f"Launching {len(jobs)} TH-101 SCB runs across problems={args.problems} model={args.model} workers={args.workers}")
    t_start = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [
            ex.submit(
                run_one,
                p,
                s,
                model=args.model,
                work_dir=args.work_dir,
                prompt_texts=prompts_by_problem[p],
                ledger=ledger,
                results=results,
                results_path=results_path,
            )
            for p, s in jobs
        ]
        for f in concurrent.futures.as_completed(futs):
            f.result()

    log(f"\n=== WAVE 17B TH-101 SCB COMPLETE in {time.time() - t_start:.1f}s ===")
    for p in args.problems:
        bench_id = PROBLEM_META[p]["benchmark_id"]
        rows = [r for r in results if r["problem"] == p]
        if not rows:
            continue
        rates = [r["pass_rate"] for r in rows]
        toks = [r["total_tokens"] for r in rows]
        walls = [r["total_wall_s"] for r in rows]
        ok_n = sum(1 for r in rows if r["status"] == "ok")
        log(
            f"  {bench_id} | {THEORY_ID}: ok={ok_n}/{len(rows)} "
            f"pass_rates={rates} median={statistics.median(rates)*100:.1f}% "
            f"med_tok={statistics.median(toks):.0f} med_wall={statistics.median(walls):.1f}s"
        )


if __name__ == "__main__":
    main()
