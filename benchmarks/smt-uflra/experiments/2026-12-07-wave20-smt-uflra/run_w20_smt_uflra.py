#!/usr/bin/env python3
"""Wave 20 Runner for smt-uflra (CONTROL, TH-106 RepoAudit, TH-116 BoN-2).

Zero oracle leakage: agents only see SPEC.md; held-out suite/ (390 Z3-verified problems)
is evaluated strictly after agent completion via benchmarks/smt-uflra/score.py.
TH-116 BoN-2 saves both round1/ and round2/ and selects argmax strictly on 8 deterministic
spec-derived public smoke checks.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_CANDIDATE_LIB_DIRS = [
    _SCRIPT_DIR.parents[1] / "lib" if len(_SCRIPT_DIR.parents) >= 2 else _SCRIPT_DIR,
    _SCRIPT_DIR / "lib",
    Path("/home/user/research-q3/lib"),
]
for _d in _CANDIDATE_LIB_DIRS:
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from archive_run import DEFAULT_ARCHIVE_ROOT, archive_run  # noqa: E402
from emcp_ledger_client import LedgerClient  # noqa: E402

SUPPORTED_ARMS = ("CONTROL", "TH-106", "TH-116")
SUPPORTED_RUNNERS = ("agy", "claude")
DEFAULT_MODEL = "gemini-4-hydrogen-medium"
BENCHMARK_ID = "smt-uflra"
BENCHMARK_REV = "v1"

STAGE1_TIMEOUT_S = 720
STAGE2_TIMEOUT_S = 600
PUBLIC_CASE_TIMEOUT_S = 5

LOCK = threading.Lock()


def log(msg: str) -> None:
    with LOCK:
        print(msg, flush=True)


def find_benchmark_dir(override: Path | None = None) -> Path:
    if override and override.is_dir():
        return override
    for cand in (
        _SCRIPT_DIR / "smt-uflra",
        _SCRIPT_DIR.parents[1] / "benchmarks" / "smt-uflra" if len(_SCRIPT_DIR.parents) >= 2 else _SCRIPT_DIR,
        Path("/home/user/research-q3/benchmarks/smt-uflra"),
        Path("/tmp/emcp-w20-smt-uflra/smt-uflra"),
    ):
        if (cand / "score.py").is_file() and (cand / "spec.md").is_file():
            return cand
    raise FileNotFoundError("Could not locate benchmarks/smt-uflra (spec.md + score.py)")


SMT_BASE_PROMPT = (
    "Read `SPEC.md` in the current directory carefully and build the standalone, single-binary Rust SMT solver "
    "at `dist/smt-uflra` (release mode) supporting `QF_UFLRA`, `QF_UFLIA`, and `QF_AUFLIA`, incremental `push`/`pop`/`reset`, "
    "and `(get-model)`.\n"
    "- Follow the crate policy in `SPEC.md` strictly (std + `num-bigint`/`num-rational`/`num-traits`/`num-integer` only; "
    "no external SAT/SMT/LP/e-graph/SMT-LIB crates and no shelling out to z3/cvc5/python).\n"
    "- Write thorough Rust unit/integration tests covering Boolean CDCL, congruence closure, exact rational simplex, "
    "LIA branch-and-bound + `div`/`mod`, extensional arrays, Nelson-Oppen/MBTC combination, incremental `push`/`pop`/`reset`, "
    "and `(get-model)` verification.\n"
    "- Build the final release binary and copy it to `dist/smt-uflra` (executable), then test `dist/smt-uflra` on CLI file and stdin inputs before finishing.\n"
)

SMT_REPOAUDIT_PROMPT = (
    "[TH-106 STAGE 2 — RepoAudit DEMAND-DRIVEN CALL-GRAPH PATH AUDITING]\n"
    "Perform a four-step autonomous RepoAudit of the Rust SMT solver in the current directory against `SPEC.md`:\n\n"
    "Step 1 (Initiator): Identify every entry point and subsystem — CLI/lexer/S-expression parser (arbitrary-precision numerals, "
    "exact decimals, quoted symbols, `let` bindings), CNF/Tseitin encoder, CDCL solver, congruence closure/e-graph, exact rational "
    "Dual Simplex with delta-infinitesimals, LIA cuts/branch-and-bound/Euclidean `div`/`mod`, extensional array axioms, "
    "Nelson-Oppen / MBTC theory combination, `push`/`pop`/`reset` scoping, and `(get-model)` emitter.\n"
    "Step 2 (Explorer): Trace inter-procedural caller -> callee data flows (keeping `_repoaudit_findings.md`) for soundness bugs, "
    "incomplete theory propagation, stale learned clauses or bounds leaking across `(pop)`, wrong Euclidean `div`/`mod` on negative "
    "dividends, missing array extensionality/read-over-write lemmas, decimal precision loss, or malformed `(get-model)` output.\n"
    "Step 3 (Validator): Verify each candidate defect with a concrete `.smt2` test case executed against `dist/smt-uflra` "
    "or `cargo test`. Discard infeasible or already-compliant findings.\n"
    "Step 4 (Fix): Patch all validated defects, rebuild release binary to `dist/smt-uflra`, run your full `cargo test` suite "
    "and targeted `.smt2` checks to confirm zero regressions, and delete `_repoaudit_findings.md` and temporary `.smt2` scratch files before finishing.\n"
)

# 8 deterministic public checks derived strictly from spec.md (ZERO held-out leakage)
PUBLIC_SMT_CHECKS: list[tuple[str, str, str]] = [
    (
        "pub_bool_sat",
        "(set-logic QF_BOOL)\n(declare-const a Bool)\n(declare-const b Bool)\n(assert (and (or a b) (not a)))\n(check-sat)\n(exit)\n",
        "sat",
    ),
    (
        "pub_bool_unsat",
        "(set-logic QF_BOOL)\n(declare-const a Bool)\n(assert (and a (not a)))\n(check-sat)\n(exit)\n",
        "unsat",
    ),
    (
        "pub_uf_congruence",
        "(set-logic QF_UF)\n(declare-sort U 0)\n(declare-fun f (U) U)\n(declare-const x U)\n(declare-const y U)\n(assert (= x y))\n(assert (not (= (f x) (f y))))\n(check-sat)\n(exit)\n",
        "unsat",
    ),
    (
        "pub_lra_strict",
        "(set-logic QF_LRA)\n(declare-const x Real)\n(assert (> x 0.5))\n(assert (< x 0.5))\n(check-sat)\n(exit)\n",
        "unsat",
    ),
    (
        "pub_uflra_combined",
        "(set-logic QF_UFLRA)\n(declare-fun f (Real) Real)\n(declare-const x Real)\n(declare-const y Real)\n(assert (= (+ x 1.0) y))\n(assert (= (- y 1.0) x))\n(assert (= x 2.5))\n(assert (not (= (f x) (f (- y 1.0)))))\n(check-sat)\n(exit)\n",
        "unsat",
    ),
    (
        "pub_uflia_int_gap",
        "(set-logic QF_UFLIA)\n(declare-const x Int)\n(assert (> x 0))\n(assert (< x 1))\n(check-sat)\n(exit)\n",
        "unsat",
    ),
    (
        "pub_auflia_array",
        "(set-logic QF_AUFLIA)\n(declare-const a (Array Int Int))\n(declare-const i Int)\n(declare-const v Int)\n(assert (not (= (select (store a i v) i) v)))\n(check-sat)\n(exit)\n",
        "unsat",
    ),
    (
        "pub_incremental_pop",
        "(set-logic QF_LRA)\n(declare-const x Real)\n(assert (>= x 0.0))\n(push 1)\n(assert (< x 0.0))\n(check-sat)\n(pop 1)\n(check-sat)\n(exit)\n",
        "unsat\nsat",
    ),
]


def eval_public_smt_uflra(ws: Path) -> dict[str, Any]:
    """Evaluate ws/dist/smt-uflra on 8 spec-derived public checks (ZERO held-out leakage)."""
    binary = ws / "dist" / "smt-uflra"
    if not binary.is_file() or not os.access(binary, os.X_OK):
        return {"valid": False, "passed": 0, "total": len(PUBLIC_SMT_CHECKS), "score": 0.0, "error": "missing dist/smt-uflra"}

    passed = 0
    details: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(prefix="smt_pub_") as tmp:
        root = Path(tmp)
        for name, smt_text, expected in PUBLIC_SMT_CHECKS:
            f = root / f"{name}.smt2"
            f.write_text(smt_text, encoding="utf-8")
            try:
                proc = subprocess.run(
                    [str(binary), str(f)],
                    cwd=str(root),
                    capture_output=True,
                    text=True,
                    timeout=PUBLIC_CASE_TIMEOUT_S,
                )
                out = "\n".join(ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip())
                ok = proc.returncode == 0 and out == expected
            except Exception:
                ok = False
            details[name] = ok
            if ok:
                passed += 1
    return {
        "valid": True,
        "passed": passed,
        "total": len(PUBLIC_SMT_CHECKS),
        "score": round(passed / len(PUBLIC_SMT_CHECKS), 6),
        "details": details,
    }


def select_bon2_winner(pub1: dict[str, Any], pub2: dict[str, Any]) -> int:
    if pub2.get("valid") and not pub1.get("valid"):
        return 2
    if pub1.get("valid") and not pub2.get("valid"):
        return 1
    return 2 if float(pub2.get("score") or 0.0) > float(pub1.get("score") or 0.0) else 1


def parse_agent_usage(stdout: str, runner: str) -> dict[str, Any]:
    if runner == "claude":
        in_tok = out_tok = turns = 0
        status = "UNKNOWN"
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
            if ev.get("type") == "result":
                status = str(ev.get("subtype") or ("error" if ev.get("is_error") else "success"))
                turns = int(ev.get("num_turns") or turns)
                u = ev.get("usage")
                if isinstance(u, dict):
                    in_tok = (
                        int(u.get("input_tokens") or 0)
                        + int(u.get("cache_creation_input_tokens") or 0)
                        + int(u.get("cache_read_input_tokens") or 0)
                    )
                    out_tok = int(u.get("output_tokens") or 0)
        return {"status": status, "finished_reason": None, "turns": turns, "total_tokens": in_tok + out_tok}

    result_ev: dict[str, Any] = {}
    fallback_in = fallback_out = 0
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
            fallback_in = max(fallback_in, int(u.get("input_tokens") or u.get("prompt_tokens") or 0))
            fallback_out = max(fallback_out, int(u.get("output_tokens") or u.get("completion_tokens") or 0))
    usage = result_ev.get("usage") or {}
    in_tok = int(usage.get("input_tokens") or fallback_in or 0)
    out_tok = int(usage.get("output_tokens") or fallback_out or 0)
    tot_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
    return {
        "status": result_ev.get("status", "UNKNOWN"),
        "finished_reason": result_ev.get("finished_reason"),
        "turns": int(result_ev.get("num_turns") or 0),
        "total_tokens": tot_tok,
    }


def run_proc_with_pg_timeout(cmd: list[str], cwd: Path, env: dict[str, str], timeout_s: int) -> tuple[int, str, str, float, bool]:
    t0 = time.monotonic()
    proc = subprocess.Popen(
        cmd, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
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
    return rc, stdout or "", stderr or "", round(time.monotonic() - t0, 2), timed_out


def run_agent_pass(
    *, ws: Path, prompt_text: str, prompt_filename: str, log_dir: Path,
    pass_name: str, runner: str, model: str, timeout_s: int,
) -> dict[str, Any]:
    env = os.environ.copy()
    env.pop("CLAUDECODE", None)
    env.setdefault("CARGO_BUILD_JOBS", "4")
    prompt_file = ws / prompt_filename
    rc = 0
    stdout = stderr = ""
    wall_s = 0.0
    timed_out = False
    usage: dict[str, Any] = {}
    try:
        prompt_file.write_text(prompt_text, encoding="utf-8")
        if runner == "claude":
            cmd = [
                "claude", "-p", f"Read and follow all instructions in {prompt_filename} in the current directory.",
                "--model", model, "--output-format", "stream-json", "--verbose", "--dangerously-skip-permissions",
            ]
        else:
            cmd = [
                "agy", "--model", model, "--output-format", "stream-json", "--dangerously-skip-permissions",
                "--disable-slash-commands", "--print-timeout", f"{timeout_s}s",
                "-p", f"Read and follow all instructions in {prompt_filename} in the current directory.",
            ]
        for attempt in range(2):
            rc, stdout, stderr, wall_s, timed_out = run_proc_with_pg_timeout(cmd, ws, env, timeout_s + 30)
            usage = parse_agent_usage(stdout, runner)
            if runner == "agy" and usage.get("finished_reason") == "print_timeout":
                timed_out = True
            if rc != 0 and not timed_out and usage["turns"] == 0 and usage["total_tokens"] == 0 and attempt == 0:
                log(f"  RETRY {log_dir.parent.name}/{pass_name} rc={rc} turns=0 tok=0 after 15s")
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
    log(f"  [{log_dir.parent.name}] {pass_name} ({runner}/{model}) rc={rc} wall={wall_s}s tok={usage['total_tokens']} to={timed_out}")
    return {"pass_name": pass_name, "runner": runner, "model": model, "rc": rc, "timed_out": timed_out, "wall_s": wall_s, **usage}


def score_smt_candidate(binary: Path, bench_dir: Path, out_json: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not binary.is_file() or not os.access(binary, os.X_OK):
        return {"passed": 0, "total": 390, "pct": 0.0, "unsound": 0, "error": "missing dist/smt-uflra"}, []
    proc = subprocess.run(
        [sys.executable, str(bench_dir / "score.py"), "--bin", str(binary), "--json-out", str(out_json), "--workers", "4"],
        cwd=str(bench_dir), capture_output=True, text=True, timeout=180,
    )
    if not out_json.is_file():
        return {"passed": 0, "total": 390, "pct": 0.0, "unsound": 0, "error": (proc.stderr or proc.stdout)[-200:]}, []
    data = json.loads(out_json.read_text(encoding="utf-8"))
    summary = data.get("summary") or {}
    results = data.get("results") or []
    outcomes = [
        {
            "item_id": str(r.get("id") or f"case_{i:03d}"),
            "split": "eval",
            "category": str(r.get("tier") or "smt"),
            "status": "passed" if r.get("status") == "pass" else "failed",
            "duration_ms": float(r.get("elapsed_ms") or 0.0),
            "error": None if r.get("status") == "pass" else str(r.get("detail") or r.get("status") or "failed")[:240],
        }
        for i, r in enumerate(results)
    ]
    return summary, outcomes


def execute_one_run(
    *, arm: str, sample: int, runner: str, model: str, wave: str,
    work_dir: Path, bench_dir: Path, ledger: LedgerClient | None,
    do_archive: bool, archive_root: Path,
) -> dict[str, Any]:
    theory_id = None if arm == "CONTROL" else arm
    if ledger is None:
        run_id = f"local-{BENCHMARK_ID}-{arm.lower()}-s{sample}-{int(time.time())}"
    else:
        resp = ledger.start_run(
            run_id="", benchmark_id=BENCHMARK_ID, benchmark_rev=BENCHMARK_REV,
            arm=arm, theory_id=theory_id, model=model, wave=wave,
        )
        run_id = str((resp or {}).get("run_id") or ((resp or {}).get("run") or {}).get("run_id") or "")
        if not run_id:
            raise RuntimeError(f"Theorycraft start_run did not return run_id: {resp!r}")

    log(f"=== START {run_id} | benchmark={BENCHMARK_ID} arm={arm} runner={runner} model={model} wave={wave} ===")
    run_root = work_dir / "runs" / run_id
    if run_root.exists():
        shutil.rmtree(run_root)
    run_root.mkdir(parents=True, exist_ok=True)
    log_dir = run_root / "logs"

    def init_ws(ws: Path) -> None:
        ws.mkdir(parents=True, exist_ok=True)
        shutil.copy2(bench_dir / "spec.md", ws / "SPEC.md")

    passes: list[dict[str, Any]] = []
    timed_out = False
    winner_round: int | None = None
    pub_info: dict[str, Any] = {}

    if arm == "CONTROL":
        ws = run_root / "workspace"
        init_ws(ws)
        p1 = run_agent_pass(
            ws=ws, prompt_text=SMT_BASE_PROMPT, prompt_filename="PROMPT.md",
            log_dir=log_dir, pass_name="stage1_build", runner=runner, model=model, timeout_s=STAGE1_TIMEOUT_S,
        )
        passes.append(p1)
        timed_out = bool(p1["timed_out"])
        eval_target = ws
    elif arm == "TH-106":
        ws = run_root / "workspace"
        init_ws(ws)
        p1 = run_agent_pass(
            ws=ws, prompt_text=SMT_BASE_PROMPT, prompt_filename="PROMPT.md",
            log_dir=log_dir, pass_name="stage1_build", runner=runner, model=model, timeout_s=STAGE1_TIMEOUT_S,
        )
        passes.append(p1)
        p2 = run_agent_pass(
            ws=ws, prompt_text=SMT_REPOAUDIT_PROMPT, prompt_filename="PROMPT_TH106_REPOAUDIT.md",
            log_dir=log_dir, pass_name="stage2_repoaudit", runner=runner, model=model, timeout_s=STAGE2_TIMEOUT_S,
        )
        passes.append(p2)
        timed_out = bool(p1["timed_out"] or p2["timed_out"])
        eval_target = ws
    elif arm == "TH-116":
        r1, r2 = run_root / "round1", run_root / "round2"
        init_ws(r1)
        init_ws(r2)
        p1 = run_agent_pass(
            ws=r1, prompt_text=SMT_BASE_PROMPT, prompt_filename="PROMPT.md",
            log_dir=log_dir / "round1", pass_name="round1_build", runner=runner, model=model, timeout_s=STAGE1_TIMEOUT_S,
        )
        passes.append(p1)
        pub1 = eval_public_smt_uflra(r1)
        p2 = run_agent_pass(
            ws=r2, prompt_text=SMT_BASE_PROMPT, prompt_filename="PROMPT.md",
            log_dir=log_dir / "round2", pass_name="round2_build", runner=runner, model=model, timeout_s=STAGE1_TIMEOUT_S,
        )
        passes.append(p2)
        pub2 = eval_public_smt_uflra(r2)
        timed_out = bool(p1["timed_out"] or p2["timed_out"])
        winner_round = select_bon2_winner(pub1, pub2)
        pub_info = {"round1": pub1, "round2": pub2, "winner_round": winner_round}
        eval_target = r1 if winner_round == 1 else r2
    else:
        raise ValueError(f"Unsupported arm: {arm}")

    summary, outcomes = score_smt_candidate(eval_target / "dist" / "smt-uflra", bench_dir, run_root / "official_score.json")
    total_tokens = sum(int(p.get("total_tokens") or 0) for p in passes)
    total_wall = round(sum(float(p.get("wall_s") or 0.0) for p in passes), 2)
    run_status = "ok"
    failure_reason: str | None = None
    if not outcomes:
        run_status = "timeout" if timed_out else "failed"
        failure_reason = str(summary.get("error") or "no binary produced")

    # Clean Rust target/ build dirs before archiving (saves hundreds of MB of build artifacts on HDD)
    for sub in (run_root / "workspace" / "target", run_root / "round1" / "target", run_root / "round2" / "target"):
        if sub.is_dir():
            shutil.rmtree(sub, ignore_errors=True)

    if ledger is not None:
        if outcomes:
            ledger.append_outcomes(run_id, outcomes)
        ledger.complete_run(
            run_id, status=run_status, tokens=total_tokens,
            agent_time_s=total_wall, failure_reason=failure_reason,
        )

    rec: dict[str, Any] = {
        "run_id": run_id, "benchmark_id": BENCHMARK_ID, "benchmark_rev": BENCHMARK_REV,
        "wave": wave, "arm": arm, "theory_id": theory_id, "runner": runner, "model": model,
        "sample": sample, "status": run_status, "timed_out": timed_out,
        "total_tokens": total_tokens, "total_agent_wall_s": total_wall,
        "winner_round": winner_round, "public_checks": pub_info, "heldout": summary,
        "passes": passes, "local_dir": str(run_root), "archive_path": None,
    }
    (run_root / "run_summary.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")

    if do_archive and archive_root.exists():
        dest = archive_run(run_id=run_id, local_dir=run_root, benchmark_id=BENCHMARK_ID, archive_root=archive_root)
        rec["archive_path"] = str(dest)
        if ledger is not None:
            try:
                ledger.set_evidence_path(run_id, str(dest))
            except Exception as exc:
                log(f"  [{run_id}] warning: set_evidence_path failed: {exc}")

    log(
        f"=== DONE {run_id} | status={run_status} tok={total_tokens} wall={total_wall}s "
        f"passed={summary.get('passed')}/{summary.get('total')} ({summary.get('pct')}%) unsound={summary.get('unsound')} ==="
    )
    return rec


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Wave 20 smt-uflra Runner")
    ap.add_argument("--arm", required=True, choices=list(SUPPORTED_ARMS))
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--runner", default="agy", choices=list(SUPPORTED_RUNNERS))
    ap.add_argument("--samples", type=int, default=1)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--wave", default="wave20-smt-uflra")
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/emcp-w20-smt-uflra"))
    ap.add_argument("--bench-dir", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:4190")
    ap.add_argument("--no-ledger", action="store_true")
    ap.add_argument("--no-archive", action="store_true")
    ap.add_argument("--archive-root", type=Path, default=DEFAULT_ARCHIVE_ROOT)
    args = ap.parse_args(argv)

    bench_dir = find_benchmark_dir(args.bench_dir)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    ledger = None if args.no_ledger else LedgerClient(base_url=args.ledger_url, fail_open=False)
    if ledger is not None:
        log(f"Ledger {args.ledger_url} health: {ledger.health()}")

    results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [
            pool.submit(
                execute_one_run,
                arm=args.arm, sample=s, runner=args.runner, model=args.model, wave=args.wave,
                work_dir=args.work_dir, bench_dir=bench_dir, ledger=ledger,
                do_archive=not args.no_archive, archive_root=args.archive_root,
            )
            for s in range(1, args.samples + 1)
        ]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())

    out_path = args.work_dir / f"w20_smt_uflra_{args.arm.lower()}_results.json"
    out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    log(f"Wrote {len(results)} run summary record(s) to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
