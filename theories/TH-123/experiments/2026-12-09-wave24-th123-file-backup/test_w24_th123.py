"""Unit tests for Wave 24 interleaved TH-123 runner on scb-file_backup."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_w24_th123 as w24


def test_interleaved_schedule_pairs_control_and_th123() -> None:
    sched = w24.build_interleaved_schedule(["CONTROL", "TH-123"], [1, 2, 3])
    assert sched == [
        (1, "CONTROL"),
        (1, "TH-123"),
        (2, "CONTROL"),
        (2, "TH-123"),
        (3, "CONTROL"),
        (3, "TH-123"),
    ]


def test_benchmark_constants_match_scb_file_backup() -> None:
    assert w24.BENCHMARK_ID == "scb-file_backup"
    assert w24.PROBLEM_NAME == "file_backup"
    assert w24.EXPECTED_CHECKPOINTS == 4
    assert w24.CHECKPOINT_NAME == "checkpoint_4"
    assert w24.PINNED_TOTAL == 89


def test_stage_forwarding_ledger_applies_uniform_stage() -> None:
    captured: list[dict[str, object]] = []

    class _DummyLedger:
        def start_run(self, **kwargs: object) -> dict[str, object]:
            captured.append(kwargs)
            return {"run_id": "run-dummy"}

    proxy = w24._StageForwardingLedger(_DummyLedger(), stage="scored")  # type: ignore[arg-type]
    proxy.start_run(benchmark_id="scb-file_backup", arm="TH-123", model="gemini-4-hydrogen-medium")
    assert captured == [
        {
            "benchmark_id": "scb-file_backup",
            "arm": "TH-123",
            "model": "gemini-4-hydrogen-medium",
            "stage": "scored",
        }
    ]


def test_to_gate_row_passes_smoke_gate_lib() -> None:
    recs = [
        {
            "run_id": "run-test-ctrl",
            "benchmark_id": "scb-file_backup",
            "model": "gemini-4-hydrogen-medium",
            "arm": "CONTROL",
            "sample": 1,
            "status": "ok",
            "timed_out": False,
            "total_tokens": 310000,
            "total_agent_wall_s": 320.0,
            "heldout": {"passed": 62, "total": 89, "pass_rate": 0.696629},
            "passes": [{"timed_out": False}] * 4,
        },
        {
            "run_id": "run-test-th123",
            "benchmark_id": "scb-file_backup",
            "model": "gemini-4-hydrogen-medium",
            "arm": "TH-123",
            "sample": 1,
            "status": "ok",
            "timed_out": False,
            "total_tokens": 680000,
            "total_agent_wall_s": 410.0,
            "heldout": {"passed": 65, "total": 89, "pass_rate": 0.730337},
            "passes": [{"timed_out": False}] * 5,
        },
    ]
    payload = {
        "results": {"runs": [w24.to_gate_row(r) for r in recs]},
        "policy": {
            "arms": ["CONTROL", "TH-123"],
            "benchmarks": ["scb-file_backup"],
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
        [
            "node",
            "--input-type=module",
            "-e",
            "import { evaluate } from './plans/scripts/smoke-gate-lib.mjs';"
            "import { readFileSync } from 'node:fs';"
            "const { results, policy } = JSON.parse(readFileSync(0));"
            "console.log(JSON.stringify({ gate: evaluate(results, policy) }));",
        ],
        cwd=repo_root,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout)
    assert out["gate"]["pass"] is True
    assert len(out["gate"]["cells"]) == 2
