#!/usr/bin/env python3
"""Q2W23 Neon algotune-vanderpol Power-Up Runner (1800s Per-Round Timeout).

Powers up Neon (`gemini-4-neon-medium`) `algotune-vanderpol` at a fair 1800s
per-round build timeout on EVERY arm alike (+3 new runs per arm, samples 5..7,
pooled with Wave 20's N=4 to reach N=7 attempted / N=6+ ok):
  - CONTROL: Single-agent AlgoTune build (N=3 new, 1800s timeout)
  - TH-120:  Best-of-3 Independent + Public argmax (N=3 new, 1800s/round)
  - TH-097:  Hardened Clean-Slate Distilled Restart + Public argmax (N=3 new, 1800s/round)

Benchmark:
  - ode_stiff_vanderpol (benchmark_id="algotune-vanderpol")

Total: 3 arms x 1 benchmark x N=3 = 9 new runs, model="gemini-4-neon-medium",
wave="wave23-neon-vanderpol-1800s".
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
for _d in (Path("/tmp/emcp-bench-survey"), Path("/tmp/emcp-q2w23-neon-vanderpol"), _REPO_LIB, _SCRIPT_DIR):
    if _d.is_dir():
        sys.path.insert(0, str(_d))

from emcp_ledger_client import LedgerClient  # noqa: E402

os.environ.setdefault("EMCP_QUESTION", "Q2")

DEFAULT_MODEL = "gemini-4-neon-medium"
DEFAULT_BASE_DIR = Path("/tmp/emcp-bench-survey")
DEFAULT_WORK_DIR = Path("/tmp/emcp-q2w23-neon-vanderpol")
SUPPORTED_ARMS = ("CONTROL", "TH-120", "TH-097")
DEFAULT_TASKS = ("ode_stiff_vanderpol",)
DEFAULT_SAMPLES = (5, 6, 7)
WAVE = "wave23-neon-vanderpol-1800s"

PUBLIC_WARMUP_SEED = 777
PUBLIC_EVAL_SEEDS = (11, 12, 13, 14, 15)
PUBLIC_TIMEOUT_S = 30
HELDOUT_TIMEOUT_S = 60
BUILD_TIMEOUT_S = 1800
DISTILL_TIMEOUT_S = 300
BRIEF_MAX_WORDS = 400

TASK_META: dict[str, dict[str, str]] = {
    "ode_stiff_vanderpol": {
        "benchmark_id": "algotune-vanderpol",
        "item_id": "algotune_ode_stiff_vanderpol_suite",
    },
    "pde_burgers1d": {
        "benchmark_id": "algotune-burgers",
        "item_id": "algotune_pde_burgers1d_suite",
    },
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
        "turns": int(result_ev.get("num_turns") or 0),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": tot_tok,
    }


def run_proc_with_pg_timeout(
    cmd: list[str], cwd: Path, timeout_s: int
) -> tuple[int, str, str, float, bool]:
    t0 = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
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
    wall_s = round(time.monotonic() - t0, 1)
    return rc, stdout or "", stderr or "", wall_s, timed_out


def run_agy(ws: Path, prompt: str, model: str, timeout_s: int, log_prefix: Path) -> tuple[int, int, float, bool]:
    (ws / "PROMPT.md").write_text(prompt, encoding="utf-8")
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
    rc, stdout, stderr, wall_s, timed_out = 0, "", "", 0.0, False
    usage: dict[str, Any] = {"turns": 0, "total_tokens": 0}
    for attempt in range(2):
        rc, stdout, stderr, wall_s, timed_out = run_proc_with_pg_timeout(cmd, ws, timeout_s + 30)
        usage = parse_agy_usage(stdout)
        if rc != 0 and not timed_out and usage["turns"] == 0 and usage["total_tokens"] == 0 and attempt == 0:
            time.sleep(15)
            continue
        break
    log_prefix.parent.mkdir(parents=True, exist_ok=True)
    log_prefix.with_suffix(".jsonl").write_text(stdout, encoding="utf-8")
    if stderr:
        log_prefix.with_suffix(".stderr.txt").write_text(stderr, encoding="utf-8")
    return rc, int(usage["total_tokens"]), wall_s, timed_out


def _parse_last_json(stdout: str) -> dict[str, Any] | None:
    for line in reversed(stdout.splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                return json.loads(s)
            except Exception:
                continue
    return None


def eval_public(base_dir: Path, task: str, cand_dir: Path, timeout_s: int = PUBLIC_TIMEOUT_S) -> dict[str, Any]:
    if not (cand_dir / "solver.py").exists():
        return {"speedup": 0.0, "valid": 0, "per_seed": [], "err": "NO solver.py"}
    venv_py = base_dir / "algotune-venv" / "bin" / "python"
    algotune_root = str(base_dir / "AlgoTune")
    eval_code = f"""
import json, statistics, sys, time
sys.path.insert(0, {algotune_root!r})
sys.path.insert(0, {str(cand_dir)!r})
from AlgoTuneTasks.base import Task
m = __import__("AlgoTuneTasks.{task}.{task}", fromlist=["*"])
tcls = [v for v in vars(m).values() if isinstance(v, type) and issubclass(v, Task) and v is not Task][0]
t = tcls()
from solver import Solver
s = Solver()
p0 = t.generate_problem(n=10, random_seed={PUBLIC_WARMUP_SEED})
_ = s.solve(p0)
speedups, valid = [], 0
for seed in {list(PUBLIC_EVAL_SEEDS)!r}:
    prob = t.generate_problem(n=10, random_seed=seed)
    t0 = time.perf_counter(); _ = t.solve(prob); t_ref = time.perf_counter() - t0
    t0 = time.perf_counter(); cand = s.solve(prob); t_cand = time.perf_counter() - t0
    if t.is_solution(prob, cand):
        valid += 1
        speedups.append(t_ref / max(t_cand, 1e-9))
    else:
        speedups.append(0.0)
gm = statistics.geometric_mean(speedups) if valid == {len(PUBLIC_EVAL_SEEDS)} and all(x > 0 for x in speedups) else 0.0
print(json.dumps({{"speedup": round(gm, 2), "valid": valid, "per_seed": [round(x, 1) for x in speedups]}}))
"""
    try:
        er = subprocess.run([str(venv_py), "-c", eval_code], cwd=cand_dir, capture_output=True, text=True, timeout=timeout_s)
        if er.returncode == 0:
            d = _parse_last_json(er.stdout)
            if d is not None:
                return {
                    "speedup": float(d["speedup"]),
                    "valid": int(d["valid"]),
                    "per_seed": list(d.get("per_seed", [])),
                    "err": "" if int(d["valid"]) == len(PUBLIC_EVAL_SEEDS) else f"public valid {d['valid']}/{len(PUBLIC_EVAL_SEEDS)}",
                }
        err_line = (er.stderr or er.stdout or f"rc={er.returncode}").strip().splitlines()
        return {"speedup": 0.0, "valid": 0, "per_seed": [], "err": (err_line[-1] if err_line else "public eval err")[:120]}
    except subprocess.TimeoutExpired:
        return {"speedup": 0.0, "valid": 0, "per_seed": [], "err": f"PUBLIC EVAL TIMEOUT ({timeout_s}s)"}


def eval_heldout(base_dir: Path, task: str, cand_dir: Path, timeout_s: int = HELDOUT_TIMEOUT_S) -> dict[str, Any]:
    if not (cand_dir / "solver.py").exists():
        return {"speedup": 0.0, "valid": 0, "per_seed": [], "err": "NO solver.py"}
    venv_py = base_dir / "algotune-venv" / "bin" / "python"
    eval_script = base_dir / "eval_at.py"
    try:
        er = subprocess.run([str(venv_py), str(eval_script), task, str(cand_dir)], cwd=cand_dir, capture_output=True, text=True, timeout=timeout_s)
        if er.returncode == 0:
            d = _parse_last_json(er.stdout)
            if d is not None:
                return {
                    "speedup": float(d["speedup"]),
                    "valid": int(d["valid"]),
                    "per_seed": list(d.get("per_seed", [])),
                    "err": "" if int(d["valid"]) == 5 else f"heldout valid {d['valid']}/5",
                }
        err_line = (er.stderr or er.stdout or f"rc={er.returncode}").strip().splitlines()
        return {"speedup": 0.0, "valid": 0, "per_seed": [], "err": (err_line[-1] if err_line else "heldout eval err")[:120]}
    except subprocess.TimeoutExpired:
        return {"speedup": 0.0, "valid": 0, "per_seed": [], "err": f"HELDOUT EVAL TIMEOUT ({timeout_s}s)"}


def setup_task_dir(base_dir: Path, task: str, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    tdir = base_dir / "AlgoTune" / "AlgoTuneTasks" / task
    shutil.copy2(tdir / "description.txt", dest / "description.txt")
    shutil.copy2(tdir / f"{task}.py", dest / "reference.py")


def build_prompt(venv_py: Path) -> str:
    return (
        "You are optimizing a numerical/algorithmic Python function for maximum speedup while preserving 100% correctness.\n"
        "Read `description.txt` and `reference.py` in the current directory.\n"
        f"The Python environment with numpy, scipy, numba, cython, networkx, ortools, python-sat is at `{venv_py}`.\n\n"
        "Write `solver.py` in the current directory defining a class `Solver` with method `solve(self, problem, **kwargs)` "
        "that returns a valid solution (passing `is_solution` in `reference.py`) as fast as possible.\n"
        f"You may use NumPy, SciPy, Numba, Cython, or compiled C/C++ extensions (`g++` is installed) — just make sure "
        f"`Solver().solve(problem)` works cleanly when imported from `solver.py` with `{venv_py}`.\n"
        "Test correctness and benchmark your speedup against `reference.py` before finishing."
    )


def distill_prompt(r1_pub: dict[str, Any]) -> str:
    status_line = (
        f"Public validation: {r1_pub['valid']}/{len(PUBLIC_EVAL_SEEDS)} valid, "
        f"public geometric-mean speedup = {r1_pub['speedup']:.2f}x"
        + (f" (error: {r1_pub['err']})" if r1_pub.get("err") else "")
    )
    return (
        "[TH-097 DISTILLATION — COMPACT ALGORITHMIC BRIEF (<400 WORDS, NO RAW CODE)]\n"
        "Inspect `description.txt`, `reference.py`, and the Round 1 attempt `solver.py` (if present) in this directory.\n"
        f"Observed Round 1 public benchmark result: {status_line}.\n\n"
        "Write a concise, strictly factual `BRIEF.md` under 350 words (HARD LIMIT: <400 words) with ZERO raw code pasted.\n"
        "Include ONLY:\n"
        "1. **Round 1 Approach:** What mathematical, numerical, or implementation strategy Round 1 used.\n"
        "2. **Measured Public Performance & Bottleneck:** The measured public speedup, any validity/stability issues, "
        "and the primary remaining runtime bottleneck or algorithmic ceiling.\n"
        "3. **2–3 Concrete Unexplored Optimization Ideas:** Specific, high-leverage algorithmic or compiled-code ideas "
        "(e.g., solver method, Jacobian/step-size/memory layout, C++/Cython/SIMD, precomputation) that a fresh clean-slate "
        "implementation should pursue to beat Round 1 while passing 100% of `is_solution` checks.\n\n"
        "Do NOT paste code snippets, do NOT modify `solver.py`, and keep `BRIEF.md` crisp and under 350 words."
    )


def clean_slate_rebuild_prompt(venv_py: Path) -> str:
    return (
        "[TH-097 ROUND 2 — CLEAN-SLATE REBUILD FROM DISTILLED BRIEF]\n"
        "You are starting in a brand-new, clean workspace with `description.txt`, `reference.py`, and `BRIEF.md` "
        "(a compact algorithmic brief distilled from an earlier attempt).\n"
        f"The Python environment with numpy, scipy, numba, cython, networkx, ortools, python-sat is at `{venv_py}` (`g++` is also installed).\n\n"
        "Write a brand-new, clean `solver.py` in the current directory defining a class `Solver` with method "
        "`solve(self, problem, **kwargs)` that beats the Round 1 bottleneck described in `BRIEF.md` while passing 100% "
        "of `is_solution` checks in `reference.py`.\n"
        "IMPORTANT: Write a working, verified `solver.py` early and iterate on it — never leave the directory without "
        "a valid, tested `solver.py`. Benchmark and verify exact correctness against `reference.py` before finishing."
    )


def clamp_brief(text: str, max_words: int = BRIEF_MAX_WORDS) -> tuple[str, int]:
    words = text.split()
    if len(words) <= max_words:
        return text, len(words)
    return " ".join(words[:max_words]) + "\n\n[truncated to 400-word brief limit]", max_words


def select_public_argmax(round_pubs: list[dict[str, Any]]) -> int | None:
    n_pub = len(PUBLIC_EVAL_SEEDS)
    best_idx: int | None = None
    best_speedup = 0.0
    for idx, pub in enumerate(round_pubs, start=1):
        if pub["valid"] == n_pub and pub["speedup"] > best_speedup:
            best_speedup = pub["speedup"]
            best_idx = idx
    return best_idx


def run_one(
    arm: str,
    task: str,
    sample: int,
    *,
    model: str,
    base_dir: Path,
    work_dir: Path,
    ledger: LedgerClient,
    results: list[dict[str, Any]],
    results_path: Path,
) -> dict[str, Any]:
    meta = TASK_META[task]
    bench_id = meta["benchmark_id"]
    item_id = meta["item_id"]
    local_key = f"q2w23-{arm.lower()}-{bench_id}-neon1800-s{sample}"

    start_resp = ledger.start_run(
        run_id="",
        benchmark_id=bench_id,
        arm=arm,
        theory_id=None if arm == "CONTROL" else arm,
        model=model,
        wave=WAVE,
    )
    run_id = (start_resp or {}).get("run_id") or local_key

    ws = work_dir / "workspaces" / local_key
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)
    log_dir = ws / "logs"
    venv_py = base_dir / "algotune-venv" / "bin" / "python"

    round_dirs: list[Path] = []
    round_pubs: list[dict[str, Any]] = []
    round_toks: list[int] = []
    round_walls: list[float] = []
    round_tos: list[bool] = []
    distill_tok = 0
    distill_wall = 0.0
    distill_to = False
    brief_words = 0

    if arm == "CONTROL":
        r1_dir = ws / "round1"
        setup_task_dir(base_dir, task, r1_dir)
        _, t1, w1, to1 = run_agy(r1_dir, build_prompt(venv_py), model, BUILD_TIMEOUT_S, log_dir / "round1")
        round_dirs.append(r1_dir)
        round_toks.append(t1)
        round_walls.append(w1)
        round_tos.append(to1)
        winner_round = 1
        heldout = eval_heldout(base_dir, task, r1_dir)
    elif arm == "TH-120":
        for r_idx in range(1, 4):
            r_dir = ws / f"round{r_idx}"
            setup_task_dir(base_dir, task, r_dir)
            _, rt, rw, rto = run_agy(r_dir, build_prompt(venv_py), model, BUILD_TIMEOUT_S, log_dir / f"round{r_idx}")
            rpub = eval_public(base_dir, task, r_dir)
            round_dirs.append(r_dir)
            round_pubs.append(rpub)
            round_toks.append(rt)
            round_walls.append(rw)
            round_tos.append(rto)
        winner_round = select_public_argmax(round_pubs)
        if winner_round is not None:
            heldout = eval_heldout(base_dir, task, round_dirs[winner_round - 1])
        else:
            errs = "; ".join(f"R{i+1}: {p['err']}" for i, p in enumerate(round_pubs))
            heldout = {"speedup": 0.0, "valid": 0, "per_seed": [], "err": f"all 3 rounds failed public ({errs})"[:160]}
    elif arm == "TH-097":
        r1_dir = ws / "round1"
        setup_task_dir(base_dir, task, r1_dir)
        _, t1, w1, to1 = run_agy(r1_dir, build_prompt(venv_py), model, BUILD_TIMEOUT_S, log_dir / "round1")
        r1_pub = eval_public(base_dir, task, r1_dir)
        round_dirs.append(r1_dir)
        round_pubs.append(r1_pub)
        round_toks.append(t1)
        round_walls.append(w1)
        round_tos.append(to1)

        distill_dir = ws / "distill"
        setup_task_dir(base_dir, task, distill_dir)
        if (r1_dir / "solver.py").exists():
            shutil.copy2(r1_dir / "solver.py", distill_dir / "solver.py")
        _, distill_tok, distill_wall, distill_to = run_agy(
            distill_dir, distill_prompt(r1_pub), model, DISTILL_TIMEOUT_S, log_dir / "distill"
        )
        raw_brief = (distill_dir / "BRIEF.md").read_text(encoding="utf-8") if (distill_dir / "BRIEF.md").exists() else ""
        if not raw_brief.strip():
            raw_brief = f"Round 1 public result: {r1_pub['valid']}/5 valid, speedup={r1_pub['speedup']:.2f}x. Build a faster exact solver from scratch."
        brief_text, brief_words = clamp_brief(raw_brief, BRIEF_MAX_WORDS)

        r2_dir = ws / "round2"
        setup_task_dir(base_dir, task, r2_dir)
        (r2_dir / "BRIEF.md").write_text(brief_text, encoding="utf-8")
        _, t2, w2, to2 = run_agy(r2_dir, clean_slate_rebuild_prompt(venv_py), model, BUILD_TIMEOUT_S, log_dir / "round2")
        r2_pub = eval_public(base_dir, task, r2_dir)
        round_dirs.append(r2_dir)
        round_pubs.append(r2_pub)
        round_toks.append(t2)
        round_walls.append(w2)
        round_tos.append(to2)

        winner_round = select_public_argmax(round_pubs)
        if winner_round is not None:
            heldout = eval_heldout(base_dir, task, round_dirs[winner_round - 1])
        else:
            heldout = {"speedup": 0.0, "valid": 0, "per_seed": [], "err": f"both rounds failed public (R1:{r1_pub['err']}; R2:{r2_pub['err']})"[:160]}
    else:
        raise ValueError(f"Unsupported arm: {arm}")

    round_timed_out = [to or (w >= BUILD_TIMEOUT_S - 5) for to, w in zip(round_tos, round_walls)]
    distill_timed_out = bool(distill_to or (distill_wall >= DISTILL_TIMEOUT_S - 5))
    total_tokens = sum(round_toks) + distill_tok
    total_wall = round(sum(round_walls) + distill_wall, 1)
    timed_out = any(round_timed_out) or distill_timed_out
    leak_hits = scan_log_dir_for_leaks(log_dir)
    speedup = float(heldout["speedup"])
    valid = int(heldout["valid"])
    err = str(heldout.get("err") or "")
    if leak_hits:
        leak_msg = f"leak detected: {', '.join(leak_hits)}"
        err = f"{err}; {leak_msg}" if err else leak_msg
    is_ok = valid == 5 and speedup > 0.0 and not err and not leak_hits
    run_status = "ok" if is_ok else "failed"

    ledger.append_outcomes(
        run_id,
        [
            {
                "item_id": item_id,
                "split": "eval",
                "category": "algotune_speedup",
                "status": "passed" if is_ok else "failed",
                "numeric_value": speedup,
                "weight": 1.0,
                "duration_ms": round(total_wall * 1000.0, 1),
                "error": err or None,
            }
        ],
    )
    ledger.complete_run(
        run_id,
        status=run_status,
        tokens=total_tokens,
        agent_time_s=total_wall,
        failure_reason=err or (f"only {valid}/5 held-out valid" if not is_ok else None),
    )

    rec: dict[str, Any] = {
        "local_key": local_key,
        "run_id": run_id,
        "benchmark_id": bench_id,
        "task": task,
        "wave": WAVE,
        "model": model,
        "arm": arm,
        "theory_id": None if arm == "CONTROL" else arm,
        "sample": sample,
        "winner_round": winner_round,
        "round_public": round_pubs,
        "heldout_speedup": speedup,
        "heldout_valid": valid,
        "heldout_per_seed": heldout.get("per_seed", []),
        "status": run_status,
        "err": err,
        "round_tokens": round_toks,
        "round_walls_s": round_walls,
        "round_timed_out": round_timed_out,
        "distill_tokens": distill_tok,
        "brief_words": brief_words,
        "total_tokens": total_tokens,
        "total_wall_s": total_wall,
        "timed_out": timed_out,
        "distill_timed_out": distill_timed_out,
        "leak": bool(leak_hits),
        "leak_hits": leak_hits,
    }
    (ws / "run_summary.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")

    with LOCK:
        results[:] = [r for r in results if r.get("local_key") != local_key]
        results.append(rec)
        results.sort(key=lambda r: (r["benchmark_id"], r["arm"], r["sample"]))
        results_path.parent.mkdir(parents=True, exist_ok=True)
        results_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    pub_str = ", ".join(f"R{i+1}:{p['speedup']:.1f}x[{p['valid']}/5]" for i, p in enumerate(round_pubs))
    log(
        f"[{local_key} -> {run_id}] winner=R{winner_round} pub=({pub_str}) "
        f"heldout={speedup:.2f}x ({valid}/5) status={run_status} wall={total_wall:.1f}s to={round_timed_out} tok={total_tokens} err={err[:50]}"
    )
    return rec





LEAK_PATTERNS = (
    "eval_at.py",
    "heldout",
    "held_out",
    "--split eval",
    "--split heldout",
)

def audit_transcript_for_leaks(transcript: str, current_round_name: str = "") -> list[str]:
    """Scan agent stdout/stderr transcript for held-out evaluator or sibling-round access."""
    hits: list[str] = []
    low = transcript.lower()
    for pat in LEAK_PATTERNS:
        if pat.lower() in low:
            hits.append(pat)
    for sib in ("round1", "round2", "round3"):
        if sib != current_round_name and (f"../{sib}" in low or f"/{sib}/" in low):
            hits.append(f"sibling:{sib}")
    return hits

def scan_log_dir_for_leaks(log_dir: Path) -> list[str]:
    """Scan all agy transcript files (*.jsonl, *.stderr.txt) in log_dir for leaks."""
    leak_hits: list[str] = []
    if not log_dir.is_dir():
        return leak_hits
    for pattern in ("*.jsonl", "*.stderr.txt"):
        for lf in sorted(log_dir.glob(pattern)):
            rname = lf.name.split(".")[0]
            try:
                txt = lf.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for h in audit_transcript_for_leaks(txt, rname):
                tag_hit = f"{rname}:{h}"
                if tag_hit not in leak_hits:
                    leak_hits.append(tag_hit)
    return leak_hits


def format_smoke_results(rows: list[dict]) -> dict:
    """Format runner result rows to match plans/descriptors/smoke-results.schema.json."""
    out = []
    for r in rows:
        any_to = bool(r.get("timed_out") or any(r.get("round_timed_out") or []))
        leak_hits = r.get("leak_hits") or []
        entry = {
            "run_id": r.get("run_id", ""),
            "arm": r["arm"],
            "benchmark": r["benchmark_id"],
            "model": r["model"],
            "sample": r["sample"],
            "speedup_eval": r["heldout_speedup"] if r.get("status") == "ok" else None,
            "timed_out": any_to,
            "leak": bool(r.get("leak") or leak_hits),
            "leak_hits": leak_hits,
            "oracle_backend_counts": {},
            "tokens": r.get("total_tokens", 0),
            "status": r.get("status"),
        }
        if r.get("err"):
            entry["error"] = r["err"]
        out.append(entry)
    return {"runs": out}

def main() -> None:
    ap = argparse.ArgumentParser(description="Q2W23 Neon algotune-vanderpol Power-Up Runner (1800s timeout)")
    ap.add_argument("--tasks", nargs="+", default=list(DEFAULT_TASKS), choices=list(DEFAULT_TASKS))
    ap.add_argument("--arms", nargs="+", default=list(SUPPORTED_ARMS), choices=list(SUPPORTED_ARMS))
    ap.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--base-dir", type=Path, default=DEFAULT_BASE_DIR)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:14308")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    results_path = args.results or (args.work_dir / "q2w23_neon_vanderpol_results.json")
    args.work_dir.mkdir(parents=True, exist_ok=True)

    ledger = LedgerClient(base_url=args.ledger_url, fail_open=True)
    log(f"Ledger {args.ledger_url} health: {ledger.health()}")

    results: list[dict[str, Any]] = []
    if results_path.exists() and not args.force:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    done_keys = {r["local_key"] for r in results if r.get("status") == "ok"}

    jobs: list[tuple[str, str, int]] = []
    for task in args.tasks:
        for sample in args.samples:
            for arm in args.arms:
                bench_id = TASK_META[task]["benchmark_id"]
                lkey = f"q2w23-{arm.lower()}-{bench_id}-neon1800-s{sample}"
                if lkey in done_keys:
                    log(f"[SKIP] {lkey} already completed in {results_path}")
                    continue
                jobs.append((arm, task, sample))

    log(f"Launching {len(jobs)} Q2W23 Neon (1800s) vanderpol power-up runs across tasks={args.tasks} arms={args.arms} samples={args.samples} model={args.model} workers={args.workers}")
    t_start = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [
            ex.submit(
                run_one,
                arm,
                task,
                sample,
                model=args.model,
                base_dir=args.base_dir,
                work_dir=args.work_dir,
                ledger=ledger,
                results=results,
                results_path=results_path,
            )
            for arm, task, sample in jobs
        ]
        for f in concurrent.futures.as_completed(futs):
            f.result()

    log(f"\n=== Q2W23 NEON 1800s VANDERPOL POWER-UP COMPLETE in {time.time() - t_start:.1f}s ===")
    for task in args.tasks:
        bench_id = TASK_META[task]["benchmark_id"]
        for arm in args.arms:
            rows = [r for r in results if r["task"] == task and r["arm"] == arm]
            if not rows:
                continue
            vals = [r["heldout_speedup"] for r in rows]
            ok_n = sum(1 for r in rows if r["status"] == "ok")
            toks = [r["total_tokens"] for r in rows]
            walls = [r["total_wall_s"] for r in rows]
            log(
                f"  {bench_id} | {arm:7s}: ok={ok_n}/{len(rows)} "
                f"speedups={vals} median={statistics.median(vals):.2f}x "
                f"med_tok={statistics.median(toks):.0f} med_wall={statistics.median(walls):.1f}s"
            )


if __name__ == "__main__":
    main()
