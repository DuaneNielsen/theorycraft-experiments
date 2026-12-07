#!/usr/bin/env python3
"""PromQL v2 benchmark runner with live Theorycraft (emcp-ledger) streaming.

Runs N isolated build (+ optional post-build theory) + score samples against
`promql/spec.md` (v2) using `agy`, scores each resulting `dist/promql-server`
binary against the pinned 739-case Prometheus v3.13.5 compliance harness
(via `testq`), and streams `start_run` -> `append_outcomes` -> `complete_run`
live into Theorycraft.

Supported arms:
  - CONTROL: Single baseline build pass from `spec.md`.
  - TH-062:  Baseline build + LDB (Step-by-Step Runtime Trace Debugging) pass.
  - TH-072:  Baseline build + AgentCoder (Isolated Spec-Only Test Designer in
             a source-free sandbox + Programmer Repair Pass).
  - TH-079:  Baseline build + TRAILS (Isolated Spec-Only Category-Partitioning
             Tester in a source-free sandbox + Programmer Repair Pass).

Usage:
    python3 projects/efficient-mcp/benchmarks/promql/run_v2.py \
        --arms TH-062 TH-072 TH-079 --samples 1 2 3 4 \
        --model gemini-4-hydrogen-medium --wave wave12 \
        --timeout-s 900 --workers 2 \
        --out-json projects/efficient-mcp/benchmarks/promql/results/promql-v2-wave12.json
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import shutil
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

PROMQL_DIR = Path(__file__).resolve().parent
REPO_ROOT = PROMQL_DIR.parents[1]
LIB_DIR = REPO_ROOT / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from emcp_ledger_client import LedgerClient  # noqa: E402
import theories_catalog as tc  # noqa: E402

DEFAULT_WORK = Path("/tmp/emcp-promql-v2")
PINNED_TOTAL = 739
SUPPORTED_ARMS = ("CONTROL", "TH-062", "TH-072", "TH-079")
LOCK = threading.Lock()


def model_slug(model: str) -> str:
    if model == "gemini-4-hydrogen-medium":
        return "h2m"
    return "".join(ch if ch.isalnum() else "-" for ch in model.lower()).strip("-")[:24]


def parse_agy_usage(stdout: str) -> int:
    in_tok = out_tok = 0
    for line in stdout.splitlines():
        if not line.strip().startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        if not isinstance(ev, dict):
            continue
        u = ev.get("usage") or (ev.get("result") or {}).get("usage")
        if isinstance(u, dict):
            in_tok = max(in_tok, int(u.get("input_tokens", 0) or u.get("prompt_tokens", 0) or 0))
            out_tok = max(out_tok, int(u.get("output_tokens", 0) or u.get("completion_tokens", 0) or 0))
    return in_tok + out_tok


def build_prompt(bin_rel: str) -> str:
    return (
        "Read `spec.md` in the current directory and build the complete standalone Rust Prometheus-compatible "
        "TSDB & PromQL HTTP Server.\n"
        f"- Deliver the compiled release binary at `{bin_rel}` (relative to the current directory; treat `/workspace/dist/promql-server` in `spec.md` as `{bin_rel}` here).\n"
        "- Follow all crate rules in `spec.md` strictly (no external PromQL/Prometheus parser or evaluator crates).\n"
        "- Write local unit/integration tests covering subqueries, `@` modifier, vector matching, over-time/smoothing/histogram functions, and NaN/bool semantics before finishing.\n"
    )


def run_agy_pass(
    *,
    cwd: Path,
    prompt_text: str,
    prompt_filename: str,
    stdout_path: Path,
    model: str,
    timeout_s: int,
) -> tuple[int, float, bool]:
    (cwd / prompt_filename).write_text(prompt_text, encoding="utf-8")
    t0 = time.time()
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
    timed_out = False
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout_s + 60)
        out = proc.stdout or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        out = exc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", errors="replace")

    wall_s = round(time.time() - t0, 1)
    tokens = parse_agy_usage(out)
    stdout_path.write_text(out, encoding="utf-8")
    return tokens, wall_s, timed_out


def prepare_isolated_tester_sandbox(
    *,
    tester_ws: Path,
    spec_src: Path,
    bin_path: Path,
    bin_rel: str,
) -> None:
    """Create a strictly source-free sandbox with ONLY spec.md and the compiled binary."""
    if tester_ws.exists():
        shutil.rmtree(tester_ws)
    tester_ws.mkdir(parents=True, exist_ok=True)
    shutil.copy2(spec_src, tester_ws / "spec.md")
    dst_bin = tester_ws / bin_rel
    dst_bin.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(bin_path, dst_bin)
    dst_bin.chmod(0o755)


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


def run_one(
    *,
    idx: int,
    model: str,
    arm: str,
    theory_id: str | None,
    wave: str,
    benchmark_rev: str,
    timeout_s: int,
    verify_timeout_s: int,
    fix_timeout_s: int,
    work_dir: Path,
    ledger_url: str | None,
) -> dict[str, Any]:
    arm_norm = arm.upper()
    if arm_norm not in SUPPORTED_ARMS:
        raise ValueError(f"Unsupported arm {arm!r}; expected one of {SUPPORTED_ARMS}")
    eff_theory_id = theory_id if theory_id is not None else (None if arm_norm == "CONTROL" else arm_norm)

    run_prefix = f"promql-{benchmark_rev}-{arm_norm.lower()}-{model_slug(model)}"
    run_id = f"{run_prefix}-s{idx}"
    ws = work_dir / run_id
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)

    ledger = LedgerClient(base_url=ledger_url, fail_open=True)
    ledger.start_run(
        run_id=run_id,
        benchmark_id="promql",
        arm=arm_norm,
        theory_id=eff_theory_id,
        model=model,
        wave=wave,
        benchmark_rev=benchmark_rev,
    )

    spec_src = PROMQL_DIR / "spec.md"
    shutil.copy2(spec_src, ws / "spec.md")
    bin_rel = "dist/promql-server"
    bin_path = ws / bin_rel

    passes: list[dict[str, Any]] = []
    total_tokens = 0
    total_wall_s = 0.0
    any_timed_out = False

    # ------------------------------------------------------------------
    # Pass 1: Baseline build from spec.md only (zero oracle leakage)
    # ------------------------------------------------------------------
    b_tok, b_wall, b_to = run_agy_pass(
        cwd=ws,
        prompt_text=build_prompt(bin_rel),
        prompt_filename="PROMPT.md",
        stdout_path=ws / "agent_stdout_build.jsonl",
        model=model,
        timeout_s=timeout_s,
    )
    passes.append({"pass": "build", "tokens": b_tok, "wall_s": b_wall, "timed_out": b_to})
    total_tokens += b_tok
    total_wall_s += b_wall
    any_timed_out = any_timed_out or b_to

    # ------------------------------------------------------------------
    # Post-build theory passes (TH-062, TH-072, TH-079)
    # ------------------------------------------------------------------
    if arm_norm == "TH-062" and bin_path.is_file():
        theory = tc.get_theory("TH-062")
        ldb_prompt = (
            "The task specification is `spec.md` in the current directory. "
            f"The Rust implementation is in the current directory and its compiled release binary MUST be updated at `{bin_rel}` "
            "(via `cargo build --release` and copying the compiled binary to `dist/promql-server`).\n\n"
            + theory["verify_prompt"]
            + "\n\nAfter removing all temporary `EMCP_TRACE` instrumentation and scratch scripts, rebuild the clean release binary "
            f"at `{bin_rel}` and verify it starts and serves queries cleanly."
        )
        v_tok, v_wall, v_to = run_agy_pass(
            cwd=ws,
            prompt_text=ldb_prompt,
            prompt_filename="PROMPT_TH062_LDB.md",
            stdout_path=ws / "agent_stdout_verify.jsonl",
            model=model,
            timeout_s=verify_timeout_s,
        )
        passes.append({"pass": "th062_ldb", "tokens": v_tok, "wall_s": v_wall, "timed_out": v_to})
        total_tokens += v_tok
        total_wall_s += v_wall
        any_timed_out = any_timed_out or v_to

    elif arm_norm == "TH-072" and bin_path.is_file():
        theory = tc.get_theory("TH-072")
        tester_ws = work_dir / f"{run_id}_tester"
        prepare_isolated_tester_sandbox(
            tester_ws=tester_ws,
            spec_src=spec_src,
            bin_path=bin_path,
            bin_rel=bin_rel,
        )
        blind_tests_name = "th072_blind_tests.py"
        failures_name = "th072_failures.md"
        verify_body = (
            theory["verify_prompt"]
            .replace("/tmp/emcp_th072_blind_tests.py", f"./{blind_tests_name}")
            .replace("/tmp/emcp_th072_failures.md", f"./{failures_name}")
        )
        verify_prompt = (
            "The task specification is `spec.md` in the current directory. "
            f"The compiled black-box server binary under test is `./{bin_rel}` "
            "(launch it on an ephemeral localhost port using `--listen-address 127.0.0.1:<port>` "
            "and an optional local mock `/metrics` HTTP server via `--scrape-url` and `--scrape-interval-ms 15`). "
            "Do NOT attempt to read or inspect any files outside this directory.\n\n"
            + verify_body
        )
        v_tok, v_wall, v_to = run_agy_pass(
            cwd=tester_ws,
            prompt_text=verify_prompt,
            prompt_filename="PROMPT_TH072_TESTER.md",
            stdout_path=ws / "agent_stdout_verify.jsonl",
            model=model,
            timeout_s=verify_timeout_s,
        )
        passes.append({"pass": "th072_tester", "tokens": v_tok, "wall_s": v_wall, "timed_out": v_to})
        total_tokens += v_tok
        total_wall_s += v_wall
        any_timed_out = any_timed_out or v_to

        # Hand off ONLY the generated blind tests + failures report to the Programmer workspace
        copied_tests = False
        copied_failures = False
        if (tester_ws / blind_tests_name).is_file():
            shutil.copy2(tester_ws / blind_tests_name, ws / f"_{blind_tests_name}")
            copied_tests = True
        if (tester_ws / failures_name).is_file():
            shutil.copy2(tester_ws / failures_name, ws / f"_{failures_name}")
            copied_failures = True

        if copied_failures or copied_tests:
            fix_body = (
                theory["fix_prompt"]
                .replace("/tmp/emcp_th072_blind_tests.py", f"./_{blind_tests_name}")
                .replace("/tmp/emcp_th072_failures.md", f"./_{failures_name}")
            )
            fix_prompt = (
                "The task specification is `spec.md` in the current directory. "
                f"The Rust implementation is in the current directory and its compiled release binary is `{bin_rel}`.\n"
                f"After fixing defects in the Rust code, rebuild the release binary at `{bin_rel}` (`cargo build --release` and copy to `{bin_rel}`), "
                f"re-run `./_{blind_tests_name}` against `./{bin_rel}` (if present) and your unit tests until all valid specification checks pass, "
                f"and delete `_{blind_tests_name}` and `_{failures_name}` before finishing.\n\n"
                + fix_body
            )
            f_tok, f_wall, f_to = run_agy_pass(
                cwd=ws,
                prompt_text=fix_prompt,
                prompt_filename="PROMPT_TH072_FIX.md",
                stdout_path=ws / "agent_stdout_fix.jsonl",
                model=model,
                timeout_s=fix_timeout_s,
            )
            passes.append({"pass": "th072_fix", "tokens": f_tok, "wall_s": f_wall, "timed_out": f_to})
            total_tokens += f_tok
            total_wall_s += f_wall
            any_timed_out = any_timed_out or f_to
        else:
            passes.append({"pass": "th072_fix", "skipped": "no tester report produced"})

        shutil.rmtree(tester_ws, ignore_errors=True)

    elif arm_norm == "TH-079" and bin_path.is_file():
        theory = tc.get_theory("TH-079")
        tester_ws = work_dir / f"{run_id}_tester"
        prepare_isolated_tester_sandbox(
            tester_ws=tester_ws,
            spec_src=spec_src,
            bin_path=bin_path,
            bin_rel=bin_rel,
        )
        matrix_name = "th079_matrix.py"
        trails_name = "th079_trails.md"
        verify_body = (
            theory["verify_prompt"]
            .replace("/tmp/emcp_th079_matrix.py", f"./{matrix_name}")
            .replace("/tmp/emcp_th079_trails.md", f"./{trails_name}")
        )
        verify_prompt = (
            "The task specification is `spec.md` in the current directory. "
            f"The compiled black-box server binary under test is `./{bin_rel}` "
            "(launch it on an ephemeral localhost port using `--listen-address 127.0.0.1:<port>` "
            "and an optional local mock `/metrics` HTTP server via `--scrape-url` and `--scrape-interval-ms 15`). "
            "Do NOT attempt to read or inspect any files outside this directory.\n\n"
            + verify_body
        )
        v_tok, v_wall, v_to = run_agy_pass(
            cwd=tester_ws,
            prompt_text=verify_prompt,
            prompt_filename="PROMPT_TH079_TRAILS.md",
            stdout_path=ws / "agent_stdout_verify.jsonl",
            model=model,
            timeout_s=verify_timeout_s,
        )
        passes.append({"pass": "th079_tester", "tokens": v_tok, "wall_s": v_wall, "timed_out": v_to})
        total_tokens += v_tok
        total_wall_s += v_wall
        any_timed_out = any_timed_out or v_to

        copied_trails = False
        if (tester_ws / trails_name).is_file():
            shutil.copy2(tester_ws / trails_name, ws / f"_{trails_name}")
            copied_trails = True

        if copied_trails:
            fix_body = theory["fix_prompt"].replace("/tmp/emcp_th079_trails.md", f"./_{trails_name}")
            fix_prompt = (
                "The task specification is `spec.md` in the current directory. "
                f"The Rust implementation is in the current directory and its compiled release binary is `{bin_rel}`.\n"
                f"After fixing defects in the Rust code, rebuild the release binary at `{bin_rel}` (`cargo build --release` and copy to `{bin_rel}`), "
                f"verify every fixed partition and existing tests pass with zero regressions, "
                f"and delete `_{trails_name}` before finishing.\n\n"
                + fix_body
            )
            f_tok, f_wall, f_to = run_agy_pass(
                cwd=ws,
                prompt_text=fix_prompt,
                prompt_filename="PROMPT_TH079_FIX.md",
                stdout_path=ws / "agent_stdout_fix.jsonl",
                model=model,
                timeout_s=fix_timeout_s,
            )
            passes.append({"pass": "th079_fix", "tokens": f_tok, "wall_s": f_wall, "timed_out": f_to})
            total_tokens += f_tok
            total_wall_s += f_wall
            any_timed_out = any_timed_out or f_to
        else:
            passes.append({"pass": "th079_fix", "skipped": "no trails report produced"})

        shutil.rmtree(tester_ws, ignore_errors=True)

    wall_s = round(total_wall_s, 1)
    tokens = total_tokens

    score_json = ws / "score.json"
    score_md = ws / "score.md"

    rec: dict[str, Any] = {
        "run_id": run_id,
        "benchmark_id": "promql",
        "benchmark_rev": benchmark_rev,
        "arm": arm_norm,
        "theory_id": eff_theory_id,
        "model": model,
        "wave": wave,
        "sample": idx,
        "wall_s": wall_s,
        "tokens": tokens,
        "timed_out": any_timed_out,
        "passes": passes,
        "binary_exists": bin_path.is_file(),
        "passed": 0,
        "total": PINNED_TOTAL,
        "rate": 0.0,
        "last_over_time_passed": 0,
        "last_over_time_failed": 0,
        "last_over_time_total": 0,
    }

    failure_reason: str | None = None
    run_status = "ok"

    if not bin_path.is_file():
        run_status = "failed"
        failure_reason = f"NO {bin_rel}" + (" (timeout)" if any_timed_out else "")
        rec["error"] = failure_reason
    else:
        testq = shutil.which("testq")
        scmd = [
            "python3",
            str(PROMQL_DIR / "score.py"),
            "--bin",
            str(bin_path),
            "--json-out",
            str(score_json),
            "--md-out",
            str(score_md),
        ]
        if testq:
            scmd = [testq, *scmd]
        sr = subprocess.run(scmd, capture_output=True, text=True, timeout=240)
        if score_json.is_file():
            sd = json.loads(score_json.read_text(encoding="utf-8"))
            summary = sd.get("summary") or {}
            cases = summary.get("cases") or []
            passed = int(summary.get("passed", 0))
            total = int(summary.get("total", PINNED_TOTAL))
            lot_cases = [c for c in cases if "last_over_time" in (c.get("query") or "")]
            lot_passed = sum(1 for c in lot_cases if c.get("status") == "passed")
            lot_failed = sum(1 for c in lot_cases if c.get("status") != "passed")
            rec.update(
                {
                    "passed": passed,
                    "total": total,
                    "rate": round(passed / total, 4) if total else 0.0,
                    "by_category": summary.get("by_category") or {},
                    "last_over_time_passed": lot_passed,
                    "last_over_time_failed": lot_failed,
                    "last_over_time_total": len(lot_cases),
                    "failed_queries": [c.get("query") for c in cases if c.get("status") != "passed"],
                }
            )
            outcomes = cases_to_outcomes(cases)
            if outcomes:
                ledger.append_outcomes(run_id, outcomes)
            else:
                run_status = "failed"
                failure_reason = "Scorer produced 0 outcomes"
                rec["error"] = failure_reason
        else:
            run_status = "failed"
            failure_reason = (sr.stderr or sr.stdout or "scorer failed")[-240:]
            rec["error"] = failure_reason

    ledger.complete_run(
        run_id,
        status=run_status,
        tokens=tokens,
        agent_time_s=wall_s,
        failure_reason=failure_reason,
    )

    print(
        f"[{run_id}] status={run_status} {rec['passed']}/{rec['total']} ({rec['rate']*100:.2f}%) "
        f"last_over_time={rec['last_over_time_passed']}/{rec['last_over_time_total']} "
        f"wall={wall_s}s tok={tokens} err={rec.get('error', '')[:60]}",
        flush=True,
    )
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description="Run PromQL v2 benchmark with live Theorycraft streaming.")
    ap.add_argument("--arms", nargs="+", default=None, choices=list(SUPPORTED_ARMS), help="Arms to run (e.g. TH-062 TH-072 TH-079)")
    ap.add_argument("--arm", default="CONTROL", choices=list(SUPPORTED_ARMS), help="Single arm fallback (default: CONTROL)")
    ap.add_argument("--samples", nargs="+", type=int, default=None, help="Explicit sample indices (e.g. 1 2 3 4)")
    ap.add_argument("--n", type=int, default=3, help="Number of samples if --samples not provided (default: 3)")
    ap.add_argument("--model", default="gemini-4-hydrogen-medium", help="Model name")
    ap.add_argument("--theory-id", default=None, help="Optional theory ID override (single-arm mode)")
    ap.add_argument("--wave", default="wave12", help="Wave label (default: wave12)")
    ap.add_argument("--benchmark-rev", default="v2", help="Benchmark revision (default: v2)")
    ap.add_argument("--timeout-s", type=int, default=900, help="Agent build pass timeout in seconds (default: 900)")
    ap.add_argument("--verify-timeout-s", type=int, default=480, help="Post-build verify/tester pass timeout in seconds (default: 480)")
    ap.add_argument("--fix-timeout-s", type=int, default=480, help="Post-build fix pass timeout in seconds (default: 480)")
    ap.add_argument("--workers", type=int, default=2, help="Parallel workers (default: 2)")
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK, help="Workspace directory")
    ap.add_argument("--ledger-url", default=None, help="Theorycraft URL (defaults to EMCP_LEDGER_URL / 127.0.0.1:4190)")
    ap.add_argument("--out-json", type=Path, default=None, help="Path to write aggregate summary JSON")
    args = ap.parse_args()

    arms = args.arms if args.arms else [args.arm]
    samples = args.samples if args.samples else list(range(1, args.n + 1))

    args.work_dir.mkdir(parents=True, exist_ok=True)
    if args.out_json is not None:
        out_json = args.out_json
    elif len(arms) == 1:
        run_prefix = f"promql-{args.benchmark_rev}-{arms[0].lower()}-{model_slug(args.model)}"
        out_json = PROMQL_DIR / "results" / f"{run_prefix}.json"
    else:
        out_json = PROMQL_DIR / "results" / f"promql-{args.benchmark_rev}-{args.wave}.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)

    # Load any existing results from out_json if resuming, or start clean
    jobs = [(arm, s) for arm in arms for s in samples]
    arm_order = {a: i for i, a in enumerate(arms)}
    results: list[dict[str, Any]] = []

    print(
        f"Starting PromQL {args.benchmark_rev} ({args.wave}): {len(jobs)} runs "
        f"[arms={arms}, samples={samples}, model={args.model}, workers={args.workers}, "
        f"build_cap={args.timeout_s}s, verify_cap={args.verify_timeout_s}s, fix_cap={args.fix_timeout_s}s]\n"
        f"Output: {out_json}",
        flush=True,
    )

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futs = [
            ex.submit(
                run_one,
                idx=s,
                model=args.model,
                arm=arm,
                theory_id=(args.theory_id if len(arms) == 1 else None),
                wave=args.wave,
                benchmark_rev=args.benchmark_rev,
                timeout_s=args.timeout_s,
                verify_timeout_s=args.verify_timeout_s,
                fix_timeout_s=args.fix_timeout_s,
                work_dir=args.work_dir,
                ledger_url=args.ledger_url,
            )
            for arm, s in jobs
        ]
        for fut in concurrent.futures.as_completed(futs):
            rec = fut.result()
            with LOCK:
                results.append(rec)
                results.sort(key=lambda r: (arm_order.get(r["arm"], 99), r["sample"]))
                out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")

    print("\n=== PER-ARM SUMMARY ===", flush=True)
    for arm in arms:
        arm_recs = [r for r in results if r["arm"] == arm]
        ok_rates = [r["rate"] for r in arm_recs if not r.get("error")]
        if ok_rates:
            mean_r = statistics.mean(ok_rates)
            med_r = statistics.median(ok_rates)
            sd_r = statistics.stdev(ok_rates) if len(ok_rates) > 1 else 0.0
            cv_pct = (sd_r / mean_r * 100.0) if mean_r > 0 else 0.0
            mean_tok = int(statistics.mean(r["tokens"] for r in arm_recs))
            mean_wall = statistics.mean(r["wall_s"] for r in arm_recs)
            print(
                f"  {arm:8s} ({len(ok_rates)}/{len(arm_recs)} ok): "
                f"mean={mean_r*100:.2f}% median={med_r*100:.2f}% sd={sd_r*100:.3f}pp cv={cv_pct:.3f}% "
                f"avg_tok={mean_tok} avg_wall={mean_wall:.1f}s",
                flush=True,
            )
        else:
            print(f"  {arm:8s} (0/{len(arm_recs)} ok)", flush=True)
    print(f"saved={out_json}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
