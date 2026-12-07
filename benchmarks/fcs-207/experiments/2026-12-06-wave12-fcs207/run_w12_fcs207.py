#!/usr/bin/env python3
"""Wave 12 Q2 Frontier-CS Problem 207 Experiment Runner (TH-065, TH-052, TH-082).

Runs TH-065 (MapCoder 4-Stage Pipeline), TH-052 (Parallel-Distill-Refine), and
TH-082 (Stacked Champions: ContractEval + LDB) x N=4 (12 runs total) on
Frontier-CS Problem 207 (`fcs-207`) using `gemini-4-hydrogen-medium`.

Protocol:
  - Build-time theories (TH-065, TH-052): start from a clean workspace containing
    ONLY `statement.txt` (ZERO leakage of hidden `testdata/` or `chk_207`).
  - Two-round post-build theory (TH-082): paired 1:1 to frozen Wave 9 Hydrogen
    control workspaces `fcs-207-s1..s4` (copying ONLY `statement.txt` and
    `solution.cpp`), recording both incremental and total (baseline + treatment)
    tokens and wall time.
  - Every run is evaluated post-hoc against `/tmp/emcp-bench-survey/Frontier-CS/
    algorithmic/problems/207/testdata/` using `/tmp/emcp-bench-survey/chk_207`.
  - Streams every run live into Theorycraft (`benchmark_id="fcs-207"`,
    `wave="wave12"`, `numeric_value=score`) via `LedgerClient(fail_open=True)`.

Example usage (on ledger-host):
  EMCP_LEDGER_URL=http://devhost:4190 \\
    python3 run_w12_fcs207.py --workers 3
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

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_LIB = _SCRIPT_DIR.parents[1] / "lib"
if _REPO_LIB.is_dir() and str(_REPO_LIB) not in sys.path:
    sys.path.insert(0, str(_REPO_LIB))
_CANDIDATE_DIRS = [
    _SCRIPT_DIR.parent / "results-db",
    _SCRIPT_DIR.parent / "benchmarks",
    _SCRIPT_DIR,
    Path("/tmp/emcp-w12-fcs207"),
    Path("/tmp/emcp-bench-survey"),
]
for _d in _CANDIDATE_DIRS:
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import theories_catalog as tc  # noqa: E402
from emcp_ledger_client import LedgerClient  # noqa: E402

DEFAULT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_BASE_DIR = Path("/tmp/emcp-bench-survey")
DEFAULT_WORK_DIR = Path("/tmp/emcp-w12-fcs207")
DEFAULT_ARMS = ("TH-065", "TH-052", "TH-082")
DEFAULT_SAMPLES = (1, 2, 3, 4)
BENCHMARK_ID = "fcs-207"
PROBLEM_ID = "207"
WAVE = "wave12"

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


def fcs_base_prompt() -> str:
    return (
        "You are solving an algorithmic optimization problem.\n"
        "Read `statement.txt` in the current directory (and `examples/` if present).\n"
        "Write a complete, self-contained C++20 solution in `solution.cpp` that compiles with "
        "`g++ -O2 -std=c++20 solution.cpp -o solution`.\n"
        "Test and verify `solution.cpp` locally and optimize its algorithmic objective score as high "
        "as possible within the per-case time limit."
    )


def eval_fcs_207(base_dir: Path, ws: Path) -> tuple[float, int, int, str]:
    """Compile and evaluate ws/solution.cpp against hidden fcs:207 testdata."""
    pdir = base_dir / "Frontier-CS" / "algorithmic" / "problems" / PROBLEM_ID
    chk = base_dir / f"chk_{PROBLEM_ID}"
    sol = ws / "solution.cpp"
    binp = ws / "eval_sol"
    if not sol.exists():
        return 0.0, 0, 0, "NO solution.cpp"
    c = subprocess.run(
        ["g++", "-O2", "-std=c++20", str(sol), "-o", str(binp)],
        capture_output=True,
        text=True,
    )
    if c.returncode != 0:
        return 0.0, 0, 0, "CE: " + c.stderr.strip().replace("\n", " ")[:120]

    in_files = sorted((pdir / "testdata").glob("*.in"))
    ratios: list[float] = []
    valid = 0
    err = ""
    tlim = 10.5
    for inf in in_files:
        ansf = inf.with_suffix(".ans")
        outf = ws / f"eval_out_{inf.stem}.txt"
        try:
            with inf.open("rb") as fi, outf.open("wb") as fo:
                r = subprocess.run(
                    [str(binp)],
                    stdin=fi,
                    stdout=fo,
                    stderr=subprocess.PIPE,
                    timeout=tlim,
                )
            if r.returncode != 0:
                ratios.append(0.0)
                err = err or f"RE(rc={r.returncode}) on {inf.name}"
                outf.unlink(missing_ok=True)
                continue
            cr = subprocess.run(
                [str(chk), str(inf), str(outf), str(ansf)],
                capture_output=True,
                text=True,
                timeout=15,
            )
            msg = (cr.stdout or "") + "\n" + (cr.stderr or "")
            outf.unlink(missing_ok=True)
            if cr.returncode in (0, 7):
                mb = re.search(r"Ratio:\s*([\d.]+)", msg)
                ratios.append(float(mb.group(1)) if mb else (1.0 if cr.returncode == 0 else 0.0))
                valid += 1
            else:
                ratios.append(0.0)
                err = err or msg.strip().replace("\n", " ")[:100]
        except subprocess.TimeoutExpired:
            ratios.append(0.0)
            outf.unlink(missing_ok=True)
            err = err or f"TLE on {inf.name}"
    binp.unlink(missing_ok=True)
    score = round(100.0 * sum(ratios) / len(in_files), 3) if in_files else 0.0
    return score, valid, len(in_files), err


def load_pilot_baselines(base_dir: Path) -> dict[int, dict[str, Any]]:
    """Load frozen Wave 9 Hydrogen baseline runs fcs-207-s1..s5."""
    pilot_path = base_dir / "fcs_pilot_results.json"
    rows = json.loads(pilot_path.read_text(encoding="utf-8"))
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        if str(r.get("problem_id")) == PROBLEM_ID:
            s = int(r["sample"])
            out[s] = {
                "run_id": r["run_id"],
                "ws": base_dir / "fcs_pilot_work" / r["run_id"],
                "score": float(r["score"]),
                "tokens": int(r["total_tokens"]),
                "wall_s": float(r["wall_s"]),
            }
    return out


def assert_no_leakage(ws: Path) -> None:
    """Verify no hidden eval files were copied into the agent workspace."""
    forbidden = {"testdata", "chk.cc", "chk_207", "config.yaml", "1.in", "2.in", "3.in", "1.ans", "2.ans", "3.ans"}
    present = {p.name for p in ws.iterdir()}
    leaked = present & forbidden
    if leaked:
        raise RuntimeError(f"LEAKAGE DETECTED in {ws}: {sorted(leaked)}")


def run_one(
    th_id: str,
    sample: int,
    *,
    model: str,
    base_dir: Path,
    work_dir: Path,
    baselines: dict[int, dict[str, Any]],
    ledger: LedgerClient,
    results: list[dict[str, Any]],
    results_path: Path,
) -> dict[str, Any]:
    theory = tc.THEORIES[th_id]
    kind = theory["kind"]
    run_id = f"w12-{th_id.lower()}-fcs-{PROBLEM_ID}-s{sample}"
    ws = work_dir / "workspaces" / run_id
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)

    pdir = base_dir / "Frontier-CS" / "algorithmic" / "problems" / PROBLEM_ID
    base_tokens = 0
    base_wall = 0.0
    paired_baseline: str | None = None
    timed_out = False

    ledger.start_run(
        run_id=run_id,
        benchmark_id=BENCHMARK_ID,
        arm=th_id,
        theory_id=th_id,
        model=model,
        wave=WAVE,
    )

    if kind == "build":
        shutil.copy2(pdir / "statement.txt", ws / "statement.txt")
        if (pdir / "examples").exists():
            shutil.copytree(pdir / "examples", ws / "examples")
        assert_no_leakage(ws)

        base_p = fcs_base_prompt()
        full_p = "\n\n".join(x for x in [theory["build_prefix"], base_p, theory["build_suffix"]] if x)
        _, inc_tok, inc_wall, timed_out = run_agy(ws, full_p, model, timeout_s=600)
    elif kind == "two_round_post_build":
        binfo = baselines[sample]
        paired_baseline = binfo["run_id"]
        src_ws: Path = binfo["ws"]
        shutil.copy2(src_ws / "statement.txt", ws / "statement.txt")
        shutil.copy2(src_ws / "solution.cpp", ws / "solution.cpp")
        assert_no_leakage(ws)

        base_tokens = int(binfo["tokens"])
        base_wall = float(binfo["wall_s"])
        spec_note = (
            "The specification is `statement.txt` and the implementation is `solution.cpp` "
            "(compile with `g++ -O2 -std=c++20 solution.cpp -o solution`). Optimize the objective score."
        )
        # Localize scratch contract script path so parallel workers never collide on /tmp.
        r1_body = theory["verify_prompt"].replace("/tmp/emcp_th082_contracts.py", "./emcp_th082_contracts.py")
        p1 = spec_note + "\n\n" + r1_body
        _, t1, w1, to1 = run_agy(ws, p1, model, timeout_s=360)

        p2 = spec_note + "\n\n" + theory["fix_prompt"]
        _, t2, w2, to2 = run_agy(ws, p2, model, timeout_s=360)

        inc_tok = t1 + t2
        inc_wall = round(w1 + w2, 1)
        timed_out = to1 or to2
    else:
        raise ValueError(f"Unsupported theory kind for Wave 12 fcs-207: {th_id} ({kind})")

    score, valid_cases, total_cases, err = eval_fcs_207(base_dir, ws)
    total_tokens = base_tokens + inc_tok
    total_wall = round(base_wall + inc_wall, 1)
    is_ok = score > 0.0 and valid_cases == total_cases and total_cases > 0 and not err
    run_status = "ok" if is_ok else ("timeout" if timed_out else "failed")

    ledger.append_outcomes(
        run_id,
        [
            {
                "item_id": f"{BENCHMARK_ID}_eval",
                "split": "eval",
                "category": "fcs",
                "status": "passed" if is_ok else "failed",
                "numeric_value": float(score),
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
        failure_reason=err or (f"only {valid_cases}/{total_cases} valid" if not is_ok else None),
    )

    rec: dict[str, Any] = {
        "run_id": run_id,
        "benchmark_id": BENCHMARK_ID,
        "wave": WAVE,
        "model": model,
        "theory_id": th_id,
        "theory_name": theory["name"],
        "kind": kind,
        "sample": sample,
        "paired_baseline": paired_baseline,
        "score": score,
        "valid_cases": valid_cases,
        "total_cases": total_cases,
        "detail": f"{valid_cases}/{total_cases} valid",
        "status": run_status,
        "timed_out": timed_out,
        "err": err,
        "inc_tokens": inc_tok,
        "inc_wall_s": round(inc_wall, 1),
        "base_tokens": base_tokens,
        "base_wall_s": round(base_wall, 1),
        "total_tokens": total_tokens,
        "total_wall_s": total_wall,
    }
    with LOCK:
        results[:] = [r for r in results if r.get("run_id") != run_id]
        results.append(rec)
        results.sort(key=lambda r: (r["theory_id"], r["sample"]))
        results_path.parent.mkdir(parents=True, exist_ok=True)
        results_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print(
        f"[{run_id}] score={score:7.3f} ({valid_cases}/{total_cases} valid) "
        f"status={run_status} wall={total_wall:.1f}s (inc={inc_wall:.1f}s) "
        f"tok={total_tokens} (inc={inc_tok}) err={err[:50]}",
        flush=True,
    )
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description="Wave 12 Q2 fcs:207 runner (TH-065, TH-052, TH-082 x N=4)")
    ap.add_argument("--arms", nargs="+", default=list(DEFAULT_ARMS), choices=list(DEFAULT_ARMS))
    ap.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--base-dir", type=Path, default=DEFAULT_BASE_DIR)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://devhost:4190")
    ap.add_argument("--force", action="store_true", help="Re-run even if run_id already present in results JSON")
    args = ap.parse_args()

    results_path = args.results or (args.work_dir / "w12_fcs207_results.json")
    args.work_dir.mkdir(parents=True, exist_ok=True)

    baselines = load_pilot_baselines(args.base_dir)
    ledger = LedgerClient(base_url=args.ledger_url, fail_open=True)
    health = ledger.health()
    print(f"Ledger {args.ledger_url} health: {health}", flush=True)

    results: list[dict[str, Any]] = []
    if results_path.exists() and not args.force:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    done_ids = {r["run_id"] for r in results if r.get("status") == "ok"}

    jobs: list[tuple[str, int]] = []
    # Interleave arms across samples so all 3 arms stream results early.
    for sample in args.samples:
        for arm in args.arms:
            rid = f"w12-{arm.lower()}-fcs-{PROBLEM_ID}-s{sample}"
            if rid in done_ids:
                print(f"[SKIP] {rid} already completed in {results_path}", flush=True)
                continue
            jobs.append((arm, sample))

    print(
        f"Launching {len(jobs)} runs on {BENCHMARK_ID} ({args.model}) with workers={args.workers}",
        flush=True,
    )
    t_start = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [
            ex.submit(
                run_one,
                arm,
                sample,
                model=args.model,
                base_dir=args.base_dir,
                work_dir=args.work_dir,
                baselines=baselines,
                ledger=ledger,
                results=results,
                results_path=results_path,
            )
            for arm, sample in jobs
        ]
        for f in concurrent.futures.as_completed(futs):
            f.result()

    print(f"\n=== WAVE 12 Q2 FCS-207 COMPLETE in {time.time() - t_start:.1f}s ===", flush=True)
    for arm in args.arms:
        arm_rows = [r for r in results if r["theory_id"] == arm]
        scores = [r["score"] for r in arm_rows]
        toks = [r["total_tokens"] for r in arm_rows]
        walls = [r["total_wall_s"] for r in arm_rows]
        if scores:
            print(
                f"  {arm}: n={len(scores)} scores={scores} "
                f"mean={statistics.mean(scores):.3f} median={statistics.median(scores):.3f} "
                f"mean_tok={statistics.mean(toks):.0f} mean_wall={statistics.mean(walls):.1f}s",
                flush=True,
            )


if __name__ == "__main__":
    main()
