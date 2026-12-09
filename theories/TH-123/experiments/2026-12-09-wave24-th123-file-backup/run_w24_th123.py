#!/usr/bin/env python3
"""Wave 24 runner: Interleaved Hydrogen CONTROL + TH-123 (Claude Sonnet 5.5 auditing Hydrogen) on scb-file_backup."""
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
W17_DIR = REPO_ROOT / "experiments" / "2026-12-07-wave17-gated-repoaudit"
for p in (SCRIPT_DIR, SCRIPT_DIR / "lib", W17_DIR, REPO_ROOT / "lib"):
    if p.exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

from emcp_ledger_client import LedgerClient  # noqa: E402
import run_w17_gated as w17  # noqa: E402

BENCHMARK_ID = "scb-file_backup"
PROBLEM_NAME = "file_backup"
EXPECTED_CHECKPOINTS = 4
CHECKPOINT_NAME = "checkpoint_4"
PINNED_TOTAL = 89
ARMS = ("CONTROL", "TH-123")
MODEL_STAGE1 = "gemini-4-hydrogen-medium"
MODEL_STAGE2 = "claude-sonnet-5-5"


def build_interleaved_schedule(arms: list[str], samples: list[int]) -> list[tuple[int, str]]:
    """Interleave CONTROL and TH-123 per sample index in the same launch."""
    return [(s, a) for s in samples for a in arms]


def execute_control_run(
    *,
    sample: int,
    model: str,
    wave: str,
    stage: str,
    work_dir: Path,
    ledger: LedgerClient | None,
) -> dict[str, Any]:
    benchmark_rev = "v1"
    if ledger is None:
        run_id = f"local-{BENCHMARK_ID}-control-s{sample}-{int(time.time())}"
    else:
        resp = ledger.start_run(
            run_id="",
            benchmark_id=BENCHMARK_ID,
            benchmark_rev=benchmark_rev,
            arm="CONTROL",
            theory_id=None,
            model=model,
            wave=wave,
            question="Q3",
            stage=stage,
        )
        run_id = str((resp or {}).get("run_id") or ((resp or {}).get("run") or {}).get("run_id") or "")
        if not run_id:
            raise RuntimeError(f"Theorycraft start_run did not return run_id: {resp!r}")

    w17.log(f"=== START {run_id} | benchmark={BENCHMARK_ID} arm=CONTROL runner=agy model={model} wave={wave} stage={stage} ===")
    run_root = work_dir / "runs" / run_id
    if run_root.exists():
        shutil.rmtree(run_root)
    run_root.mkdir(parents=True, exist_ok=True)
    log_dir = run_root / "logs"
    ws = run_root / "workspace"
    ws.mkdir(parents=True, exist_ok=True)

    prompts, _spec_text = w17.load_scb_prompts(PROBLEM_NAME, expected_count=EXPECTED_CHECKPOINTS)
    passes, timed_out = w17.run_scb_build_stages(
        ws=ws,
        prompt_texts=prompts,
        log_dir=log_dir,
        runner="agy",
        model=model,
    )
    sc = w17.eval_heldout_scb(
        ws=ws,
        eval_root=run_root / "heldout_eval",
        problem=PROBLEM_NAME,
        checkpoint_name=CHECKPOINT_NAME,
        pinned_total=PINNED_TOTAL,
    )
    passed = int(sc.get("passed", 0))
    total = int(sc.get("total", PINNED_TOTAL))
    outcomes = w17.make_scb_outcomes(BENCHMARK_ID, passed, PINNED_TOTAL)
    heldout_summary = {
        "passed": passed,
        "total": total,
        "pass_rate": round(passed / PINNED_TOTAL, 6) if PINNED_TOTAL else 0.0,
        "error": sc.get("error"),
    }
    run_status = "ok"
    failure_reason: str | None = None
    if sc.get("error"):
        run_status = "error"
        failure_reason = str(sc["error"])
    elif timed_out:
        run_status = "timeout"
        failure_reason = "stage1_timeout"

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
        "benchmark_id": BENCHMARK_ID,
        "benchmark_rev": benchmark_rev,
        "wave": wave,
        "stage": stage,
        "arm": "CONTROL",
        "theory_id": None,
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
        "tokens": int(rec.get("total_tokens") or 0),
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


class _StageForwardingLedger:
    """Thin proxy ensuring both CONTROL and TH-123 pass the exact same stage tag."""

    def __init__(self, inner: LedgerClient, stage: str) -> None:
        self._inner = inner
        self._stage = stage

    def start_run(self, *args: Any, **kwargs: Any) -> dict[str, Any] | None:
        kwargs.setdefault("stage", self._stage)
        return self._inner.start_run(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("EMCP_QUESTION", "Q3")
    ap = argparse.ArgumentParser(description="Wave 24 interleaved TH-123 runner on scb-file_backup")
    ap.add_argument("--arms", nargs="+", default=list(ARMS), choices=ARMS)
    ap.add_argument("--samples", default="1", help="Comma list, e.g. '1' or '2,3,4,5,6'")
    ap.add_argument("--model", default=MODEL_STAGE1)
    ap.add_argument("--stage2-model", default=MODEL_STAGE2)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--wave", default="wave24-th123-interleaved")
    ap.add_argument("--stage", default="scored", choices=("screener", "pilot", "smoke", "scored"))
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/emcp-w24-th123"))
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:4190")
    ap.add_argument("--no-ledger", action="store_true")
    ap.add_argument("--out-json", type=Path, default=None)
    args = ap.parse_args(argv)

    samples = w17.parse_samples(args.samples)
    schedule = build_interleaved_schedule(args.arms, samples)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    raw_ledger = None if args.no_ledger else LedgerClient(base_url=args.ledger_url, fail_open=False)
    ledger: Any = None if raw_ledger is None else _StageForwardingLedger(raw_ledger, args.stage)
    if ledger is not None:
        w17.log(f"Ledger {args.ledger_url} health: {ledger.health()}")

    def run_item(item: tuple[int, str]) -> dict[str, Any]:
        sample, arm = item
        if arm == "CONTROL":
            return execute_control_run(
                sample=sample,
                model=args.model,
                wave=args.wave,
                stage=args.stage,
                work_dir=args.work_dir,
                ledger=ledger,
            )
        return w17.execute_one_run(
            benchmark_id=BENCHMARK_ID,
            arm="TH-123",
            sample=sample,
            runner="agy",
            model=args.model,
            stage2_runner="claude",
            stage2_model=args.stage2_model,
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

    recs.sort(key=lambda r: (r["arm"], r["sample"]))
    payload = {
        "wave": args.wave,
        "stage": args.stage,
        "benchmark": BENCHMARK_ID,
        "model": args.model,
        "stage2_model": args.stage2_model,
        "runs": [to_gate_row(r) for r in recs],
    }
    out_path = args.out_json or (args.work_dir / f"{args.wave}_results.json")
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    w17.log(f"Wrote {len(recs)} row(s) to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
