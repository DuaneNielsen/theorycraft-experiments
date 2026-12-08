"""Unit tests for Q2W23 Neon algotune-vanderpol 1800s power-up runner."""

import importlib.util
from pathlib import Path

RUNNER_PATH = Path(__file__).parent / "run_q2w23_neon_vanderpol.py"
spec = importlib.util.spec_from_file_location("run_q2w23_neon_vanderpol", RUNNER_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_defaults_match_prereg():
    assert mod.WAVE == "wave23-neon-vanderpol-1800s"
    assert mod.DEFAULT_MODEL == "gemini-4-neon-medium"
    assert mod.BUILD_TIMEOUT_S == 1800
    assert tuple(mod.DEFAULT_TASKS) == ("ode_stiff_vanderpol",)
    assert tuple(mod.DEFAULT_SAMPLES) == (5, 6, 7)
    assert set(mod.SUPPORTED_ARMS) == {"CONTROL", "TH-120", "TH-097"}


def test_format_smoke_results_schema():
    rows = [
        {
            "run_id": "run-test-1",
            "arm": "CONTROL",
            "benchmark_id": "algotune-vanderpol",
            "model": "gemini-4-neon-medium",
            "sample": 5,
            "heldout_speedup": 5300.0,
            "status": "ok",
            "timed_out": False,
            "round_timed_out": [False],
            "total_tokens": 200000,
            "err": "",
        },
        {
            "run_id": "run-test-2",
            "arm": "TH-097",
            "benchmark_id": "algotune-vanderpol",
            "model": "gemini-4-neon-medium",
            "sample": 5,
            "heldout_speedup": 15000.0,
            "status": "ok",
            "timed_out": False,
            "round_timed_out": [False, True],
            "total_tokens": 550000,
            "err": "",
        },
    ]
    res = mod.format_smoke_results(rows)
    assert "runs" in res and len(res["runs"]) == 2
    r0, r1 = res["runs"]
    assert r0["speedup_eval"] == 5300.0
    assert r0["timed_out"] is False
    assert r0["leak"] is False
    assert r1["timed_out"] is True  # any round timeout surfaces to smoke gate
