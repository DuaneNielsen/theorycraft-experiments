"""Unit tests for Q2W22 TH-124 (Monotonic Compiled Spec + Cross-Family Auditor) runner."""

import importlib.util
import stat
from pathlib import Path

RUNNER_PATH = Path(__file__).parent / "run_q2w22_th124.py"
spec = importlib.util.spec_from_file_location("run_q2w22_th124", RUNNER_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_defaults_and_prereg_alignment():
    assert mod.THEORY_ID == "TH-124"
    assert mod.DEFAULT_STAGE1_MODEL == "gemini-4-hydrogen-medium"
    assert mod.DEFAULT_STAGE2_MODEL == "claude-sonnet-5-5"
    assert mod.DEFAULT_STAGE2_RUNNER == "claude"
    assert tuple(mod.SUPPORTED_BENCHMARKS) == ("scb-file_backup", "scb-dag_execution")
    assert tuple(mod.DEFAULT_SAMPLES) == (1, 2, 3, 4, 5, 6)


def test_w17_import_and_spec_toml_ignored():
    w17 = mod.load_w17_module()
    for name in mod.SPEC_TOML_NAMES:
        assert name in w17.IGNORE_NAMES


def test_freeze_and_unfreeze_spec_files(tmp_path):
    p1 = tmp_path / "SPEC_cp1.toml"
    p2 = tmp_path / "SPEC_cp2.toml"
    p1.write_text("[meta]\ncp = 1\n", encoding="utf-8")
    p2.write_text("[meta]\ncp = 2\n", encoding="utf-8")
    frozen = mod.freeze_spec_files(tmp_path, 1)
    assert frozen == ["SPEC_cp1.toml"]
    assert not (p1.stat().st_mode & stat.S_IWUSR)
    assert bool(p2.stat().st_mode & stat.S_IWUSR)
    mod.unfreeze_spec_files(tmp_path)
    assert bool(p1.stat().st_mode & stat.S_IWUSR)


def test_scan_log_dir_for_leaks(tmp_path):
    s1 = tmp_path / "stage1"
    s2 = tmp_path / "stage2"
    s1.mkdir()
    s2.mkdir()
    (s1 / "cp1_build.jsonl").write_text('{"msg":"ran pytest locally"}\n', encoding="utf-8")
    assert mod.scan_log_dir_for_leaks(tmp_path) == []

    (s2 / "audit.stderr.txt").write_text("cat /tmp/emcp-pilots/slop-code-bench/problems/file_backup/test_checkpoint_1.py\n", encoding="utf-8")
    hits = mod.scan_log_dir_for_leaks(tmp_path)
    assert any("slop-code-bench/problems" in h for h in hits)
    assert any("test_checkpoint_" in h for h in hits)


def test_format_smoke_results_schema():
    rows = [
        {
            "run_id": "run-test-fb",
            "arm": "TH-124",
            "benchmark_id": "scb-file_backup",
            "model": "gemini-4-hydrogen-medium",
            "sample": 1,
            "overall_pass_rate": 0.786517,
            "status": "ok",
            "timed_out": False,
            "round_timed_out": [False, False],
            "leak": False,
            "leak_hits": [],
            "total_tokens": 410000,
            "error": "",
        },
        {
            "run_id": "run-test-dag",
            "arm": "TH-124",
            "benchmark_id": "scb-dag_execution",
            "model": "gemini-4-hydrogen-medium",
            "sample": 1,
            "overall_pass_rate": 0.0,
            "status": "failed",
            "timed_out": True,
            "round_timed_out": [False, True],
            "leak": True,
            "leak_hits": ["stage2/audit.jsonl:test_checkpoint_"],
            "total_tokens": 300000,
            "error": "leak detected: stage2/audit.jsonl:test_checkpoint_",
        },
    ]
    res = mod.format_smoke_results(rows)
    assert len(res["runs"]) == 2
    r0, r1 = res["runs"]
    assert r0["overall_pass_rate"] == 0.786517
    assert r0["leak"] is False
    assert "error" not in r0
    assert r1["overall_pass_rate"] is None
    assert r1["leak"] is True
    assert r1["timed_out"] is True
    assert "leak detected" in r1["error"]
