#!/usr/bin/env python3
"""Wave 17A Compute-Matched BoN-3 (TH-120) Experiment on AlgoTune.

Evaluates:
  - TH-120 (BoN-3: Best-of-3 Independent + Public argmax)

across:
  - pde_burgers1d       (benchmark_id="algotune-burgers")
  - ode_stiff_vanderpol (benchmark_id="algotune-vanderpol")

at N=5 samples each (10 runs total), model="gemini-4-hydrogen-medium", wave="wave17a",
comparing directly against existing Wave 14 Hydrogen CONTROL (N=5), TH-116 BoN-2 (N=5),
and TH-097 Distilled Clean-Slate (N=5, which spent 2.70x-3.38x CONTROL tokens).

Experimental Design Guarantees:
  1. All 3 rounds run in separate isolated directories (`round1/`, `round2/`, `round3/`),
     preserving every `solver.py` on disk permanently.
  2. Public-only selection (`public argmax`, ZERO held-out leakage):
     - Public harness uses seeds [11, 12, 13, 14, 15] (warmup 777) at n=10 with 30s timeout.
     - Official held-out evaluator (`eval_at.py`) uses seeds [101, 102, 103, 104, 105]
       (warmup 999) at n=10 and is invoked ONLY on the winning candidate.
  3. Total tokens and wall time = Round 1 + Round 2 + Round 3.
  4. Live Theorycraft streaming via LedgerClient (EMCP_LEDGER_URL) with atomic auto-allocated run_id.

Example usage (on ledger-host via reverse SSH tunnel):
  EMCP_LEDGER_URL=http://127.0.0.1:14193 \\
    python3 run_w17a_algotune_bon3.py --tasks pde_burgers1d --samples 1 --workers 1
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
for _d in (_SCRIPT_DIR, Path("/tmp/emcp-w17a-algotune-bon3"), Path("/tmp/emcp-bench-survey")):
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from emcp_ledger_client import LedgerClient  # noqa: E402

THEORY_ID = "TH-120"
DEFAULT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_BASE_DIR = Path("/tmp/emcp-bench-survey")
DEFAULT_WORK_DIR = Path("/tmp/emcp-w17a-algotune-bon3")
DEFAULT_TASKS = ("pde_burgers1d", "ode_stiff_vanderpol")
DEFAULT_SAMPLES = (1, 2, 3, 4, 5)
WAVE = "wave17a"
N_ROUNDS = 3

PUBLIC_WARMUP_SEED = 777
PUBLIC_EVAL_SEEDS = (11, 12, 13, 14, 15)
PUBLIC_TIMEOUT_S = 30
HELDOUT_TIMEOUT_S = 60
BUILD_TIMEOUT_S = 600

TASK_META: dict[str, dict[str, str]] = {
    "pde_burgers1d": {
        "benchmark_id": "algotune-burgers",
        "item_id": "algotune_pde_burgers1d_suite",
    },
    "ode_stiff_vanderpol": {
        "benchmark_id": "algotune-vanderpol",
        "item_id": "algotune_ode_stiff_vanderpol_suite",
    },
}

LOCK = threading.Lock()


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
    """Write PROMPT.md in ws and invoke `agy`, with 1 retry on transient 0-turn/0-token crash."""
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
    """Evaluate cand_dir/solver.py on PUBLIC seeds [11..15] (warmup 777), strictly isolated from held-out."""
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
        er = subprocess.run(
            [str(venv_py), "-c", eval_code],
            cwd=cand_dir,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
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
    """Evaluate ONLY the winning candidate on the official held-out evaluator (eval_at.py, seeds 101..105)."""
    if not (cand_dir / "solver.py").exists():
        return {"speedup": 0.0, "valid": 0, "per_seed": [], "err": "NO solver.py"}

    venv_py = base_dir / "algotune-venv" / "bin" / "python"
    eval_script = base_dir / "eval_at.py"
    try:
        er = subprocess.run(
            [str(venv_py), str(eval_script), task, str(cand_dir)],
            cwd=cand_dir,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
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
    """Populate dest with ONLY description.txt and reference.py."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    tdir = base_dir / "AlgoTune" / "AlgoTuneTasks" / task
    shutil.copy2(tdir / "description.txt", dest / "description.txt")
    shutil.copy2(tdir / f"{task}.py", dest / "reference.py")


def build_prompt(venv_py: Path) -> str:
    """Exact single-agent AlgoTune control prompt (matching Wave 9 & Wave 14)."""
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


def select_public_argmax(round_pubs: list[dict[str, Any]]) -> int | None:
    """Return 1-based winning round based strictly on public harness, or None if none valid."""
    n_pub = len(PUBLIC_EVAL_SEEDS)
    best_idx: int | None = None
    best_speedup = 0.0
    for idx, pub in enumerate(round_pubs, start=1):
        if pub["valid"] == n_pub and pub["speedup"] > best_speedup:
            best_speedup = pub["speedup"]
            best_idx = idx
    return best_idx


def run_one(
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
    local_key = f"w17a-{THEORY_ID.lower()}-{bench_id}-s{sample}"

    start_resp = ledger.start_run(
        run_id="",
        benchmark_id=bench_id,
        arm=THEORY_ID,
        theory_id=THEORY_ID,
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

    for r_idx in range(1, N_ROUNDS + 1):
        r_dir = ws / f"round{r_idx}"
        setup_task_dir(base_dir, task, r_dir)
        _, r_tok, r_wall, r_to = run_agy(
            r_dir,
            build_prompt(venv_py),
            model,
            timeout_s=BUILD_TIMEOUT_S,
            log_prefix=log_dir / f"round{r_idx}",
        )
        r_pub = eval_public(base_dir, task, r_dir)
        round_dirs.append(r_dir)
        round_pubs.append(r_pub)
        round_toks.append(r_tok)
        round_walls.append(r_wall)
        round_tos.append(r_to)

    winner_round = select_public_argmax(round_pubs)
    if winner_round is not None:
        heldout = eval_heldout(base_dir, task, round_dirs[winner_round - 1])
    else:
        errs = "; ".join(f"R{i+1}: {p['err']}" for i, p in enumerate(round_pubs))
        heldout = {
            "speedup": 0.0,
            "valid": 0,
            "per_seed": [],
            "err": f"all 3 rounds failed public check ({errs})"[:160],
        }

    total_tokens = sum(round_toks)
    total_wall = round(sum(round_walls), 1)
    timed_out = any(round_tos)
    speedup = float(heldout["speedup"])
    valid = int(heldout["valid"])
    err = str(heldout.get("err") or "")
    is_ok = valid == 5 and speedup > 0.0 and not err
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
        "arm": THEORY_ID,
        "theory_id": THEORY_ID,
        "sample": sample,
        "winner_round": winner_round,
        "round_solvers_exist": [(d / "solver.py").exists() for d in round_dirs],
        "round_public": round_pubs,
        "heldout_speedup": speedup,
        "heldout_valid": valid,
        "heldout_per_seed": heldout.get("per_seed", []),
        "status": run_status,
        "err": err,
        "round_tokens": round_toks,
        "round_walls_s": round_walls,
        "total_tokens": total_tokens,
        "total_wall_s": total_wall,
        "timed_out": timed_out,
    }
    (ws / "run_summary.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")

    with LOCK:
        results[:] = [r for r in results if r.get("local_key") != local_key]
        results.append(rec)
        results.sort(key=lambda r: (r["benchmark_id"], r["sample"]))
        results_path.parent.mkdir(parents=True, exist_ok=True)
        results_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    pub_str = ", ".join(f"R{i+1}:{p['speedup']:.1f}x[{p['valid']}/5]" for i, p in enumerate(round_pubs))
    print(
        f"[{local_key} -> {run_id}] winner=R{winner_round} pub=({pub_str}) "
        f"heldout={speedup:.2f}x ({valid}/5) status={run_status} "
        f"wall={total_wall:.1f}s tok={total_tokens} err={err[:50]}",
        flush=True,
    )
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description="Wave 17A Compute-Matched BoN-3 (TH-120) AlgoTune Runner")
    ap.add_argument("--tasks", nargs="+", default=list(DEFAULT_TASKS), choices=list(DEFAULT_TASKS))
    ap.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--base-dir", type=Path, default=DEFAULT_BASE_DIR)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:14193")
    ap.add_argument("--force", action="store_true", help="Re-run even if local_key already completed")
    args = ap.parse_args()

    results_path = args.results or (args.work_dir / "w17a_algotune_bon3_results.json")
    args.work_dir.mkdir(parents=True, exist_ok=True)

    ledger = LedgerClient(base_url=args.ledger_url, fail_open=True)
    print(f"Ledger {args.ledger_url} health: {ledger.health()}", flush=True)

    results: list[dict[str, Any]] = []
    if results_path.exists() and not args.force:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    done_keys = {r["local_key"] for r in results if r.get("status") == "ok"}

    jobs: list[tuple[str, int]] = []
    for sample in args.samples:
        for task in args.tasks:
            bench_id = TASK_META[task]["benchmark_id"]
            lkey = f"w17a-{THEORY_ID.lower()}-{bench_id}-s{sample}"
            if lkey in done_keys:
                print(f"[SKIP] {lkey} already completed in {results_path}", flush=True)
                continue
            jobs.append((task, sample))

    print(
        f"Launching {len(jobs)} BoN-3 ({THEORY_ID}) runs across tasks={args.tasks} "
        f"samples={args.samples} model={args.model} workers={args.workers}",
        flush=True,
    )
    t_start = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [
            ex.submit(
                run_one,
                task,
                sample,
                model=args.model,
                base_dir=args.base_dir,
                work_dir=args.work_dir,
                ledger=ledger,
                results=results,
                results_path=results_path,
            )
            for task, sample in jobs
        ]
        for f in concurrent.futures.as_completed(futs):
            f.result()

    print(f"\n=== WAVE 17A BoN-3 COMPLETE in {time.time() - t_start:.1f}s ===", flush=True)
    for task in args.tasks:
        bench_id = TASK_META[task]["benchmark_id"]
        rows = [r for r in results if r["task"] == task]
        if not rows:
            continue
        vals = [r["heldout_speedup"] for r in rows]
        ok_n = sum(1 for r in rows if r["status"] == "ok")
        toks = [r["total_tokens"] for r in rows]
        walls = [r["total_wall_s"] for r in rows]
        print(
            f"  {bench_id} | {THEORY_ID}: valid={ok_n}/{len(rows)} "
            f"speedups={vals} median={statistics.median(vals):.2f}x "
            f"med_tok={statistics.median(toks):.0f} med_wall={statistics.median(walls):.1f}s",
            flush=True,
        )


if __name__ == "__main__":
    main()
