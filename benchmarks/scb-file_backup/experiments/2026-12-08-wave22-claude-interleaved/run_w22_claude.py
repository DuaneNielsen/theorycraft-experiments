#!/usr/bin/env python3
"""Wave 22 runner: Interleaved CONTROL, TH-106, and TH-116 on Claude Sonnet 5.5.

Runs `scb-file_backup` and `frontier-spec-ab` with CONTROL interleaved in the exact
same launch as TH-106 and TH-116 (resolving README item 5 / 2110800), delegating
TH-106 and TH-116 to the frozen Wave 17 harness (`run_w17_gated.py`) and using its
identical Stage-1 build & heldout scoring helpers for CONTROL.

Outputs `smoke_results.json` / `batch_results.json` matching `plans/scripts/smoke-gate-lib.mjs`.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[1] if len(SCRIPT_DIR.parents) > 1 and (SCRIPT_DIR.parents[1] / "lib").exists() else SCRIPT_DIR
W17_DIR = (REPO_ROOT / "experiments" / "2026-12-07-wave17-gated-repoaudit")
for p in (SCRIPT_DIR, SCRIPT_DIR / "lib", W17_DIR, REPO_ROOT / "lib"):
    if p.exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

from emcp_ledger_client import LedgerClient  # noqa: E402
import run_w17_gated as w17  # noqa: E402

BENCHMARKS = ("scb-file_backup", "frontier-spec-ab")
ARMS = ("CONTROL", "TH-106", "TH-116")
MODEL_DEFAULT = "claude-sonnet-5-5"


def build_interleaved_schedule(
    benchmarks: list[str],
    arms: list[str],
    samples: list[int],
) -> list[tuple[int, str, str]]:
    """Build an interleaved (sample, benchmark, arm) schedule so CONTROL runs alongside treatments."""
    schedule: list[tuple[int, str, str]] = []
    for sample in samples:
        for bm in benchmarks:
            for arm in arms:
                schedule.append((sample, bm, arm))
    return schedule


def execute_control_run(
    *,
    benchmark_id: str,
    sample: int,
    model: str,
    wave: str,
    work_dir: Path,
    ledger: LedgerClient | None,
) -> dict[str, Any]:
    """Run a single-pass CONTROL build using run_w17_gated's exact Stage-1 & heldout helpers."""
    benchmark_rev = "v1"
    if ledger is None:
        run_id = f"local-{benchmark_id}-control-s{sample}-{int(time.time())}"
    else:
        resp = ledger.start_run(
            run_id="",
            benchmark_id=benchmark_id,
            benchmark_rev=benchmark_rev,
            arm="CONTROL",
            theory_id=None,
            model=model,
            wave=wave,
        )
        run_id = str((resp or {}).get("run_id") or ((resp or {}).get("run") or {}).get("run_id") or "")
        if not run_id:
            raise RuntimeError(f"Theorycraft start_run did not return run_id: {resp!r}")

    w17.log(f"=== START {run_id} | benchmark={benchmark_id} arm=CONTROL runner=claude model={model} wave={wave} ===")
    run_root = work_dir / "runs" / run_id
    if run_root.exists():
        shutil.rmtree(run_root)
    run_root.mkdir(parents=True, exist_ok=True)
    log_dir = run_root / "logs"
    ws = run_root / "workspace"
    ws.mkdir(parents=True, exist_ok=True)

    passes: list[dict[str, Any]] = []
    timed_out = False
    outcomes: list[dict[str, Any]] = []
    heldout_summary: dict[str, Any] = {}
    run_status = "ok"
    failure_reason: str | None = None

    if benchmark_id == "scb-file_backup":
        prompts, _spec_text = w17.load_scb_prompts("file_backup", expected_count=4)
        passes, timed_out = w17.run_scb_build_stages(
            ws=ws,
            prompt_texts=prompts,
            log_dir=log_dir,
            runner="claude",
            model=model,
        )
        sc = w17.eval_heldout_scb(
            ws=ws,
            eval_root=run_root / "heldout_eval",
            problem="file_backup",
            checkpoint_name="checkpoint_4",
            pinned_total=89,
        )
        passed = int(sc.get("passed", 0))
        total = int(sc.get("total", 89))
        outcomes = w17.make_scb_outcomes("scb-file_backup", passed, total)
        heldout_summary = {
            "passed": passed,
            "total": total,
            "pass_rate": round(passed / total, 6) if total else 0.0,
            "error": sc.get("error"),
        }
        if sc.get("error"):
            run_status = "error"
            failure_reason = str(sc["error"])
        elif timed_out:
            run_status = "timeout"
            failure_reason = "stage1_timeout"
    elif benchmark_id == "frontier-spec-ab":
        shutil.copy2(w17.FRONTIER_CONTROL_SPEC, ws / "SPEC.md")
        res = w17.run_agent_pass(
            ws=ws,
            prompt_text=w17.FRONTIER_BASE_PROMPT,
            prompt_filename="PROMPT.md",
            log_dir=log_dir,
            pass_name="stage1_build",
            runner="claude",
            model=model,
            timeout_s=w17.FRONTIER_TIMEOUT_S,
            remove_prompt_after=True,
        )
        passes = [res]
        timed_out = bool(res.get("timed_out"))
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
        if sc.get("error"):
            run_status = "error"
            failure_reason = str(sc["error"])
        elif timed_out:
            run_status = "timeout"
            failure_reason = "stage1_timeout"
    else:
        raise ValueError(f"Unsupported benchmark_id: {benchmark_id}")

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
        "arm": "CONTROL",
        "theory_id": None,
        "runner": "claude",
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
    """Convert a run record into the manifest row schema consumed by plans/scripts/smoke-gate-lib.mjs."""
    held = rec.get("heldout") or {}
    passed = held.get("hidden_passed") if held.get("hidden_passed") is not None else held.get("passed")
    total = held.get("hidden_total") if held.get("hidden_total") is not None else held.get("total")
    if held.get("s_test") is not None:
        pass_rate = float(held["s_test"])
    elif held.get("pass_rate") is not None:
        pass_rate = float(held["pass_rate"])
    elif passed is not None and total:
        pass_rate = round(float(passed) / float(total), 6)
    else:
        pass_rate = None

    passes = rec.get("passes") or []
    round_timed_out = any(bool(p.get("timed_out")) for p in passes)
    err = held.get("error") or (rec.get("status") if rec.get("status") not in ("ok",) else None)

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
        "tokens": int(rec.get("total_tokens") or 0),
        "wall_s": float(rec.get("total_agent_wall_s") or 0.0),
        "timed_out": bool(rec.get("timed_out")),
        "round_timed_out": round_timed_out,
        "leak": False,
        "fallback": False,
        "error": err,
        "local_dir": rec.get("local_dir"),
        "archive_path": rec.get("archive_path"),
    }


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("EMCP_QUESTION", "Q3")
    ap = argparse.ArgumentParser(description="Wave 22 interleaved Claude Sonnet 5.5 runner")
    ap.add_argument("--benchmarks", nargs="+", default=list(BENCHMARKS), choices=BENCHMARKS)
    ap.add_argument("--arms", nargs="+", default=list(ARMS), choices=ARMS)
    ap.add_argument("--samples", default="1", help="Comma list or range, e.g. '1' or '2..6'")
    ap.add_argument("--model", default=MODEL_DEFAULT)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--wave", default="wave22-claude-interleaved")
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/emcp-w22-claude"))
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
        if arm == "CONTROL":
            return execute_control_run(
                benchmark_id=bm,
                sample=sample,
                model=args.model,
                wave=args.wave,
                work_dir=args.work_dir,
                ledger=ledger,
            )
        return w17.execute_one_run(
            benchmark_id=bm,
            arm=arm,
            sample=sample,
            runner="claude",
            model=args.model,
            wave=args.wave,
            work_dir=args.work_dir,
            ledger=ledger,
            do_archive=False,
            archive_root=Path("/data/archive/research-evidence"),
        )

    recs: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = [pool.submit(run_item, item) for item in schedule]
        for fut in concurrent.futures.as_completed(futs):
            recs.append(fut.result())

    recs.sort(key=lambda r: (r["benchmark_id"], r["arm"], r["sample"]))
    payload = {
        "wave": args.wave,
        "model": args.model,
        "runs": [to_gate_row(r) for r in recs],
    }
    out_path = args.out_json or (args.work_dir / f"{args.wave}_results.json")
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    w17.log(f"Wrote {len(recs)} row(s) to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
