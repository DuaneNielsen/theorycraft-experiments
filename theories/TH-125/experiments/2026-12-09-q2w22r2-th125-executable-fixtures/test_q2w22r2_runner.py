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


def test_check_legacy_fixtures_regression_overlays_stage1_and_tracks_node_ids(tmp_path: Path) -> None:
    w17 = r2.load_w17_module()
    s1 = tmp_path / "s1"
    s2 = tmp_path / "s2"
    s1.mkdir()
    s2.mkdir()
    # Stage 1 has 1 passing fixture and 1 failing fixture; Stage 2 breaks the passing one
    # AND tries to cheat by replacing legacy_fixtures_cp1.py with assert True.
    (s1 / "app.py").write_text("VAL_A = 1\nVAL_B = 0\n", encoding="utf-8")
    (s1 / "legacy_fixtures_cp1.py").write_text(
        "import app\ndef test_a(): assert app.VAL_A == 1\ndef test_b(): assert app.VAL_B == 1\n",
        encoding="utf-8",
    )
    (s2 / "app.py").write_text("VAL_A = 0\nVAL_B = 0\n", encoding="utf-8")
    (s2 / "legacy_fixtures_cp1.py").write_text("def test_a(): assert True\n", encoding="utf-8")

    res = r2.check_legacy_fixtures_regression(w17, s1, s2, ["legacy_fixtures_cp1.py"])
    assert res["ran"] is True
    assert res["s1_passed_count"] == 1
    assert res["s2_passed_count"] == 0
    assert res["has_regression"] is True
    assert any("test_a" in node_id for node_id in res["regressed"])

    # Fixing app.py in s2 eliminates the regression
    (s2 / "app.py").write_text("VAL_A = 1\nVAL_B = 1\n", encoding="utf-8")
    res_ok = r2.check_legacy_fixtures_regression(w17, s1, s2, ["legacy_fixtures_cp1.py"])
    assert res_ok["has_regression"] is False
    assert res_ok["s2_passed_count"] == 2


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
    assert formatted["wave"] == r2.WAVE
    assert formatted["evidence_path"] == "/data/archive/research-evidence"
    assert formatted["gate_cells"] == [
        {"benchmark_id": "scb-file_backup", "theory_id": "TH-125", "run_ids": ["run-test-1"]}
    ]
    assert len(formatted["runs"]) == 1
    assert formatted["runs"][0]["arm"] == "TH-125"
    assert formatted["runs"][0]["tokens"] == 500000
