"""Unit tests for Wave 23 interleaved TH-123 runner on scb-dag_execution."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_w23_th123 as w23


def test_interleaved_schedule_pairs_control_and_th123() -> None:
    sched = w23.build_interleaved_schedule(["CONTROL", "TH-123"], [1, 2, 3])
    assert sched == [
        (1, "CONTROL"),
        (1, "TH-123"),
        (2, "CONTROL"),
        (2, "TH-123"),
        (3, "CONTROL"),
        (3, "TH-123"),
    ]


def test_to_gate_row_passes_smoke_gate_lib() -> None:
    recs = [
        {
            "run_id": "run-test-ctrl",
            "benchmark_id": "scb-dag_execution",
            "model": "gemini-4-hydrogen-medium",
            "arm": "CONTROL",
            "sample": 1,
            "status": "ok",
            "timed_out": False,
            "total_tokens": 230000,
            "total_agent_wall_s": 210.0,
            "heldout": {"passed": 47, "total": 51, "pass_rate": 0.9216},
            "passes": [{"timed_out": False}, {"timed_out": False}, {"timed_out": False}],
        },
        {
            "run_id": "run-test-th123",
            "benchmark_id": "scb-dag_execution",
            "model": "gemini-4-hydrogen-medium",
            "arm": "TH-123",
            "sample": 1,
            "status": "ok",
            "timed_out": False,
            "total_tokens": 520000,
            "total_agent_wall_s": 290.0,
            "heldout": {"passed": 49, "total": 51, "pass_rate": 0.9608},
            "passes": [{"timed_out": False}, {"timed_out": False}, {"timed_out": False}, {"timed_out": False}],
        },
    ]
    payload = {
        "results": {"runs": [w23.to_gate_row(r) for r in recs]},
        "policy": {
            "arms": ["CONTROL", "TH-123"],
            "benchmarks": ["scb-dag_execution"],
            "models": ["gemini-4-hydrogen-medium"],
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
    assert len(out["gate"]["cells"]) == 2
