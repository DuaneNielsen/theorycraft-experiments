#!/usr/bin/env python3
"""Wave 25 Q3 Elimination Sweep: interleaved CONTROL + TH-057, TH-107, TH-108, TH-110
on frontier-spec-ab and ircv3 (gemini-4-hydrogen-medium, Antigravity pool only).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[1] if len(SCRIPT_DIR.parents) > 1 and (SCRIPT_DIR.parents[1] / "lib").exists() else SCRIPT_DIR
W13_DIR = REPO_ROOT / "experiments" / "2026-12-06-wave13-ircv3"
W16B_DIR = REPO_ROOT / "experiments" / "2026-12-07-wave16b-ircv3"
W17_DIR = REPO_ROOT / "experiments" / "2026-12-07-wave17-gated-repoaudit"
IRCV3_DIR = REPO_ROOT / "benchmarks" / "ircv3"

for p in (SCRIPT_DIR, W13_DIR, W16B_DIR, W17_DIR, REPO_ROOT / "lib"):
    if p.exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

from emcp_ledger_client import LedgerClient  # noqa: E402
import run_w13_code_review as w13  # noqa: E402
import run_w17_gated as w17  # noqa: E402

BENCHMARKS = ("frontier-spec-ab", "ircv3")
ARMS = ("CONTROL", "TH-057", "TH-107", "TH-108", "TH-110")
DEFAULT_MODEL = "gemini-4-hydrogen-medium"
IRCV3_BIN_REL = "dist/irc-server"
IRCV3_PASS_TIMEOUT_S = 600
FSAB_STAGE2_TIMEOUT_S = 420


def build_interleaved_schedule(
    benchmarks: list[str],
    arms: list[str],
    samples: list[int],
) -> list[tuple[int, str, str]]:
    """Interleave all arms per sample across benchmarks in the same launch."""
    return [(s, bm, a) for s in samples for bm in benchmarks for a in arms]


def get_th057_prompt_core() -> str:
    """Load the exact TH-057 MutGen prompt core (matching Wave 16B)."""
    try:
        import run_w16b_ircv3 as w16b  # noqa: E402

        return str(w16b.get_theory("TH-057")["verify_prompt"])
    except Exception:
        return (
            "[TH-057 — META ACH / MUTGEN MUTATION-GUIDED HARDENING]\n"
            "Perform mutation-guided test hardening on the implementation against the spec:\n"
            "1. Identify critical branches, boundary conditions, and invariant checks in the code.\n"
            "2. Inject 6-10 realistic, subtle semantic mutants one at a time (or via a temporary test script), "
            "verify whether your existing tests kill each mutant, and add targeted tests to kill every surviving mutant.\n"
            "3. Inspect each surviving mutant against the spec to uncover any genuine spec violations in the original code.\n"
            "4. Revert 100% of injected mutants, apply clean fixes for any real spec defects discovered, and verify all tests pass."
        )


def get_ircv3_stage2_passes(arm: str) -> list[tuple[str, str, str]]:
    """Return ordered (pass_name, prompt_filename, prompt_text) for IRCv3 Stage 2."""
    if arm == "CONTROL":
        return []
    if arm == "TH-057":
        footer = (
            "\n\n[WORKSPACE & REBUILD REQUIREMENTS]\n"
            "- The specification is `spec.md` in the current directory, and the implementation is the Rust IRCv3 server.\n"
            "- Place any temporary mutation test script in the current directory (`./_emcp_th057_mut_tests.py`), "
            "binding any live test server to an ephemeral localhost port (`--port <free_port> --data-dir <tmpdir>`).\n"
            f"- After reverting 100% of injected mutants and fixing any real spec defects, run `cargo test` and "
            f"`cargo build --release`, copy the release binary to `./{IRCV3_BIN_REL}` (executable), and delete "
            "`./_emcp_th057_mut_tests.py` and any temporary scratch files."
        )
        return [("th057_mutgen", "PROMPT_TH057_MUTGEN.md", get_th057_prompt_core() + footer)]
    return w13.get_review_passes(arm, IRCV3_BIN_REL)


def get_fsab_stage2_passes(arm: str) -> list[tuple[str, str, str]]:
    """Return ordered (pass_name, prompt_filename, prompt_text) for frontier-spec-ab Stage 2."""
    if arm == "CONTROL":
        return []
    footer = (
        "\n\nCleanup & verification requirement: After applying fixes, verify all your local tests pass "
        "(`node --test` or your test runner), ensure the implementation conforms cleanly to `SPEC.md`, and "
        "delete any temporary review/scratch files (`_review_*.md`, `_proven_*.md`, `_repro_*.mjs`, "
        "`_symbolic_*.mjs`, `_emcp_th057_*`) before finishing."
    )
    if arm == "TH-057":
        return [
            (
                "th057_mutgen",
                "PROMPT_TH057_MUTGEN.md",
                get_th057_prompt_core()
                + "\n\n[WORKSPACE REQUIREMENTS]\n"
                "- The specification is `SPEC.md` and the implementation is the Node.js codebase in the current directory.\n"
                "- Keep temporary mutation scripts inside the current directory (`./_emcp_th057_mut_tests.mjs`), "
                "revert 100% of injected mutants, fix any real spec defects found, and run `node --test`."
                + footer,
            )
        ]
    if arm == "TH-107":
        p1 = (
            "[TH-107 STAGE 2A — SWE-Review ACTIVE REPO-EXPLORING REVIEWER]\n"
            "You are an active repository-exploring PR reviewer (SWE-Review). Do NOT skim isolated functions.\n"
            "Read `SPEC.md` thoroughly, then explore the entire Node.js codebase (callers, callees, shared state, "
            "error handling, edge cases, and tests across all files) to uncover cross-file invariant breaks and spec mismatches.\n"
            "Write structured revision tickets to `_review_tickets.md` (Ticket ID & Severity, Affected files/symbols, "
            "Exact `SPEC.md` clause violated, Root cause, Acceptance criteria).\n"
            "Do NOT edit any implementation source files in this pass."
        )
        p2 = (
            "[TH-107 STAGE 2B — SWE-Review CLOSED-LOOP REVISE & VERIFY]\n"
            "Read `_review_tickets.md` and `SPEC.md`. Work through every valid revision ticket, apply clean surgical fixes "
            "across affected callers/callees, and add regression tests satisfying each ticket's acceptance criteria."
            + footer
        )
        return [
            ("th107_reviewer", "PROMPT_TH107_REVIEWER.md", p1),
            ("th107_revise", "PROMPT_TH107_REVISE.md", p2),
        ]
    if arm == "TH-108":
        p1 = (
            "[TH-108 STAGE 2A — COUNTERFACTUAL PROOF-OF-BUG REVIEWER]\n"
            "Review the Node.js implementation in the current directory against `SPEC.md`.\n"
            "STRICT PROOF-OF-BUG RULE: You may NOT report a speculative defect. For EVERY candidate bug, write an "
            "executable minimal reproducer script (`_repro_check.mjs`) and RUN it against the current code.\n"
            "  - If the reproducer FAILS (proving a real `SPEC.md` violation), record it as `PROVEN` in `_proven_bugs.md`.\n"
            "  - If the reproducer PASSES, silently DROP the finding.\n"
            "Do NOT edit any implementation source files in this pass."
        )
        p2 = (
            "[TH-108 STAGE 2B — FIX ONLY EXECUTION-PROVEN BUGS]\n"
            "Read `_proven_bugs.md`, `_repro_check.mjs` (if present), and `SPEC.md`.\n"
            "Patch ONLY the execution-proven defects listed in `_proven_bugs.md`. Re-run `_repro_check.mjs` and "
            "your tests to prove every previously failing reproducer now PASSES with zero regressions."
            + footer
        )
        return [
            ("th108_repro_review", "PROMPT_TH108_REPRO_REVIEW.md", p1),
            ("th108_fix_proven", "PROMPT_TH108_FIX_PROVEN.md", p2),
        ]
    if arm == "TH-110":
        p1 = (
            "[TH-110 STAGE 2 — AGENTIC SYMBOLIC / PATH-CONDITION CODE REVIEW]\n"
            "Perform a systematic symbolic / path-condition and boundary-condition review of the Node.js codebase "
            "in the current directory against `SPEC.md`.\n"
            "1. Extract formal invariants, state-machine transitions, and domain boundary conditions from `SPEC.md`.\n"
            "2. Systematically trace code paths and write an automated boundary/property-checking script (`_symbolic_probe.mjs`) "
            "to synthesize concrete counterexample inputs that falsify any violated invariant.\n"
            "3. For every concrete counterexample found, fix the root cause in the implementation and re-run `_symbolic_probe.mjs` "
            "and your test suite until every invariant holds with zero counterexamples."
            + footer
        )
        return [("th110_symbolic_review", "PROMPT_TH110_SYMBOLIC.md", p1)]
    raise ValueError(f"Unsupported arm: {arm}")


def execute_fsab_run(
    *,
    arm: str,
    sample: int,
    model: str,
    wave: str,
    stage: str,
    work_dir: Path,
    ledger: LedgerClient | None,
) -> dict[str, Any]:
    benchmark_id = "frontier-spec-ab"
    benchmark_rev = "v1"
    theory_id = None if arm == "CONTROL" else arm
    if ledger is None:
        run_id = f"local-{benchmark_id}-{arm.lower()}-s{sample}-{int(time.time())}"
    else:
        resp = ledger.start_run(
            run_id="",
            benchmark_id=benchmark_id,
            benchmark_rev=benchmark_rev,
            arm=arm,
            theory_id=theory_id,
            model=model,
            wave=wave,
            question="Q3",
            stage=stage,
        )
        run_id = str((resp or {}).get("run_id") or ((resp or {}).get("run") or {}).get("run_id") or "")
        if not run_id:
            raise RuntimeError(f"Theorycraft start_run did not return run_id: {resp!r}")

    w17.log(f"=== START {run_id} | benchmark={benchmark_id} arm={arm} model={model} wave={wave} ===")
    run_root = work_dir / "runs" / run_id
    if run_root.exists():
        shutil.rmtree(run_root)
    run_root.mkdir(parents=True, exist_ok=True)
    log_dir = run_root / "logs"
    ws = run_root / "workspace"
    ws.mkdir(parents=True, exist_ok=True)

    shutil.copy2(w17.FRONTIER_CONTROL_SPEC, ws / "SPEC.md")
    passes: list[dict[str, Any]] = []
    res1 = w17.run_agent_pass(
        ws=ws,
        prompt_text=w17.FRONTIER_BASE_PROMPT,
        prompt_filename="PROMPT.md",
        log_dir=log_dir,
        pass_name="stage1_build",
        runner="agy",
        model=model,
        timeout_s=w17.FRONTIER_TIMEOUT_S,
        remove_prompt_after=True,
    )
    passes.append(res1)
    timed_out = bool(res1.get("timed_out"))

    if not timed_out:
        for pname, pfile, ptext in get_fsab_stage2_passes(arm):
            res2 = w17.run_agent_pass(
                ws=ws,
                prompt_text=ptext,
                prompt_filename=pfile,
                log_dir=log_dir,
                pass_name=pname,
                runner="agy",
                model=model,
                timeout_s=FSAB_STAGE2_TIMEOUT_S,
                remove_prompt_after=True,
            )
            passes.append(res2)
            if res2.get("timed_out"):
                timed_out = True
                break

    sc = w17.score_frontier_candidate(ws, split="all")
    outcomes = w17.build_frontier_outcomes(sc)
    hidden_passed = int(sc.get("hidden_passed", 0))
    hidden_total = int(sc.get("hidden_total", 34) or 34)
    s_test = float(sc.get("s_test", round(hidden_passed / hidden_total, 4)))
    heldout_summary = {
        "visible_passed": int(sc.get("visible_passed", 0)),
        "visible_total": int(sc.get("visible_total", 16)),
        "hidden_passed": hidden_passed,
        "hidden_total": hidden_total,
        "passed": hidden_passed,
        "total": hidden_total,
        "s_test": s_test,
        "pass_rate": s_test,
        "error": sc.get("error"),
    }
    run_status = "ok"
    failure_reason: str | None = None
    if sc.get("error"):
        run_status = "invalid"
        failure_reason = str(sc["error"])
    elif timed_out:
        run_status = "timeout"
        failure_reason = "stage_timeout"

    total_tokens = sum(int(p.get("total_tokens", 0)) for p in passes)
    total_wall = round(sum(float(p.get("wall_s", 0.0)) for p in passes), 2)

    if ledger is not None:
        if outcomes:
            ledger.append_outcomes(run_id, outcomes)
        ledger.complete_run(
            run_id,
            status=run_status,
            tokens=total_tokens,
            agent_time_s=total_wall,
            failure_reason=failure_reason,
        )

    rec: dict[str, Any] = {
        "run_id": run_id,
        "benchmark_id": benchmark_id,
        "benchmark_rev": benchmark_rev,
        "wave": wave,
        "stage": stage,
        "arm": arm,
        "theory_id": theory_id,
        "runner": "agy",
        "model": model,
        "sample": sample,
        "status": run_status,
        "timed_out": timed_out,
        "total_tokens": total_tokens,
        "total_agent_wall_s": total_wall,
        "heldout": heldout_summary,
        "passes": passes,
        "local_dir": str(run_root),
        "archive_path": None,
    }
    (run_root / "run_summary.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    w17.log(f"=== DONE {run_id} | status={run_status} tok={total_tokens} wall={total_wall}s heldout={heldout_summary} ===")
    return rec


def execute_ircv3_run(
    *,
    arm: str,
    sample: int,
    model: str,
    wave: str,
    stage: str,
    work_dir: Path,
    ledger: LedgerClient | None,
) -> dict[str, Any]:
    benchmark_id = "ircv3"
    benchmark_rev = "v1"
    theory_id = None if arm == "CONTROL" else arm
    if ledger is None:
        run_id = f"local-{benchmark_id}-{arm.lower()}-s{sample}-{int(time.time())}"
    else:
        resp = ledger.start_run(
            run_id="",
            benchmark_id=benchmark_id,
            benchmark_rev=benchmark_rev,
            arm=arm,
            theory_id=theory_id,
            model=model,
            wave=wave,
            question="Q3",
            stage=stage,
        )
        run_id = str((resp or {}).get("run_id") or ((resp or {}).get("run") or {}).get("run_id") or "")
        if not run_id:
            raise RuntimeError(f"Theorycraft start_run did not return run_id: {resp!r}")

    w17.log(f"=== START {run_id} | benchmark={benchmark_id} arm={arm} model={model} wave={wave} ===")
    run_root = work_dir / "runs" / run_id
    if run_root.exists():
        shutil.rmtree(run_root)
    run_root.mkdir(parents=True, exist_ok=True)
    log_dir = run_root / "logs"
    ws = run_root / "workspace"
    ws.mkdir(parents=True, exist_ok=True)

    shutil.copy2(IRCV3_DIR / "spec.md", ws / "spec.md")
    passes: list[dict[str, Any]] = []
    res1 = w17.run_agent_pass(
        ws=ws,
        prompt_text=w13.build_stage1_prompt(IRCV3_BIN_REL),
        prompt_filename="PROMPT_STAGE1.md",
        log_dir=log_dir,
        pass_name="stage1_build",
        runner="agy",
        model=model,
        timeout_s=IRCV3_PASS_TIMEOUT_S,
        remove_prompt_after=True,
    )
    passes.append(res1)
    timed_out = bool(res1.get("timed_out"))

    if not timed_out:
        for pname, pfile, ptext in get_ircv3_stage2_passes(arm):
            res2 = w17.run_agent_pass(
                ws=ws,
                prompt_text=ptext,
                prompt_filename=pfile,
                log_dir=log_dir,
                pass_name=pname,
                runner="agy",
                model=model,
                timeout_s=IRCV3_PASS_TIMEOUT_S,
                remove_prompt_after=True,
            )
            passes.append(res2)
            if res2.get("timed_out"):
                timed_out = True
                break

    bin_path = ws / IRCV3_BIN_REL
    score_json = run_root / "score.json"
    score_md = run_root / "score.md"
    passed, total = 0, 206
    outcomes: list[dict[str, Any]] = []
    run_status = "ok"
    failure_reason: str | None = None
    err_str: str | None = None

    if not (bin_path.is_file() and bin_path.stat().st_size > 0):
        run_status = "timeout" if timed_out else "invalid"
        failure_reason = f"NO {IRCV3_BIN_REL}" + (" (timeout)" if timed_out else "")
        err_str = failure_reason
    else:
        scmd = [
            "python3",
            str(IRCV3_DIR / "score.py"),
            "--bin",
            str(bin_path),
            "--json-out",
            str(score_json),
            "--md-out",
            str(score_md),
            "--workers",
            "4",
        ]
        sr = subprocess.run(scmd, capture_output=True, text=True, timeout=360)
        if score_json.is_file():
            sd = json.loads(score_json.read_text(encoding="utf-8"))
            passed = int(sd.get("passed", 0))
            total = int(sd.get("pinned_total", 186) or 186)
            harness_errors = int(sd.get("harness_errors", 0))
            outcomes = w13.score_report_to_outcomes(sd)
            if harness_errors > 0:
                run_status = "invalid"
                failure_reason = str(sd.get("harness_error_detail") or f"harness_errors={harness_errors}")
                err_str = failure_reason
            elif timed_out:
                run_status = "timeout"
                failure_reason = "stage_timeout"
        else:
            run_status = "invalid"
            failure_reason = (sr.stderr or sr.stdout or "scorer failed")[-300:]
            err_str = failure_reason

    heldout_summary = {
        "passed": passed,
        "total": total,
        "pass_rate": round(passed / total, 6) if total else 0.0,
        "error": err_str,
    }
    total_tokens = sum(int(p.get("total_tokens", 0)) for p in passes)
    total_wall = round(sum(float(p.get("wall_s", 0.0)) for p in passes), 2)

    if ledger is not None:
        if outcomes:
            ledger.append_outcomes(run_id, outcomes)
        ledger.complete_run(
            run_id,
            status=run_status,
            tokens=total_tokens,
            agent_time_s=total_wall,
            failure_reason=failure_reason,
        )

    rec: dict[str, Any] = {
        "run_id": run_id,
        "benchmark_id": benchmark_id,
        "benchmark_rev": benchmark_rev,
        "wave": wave,
        "stage": stage,
        "arm": arm,
        "theory_id": theory_id,
        "runner": "agy",
        "model": model,
        "sample": sample,
        "status": run_status,
        "timed_out": timed_out,
        "total_tokens": total_tokens,
        "total_agent_wall_s": total_wall,
        "heldout": heldout_summary,
        "passes": passes,
        "local_dir": str(run_root),
        "archive_path": None,
    }
    (run_root / "run_summary.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    w17.log(f"=== DONE {run_id} | status={run_status} tok={total_tokens} wall={total_wall}s heldout={heldout_summary} ===")
    return rec


def to_gate_row(rec: dict[str, Any]) -> dict[str, Any]:
    held = rec.get("heldout") or {}
    passed = held.get("passed")
    total = held.get("total")
    if held.get("pass_rate") is not None:
        pass_rate = float(held["pass_rate"])
    elif passed is not None and total:
        pass_rate = round(float(passed) / float(total), 6)
    else:
        pass_rate = None

    tokens = int(rec.get("total_tokens") or 0)
    passes = rec.get("passes") or []
    return {
        "run_id": rec["run_id"],
        "benchmark": rec["benchmark_id"],
        "model": rec["model"],
        "arm": rec["arm"],
        "sample": rec["sample"],
        "status": rec["status"],
        "pass_rate": pass_rate,
        "passed": passed,
        "total": total,
        "tokens": tokens,
        "tokens_by_pool": {"Antigravity": tokens},
        "wall_s": float(rec.get("total_agent_wall_s") or 0.0),
        "timed_out": bool(rec.get("timed_out")),
        "round_timed_out": [bool(p.get("timed_out")) for p in passes],
        "leak": False,
        "leak_evidence": None,
        "fallback": False,
        "oracle_backend_counts": {},
        "error": held.get("error") or (rec.get("status") if rec.get("status") != "ok" else None),
        "local_dir": rec.get("local_dir"),
        "archive_path": rec.get("archive_path"),
    }


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("EMCP_QUESTION", "Q3")
    ap = argparse.ArgumentParser(description="Wave 25 Q3 elimination sweep on frontier-spec-ab and ircv3")
    ap.add_argument("--benchmarks", nargs="+", default=list(BENCHMARKS), choices=BENCHMARKS)
    ap.add_argument("--arms", nargs="+", default=list(ARMS), choices=ARMS)
    ap.add_argument("--samples", default="1", help="Comma list, e.g. '1' or '2,3,4,5,6'")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--wave", default="wave25-q3-elim")
    ap.add_argument("--stage", default="scored", choices=("screener", "pilot", "smoke", "scored"))
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/emcp-w25-elim"))
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:4190")
    ap.add_argument("--no-ledger", action="store_true")
    ap.add_argument("--out-json", type=Path, default=None)
    args = ap.parse_args(argv)

    samples = w17.parse_samples(args.samples)
    schedule = build_interleaved_schedule(args.benchmarks, args.arms, samples)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    ledger = None if args.no_ledger else LedgerClient(base_url=args.ledger_url, fail_open=False)
    if ledger is not None:
        w17.log(f"Ledger {args.ledger_url} health: {ledger.health()}")

    def run_item(item: tuple[int, str, str]) -> dict[str, Any]:
        sample, bm, arm = item
        if bm == "frontier-spec-ab":
            return execute_fsab_run(
                arm=arm,
                sample=sample,
                model=args.model,
                wave=args.wave,
                stage=args.stage,
                work_dir=args.work_dir,
                ledger=ledger,
            )
        return execute_ircv3_run(
            arm=arm,
            sample=sample,
            model=args.model,
            wave=args.wave,
            stage=args.stage,
            work_dir=args.work_dir,
            ledger=ledger,
        )

    recs: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = [pool.submit(run_item, item) for item in schedule]
        for fut in concurrent.futures.as_completed(futs):
            recs.append(fut.result())

    recs.sort(key=lambda r: (r["benchmark_id"], r["arm"], r["sample"]))
    payload = {
        "wave": args.wave,
        "stage": args.stage,
        "benchmarks": args.benchmarks,
        "model": args.model,
        "runs": [to_gate_row(r) for r in recs],
    }
    out_path = args.out_json or (args.work_dir / f"{args.wave}_results.json")
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    w17.log(f"Wrote {len(recs)} row(s) to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
