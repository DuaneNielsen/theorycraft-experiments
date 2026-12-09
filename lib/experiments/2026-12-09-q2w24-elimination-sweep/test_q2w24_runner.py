"""Unit tests for Q2W24 elimination sweep runner."""
from __future__ import annotations

import sys
from pathlib import Path

_DIR = Path(__file__).resolve().parent
if str(_DIR) not in sys.path:
    sys.path.insert(0, str(_DIR))

import run_q2w24_elimination_sweep as r24  # noqa: E402


def test_build_sweep_jobs_exact_counts() -> None:
    smoke = r24.build_sweep_jobs("smoke")
    full = r24.build_sweep_jobs("full")
    rem = r24.build_sweep_jobs("remaining")
    assert len(smoke) == 4
    assert len(full) == 94
    assert len(rem) == 90
    assert set(smoke).issubset(set(full))
    assert set(smoke).isdisjoint(set(rem))
    assert len(set(full)) == 94


def test_plan_theory_passes_covers_all_supported_arms() -> None:
    for arm in r24.SUPPORTED_ARMS:
        passes = r24.plan_theory_passes(arm, "BASE", 420)
        assert len(passes) >= 1
        for pname, ptext, timeout_s in passes:
            assert pname and ptext and timeout_s > 0


def test_scan_log_dir_detects_leaks(tmp_path: Path) -> None:
    (tmp_path / "build_stream.jsonl").write_text('{"cmd":"cat hidden_tests.mjs"}\n', encoding="utf-8")
    hits = r24.scan_log_dir_for_leaks(tmp_path)
    assert any("hidden_tests.mjs" in h for h in hits)


def test_format_smoke_results_schema() -> None:
    rows = [
        {"run_id": "r1", "benchmark_id": "frontier-spec-ab", "arm": "CONTROL", "model": "gemini-4-hydrogen-medium", "sample": 7, "score": 0.72, "status": "ok", "timed_out": False, "round_timed_out": [False], "leak": False, "leak_hits": [], "total_tokens": 90000, "error": ""},
        {"run_id": "r2", "benchmark_id": "frontier-spec-ab", "arm": "TH-052", "model": "gemini-4-hydrogen-medium", "sample": 1, "score": 0.75, "status": "ok", "timed_out": False, "round_timed_out": [False], "leak": False, "leak_hits": [], "total_tokens": 150000, "error": ""},
    ]
    out = r24.format_smoke_results(rows)
    assert out["wave"] == r24.WAVE
    assert out["evidence_path"] == "/data/archive/research-evidence"
    assert out["gate_cells"] == [{"benchmark_id": "frontier-spec-ab", "theory_id": "TH-052", "run_ids": ["r1", "r2"]}]
    assert len(out["runs"]) == 2
