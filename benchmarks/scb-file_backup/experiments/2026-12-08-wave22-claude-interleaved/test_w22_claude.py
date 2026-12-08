"""Unit tests for Wave 22 interleaved Claude Sonnet 5.5 runner."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_w22_claude as w22


def test_interleaved_schedule_places_control_in_every_sample_and_benchmark() -> None:
    sched = w22.build_interleaved_schedule(
        ["scb-file_backup", "frontier-spec-ab"],
        ["CONTROL", "TH-106", "TH-116"],
        [1, 2],
    )
    assert len(sched) == 12
    assert sched[:3] == [
        (1, "scb-file_backup", "CONTROL"),
        (1, "scb-file_backup", "TH-106"),
        (1, "scb-file_backup", "TH-116"),
    ]
    assert sched[3:6] == [
        (1, "frontier-spec-ab", "CONTROL"),
        (1, "frontier-spec-ab", "TH-106"),
        (1, "frontier-spec-ab", "TH-116"),
    ]


def test_to_gate_row_passes_smoke_gate_lib() -> None:
    sample_recs = [
        {
            "run_id": f"run-test-{bm}-{arm}",
            "benchmark_id": bm,
            "model": "claude-sonnet-5-5",
            "arm": arm,
            "sample": 1,
            "status": "ok",
            "timed_out": False,
            "total_tokens": 120000,
            "total_agent_wall_s": 180.0,
            "heldout": {"passed": 25, "total": 34} if bm == "frontier-spec-ab" else {"passed": 63, "total": 89},
            "passes": [{"timed_out": False}],
        }
        for bm in ("scb-file_backup", "frontier-spec-ab")
        for arm in ("CONTROL", "TH-106", "TH-116")
    ]
    payload = {
        "results": {"runs": [w22.to_gate_row(r) for r in sample_recs]},
        "policy": {
            "arms": ["CONTROL", "TH-106", "TH-116"],
            "benchmarks": ["scb-file_backup", "frontier-spec-ab"],
            "models": ["claude-sonnet-5-5"],
            "metric": "pass_rate",
            "direction": "higher",
            "floor": 0,
            "ceiling": 1,
            "allow_budget_timeout": False,
        },
    }
    repo_root = Path(__file__).resolve().parents[2]
    proc = subprocess.run(
        ["node", "--input-type=module", "-e",
         "import { evaluate } from './plans/scripts/smoke-gate-lib.mjs';"
         "import { readFileSync } from 'node:fs';"
         "const { results, policy } = JSON.parse(readFileSync(0));"
         "console.log(JSON.stringify({ gate: evaluate(results, policy) }));"],
        cwd=repo_root,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout)
    assert out["gate"]["pass"] is True
    assert len(out["gate"]["cells"]) == 6
