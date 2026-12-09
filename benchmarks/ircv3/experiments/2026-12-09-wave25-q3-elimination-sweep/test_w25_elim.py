"""Unit tests for Wave 25 Q3 elimination sweep runner."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_w25_elim as w25


def test_interleaved_schedule_orders_by_sample_benchmark_arm() -> None:
    sched = w25.build_interleaved_schedule(["frontier-spec-ab", "ircv3"], ["CONTROL", "TH-057"], [1, 2])
    assert sched == [
        (1, "frontier-spec-ab", "CONTROL"),
        (1, "frontier-spec-ab", "TH-057"),
        (1, "ircv3", "CONTROL"),
        (1, "ircv3", "TH-057"),
        (2, "frontier-spec-ab", "CONTROL"),
        (2, "frontier-spec-ab", "TH-057"),
        (2, "ircv3", "CONTROL"),
        (2, "ircv3", "TH-057"),
    ]


def test_all_arm_stage2_prompts_present_on_both_benchmarks() -> None:
    assert w25.get_ircv3_stage2_passes("CONTROL") == []
    assert w25.get_fsab_stage2_passes("CONTROL") == []
    for arm, expected_n in (("TH-057", 1), ("TH-107", 2), ("TH-108", 2), ("TH-110", 1)):
        assert len(w25.get_ircv3_stage2_passes(arm)) == expected_n
        assert len(w25.get_fsab_stage2_passes(arm)) == expected_n


def test_to_gate_row_emits_tokens_by_pool_and_passes_smoke_gate_lib() -> None:
    recs = []
    for bm, passed, total, tok in (
        ("frontier-spec-ab", 24, 34, 110000),
        ("ircv3", 195, 206, 210000),
    ):
        for arm in w25.ARMS:
            recs.append(
                {
                    "run_id": f"run-{bm}-{arm.lower()}",
                    "benchmark_id": bm,
                    "model": w25.DEFAULT_MODEL,
                    "arm": arm,
                    "sample": 1,
                    "status": "ok",
                    "timed_out": False,
                    "total_tokens": tok,
                    "total_agent_wall_s": 180.0,
                    "heldout": {"passed": passed, "total": total, "pass_rate": round(passed / total, 6)},
                    "passes": [{"timed_out": False}],
                }
            )
    rows = [w25.to_gate_row(r) for r in recs]
    assert all(r["tokens_by_pool"] == {"Antigravity": r["tokens"]} for r in rows)

    payload = {
        "results": {"runs": rows},
        "policy": {
            "arms": list(w25.ARMS),
            "benchmarks": list(w25.BENCHMARKS),
            "models": [w25.DEFAULT_MODEL],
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
    assert len(out["gate"]["cells"]) == 10
