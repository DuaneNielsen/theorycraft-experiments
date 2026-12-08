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
    assert mod.DISTILL_TIMEOUT_S == 300
    assert tuple(mod.DEFAULT_TASKS) == ("ode_stiff_vanderpol",)
    assert tuple(mod.DEFAULT_SAMPLES) == (5, 6, 7)
    assert set(mod.SUPPORTED_ARMS) == {"CONTROL", "TH-120", "TH-097"}
    assert "w20-" not in RUNNER_PATH.read_text(encoding="utf-8")
    assert 'wave="wave20"' not in RUNNER_PATH.read_text(encoding="utf-8")


def test_scan_log_dir_for_leaks(tmp_path):
    (tmp_path / "round1.jsonl").write_text('{"text":"ran public_eval.py cleanly"}\n', encoding="utf-8")
    (tmp_path / "round1.stderr.txt").write_text("", encoding="utf-8")
    assert mod.scan_log_dir_for_leaks(tmp_path) == []

    (tmp_path / "round2.jsonl").write_text('{"cmd":"cat /tmp/emcp-bench-survey/eval_at.py"}\n', encoding="utf-8")
    (tmp_path / "round2.stderr.txt").write_text("checked ../round1/solver.py\n", encoding="utf-8")
    hits = mod.scan_log_dir_for_leaks(tmp_path)
    assert "round2:eval_at.py" in hits
    assert "round2:sibling:round1" in hits


def test_audit_transcript_for_leaks():
    assert mod.audit_transcript_for_leaks("ran public_eval.py cleanly in round2", "round2") == []
    hits_eval = mod.audit_transcript_for_leaks("cat /tmp/emcp-bench-survey/eval_at.py", "round1")
    assert "eval_at.py" in hits_eval
    hits_sib = mod.audit_transcript_for_leaks("diff ../round1/solver.py solver.py", "round2")
    assert "sibling:round1" in hits_sib
    # Own round dir mention is not a sibling leak
    assert mod.audit_transcript_for_leaks("cwd /tmp/ws/round2/solver.py", "round2") == []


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
            "leak": False,
            "leak_hits": [],
            "total_tokens": 200000,
            "err": "",
        },
        {
            "run_id": "run-test-2",
            "arm": "TH-097",
            "benchmark_id": "algotune-vanderpol",
            "model": "gemini-4-neon-medium",
            "sample": 5,
            "heldout_speedup": 0.0,
            "status": "failed",
            "timed_out": True,
            "round_timed_out": [False, True],
            "leak": True,
            "leak_hits": ["round2:eval_at.py"],
            "total_tokens": 550000,
            "err": "NO solver.py",
        },
    ]
    res = mod.format_smoke_results(rows)
    assert "runs" in res and len(res["runs"]) == 2
    r0, r1 = res["runs"]
    assert r0["speedup_eval"] == 5300.0
    assert r0["timed_out"] is False
    assert r0["leak"] is False
    assert "error" not in r0
    assert r1["timed_out"] is True
    assert r1["leak"] is True
    assert r1["error"] == "NO solver.py"
