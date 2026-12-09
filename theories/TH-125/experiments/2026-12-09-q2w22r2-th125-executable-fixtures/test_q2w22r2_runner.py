"""Unit tests for Q2W22R2 TH-125 runner (monotonic specs + executable prior-checkpoint prose fixtures)."""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

_DIR = Path(__file__).resolve().parent
if str(_DIR) not in sys.path:
    sys.path.insert(0, str(_DIR))

import run_q2w22r2_th125 as r2  # noqa: E402


def test_freeze_copy_and_unfreeze_specs_and_fixtures(tmp_path: Path) -> None:
    s1 = tmp_path / "stage1"
    s2 = tmp_path / "stage2"
    s1.mkdir()
    s2.mkdir()

    (s1 / "SPEC_cp1.toml").write_text("[meta]\ncp = 1\n", encoding="utf-8")
    (s1 / "SPEC_cp2.toml").write_text("[meta]\ncp = 2\n", encoding="utf-8")
    (s1 / "legacy_fixtures_cp1.py").write_text("def test_cp1(): assert True\n", encoding="utf-8")
    (s1 / "legacy_fixtures_cp2.py").write_text("def test_cp2(): assert True\n", encoding="utf-8")

    frozen_specs = r2.freeze_spec_files(s1, 2)
    frozen_fix = r2.freeze_fixture_files(s1, 2)
    assert frozen_specs == ["SPEC_cp1.toml", "SPEC_cp2.toml"]
    assert frozen_fix == ["legacy_fixtures_cp1.py", "legacy_fixtures_cp2.py"]
    assert (os.stat(s1 / "SPEC_cp1.toml").st_mode & stat.S_IWUSR) == 0
    assert (os.stat(s1 / "legacy_fixtures_cp1.py").st_mode & stat.S_IWUSR) == 0

    r2.unfreeze_frozen_artifacts(s1)
    assert (os.stat(s1 / "SPEC_cp1.toml").st_mode & stat.S_IWUSR) != 0
    assert (os.stat(s1 / "legacy_fixtures_cp1.py").st_mode & stat.S_IWUSR) != 0

    copied_specs, copied_fix = r2.copy_frozen_artifacts(s1, s2)
    assert copied_specs == ["SPEC_cp1.toml", "SPEC_cp2.toml"]
    assert copied_fix == ["legacy_fixtures_cp1.py", "legacy_fixtures_cp2.py"]
    assert (s2 / "legacy_fixtures_cp2.py").is_file()


def test_run_frozen_legacy_fixtures_pass_and_fail(tmp_path: Path) -> None:
    (tmp_path / "legacy_fixtures_cp1.py").write_text("def test_ok(): assert 1 + 1 == 2\n", encoding="utf-8")
    res_ok = r2.run_frozen_legacy_fixtures(tmp_path, ["legacy_fixtures_cp1.py"])
    assert res_ok["ran"] is True
    assert res_ok["passed"] is True
    assert res_ok["returncode"] == 0

    (tmp_path / "legacy_fixtures_cp2.py").write_text("def test_fail(): assert False\n", encoding="utf-8")
    res_fail = r2.run_frozen_legacy_fixtures(tmp_path, ["legacy_fixtures_cp1.py", "legacy_fixtures_cp2.py"])
    assert res_fail["ran"] is True
    assert res_fail["passed"] is False
    assert res_fail["returncode"] != 0


def test_prompts_require_compatibility_and_fixture_replay() -> None:
    p_comp = r2.monotonic_spec_compile_prompt(
        3, "Checkpoint 3 prose", ["SPEC_cp1.toml", "SPEC_cp2.toml"], ["legacy_fixtures_cp1.py", "legacy_fixtures_cp2.py"]
    )
    assert "[compatibility]" in p_comp
    assert "legacy_fixtures_cp3.py" in p_comp
    assert "legacy_fixtures_cp1.py" in p_comp

    p_build = r2.monotonic_build_prompt(
        3,
        "Checkpoint 3 prose",
        ["SPEC_cp1.toml", "SPEC_cp2.toml", "SPEC_cp3.toml"],
        ["legacy_fixtures_cp1.py", "legacy_fixtures_cp2.py"],
        "legacy_fixtures_cp3.py",
    )
    assert "pytest -q legacy_fixtures_cp1.py legacy_fixtures_cp2.py legacy_fixtures_cp3.py" in p_build

    p_s2 = r2.stage2_spec_addendum(["SPEC_cp1.toml"], ["legacy_fixtures_cp1.py"])
    assert "pytest -q legacy_fixtures_cp1.py" in p_s2


def test_load_w17_ignores_all_frozen_artifacts() -> None:
    w17 = r2.load_w17_module()
    for name in r2.FROZEN_ARTIFACT_NAMES:
        assert name in w17.IGNORE_NAMES


def test_scan_log_dir_detects_leaks(tmp_path: Path) -> None:
    (tmp_path / "stage1").mkdir()
    (tmp_path / "stage1" / "cp1_build_stream.jsonl").write_text('{"cmd":"pytest test_checkpoint_1.py"}\n', encoding="utf-8")
    hits = r2.scan_log_dir_for_leaks(tmp_path)
    assert any("test_checkpoint_" in h for h in hits)


def test_format_smoke_results_schema() -> None:
    formatted = r2.format_smoke_results(
        [
            {
                "run_id": "run-test-1",
                "arm": "TH-125",
                "benchmark_id": "scb-file_backup",
                "model": "gemini-4-hydrogen-medium",
                "sample": 1,
                "overall_pass_rate": 0.72,
                "timed_out": False,
                "round_timed_out": [False, False],
                "leak": False,
                "leak_hits": [],
                "total_tokens": 500000,
                "status": "ok",
                "error": "",
            }
        ]
    )
    assert len(formatted["runs"]) == 1
    assert formatted["runs"][0]["arm"] == "TH-125"
    assert formatted["runs"][0]["tokens"] == 500000
