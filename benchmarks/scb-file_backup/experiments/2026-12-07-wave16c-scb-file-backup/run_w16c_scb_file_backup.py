#!/usr/bin/env python3
"""Wave 16 Track 16C SlopCodeBench `scb-file_backup` Runner.

Evaluates 4 arms x N=4 = 16 runs on `scb-file_backup` (`benchmark_rev="v1"`,
`PINNED_TOTAL=89`, `model="gemini-4-hydrogen-medium"`, `wave="wave16"`),
streaming live into Theorycraft (`EMCP_LEDGER_URL`).

Arms:
  - TH-119: Stacked Champions (MapCoder Build + RepoAudit Review)
      * Stage 1: TH-065 MapCoder 4-Stage Pipeline build (4 checkpoints)
      * Stage 2: TH-106 RepoAudit demand-driven call-graph path audit & fix
      * Sums Stage 1 + Stage 2 tokens & agent wall time
  - TH-057: Meta ACH / MutGen Mutation-Guided Hardening
      * Standard 4-checkpoint build + exact catalog verify_prompt from theories_catalog.py
  - TH-077: TraceCoder: 2-Round Trace-Driven Causal Analysis + Lesson Log
      * Standard 4-checkpoint build + exact catalog Round 1 (verify_prompt) & Round 2 (fix_prompt)
  - TH-056: CoverUp Coverage-Guided Iterative Hardening
      * Standard 4-checkpoint build + exact catalog verify_prompt from theories_catalog.py

Example usage (on ledger-host with reverse SSH tunnel to Theorycraft on port 14192):
  ssh -R 14192:127.0.0.1:4190 ledger-host \\
    'EMCP_LEDGER_URL=http://127.0.0.1:14192 python3 /tmp/emcp-w16c-scb-file-backup/run_w16c_scb_file_backup.py --workers 2'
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
_CANDIDATE_DIRS = [
    _SCRIPT_DIR.parent / "results-db",
    _SCRIPT_DIR.parent / "benchmarks",
    Path("/tmp/emcp-w16c-scb-file-backup"),
    Path("/tmp/emcp-pilots"),
]
for _d in _CANDIDATE_DIRS:
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from emcp_ledger_client import LedgerClient  # noqa: E402
import theories_catalog as tc  # noqa: E402

BENCHMARK_ID = "scb-file_backup"
BENCHMARK_REV = "v1"
PROBLEM = "file_backup"
PINNED_TOTAL = 89
WAVE = "wave16"
DEFAULT_MODEL = "gemini-4-hydrogen-medium"

SCB_DIR = Path("/tmp/emcp-pilots/slop-code-bench")
SLOP_CODE_BIN = SCB_DIR / ".venv" / "bin" / "slop-code"
PROMPTS_DIR = Path("/tmp/emcp-pilots/prompts") / PROBLEM
SCBENCH_HOME = Path("/tmp/emcp-pilots/scbench_home")
DEFAULT_WORK_DIR = Path("/tmp/emcp-w16c-scb-file-backup")

SUPPORTED_ARMS = ("TH-119", "TH-057", "TH-077", "TH-056")
DEFAULT_SAMPLES = (1, 2, 3, 4)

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
    "BRIEF.md",
    ".uv-cache",
    "_review_candidates.md",
    "_review_filtered.md",
    "_repoaudit_findings.md",
    "_symbolic_probe.py",
}

LOCK = threading.Lock()
ARM_TMP_LOCKS: dict[str, threading.Lock] = {
    "TH-056": threading.Lock(),
    "TH-057": threading.Lock(),
    "TH-077": threading.Lock(),
}


def log(msg: str) -> None:
    with LOCK:
        print(msg, flush=True)


def parse_agy_usage(stdout: str) -> dict[str, Any]:
    """Parse `agy --output-format stream-json` usage consistently across runners."""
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
    cache_tok = int(usage.get("cache_read_tokens") or 0)
    out_tok = int(usage.get("output_tokens") or fallback_out or 0)
    think_tok = int(usage.get("thinking_tokens") or 0)
    tot_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
    return {
        "status": result_ev.get("status", "UNKNOWN"),
        "turns": int(result_ev.get("num_turns") or 0),
        "input_tokens": in_tok,
        "cache_read_tokens": cache_tok,
        "output_tokens": out_tok,
        "thinking_tokens": think_tok,
        "total_tokens": tot_tok,
    }


def run_proc_with_pg_timeout(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
    timeout_s: int,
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
    """Run one `agy` pass in `ws` with retry on transient 0-turn/0-token crash."""
    env = os.environ.copy()
    prompt_file = ws / prompt_filename
    rc = 0
    stdout = ""
    stderr = ""
    wall_s = 0.0
    timed_out = False
    usage: dict[str, Any] = {}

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
            rc, stdout, stderr, wall_s, timed_out = run_proc_with_pg_timeout(
                cmd, ws, env, timeout_s + 30
            )
            usage = parse_agy_usage(stdout)
            if (
                rc != 0
                and not timed_out
                and usage["turns"] == 0
                and usage["total_tokens"] == 0
                and attempt == 0
            ):
                log(f"RETRY {log_dir.name}/{pass_name} rc={rc} turns=0 tok=0 after 15s")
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

    return {
        "pass_name": pass_name,
        "rc": rc,
        "timed_out": timed_out,
        "wall_s": wall_s,
        **usage,
    }


def load_prompts() -> tuple[list[Path], list[str], str]:
    prompt_files = sorted(PROMPTS_DIR.glob("part_*.md"))
    if len(prompt_files) != 4:
        raise FileNotFoundError(f"Expected 4 prompt files in {PROMPTS_DIR}, found {len(prompt_files)}")
    texts = [pf.read_text(encoding="utf-8") for pf in prompt_files]
    full_spec = "\n\n---\n\n".join(
        f"# Checkpoint {i} Specification\n\n{txt.strip()}"
        for i, txt in enumerate(texts, start=1)
    )
    return prompt_files, texts, full_spec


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
    """Run official SlopCodeBench checkpoint_4 evaluation (89 tests) on `ws`."""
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
        "checkpoint_4",
        "-e",
        "configs/environments/local-py.yaml",
        "--json",
    ]
    rc, stdout, stderr, eval_wall_s, timed_out = run_proc_with_pg_timeout(
        cmd, SCB_DIR, env, EVAL_TIMEOUT_S
    )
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
    """Build exact 1:1 outcomes matching existing `ctrl-scb-file_backup-hydrogen-var-*` runs."""
    passed_clamped = max(0, min(int(passed), pinned_total))
    outcomes: list[dict[str, Any]] = []
    for idx in range(pinned_total):
        outcomes.append(
            {
                "item_id": f"scb-file_backup_case_{idx:03d}",
                "split": "eval",
                "category": "scb-file_backup",
                "status": "passed" if idx < passed_clamped else "failed",
                "duration_ms": 1.0,
            }
        )
    return outcomes


def get_repoaudit_prompt() -> str:
    """Exact TH-106 RepoAudit Stage 2 prompt from run_w15_scb_file_backup.py."""
    cleanup_footer = (
        "\n\nVerification & cleanup requirement: After applying fixes, test `backup_scheduler.py` end-to-end "
        "(ensuring `requirements.txt` is up to date), and delete any temporary review/scratch files "
        "(`_review_*.md`, `_repoaudit_*.md`, `_symbolic_*.py`) before finishing. Do NOT delete `backup_scheduler.py` "
        "or `requirements.txt`."
    )
    return (
        "[TH-106 STAGE 2 — RepoAudit DEMAND-DRIVEN CALL-GRAPH PATH AUDITING]\n"
        "Perform a four-step autonomous RepoAudit of the Python backup scheduler (`backup_scheduler.py` and any helper modules) "
        "in the current directory against `SPEC.md`:\n\n"
        "Step 1 (Initiator): Identify every entry point — CLI argument parser, YAML/schedule loader & validator, "
        "timezone/window scheduler, glob matcher, filesystem walker, `full`/`verify`/`pack` strategy engines, "
        "incremental destination & tar state loaders, and compact JSONL event emitters.\n"
        "Step 2 (Explorer): Starting from each entry point, trace inter-procedural caller -> callee data flows "
        "across functions and modules (keeping an explicit audit memory in `_repoaudit_findings.md`). Track how "
        "YAML config fields, timestamps/timezones, relative `mount://` and `backup://` paths, glob patterns, "
        "file bytes/hashes, tar entries, pack boundaries (`max_pack_bytes`), and event fields propagate from input to output.\n"
        "Step 3 (Validator): For every candidate bug discovered by the Explorer, check path-condition satisfiability: "
        "verify that a concrete CLI invocation + schedule + filesystem state can actually reach the buggy branch and "
        "produce output or disk state that violates `SPEC.md`. Discard any infeasible or unreachable findings.\n"
        "Step 4 (Fix): Patch all validated defects, verify each validated call-graph path with targeted checks, "
        "and ensure zero regressions."
        + cleanup_footer
    )


def cleanup_catalog_tmp(arm: str, ws: Path) -> None:
    tmp_map = {
        "TH-056": [Path("/tmp/emcp_th056_cov_tests.py"), ws / ".coverage"],
        "TH-057": [Path("/tmp/emcp_th057_mut_tests.py")],
        "TH-077": [Path("/tmp/emcp_th077_lessons.md")],
    }
    for p in tmp_map.get(arm, []):
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass


def run_4cp_build(
    *,
    ws: Path,
    prompt_texts: list[str],
    log_dir: Path,
    model: str,
    arm_for_catalog: str | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Run the 4 sequential checkpoints (part_1..4.md) in `ws`."""
    passes: list[dict[str, Any]] = []
    timed_out = False
    for idx, raw_prompt in enumerate(prompt_texts, start=1):
        prompt = raw_prompt
        if arm_for_catalog is not None:
            prompt = tc.apply_build_prompt(prompt, arm_for_catalog)
        res = run_agy_pass(
            ws=ws,
            prompt_text=prompt,
            prompt_filename="PROMPT.md",
            log_dir=log_dir,
            pass_name=f"cp{idx}_build",
            model=model,
            timeout_s=CP_TIMEOUT_S,
        )
        passes.append(res)
        if res["timed_out"]:
            timed_out = True
            break
    return passes, timed_out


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
    run_id = f"w16c-{arm.lower()}-{BENCHMARK_ID}-s{sample}"
    run_root = work_dir / "workspaces" / run_id
    if run_root.exists():
        shutil.rmtree(run_root)
    run_root.mkdir(parents=True, exist_ok=True)
    log_dir = run_root / "logs"
    ws = run_root / "workspace"
    ws.mkdir(parents=True, exist_ok=True)

    ledger.start_run(
        run_id=run_id,
        benchmark_id=BENCHMARK_ID,
        benchmark_rev=BENCHMARK_REV,
        arm=arm,
        theory_id=arm,
        model=model,
        wave=WAVE,
    )

    stage1_passes: list[dict[str, Any]] = []
    stage2_passes: list[dict[str, Any]] = []
    timed_out = False

    if arm == "TH-119":
        # Stage 1: TH-065 MapCoder 4-Stage Pipeline build
        stage1_passes, timed_out = run_4cp_build(
            ws=ws,
            prompt_texts=prompt_texts,
            log_dir=log_dir,
            model=model,
            arm_for_catalog="TH-065",
        )
        # Stage 2: TH-106 RepoAudit review-and-fix against SPEC.md
        if not timed_out:
            (ws / "SPEC.md").write_text(full_spec, encoding="utf-8")
            try:
                r_res = run_agy_pass(
                    ws=ws,
                    prompt_text=get_repoaudit_prompt(),
                    prompt_filename="PROMPT_TH106_REPOAUDIT.md",
                    log_dir=log_dir,
                    pass_name="th106_repoaudit",
                    model=model,
                    timeout_s=REVIEW_TIMEOUT_S,
                )
                stage2_passes.append(r_res)
                if r_res["timed_out"]:
                    timed_out = True
            finally:
                spec_f = ws / "SPEC.md"
                if spec_f.exists():
                    try:
                        spec_f.unlink()
                    except OSError:
                        pass

    elif arm in ("TH-057", "TH-056"):
        # Stage 1: standard 4-checkpoint build
        stage1_passes, timed_out = run_4cp_build(
            ws=ws,
            prompt_texts=prompt_texts,
            log_dir=log_dir,
            model=model,
            arm_for_catalog=None,
        )
        # Stage 2: exact catalog post_build verify_prompt
        if not timed_out:
            v_prompt = tc.format_verify_prompt(arm, full_spec)
            with ARM_TMP_LOCKS[arm]:
                try:
                    cleanup_catalog_tmp(arm, ws)
                    v_res = run_agy_pass(
                        ws=ws,
                        prompt_text=v_prompt,
                        prompt_filename=f"PROMPT_{arm.replace('-', '_')}_VERIFY.md",
                        log_dir=log_dir,
                        pass_name=f"{arm.lower().replace('-', '')}_verify",
                        model=model,
                        timeout_s=REVIEW_TIMEOUT_S,
                    )
                    stage2_passes.append(v_res)
                    if v_res["timed_out"]:
                        timed_out = True
                finally:
                    cleanup_catalog_tmp(arm, ws)

    elif arm == "TH-077":
        # Stage 1: standard 4-checkpoint build
        stage1_passes, timed_out = run_4cp_build(
            ws=ws,
            prompt_texts=prompt_texts,
            log_dir=log_dir,
            model=model,
            arm_for_catalog=None,
        )
        # Stage 2: exact catalog two_round_post_build (Round 1 verify_prompt + Round 2 fix_prompt)
        if not timed_out:
            r1_prompt = tc.format_verify_prompt("TH-077", full_spec)
            r2_prompt = tc.format_fix_prompt("TH-077", full_spec)
            with ARM_TMP_LOCKS["TH-077"]:
                try:
                    cleanup_catalog_tmp("TH-077", ws)
                    r1_res = run_agy_pass(
                        ws=ws,
                        prompt_text=r1_prompt,
                        prompt_filename="PROMPT_TH077_ROUND1.md",
                        log_dir=log_dir,
                        pass_name="th077_round1",
                        model=model,
                        timeout_s=REVIEW_TIMEOUT_S,
                    )
                    stage2_passes.append(r1_res)
                    if r1_res["timed_out"]:
                        timed_out = True
                    else:
                        r2_res = run_agy_pass(
                            ws=ws,
                            prompt_text=r2_prompt,
                            prompt_filename="PROMPT_TH077_ROUND2.md",
                            log_dir=log_dir,
                            pass_name="th077_round2",
                            model=model,
                            timeout_s=REVIEW_TIMEOUT_S,
                        )
                        stage2_passes.append(r2_res)
                        if r2_res["timed_out"]:
                            timed_out = True
                finally:
                    cleanup_catalog_tmp("TH-077", ws)

    else:
        raise ValueError(f"Unsupported arm: {arm}")

    all_passes = stage1_passes + stage2_passes

    # Official held-out evaluation (zero oracle leakage)
    ev = eval_heldout_cp4(ws, run_root / "official_eval")

    stage1_tokens = sum(int(p.get("total_tokens") or 0) for p in stage1_passes)
    stage2_tokens = sum(int(p.get("total_tokens") or 0) for p in stage2_passes)
    stage1_wall_s = round(sum(float(p.get("wall_s") or 0.0) for p in stage1_passes), 2)
    stage2_wall_s = round(sum(float(p.get("wall_s") or 0.0) for p in stage2_passes), 2)

    total_tokens = stage1_tokens + stage2_tokens
    total_agent_wall = round(stage1_wall_s + stage2_wall_s, 2)
    total_wall = round(total_agent_wall + float(ev["eval_wall_s"]), 2)
    passed = int(ev["passed"])
    pass_rate = float(ev["pass_rate"])
    infra_fail = bool(ev["infrastructure_failure"])
    run_status = "failed" if infra_fail else "ok"

    outcomes = make_outcomes(passed, PINNED_TOTAL)
    ledger.append_outcomes(run_id, outcomes)
    ledger.complete_run(
        run_id,
        status=run_status,
        tokens=total_tokens,
        agent_time_s=total_agent_wall,
        failure_reason="infrastructure_failure or eval timeout" if infra_fail else None,
    )

    rec: dict[str, Any] = {
        "run_id": run_id,
        "benchmark_id": BENCHMARK_ID,
        "benchmark_rev": BENCHMARK_REV,
        "wave": WAVE,
        "model": model,
        "arm": arm,
        "theory_id": arm,
        "sample": sample,
        "status": run_status,
        "final_passed": passed,
        "final_total": PINNED_TOTAL,
        "final_pass_rate": pass_rate,
        "pass_counts": ev["pass_counts"],
        "total_counts": ev["total_counts"],
        "infrastructure_failure": infra_fail,
        "timed_out": timed_out,
        "stage1_tokens": stage1_tokens,
        "stage2_tokens": stage2_tokens,
        "total_tokens": total_tokens,
        "stage1_wall_s": stage1_wall_s,
        "stage2_wall_s": stage2_wall_s,
        "total_agent_wall_s": total_agent_wall,
        "eval_wall_s": ev["eval_wall_s"],
        "total_wall_s": total_wall,
        "passes": [
            {
                "pass_name": p["pass_name"],
                "rc": p["rc"],
                "timed_out": p["timed_out"],
                "wall_s": p["wall_s"],
                "turns": p["turns"],
                "total_tokens": p["total_tokens"],
            }
            for p in all_passes
        ],
    }

    with LOCK:
        results[:] = [r for r in results if r.get("run_id") != run_id]
        results.append(rec)
        results.sort(key=lambda r: (SUPPORTED_ARMS.index(r["arm"]) if r["arm"] in SUPPORTED_ARMS else 99, r["sample"]))
        results_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = results_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_path, results_path)

    log(
        f"[{run_id}] {passed}/{PINNED_TOTAL} ({pass_rate * 100:.1f}%) status={run_status} "
        f"s1_s={stage1_wall_s} s2_s={stage2_wall_s} eval_s={ev['eval_wall_s']} "
        f"tok={total_tokens} (s1={stage1_tokens},s2={stage2_tokens}) to={timed_out}"
    )
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description="Wave 16 Track 16C SlopCodeBench scb-file_backup Runner")
    ap.add_argument("--arms", nargs="+", default=list(SUPPORTED_ARMS), choices=list(SUPPORTED_ARMS))
    ap.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:4190")
    ap.add_argument("--force", action="store_true", help="Re-run even if run_id already ok in results JSON")
    args = ap.parse_args()

    results_path = args.results or (args.work_dir / "w16c_scb_file_backup_results.json")
    args.work_dir.mkdir(parents=True, exist_ok=True)

    _, prompt_texts, full_spec = load_prompts()

    ledger = LedgerClient(base_url=args.ledger_url, fail_open=True)
    health = ledger.health()
    log(f"Ledger {args.ledger_url} health: {health}")

    results: list[dict[str, Any]] = []
    if results_path.exists() and not args.force:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    done_ids = {r["run_id"] for r in results if r.get("status") == "ok"}

    # Interleave arms across samples so all arms stream live early
    jobs: list[tuple[str, int]] = []
    for sample in args.samples:
        for arm in args.arms:
            rid = f"w16c-{arm.lower()}-{BENCHMARK_ID}-s{sample}"
            if rid in done_ids:
                log(f"[SKIP] {rid} already ok in {results_path}")
                continue
            jobs.append((arm, sample))

    log(
        f"Launching {len(jobs)} runs across arms={args.arms} samples={args.samples} "
        f"model={args.model} workers={args.workers}"
    )
    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [
            pool.submit(
                run_one,
                arm,
                sample,
                model=args.model,
                work_dir=args.work_dir,
                prompt_texts=prompt_texts,
                full_spec=full_spec,
                ledger=ledger,
                results=results,
                results_path=results_path,
            )
            for arm, sample in jobs
        ]
        for fut in concurrent.futures.as_completed(futs):
            fut.result()

    log(f"\n=== WAVE 16C scb-file_backup COMPLETE in {time.monotonic() - t0:.1f}s ===")
    for arm in args.arms:
        rows = [r for r in results if r["arm"] == arm]
        if not rows:
            continue
        rates = [r["final_pass_rate"] for r in rows]
        toks = [r["total_tokens"] for r in rows]
        walls = [r["total_agent_wall_s"] for r in rows]
        log(
            f"  {arm:6s} | n={len(rows)} rates={[round(x*100,1) for x in rates]} "
            f"med={statistics.median(rates)*100:.1f}% "
            f"mean_tok={statistics.mean(toks):.0f} mean_wall={statistics.mean(walls):.1f}s"
        )


if __name__ == "__main__":
    main()
