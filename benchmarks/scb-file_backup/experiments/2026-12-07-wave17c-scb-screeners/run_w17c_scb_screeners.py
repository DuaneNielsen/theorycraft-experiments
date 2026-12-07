#!/usr/bin/env python3
"""Wave 17C SlopCodeBench `scb-file_backup` Screener Power-Up Runner (TH-066 & TH-072).

Powers up the top 2 N=1 screeners that beat CONTROL median (0.7191) on `scb-file_backup`:
  - TH-066: MetaGPT 3-Role SOP (Architect -> Engineer -> QA -> Engineer Fix)
  - TH-072: AgentCoder (Blind Spec-Only Test Designer + Programmer Fix)

from N=1 to N=5 (+4 samples s2..s5 each = 8 runs total), model="gemini-4-hydrogen-medium",
wave="wave17c", streaming live to Theorycraft with atomic auto-allocated run_id.

Exact protocol fidelity:
  - Uses exact `build_prefix`, `verify_prompt`, and `fix_prompt` from `lib/theories_catalog.py`.
  - Runs 4 sequential checkpoints (`part_1..4.md`), writes full `SPEC.md`, then executes
    the catalog verify_prompt + separate fix_prompt under per-arm `/tmp` locks (preventing
    collision on `/tmp/emcp_th066_*` and `/tmp/emcp_th072_*`).
  - Sums all build + verify + fix pass tokens and wall time.
  - Reuses existing Hydrogen CONTROL (n=20) and compute-matched TH-116 BoN-2 (n=4).

Example usage (on ledger-host via reverse SSH tunnel):
  EMCP_LEDGER_URL=http://127.0.0.1:14197 \\
    python3 run_w17c_scb_screeners.py --arms TH-066 TH-072 --samples 2 --workers 2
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
for _d in (Path("/tmp/emcp-pilots"), Path("/tmp/emcp-w17c-scb-screeners"), _REPO_LIB, _SCRIPT_DIR):
    if _d.is_dir():
        sys.path.insert(0, str(_d))

from emcp_ledger_client import LedgerClient  # noqa: E402
import theories_catalog as tc  # noqa: E402

BENCHMARK_ID = "scb-file_backup"
BENCHMARK_REV = "v1"
PROBLEM = "file_backup"
CHECKPOINT_NAME = "checkpoint_4"
PINNED_TOTAL = 89
WAVE = "wave17c"
DEFAULT_MODEL = "gemini-4-hydrogen-medium"

SCB_DIR = Path("/tmp/emcp-pilots/slop-code-bench")
SLOP_CODE_BIN = SCB_DIR / ".venv" / "bin" / "slop-code"
PROMPTS_DIR = Path("/tmp/emcp-pilots/prompts") / PROBLEM
SCBENCH_HOME = Path("/tmp/emcp-pilots/scbench_home")
DEFAULT_WORK_DIR = Path("/tmp/emcp-w17c-scb-screeners")

SUPPORTED_ARMS = ("TH-066", "TH-072")
DEFAULT_SAMPLES = (2, 3, 4, 5)

CP_TIMEOUT_S = 600
REVIEW_TIMEOUT_S = 600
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
    ".uv-cache",
    ".pipe-cache",
}

LOCK = threading.Lock()
ARM_TMP_LOCKS: dict[str, threading.Lock] = {
    "TH-066": threading.Lock(),
    "TH-072": threading.Lock(),
}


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


def load_prompts() -> tuple[list[str], str]:
    prompt_files = sorted(PROMPTS_DIR.glob("part_*.md"))
    if len(prompt_files) != 4:
        raise FileNotFoundError(f"Expected 4 prompt files in {PROMPTS_DIR}, found {len(prompt_files)}")
    texts = [pf.read_text(encoding="utf-8") for pf in prompt_files]
    full_spec = "\n\n---\n\n".join(
        f"# Checkpoint {i} Specification\n\n{txt.strip()}"
        for i, txt in enumerate(texts, start=1)
    )
    return texts, full_spec


def copy_snapshot(ws: Path, snap_dir: Path) -> None:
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
        (snap_dir / "requirements.txt").write_text("pyyaml\n", encoding="utf-8")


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


def eval_heldout_cp4(ws: Path, eval_root: Path) -> dict[str, Any]:
    snap_dir = eval_root / "snapshot"
    eval_out = eval_root / "eval_cp4"
    copy_snapshot(ws, snap_dir)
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
        PROBLEM,
        "-c",
        CHECKPOINT_NAME,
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
        "total": total or PINNED_TOTAL,
        "pass_rate": round(passed / PINNED_TOTAL, 4),
        "pass_counts": pass_counts,
        "total_counts": total_counts,
        "infrastructure_failure": infra_fail,
    }


def make_outcomes(passed: int, pinned_total: int = PINNED_TOTAL) -> list[dict[str, Any]]:
    passed_clamped = max(0, min(int(passed), pinned_total))
    return [
        {
            "item_id": f"scb-file_backup_case_{idx:03d}",
            "split": "eval",
            "category": BENCHMARK_ID,
            "status": "passed" if idx < passed_clamped else "failed",
            "duration_ms": 1.0,
        }
        for idx in range(pinned_total)
    ]


def cleanup_tmp(arm: str) -> None:
    tmp_map = {
        "TH-066": [Path("/tmp/emcp_th066_qa.py"), Path("/tmp/emcp_th066_qa_report.md")],
        "TH-072": [Path("/tmp/emcp_th072_blind_tests.py"), Path("/tmp/emcp_th072_failures.md")],
    }
    for p in tmp_map.get(arm, []):
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass


def run_one(
    arm: str,
    sample: int,
    *,
    model: str,
    work_dir: Path,
    prompt_texts: list[str],
    full_spec: str,
    ledger: LedgerClient,
    results: list[dict[str, Any]],
    results_path: Path,
) -> dict[str, Any]:
    local_key = f"w17c-{arm.lower()}-{BENCHMARK_ID}-s{sample}"
    start_resp = ledger.start_run(
        run_id="",
        benchmark_id=BENCHMARK_ID,
        benchmark_rev=BENCHMARK_REV,
        arm=arm,
        theory_id=arm,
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

    theory = tc.THEORIES[arm]
    passes: list[dict[str, Any]] = []
    timed_out = False

    # Stage 1: 4 sequential checkpoints
    for cp_idx, raw_prompt in enumerate(prompt_texts, start=1):
        prompt = tc.apply_build_prompt(raw_prompt, arm)
        res = run_agy_pass(
            ws=ws,
            prompt_text=prompt,
            prompt_filename="PROMPT.md",
            log_dir=log_dir,
            pass_name=f"cp{cp_idx}_build",
            model=model,
            timeout_s=CP_TIMEOUT_S,
        )
        passes.append(res)
        if res["timed_out"]:
            timed_out = True
            break

    # Stage 2: post-build verify + separate fix pass (serialized per arm for /tmp files)
    if not timed_out:
        (ws / "SPEC.md").write_text(full_spec, encoding="utf-8")
        verify_text = (
            f"{theory['verify_prompt']}\n\n"
            "The full 4-checkpoint task specification is in `SPEC.md` in the current directory. "
            "The entrypoint is `backup_scheduler.py`."
        )
        fix_text = (
            f"{theory['fix_prompt']}\n\n"
            "The full 4-checkpoint task specification is in `SPEC.md` in the current directory. "
            "Ensure `backup_scheduler.py` and `requirements.txt` remain clean and working before finishing."
        )
        with ARM_TMP_LOCKS[arm]:
            cleanup_tmp(arm)
            try:
                v_res = run_agy_pass(
                    ws=ws,
                    prompt_text=verify_text,
                    prompt_filename="PROMPT_VERIFY.md",
                    log_dir=log_dir,
                    pass_name="stage2_verify",
                    model=model,
                    timeout_s=REVIEW_TIMEOUT_S,
                )
                passes.append(v_res)
                if v_res["timed_out"]:
                    timed_out = True
                else:
                    f_res = run_agy_pass(
                        ws=ws,
                        prompt_text=fix_text,
                        prompt_filename="PROMPT_FIX.md",
                        log_dir=log_dir,
                        pass_name="stage2_fix",
                        model=model,
                        timeout_s=REVIEW_TIMEOUT_S,
                    )
                    passes.append(f_res)
                    if f_res["timed_out"]:
                        timed_out = True
            finally:
                cleanup_tmp(arm)

    eval_res = eval_heldout_cp4(ws, run_root / "eval")
    total_tokens = sum(int(p.get("total_tokens") or 0) for p in passes)
    build_tokens = sum(int(p.get("total_tokens") or 0) for p in passes if p["pass_name"].startswith("cp"))
    stage2_tokens = sum(int(p.get("total_tokens") or 0) for p in passes if p["pass_name"].startswith("stage2"))
    total_wall = round(sum(float(p.get("wall_s") or 0.0) for p in passes), 1)
    infra_fail = bool(eval_res["infrastructure_failure"])
    run_status = "failed" if (infra_fail or timed_out) else "ok"
    fail_reason = "agent_timeout" if timed_out else (f"eval_infra_failure rc={eval_res['eval_rc']}" if infra_fail else None)

    ledger.append_outcomes(run_id, make_outcomes(eval_res["passed"], PINNED_TOTAL))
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
        "benchmark_id": BENCHMARK_ID,
        "wave": WAVE,
        "model": model,
        "arm": arm,
        "theory_id": arm,
        "sample": sample,
        "passed": eval_res["passed"],
        "total": PINNED_TOTAL,
        "pass_rate": eval_res["pass_rate"],
        "build_tokens": build_tokens,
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
        results.sort(key=lambda r: (r["arm"], r["sample"]))
        results_path.parent.mkdir(parents=True, exist_ok=True)
        results_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    log(
        f"[{local_key} -> {run_id}] score={eval_res['passed']}/{PINNED_TOTAL} ({eval_res['pass_rate']*100:.1f}%) "
        f"build_tok={build_tokens} s2_tok={stage2_tokens} tot_tok={total_tokens} wall={total_wall:.1f}s status={run_status}"
    )
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description="Wave 17C TH-066 & TH-072 Screener Power-Up on scb-file_backup")
    ap.add_argument("--arms", nargs="+", default=list(SUPPORTED_ARMS), choices=list(SUPPORTED_ARMS))
    ap.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:14197")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    results_path = args.results or (args.work_dir / "w17c_scb_screeners_results.json")
    args.work_dir.mkdir(parents=True, exist_ok=True)

    ledger = LedgerClient(base_url=args.ledger_url, fail_open=True)
    log(f"Ledger {args.ledger_url} health: {ledger.health()}")

    results: list[dict[str, Any]] = []
    if results_path.exists() and not args.force:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    done_keys = {r["local_key"] for r in results if r.get("status") == "ok"}

    prompt_texts, full_spec = load_prompts()
    jobs: list[tuple[str, int]] = []
    for s in args.samples:
        for arm in args.arms:
            lkey = f"w17c-{arm.lower()}-{BENCHMARK_ID}-s{s}"
            if lkey in done_keys:
                log(f"[SKIP] {lkey} already completed in {results_path}")
                continue
            jobs.append((arm, s))

    log(f"Launching {len(jobs)} Wave 17C runs across arms={args.arms} samples={args.samples} model={args.model} workers={args.workers}")
    t_start = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [
            ex.submit(
                run_one,
                arm,
                s,
                model=args.model,
                work_dir=args.work_dir,
                prompt_texts=prompt_texts,
                full_spec=full_spec,
                ledger=ledger,
                results=results,
                results_path=results_path,
            )
            for arm, s in jobs
        ]
        for f in concurrent.futures.as_completed(futs):
            f.result()

    log(f"\n=== WAVE 17C SCREENERS COMPLETE in {time.time() - t_start:.1f}s ===")
    for arm in args.arms:
        rows = [r for r in results if r["arm"] == arm]
        if not rows:
            continue
        rates = [r["pass_rate"] for r in rows]
        toks = [r["total_tokens"] for r in rows]
        walls = [r["total_wall_s"] for r in rows]
        ok_n = sum(1 for r in rows if r["status"] == "ok")
        log(
            f"  {BENCHMARK_ID} | {arm}: ok={ok_n}/{len(rows)} "
            f"pass_rates={rates} median={statistics.median(rates)*100:.1f}% "
            f"med_tok={statistics.median(toks):.0f} med_wall={statistics.median(walls):.1f}s"
        )


if __name__ == "__main__":
    main()
