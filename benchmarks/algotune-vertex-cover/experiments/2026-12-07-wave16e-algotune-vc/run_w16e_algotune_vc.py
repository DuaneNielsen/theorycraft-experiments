#!/usr/bin/env python3
"""Wave 16 Track 16E Experiment on AlgoTune Vertex Cover (TH-097 vs TH-116 vs TH-065).

Evaluates:
  - TH-097 (Hardened Clean-Slate Distilled Restart + Public argmax)
  - TH-116 (BoN-2: Best-of-2 Independent + Public argmax)
  - TH-065 (MapCoder 4-Stage Pipeline — single-stage build from theories_catalog.py)

on:
  - vertex_cover (benchmark_id="algotune-vertex-cover", benchmark_rev="v1")

at N=4 samples each (12 runs total), model="gemini-4-hydrogen-medium", wave="wave16".

Experimental Design Guarantees:
  1. For 2-program arms (TH-097, TH-116), both Round 1 and Round 2 run in separate isolated
     directories (`round1/`, `round2/`), preserving both `round1/solver.py` and
     `round2/solver.py` on disk permanently.
  2. Public-only selection (`public argmax`, ZERO held-out leakage):
     - Public harness uses seeds [11, 12, 13, 14, 15] (warmup 777) at n=10 with a strict
       30s per-program timeout.
     - Official held-out evaluator (`eval_at.py`) uses seeds [101, 102, 103, 104, 105]
       (warmup 999) at n=10 and is invoked ONLY on the winning candidate selected by
       public argmax (or the single candidate for TH-065).
  3. Live Theorycraft streaming via LedgerClient (EMCP_LEDGER_URL).

Example usage (on ledger-host via reverse SSH tunnel on port 14193):
  EMCP_LEDGER_URL=http://127.0.0.1:14193 \\
    python3 run_w16e_algotune_vc.py --workers 2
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

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_LIB = _SCRIPT_DIR.parents[1] / "lib"
if _REPO_LIB.is_dir() and str(_REPO_LIB) not in sys.path:
    sys.path.insert(0, str(_REPO_LIB))
_CANDIDATE_DIRS = [
    _SCRIPT_DIR.parent / "results-db",
    _SCRIPT_DIR,
    Path("/tmp/emcp-w16e-algotune-vc"),
    Path("/tmp/emcp-bench-survey"),
]
for _d in _CANDIDATE_DIRS:
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from emcp_ledger_client import LedgerClient  # noqa: E402

DEFAULT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_BASE_DIR = Path("/tmp/emcp-bench-survey")
DEFAULT_WORK_DIR = Path("/tmp/emcp-w16e-algotune-vc")
DEFAULT_ARMS = ("TH-097", "TH-116", "TH-065")
DEFAULT_TASKS = ("vertex_cover",)
DEFAULT_SAMPLES = (1, 2, 3, 4)
WAVE = "wave16"
BENCHMARK_REV = "v1"

PUBLIC_WARMUP_SEED = 777
PUBLIC_EVAL_SEEDS = (11, 12, 13, 14, 15)
PUBLIC_TIMEOUT_S = 30
HELDOUT_TIMEOUT_S = 60
BUILD_TIMEOUT_S = 600
DISTILL_TIMEOUT_S = 180
BRIEF_MAX_WORDS = 400

TASK_META: dict[str, dict[str, str]] = {
    "vertex_cover": {
        "benchmark_id": "algotune-vertex-cover",
        "item_id": "algotune_vertex_cover_suite",
    },
}

# Exact TH-065 build_prefix from projects/efficient-mcp/benchmarks/theories_catalog.py
TH065_BUILD_PREFIX = (
    "[MAPCODER 4-STAGE PIPELINE]\n"
    "Execute this task in 4 explicit stages:\n"
    "1. RETRIEVAL: Identify the relevant algorithms, language/library idioms, protocol/API semantics, and common failure modes for this class of problem.\n"
    "2. PLANNING: Design the concrete modules, data structures, function signatures, and control flow before editing code.\n"
    "3. CODE GENERATION: Implement the planned design cleanly and completely.\n"
    "4. DEBUGGING: Run targeted end-to-end tests against the specification, diagnose any discrepancies, and fix them until all checks pass."
)

LOCK = threading.Lock()


def parse_agy_usage(stdout: str) -> int:
    in_tok = out_tok = 0
    for line in stdout.splitlines():
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            ev = json.loads(s)
        except Exception:
            continue
        u = ev.get("usage") or (ev.get("result") or {}).get("usage") if isinstance(ev, dict) else None
        if isinstance(u, dict):
            in_tok = max(in_tok, int(u.get("input_tokens", 0) or u.get("prompt_tokens", 0) or 0))
            out_tok = max(out_tok, int(u.get("output_tokens", 0) or u.get("completion_tokens", 0) or 0))
    return in_tok + out_tok


def run_agy(ws: Path, prompt: str, model: str, timeout_s: int) -> tuple[int, int, float, bool]:
    """Write PROMPT.md in ws and invoke `agy`, returning (rc, tokens, wall_s, timed_out)."""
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
    t0 = time.time()
    timed_out = False
    try:
        p = subprocess.run(cmd, cwd=ws, capture_output=True, text=True, timeout=timeout_s + 30)
        rc, out = p.returncode, p.stdout
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        rc = -1
        out = exc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", errors="replace")
    return rc, parse_agy_usage(out), round(time.time() - t0, 1), timed_out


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
    """Exact single-agent AlgoTune control prompt (matching Wave 9 control & Wave 14)."""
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


def mapcoder_prompt(venv_py: Path) -> str:
    """Exact TH-065 MapCoder 4-stage build prompt."""
    return f"{TH065_BUILD_PREFIX}\n\n{build_prompt(venv_py)}"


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
    clamped = " ".join(words[:max_words]) + "\n\n[truncated to 400-word brief limit]"
    return clamped, max_words


def select_public_argmax(r1_pub: dict[str, Any], r2_pub: dict[str, Any]) -> int | None:
    """Return winning round (1 or 2) based strictly on public harness, or None if neither is valid."""
    n_pub = len(PUBLIC_EVAL_SEEDS)
    r1_ok = r1_pub["valid"] == n_pub and r1_pub["speedup"] > 0.0
    r2_ok = r2_pub["valid"] == n_pub and r2_pub["speedup"] > 0.0
    if r1_ok and r2_ok:
        return 2 if r2_pub["speedup"] > r1_pub["speedup"] else 1
    if r2_ok:
        return 2
    if r1_ok:
        return 1
    return None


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
    run_id = f"w16e-{arm.lower()}-{bench_id}-s{sample}"
    ws = work_dir / "workspaces" / run_id
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)

    r1_dir = ws / "round1"
    r2_dir = ws / "round2"
    venv_py = base_dir / "algotune-venv" / "bin" / "python"

    ledger.start_run(
        run_id=run_id,
        benchmark_id=bench_id,
        benchmark_rev=BENCHMARK_REV,
        arm=arm,
        theory_id=arm,
        model=model,
        wave=WAVE,
        overwrite=True,
    )

    distill_tok = 0
    distill_wall = 0.0
    distill_to = False
    brief_words = 0
    r2_tok = 0
    r2_wall = 0.0
    r2_to = False
    r2_pub: dict[str, Any] | None = None

    if arm == "TH-065":
        # Single-stage MapCoder 4-Stage Pipeline build
        setup_task_dir(base_dir, task, r1_dir)
        _, r1_tok, r1_wall, r1_to = run_agy(r1_dir, mapcoder_prompt(venv_py), model, timeout_s=BUILD_TIMEOUT_S)
        r1_pub = eval_public(base_dir, task, r1_dir)
        winner_round: int | None = 1
        heldout = eval_heldout(base_dir, task, r1_dir)
    elif arm in ("TH-116", "TH-097"):
        # --- Round 1 (identical independent build for both TH-116 and TH-097) ---
        setup_task_dir(base_dir, task, r1_dir)
        _, r1_tok, r1_wall, r1_to = run_agy(r1_dir, build_prompt(venv_py), model, timeout_s=BUILD_TIMEOUT_S)
        r1_pub = eval_public(base_dir, task, r1_dir)

        if arm == "TH-116":
            # Independent Round 2 build (BoN-2): zero shared context or brief
            setup_task_dir(base_dir, task, r2_dir)
            _, r2_tok, r2_wall, r2_to = run_agy(r2_dir, build_prompt(venv_py), model, timeout_s=BUILD_TIMEOUT_S)
        else:
            # TH-097: Lightweight distillation in isolated distill/ copy (round1/ is never touched!)
            distill_dir = ws / "distill"
            setup_task_dir(base_dir, task, distill_dir)
            if (r1_dir / "solver.py").exists():
                shutil.copy2(r1_dir / "solver.py", distill_dir / "solver.py")
            _, distill_tok, distill_wall, distill_to = run_agy(
                distill_dir, distill_prompt(r1_pub), model, timeout_s=DISTILL_TIMEOUT_S
            )
            raw_brief = (distill_dir / "BRIEF.md").read_text(encoding="utf-8") if (distill_dir / "BRIEF.md").exists() else ""
            if not raw_brief.strip():
                raw_brief = (
                    f"Round 1 public result: {r1_pub['valid']}/{len(PUBLIC_EVAL_SEEDS)} valid, "
                    f"speedup={r1_pub['speedup']:.2f}x. Error: {r1_pub.get('err') or 'none'}. "
                    "Build a clean, fast, exact solver from scratch."
                )
            brief_text, brief_words = clamp_brief(raw_brief, BRIEF_MAX_WORDS)

            # Clean-slate Round 2 with ONLY description.txt, reference.py, and BRIEF.md
            setup_task_dir(base_dir, task, r2_dir)
            (r2_dir / "BRIEF.md").write_text(brief_text, encoding="utf-8")
            _, r2_tok, r2_wall, r2_to = run_agy(
                r2_dir, clean_slate_rebuild_prompt(venv_py), model, timeout_s=BUILD_TIMEOUT_S
            )

        # --- Public argmax selection (ZERO held-out leakage) ---
        r2_pub = eval_public(base_dir, task, r2_dir)
        winner_round = select_public_argmax(r1_pub, r2_pub)

        # --- Held-out evaluation ONLY on the selected winner ---
        if winner_round == 1:
            heldout = eval_heldout(base_dir, task, r1_dir)
        elif winner_round == 2:
            heldout = eval_heldout(base_dir, task, r2_dir)
        else:
            heldout = {
                "speedup": 0.0,
                "valid": 0,
                "per_seed": [],
                "err": f"both rounds failed public check (R1: {r1_pub['err']}; R2: {r2_pub['err']})"[:140],
            }
    else:
        raise ValueError(f"Unsupported arm: {arm}")

    total_tokens = r1_tok + distill_tok + r2_tok
    total_wall = round(r1_wall + distill_wall + r2_wall, 1)
    timed_out = r1_to or distill_to or r2_to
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
        "run_id": run_id,
        "benchmark_id": bench_id,
        "benchmark_rev": BENCHMARK_REV,
        "task": task,
        "wave": WAVE,
        "model": model,
        "arm": arm,
        "theory_id": arm,
        "sample": sample,
        "winner_round": winner_round,
        "round1_solver_exists": (r1_dir / "solver.py").exists(),
        "round2_solver_exists": (r2_dir / "solver.py").exists() if arm != "TH-065" else False,
        "round1_public": r1_pub,
        "round2_public": r2_pub,
        "heldout_speedup": speedup,
        "heldout_valid": valid,
        "heldout_per_seed": heldout.get("per_seed", []),
        "status": run_status,
        "err": err,
        "round1_tokens": r1_tok,
        "round1_wall_s": r1_wall,
        "distill_tokens": distill_tok,
        "distill_wall_s": distill_wall,
        "brief_words": brief_words,
        "round2_tokens": r2_tok,
        "round2_wall_s": r2_wall,
        "total_tokens": total_tokens,
        "total_wall_s": total_wall,
        "timed_out": timed_out,
    }

    with LOCK:
        results[:] = [r for r in results if r.get("run_id") != run_id]
        results.append(rec)
        results.sort(key=lambda r: (r["benchmark_id"], r["arm"], r["sample"]))
        results_path.parent.mkdir(parents=True, exist_ok=True)
        results_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    pub_str = (
        f"R1:{r1_pub['speedup']:.1f}x[{r1_pub['valid']}/5]"
        if r2_pub is None
        else f"R1:{r1_pub['speedup']:.1f}x[{r1_pub['valid']}/5], R2:{r2_pub['speedup']:.1f}x[{r2_pub['valid']}/5]"
    )
    print(
        f"[{run_id}] winner=R{winner_round} pub=({pub_str}) "
        f"heldout={speedup:.2f}x ({valid}/5) status={run_status} "
        f"wall={total_wall:.1f}s tok={total_tokens} err={err[:50]}",
        flush=True,
    )
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description="Wave 16E AlgoTune Vertex Cover Runner (TH-097 vs TH-116 vs TH-065)")
    ap.add_argument("--tasks", nargs="+", default=list(DEFAULT_TASKS), choices=list(DEFAULT_TASKS))
    ap.add_argument("--arms", nargs="+", default=list(DEFAULT_ARMS), choices=list(DEFAULT_ARMS))
    ap.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--base-dir", type=Path, default=DEFAULT_BASE_DIR)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:14193")
    ap.add_argument("--force", action="store_true", help="Re-run even if run_id already completed in results JSON")
    args = ap.parse_args()

    results_path = args.results or (args.work_dir / "w16e_algotune_vc_results.json")
    args.work_dir.mkdir(parents=True, exist_ok=True)

    ledger = LedgerClient(base_url=args.ledger_url, fail_open=True)
    health = ledger.health()
    print(f"Ledger {args.ledger_url} health: {health}", flush=True)

    results: list[dict[str, Any]] = []
    if results_path.exists() and not args.force:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    done_ids = {r["run_id"] for r in results if r.get("status") == "ok"}

    # Interleave arms across samples so all arms stream live early
    jobs: list[tuple[str, str, int]] = []
    for sample in args.samples:
        for task in args.tasks:
            for arm in args.arms:
                bench_id = TASK_META[task]["benchmark_id"]
                rid = f"w16e-{arm.lower()}-{bench_id}-s{sample}"
                if rid in done_ids:
                    print(f"[SKIP] {rid} already completed in {results_path}", flush=True)
                    continue
                jobs.append((arm, task, sample))

    print(
        f"Launching {len(jobs)} runs across tasks={args.tasks} arms={args.arms} "
        f"samples={args.samples} model={args.model} workers={args.workers}",
        flush=True,
    )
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

    print(f"\n=== WAVE 16E ALGOTUNE VERTEX COVER COMPLETE in {time.time() - t_start:.1f}s ===", flush=True)
    for task in args.tasks:
        bench_id = TASK_META[task]["benchmark_id"]
        for arm in args.arms:
            rows = [r for r in results if r["task"] == task and r["arm"] == arm]
            if not rows:
                continue
            vals = [r["heldout_speedup"] for r in rows]
            ok_n = sum(1 for r in rows if r["status"] == "ok")
            r1_wins = sum(1 for r in rows if r["winner_round"] == 1)
            r2_wins = sum(1 for r in rows if r["winner_round"] == 2)
            toks = [r["total_tokens"] for r in rows]
            walls = [r["total_wall_s"] for r in rows]
            print(
                f"  {bench_id} | {arm}: valid={ok_n}/{len(rows)} "
                f"winners=(R1:{r1_wins}, R2:{r2_wins}) "
                f"speedups={vals} median={statistics.median(vals):.2f}x "
                f"mean_tok={statistics.mean(toks):.0f} mean_wall={statistics.mean(walls):.1f}s",
                flush=True,
            )


if __name__ == "__main__":
    main()
