#!/usr/bin/env python3
"""Wave 21 runner: CONTROL, TH-106 (RepoAudit), TH-077 (TraceCoder), TH-116 (BoN-2) on promql v2.

Designed to run on ledger-host (with SSH reverse tunnel to devhost's Theorycraft :4190)
or locally on devhost, scoring each candidate `dist/promql-server` binary against the
pinned 739-case Prometheus v3.13.5 conformance suite (`benchmarks/promql/score.py`).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[1] if len(SCRIPT_DIR.parents) > 1 and (SCRIPT_DIR.parents[1] / "lib").exists() else SCRIPT_DIR
LIB_DIR = (SCRIPT_DIR / "lib") if (SCRIPT_DIR / "lib").exists() else (REPO_ROOT / "lib")
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from emcp_ledger_client import LedgerClient  # noqa: E402

BENCHMARK_ID = "promql"
BENCHMARK_REV = "v2"
PINNED_TOTAL = 739
SUPPORTED_ARMS = ("CONTROL", "TH-106", "TH-077", "TH-116")
BIN_REL = "dist/promql-server"
LOCK = threading.Lock()


def log(msg: str) -> None:
    with LOCK:
        print(msg, flush=True)


def build_stage1_prompt(bin_rel: str = BIN_REL) -> str:
    return (
        "Read `spec.md` in the current directory and build the complete standalone Rust Prometheus-compatible "
        "TSDB & PromQL HTTP Server.\n"
        f"- Deliver the compiled release binary at `{bin_rel}` (relative to the current directory; treat `/workspace/dist/promql-server` in `spec.md` as `{bin_rel}` here).\n"
        "- Follow all crate rules in `spec.md` strictly (no external PromQL/Prometheus parser or evaluator crates).\n"
        "- Write local unit/integration tests covering subqueries, `@` modifier, vector matching, over-time/smoothing/histogram functions, and NaN/bool semantics before finishing.\n"
    )


def build_th106_prompt(bin_rel: str = BIN_REL) -> str:
    return (
        "[TH-106 REPOAUDIT — DEMAND-DRIVEN CALL-GRAPH & DATAFLOW AUDIT]\n"
        "Audit the existing Rust PromQL + TSDB implementation in this workspace against `spec.md`:\n"
        "1. Initiator: Map every entry point (HTTP API handlers, PromQL lexer/parser, evaluator, TSDB scrape/ingestion, lookback/staleness, vector matching, subqueries, `@` modifier, functions, aggregations).\n"
        "2. Explorer: Trace inter-procedural dataflows and edge cases across parser -> AST -> evaluator -> HTTP JSON serializer against `spec.md` (especially NaN/Inf/stale NaN handling, `bool` modifier, `on`/`ignoring`/`group_left`/`group_right` and many-to-many error cases, nested subqueries, `@` modifier with `start()`/`end()`, `rate`/`irate`/`increase`/`delta`/`idelta`/`changes`/`resets`/`deriv`/`predict_linear`/`holt_winters`/`histogram_quantile`, `label_replace`/`label_join`, `absent`/`absent_over_time`, `sort`/`sort_desc`/`clamp`, `atan2`/`sgn`/`deg`/`rad`, and OpenMetrics/text scraping with `honor_timestamps` and `honor_labels`).\n"
        "3. Validator: Confirm each candidate bug is truly reachable and violates `spec.md` before patching; avoid speculative refactors that could regress working behavior.\n"
        f"4. Patch confirmed defects, add targeted tests in `cargo test`, rebuild the release binary at `{bin_rel}`, and verify `cargo test` passes cleanly.\n"
    )


def build_th077_round1_prompt(bin_rel: str = BIN_REL) -> str:
    return (
        "[TH-077 TRACECODER — ROUND 1: RUNTIME TRACE + CAUSAL ANALYSIS + LESSON LOG]\n"
        "Execute Round 1 of TraceCoder debugging on the Rust PromQL + TSDB server in this workspace against `spec.md`:\n"
        "1. Instrument key execution paths (PromQL parser, evaluator, vector matching, subquery/range stepping, scrape ingestion) with lightweight runtime trace logging gated by `EMCP_TRACE=1`.\n"
        "2. Run core and edge-case scenarios with `EMCP_TRACE=1` (via `cargo test` or local CLI/HTTP probes) and compare observed runtime traces step-by-step against `spec.md`.\n"
        "3. Perform causal root-cause analysis on every mismatch found and write a structured lesson log to `.emcp_th077_lessons.md` in the current workspace (recording each bug's causal root cause and the invariant rule that must never be violated).\n"
        f"4. Apply Round 1 fixes, rebuild `{bin_rel}`, and verify all Round 1 tests pass (keep `EMCP_TRACE=1` instrumentation and `.emcp_th077_lessons.md` intact for Round 2).\n"
    )


def build_th077_round2_prompt(bin_rel: str = BIN_REL) -> str:
    return (
        "[TH-077 TRACECODER — ROUND 2: DEEP TRACE PASS + CUMULATIVE LESSONS + CLEANUP]\n"
        "Execute Round 2 of TraceCoder debugging on the Rust PromQL + TSDB server in this workspace:\n"
        "1. Read `.emcp_th077_lessons.md` first so every Round 2 change preserves all Round 1 lessons and invariants.\n"
        "2. Run a deeper set of boundary, interaction, and error-path scenarios with `EMCP_TRACE=1` (NaN/staleness, `@` modifier + subqueries, vector matching errors, histogram/over-time edge cases, HTTP API error JSON formats), inspecting traces for any remaining causal defects.\n"
        "3. Append newly discovered causal root causes and lessons to `.emcp_th077_lessons.md`, fix all remaining confirmed bugs, and verify zero regressions against both Round 1 and Round 2 tests.\n"
        f"4. Remove temporary `EMCP_TRACE` instrumentation, scratch test scripts, and `.emcp_th077_lessons.md`, rebuild the clean release binary at `{bin_rel}`, and run a final `cargo test` verification.\n"
    )


def parse_agy_stream(stdout: str) -> dict[str, Any]:
    in_tok = out_tok = 0
    finished_reason = None
    status = None
    turns = 0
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
        if ev.get("type") == "turn_end":
            turns += 1
        u = ev.get("usage") or (ev.get("result") or {}).get("usage")
        if isinstance(u, dict):
            in_tok = max(in_tok, int(u.get("input_tokens", 0) or u.get("prompt_tokens", 0) or 0))
            out_tok = max(out_tok, int(u.get("output_tokens", 0) or u.get("completion_tokens", 0) or 0))
        fr = ev.get("finished_reason") or (ev.get("result") or {}).get("finished_reason")
        if fr:
            finished_reason = str(fr)
        st = ev.get("status") or (ev.get("result") or {}).get("status")
        if st:
            status = str(st)
    return {
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": in_tok + out_tok,
        "finished_reason": finished_reason,
        "status": status,
        "turns": max(turns, 1),
    }


def run_agy_pass(
    *,
    cwd: Path,
    pass_name: str,
    prompt_text: str,
    log_dir: Path,
    model: str,
    timeout_s: int,
) -> dict[str, Any]:
    prompt_file = cwd / f".emcp_{pass_name}_prompt.md"
    prompt_file.write_text(prompt_text, encoding="utf-8")
    log_dir.mkdir(parents=True, exist_ok=True)
    stream_path = log_dir / f"{pass_name}_stream.jsonl"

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
        f"Read and follow all instructions in {prompt_file.name} in the current directory.",
    ]
    t0 = time.time()
    timed_out = False
    rc = 0
    stdout = ""
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            stdout, _stderr = proc.communicate(timeout=timeout_s + 60)
            rc = proc.returncode or 0
        except subprocess.TimeoutExpired:
            timed_out = True
            rc = 124
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                pass
            stdout, _stderr = proc.communicate()
    finally:
        try:
            prompt_file.unlink(missing_ok=True)
        except Exception:
            pass

    wall_s = round(time.time() - t0, 2)
    stream_path.write_text(stdout or "", encoding="utf-8")
    parsed = parse_agy_stream(stdout or "")
    if parsed.get("finished_reason") == "print_timeout" or rc == 3:
        timed_out = True
    return {
        "pass_name": pass_name,
        "runner": "agy",
        "model": model,
        "rc": rc,
        "timed_out": timed_out,
        "wall_s": wall_s,
        **parsed,
    }


def eval_public_promql(ws: Path) -> dict[str, Any]:
    """Public check for BoN-2 candidate selection (strictly uses no held-out cases)."""
    bin_path = ws / BIN_REL
    has_bin = bin_path.is_file() and os.access(bin_path, os.X_OK)
    cargo_passed = 0
    cargo_ok = False
    if (ws / "Cargo.toml").is_file():
        try:
            proc = subprocess.run(
                ["cargo", "test", "--quiet"],
                cwd=ws,
                capture_output=True,
                text=True,
                timeout=120,
            )
            cargo_ok = proc.returncode == 0
            for m in re.finditer(r"(\d+)\s+passed", proc.stdout + "\n" + proc.stderr):
                cargo_passed += int(m.group(1))
        except Exception:
            pass
    return {
        "has_bin": has_bin,
        "cargo_ok": cargo_ok,
        "cargo_passed": cargo_passed,
    }


def select_bon2_winner(pub1: dict[str, Any], pub2: dict[str, Any]) -> int:
    """Return 1 or 2 based strictly on public check tuples."""
    k1 = (int(pub1["has_bin"]), int(pub1["cargo_ok"]), int(pub1["cargo_passed"]))
    k2 = (int(pub2["has_bin"]), int(pub2["cargo_ok"]), int(pub2["cargo_passed"]))
    return 1 if k1 >= k2 else 2


def score_promql_binary(bin_path: Path, bench_dir: Path, out_json: Path) -> dict[str, Any]:
    cmd = [
        sys.executable,
        str(bench_dir / "score.py"),
        "--bin",
        str(bin_path),
        "--json-out",
        str(out_json),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if out_json.is_file():
        return json.loads(out_json.read_text(encoding="utf-8"))
    return {
        "error": f"score.py rc={proc.returncode}: {(proc.stderr or proc.stdout)[-400:]}",
        "total": PINNED_TOTAL,
        "passed": 0,
        "cases": [],
    }


def cases_to_outcomes(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    outcomes: list[dict[str, Any]] = []
    for idx, c in enumerate(cases):
        item_id = c.get("test_name") or f"promql_case_{idx:03d}"
        status = c.get("status", "failed")
        if status not in ("passed", "failed", "skipped"):
            status = "failed"
        entry: dict[str, Any] = {
            "item_id": item_id,
            "split": "eval",
            "category": c.get("category") or "Other",
            "status": status,
            "duration_ms": round(float(c.get("duration_s", 0.0)) * 1000.0, 2),
        }
        msg = (c.get("message") or "").strip()
        if msg:
            entry["error"] = msg[:500]
        outcomes.append(entry)
    return outcomes


def execute_one_run(
    *,
    arm: str,
    model: str,
    wave: str,
    sample_idx: int,
    work_dir: Path,
    bench_dir: Path,
    ledger: LedgerClient | None,
    timeout_s: int,
    stage2_timeout_s: int,
) -> dict[str, Any]:
    theory_id = None if arm == "CONTROL" else arm
    if ledger is not None:
        resp = ledger.start_run(
            run_id="",
            benchmark_id=BENCHMARK_ID,
            benchmark_rev=BENCHMARK_REV,
            arm=arm,
            theory_id=theory_id,
            model=model,
            wave=wave,
        )
        run_id = str((resp or {}).get("run_id") or ((resp or {}).get("run") or {}).get("run_id") or "")
        if not run_id:
            raise RuntimeError(f"Theorycraft start_run did not return run_id: {resp!r}")
    else:
        run_id = f"local-{int(time.time())}-{arm.lower()}-s{sample_idx}"

    run_dir = work_dir / "runs" / run_id
    log_dir = run_dir / "logs"
    run_dir.mkdir(parents=True, exist_ok=True)
    log(f"=== START {run_id} | benchmark={BENCHMARK_ID} rev={BENCHMARK_REV} arm={arm} model={model} wave={wave} ===")

    passes: list[dict[str, Any]] = []
    winner_round: int | None = None
    public_checks: dict[str, Any] = {}

    if arm == "TH-116":
        ws1 = run_dir / "round1_workspace"
        ws2 = run_dir / "round2_workspace"
        for ws, rnum in ((ws1, 1), (ws2, 2)):
            ws.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bench_dir / "spec.md", ws / "spec.md")
            p = run_agy_pass(
                cwd=ws,
                pass_name=f"round{rnum}_build",
                prompt_text=build_stage1_prompt(),
                log_dir=log_dir,
                model=model,
                timeout_s=timeout_s,
            )
            passes.append(p)
            log(f"  [{run_id}] round{rnum}_build rc={p['rc']} wall={p['wall_s']}s tok={p['total_tokens']} to={p['timed_out']}")
        pub1 = eval_public_promql(ws1)
        pub2 = eval_public_promql(ws2)
        public_checks = {"round1": pub1, "round2": pub2}
        winner_round = select_bon2_winner(pub1, pub2)
        final_ws = ws1 if winner_round == 1 else ws2
    else:
        final_ws = run_dir / "workspace"
        final_ws.mkdir(parents=True, exist_ok=True)
        shutil.copy2(bench_dir / "spec.md", final_ws / "spec.md")
        p1 = run_agy_pass(
            cwd=final_ws,
            pass_name="stage1_build",
            prompt_text=build_stage1_prompt(),
            log_dir=log_dir,
            model=model,
            timeout_s=timeout_s,
        )
        passes.append(p1)
        log(f"  [{run_id}] stage1_build rc={p1['rc']} wall={p1['wall_s']}s tok={p1['total_tokens']} to={p1['timed_out']}")

        if arm == "TH-106":
            p2 = run_agy_pass(
                cwd=final_ws,
                pass_name="stage2_repoaudit",
                prompt_text=build_th106_prompt(),
                log_dir=log_dir,
                model=model,
                timeout_s=stage2_timeout_s,
            )
            passes.append(p2)
            log(f"  [{run_id}] stage2_repoaudit rc={p2['rc']} wall={p2['wall_s']}s tok={p2['total_tokens']} to={p2['timed_out']}")
        elif arm == "TH-077":
            p2 = run_agy_pass(
                cwd=final_ws,
                pass_name="stage2_tracecoder_r1",
                prompt_text=build_th077_round1_prompt(),
                log_dir=log_dir,
                model=model,
                timeout_s=stage2_timeout_s,
            )
            passes.append(p2)
            log(f"  [{run_id}] stage2_tracecoder_r1 rc={p2['rc']} wall={p2['wall_s']}s tok={p2['total_tokens']} to={p2['timed_out']}")
            p3 = run_agy_pass(
                cwd=final_ws,
                pass_name="stage3_tracecoder_r2",
                prompt_text=build_th077_round2_prompt(),
                log_dir=log_dir,
                model=model,
                timeout_s=stage2_timeout_s,
            )
            passes.append(p3)
            log(f"  [{run_id}] stage3_tracecoder_r2 rc={p3['rc']} wall={p3['wall_s']}s tok={p3['total_tokens']} to={p3['timed_out']}")

    total_tokens = sum(int(p.get("total_tokens", 0)) for p in passes)
    total_wall = round(sum(float(p.get("wall_s", 0.0)) for p in passes), 2)
    any_timeout = any(bool(p.get("timed_out")) for p in passes)

    bin_path = final_ws / BIN_REL
    score_json = run_dir / "official_score.json"
    outcomes: list[dict[str, Any]] = []
    heldout: dict[str, Any] = {}
    failure_reason = None

    if bin_path.is_file() and os.access(bin_path, os.X_OK):
        heldout = score_promql_binary(bin_path, bench_dir, score_json)
        sblock = heldout.get("summary") if isinstance(heldout.get("summary"), dict) else heldout
        cases = sblock.get("cases") or []
        outcomes = cases_to_outcomes(cases)
        passed = int(sblock.get("passed", sum(1 for o in outcomes if o["status"] == "passed")))
        total = int(sblock.get("total", len(outcomes) or PINNED_TOTAL))
        status = "ok" if len(outcomes) == PINNED_TOTAL else "error"
        if status != "ok":
            failure_reason = heldout.get("error") or f"unexpected outcome count {len(outcomes)}"
    else:
        passed = 0
        total = PINNED_TOTAL
        status = "timeout" if any_timeout else "error"
        failure_reason = f"missing {BIN_REL}"

    if ledger is not None:
        if outcomes:
            ledger.append_outcomes(run_id, outcomes)
        ledger.complete_run(
            run_id,
            status=status,
            tokens=total_tokens,
            agent_time_s=total_wall,
            failure_reason=failure_reason,
        )

    summary = {
        "run_id": run_id,
        "benchmark_id": BENCHMARK_ID,
        "benchmark_rev": BENCHMARK_REV,
        "wave": wave,
        "arm": arm,
        "theory_id": theory_id,
        "model": model,
        "sample": sample_idx,
        "status": status,
        "timed_out": any_timeout,
        "total_tokens": total_tokens,
        "total_agent_wall_s": total_wall,
        "winner_round": winner_round,
        "public_checks": public_checks,
        "passed": passed,
        "total": total,
        "pct": round((passed / total) * 100.0, 2) if total else 0.0,
        "failure_reason": failure_reason,
        "passes": passes,
    }
    (run_dir / "run_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    pct_str = f"{summary['pct']:.2f}%"
    log(f"=== DONE {run_id} | status={status} tok={total_tokens} wall={total_wall}s passed={passed}/{total} ({pct_str}) ===")
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Wave 21 promql v2 runner")
    ap.add_argument("--arm", required=True, choices=SUPPORTED_ARMS)
    ap.add_argument("--model", default="gemini-4-hydrogen-medium")
    ap.add_argument("--samples", type=int, default=1)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--wave", default="wave21-promql-v2")
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/emcp-w21-promql"))
    ap.add_argument("--bench-dir", type=Path, default=REPO_ROOT / "benchmarks" / "promql")
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:4190")
    ap.add_argument("--timeout-s", type=int, default=720)
    ap.add_argument("--stage2-timeout-s", type=int, default=600)
    ap.add_argument("--no-ledger", action="store_true")
    ap.add_argument("--no-archive", action="store_true")
    args = ap.parse_args(argv)

    args.work_dir.mkdir(parents=True, exist_ok=True)
    ledger = None if args.no_ledger else LedgerClient(base_url=args.ledger_url, fail_open=False)
    if ledger is not None:
        log(f"Ledger {args.ledger_url} health: {ledger.health()}")

    results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = [
            pool.submit(
                execute_one_run,
                arm=args.arm,
                model=args.model,
                wave=args.wave,
                sample_idx=i,
                work_dir=args.work_dir,
                bench_dir=args.bench_dir,
                ledger=ledger,
                timeout_s=args.timeout_s,
                stage2_timeout_s=args.stage2_timeout_s,
            )
            for i in range(1, args.samples + 1)
        ]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())

    out_path = args.work_dir / f"w21_promql_{args.arm.lower()}_results.json"
    out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    log(f"Wrote {len(results)} run summary record(s) to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
