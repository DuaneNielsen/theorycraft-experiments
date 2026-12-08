"""Unit tests for Q2W22 Interleaved CONTROL + TH-124 runner."""

import importlib.util
import stat
from pathlib import Path
from types import SimpleNamespace

RUNNER_PATH = Path(__file__).parent / "run_q2w22_th124.py"
spec = importlib.util.spec_from_file_location("run_q2w22_th124", RUNNER_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_defaults_and_prereg_alignment():
    assert mod.THEORY_ID == "TH-124"
    assert tuple(mod.SUPPORTED_ARMS) == ("CONTROL", "TH-124")
    assert mod.DEFAULT_STAGE1_MODEL == "gemini-4-hydrogen-medium"
    assert mod.DEFAULT_STAGE2_MODEL == "claude-sonnet-5-5"
    assert mod.DEFAULT_STAGE2_RUNNER == "claude"
    assert tuple(mod.SUPPORTED_BENCHMARKS) == ("scb-file_backup", "scb-dag_execution")
    assert tuple(mod.DEFAULT_SAMPLES) == (1, 2, 3, 4, 5, 6)


def test_w17_import_and_spec_toml_ignored():
    w17 = mod.load_w17_module()
    for name in mod.SPEC_TOML_NAMES:
        assert name in w17.IGNORE_NAMES


def test_freeze_copy_and_unfreeze_spec_files(tmp_path):
    s1 = tmp_path / "stage1"
    s2 = tmp_path / "stage2"
    s1.mkdir()
    s2.mkdir()
    p1 = s1 / "SPEC_cp1.toml"
    p2 = s1 / "SPEC_cp2.toml"
    p1.write_text("[meta]\ncp = 1\n", encoding="utf-8")
    p2.write_text("[meta]\ncp = 2\n", encoding="utf-8")
    frozen = mod.freeze_spec_files(s1, 1)
    assert frozen == ["SPEC_cp1.toml"]
    assert not (p1.stat().st_mode & stat.S_IWUSR)
    assert bool(p2.stat().st_mode & stat.S_IWUSR)
    copied = mod.copy_spec_files(s1, s2)
    assert copied == ["SPEC_cp1.toml", "SPEC_cp2.toml"]
    assert (s2 / "SPEC_cp1.toml").is_file()
    mod.unfreeze_spec_files(s1)
    assert bool(p1.stat().st_mode & stat.S_IWUSR)


def test_scan_log_dir_for_leaks_matches_w17_filenames(tmp_path):
    s1 = tmp_path / "stage1"
    s2 = tmp_path / "stage2"
    s1.mkdir()
    s2.mkdir()
    (s1 / "cp1_build_stream.jsonl").write_text('{"msg":"ran pytest locally"}\n', encoding="utf-8")
    (s1 / "cp1_build_stderr.txt").write_text("clean\n", encoding="utf-8")
    assert mod.scan_log_dir_for_leaks(tmp_path) == []

    (s2 / "stage2_xfamily_repoaudit_stderr.txt").write_text(
        "cat /tmp/emcp-pilots/slop-code-bench/problems/file_backup/test_checkpoint_1.py\n",
        encoding="utf-8",
    )
    hits = mod.scan_log_dir_for_leaks(tmp_path)
    assert any("slop-code-bench/problems" in h for h in hits)
    assert any("test_checkpoint_" in h for h in hits)


def test_execute_one_run_mock_th124_and_control(tmp_path):
    """End-to-end mock verifying D1-D6 against real w17 signatures."""
    w17_real = mod.load_w17_module()
    seen_stage2_specs = []
    seen_eval_kwargs = []

    def fake_run_agent_pass(*, ws, prompt_text, prompt_filename, log_dir, pass_name, runner, model, timeout_s, remove_prompt_after):
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / f"{pass_name}_stream.jsonl").write_text('{"ok":true}\n', encoding="utf-8")
        (log_dir / f"{pass_name}_stderr.txt").write_text("", encoding="utf-8")
        if pass_name.endswith("_spec_compile"):
            cp = pass_name.split("_")[0]
            (ws / f"SPEC_{cp}.toml").write_text(f"[meta]\ncp = '{cp}'\n", encoding="utf-8")
        elif pass_name == "stage2_xfamily_repoaudit":
            seen_stage2_specs.extend(sorted(p.name for p in ws.glob("SPEC_cp*.toml")))
        return {"timed_out": False, "wall_s": 12.5, "total_tokens": 50000}

    def fake_eval_heldout_scb(*, ws, eval_root, problem, checkpoint_name, pinned_total):
        seen_eval_kwargs.append({"ws": ws, "eval_root": eval_root, "problem": problem, "checkpoint_name": checkpoint_name, "pinned_total": pinned_total})
        return {
            "passed": 48,
            "pinned_total": pinned_total,
            "pass_counts": {"cp1": 16, "cp2": 16, "cp3": 16},
            "total_counts": {"cp1": 17, "cp2": 17, "cp3": 17},
            "infrastructure_failure": False,
        }

    fake_w17 = SimpleNamespace(
        CP_TIMEOUT_S=600,
        REVIEW_TIMEOUT_S=600,
        MONOTONIC_PUBLIC_ADDENDUM="MONOTONIC",
        allocate_run_id=lambda ledger, **kw: f"mock-{kw['arm'].lower()}-s{kw['sample']}",
        load_scb_prompts=lambda problem, n: ([f"prompt {i}" for i in range(1, n + 1)], "FULL SPEC"),
        run_agent_pass=fake_run_agent_pass,
        run_scb_build_stages=lambda **kw: ([{"timed_out": False, "wall_s": 10.0, "total_tokens": 40000}], False),
        eval_public_scb_dag_execution=lambda d: SimpleNamespace(valid=True, score=1.0),
        get_scb_dag_repoaudit_prompt=lambda proof_gated: "AUDIT",
        copy_clean_tree=w17_real.copy_clean_tree,
        run_stage1_self_tests=lambda s1, s2, b: SimpleNamespace(regressed_items=[]),
        verify_reproducer_and_diff=lambda s1, s2, b: SimpleNamespace(code_modified=True),
        evaluate_regression_gate=lambda *a, **kw: SimpleNamespace(decision="accepted_stage2", winner_stage=2, reason="ok"),
        eval_heldout_scb=fake_eval_heldout_scb,
        make_scb_outcomes=w17_real.make_scb_outcomes,
    )

    rec = mod.execute_one_run(
        w17=fake_w17,
        benchmark_id="scb-dag_execution",
        arm="TH-124",
        sample=1,
        stage1_runner="agy",
        stage1_model="gemini-4-hydrogen-medium",
        stage2_runner="claude",
        stage2_model="claude-sonnet-5-5",
        wave="test-wave",
        work_dir=tmp_path,
        ledger=None,
    )
    assert rec["status"] == "ok"
    assert rec["total_tokens"] == 7 * 50000  # 3 spec + 3 build + 1 stage2
    assert seen_stage2_specs == ["SPEC_cp1.toml", "SPEC_cp2.toml", "SPEC_cp3.toml"]
    assert rec["pass_counts"] == {"cp1": 16, "cp2": 16, "cp3": 16}
    assert rec["total_counts"] == {"cp1": 17, "cp2": 17, "cp3": 17}
    assert "logs" not in str(seen_eval_kwargs[0]["eval_root"])

    ctrl = mod.execute_one_run(
        w17=fake_w17,
        benchmark_id="scb-dag_execution",
        arm="CONTROL",
        sample=1,
        stage1_runner="agy",
        stage1_model="gemini-4-hydrogen-medium",
        stage2_runner="claude",
        stage2_model="claude-sonnet-5-5",
        wave="test-wave",
        work_dir=tmp_path,
        ledger=None,
    )
    assert ctrl["status"] == "ok"
    assert ctrl["arm"] == "CONTROL"
    assert ctrl["total_tokens"] == 40000
    assert ctrl["stage2_model"] is None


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
            "leak_hits": ["stage2/audit_stderr.txt:test_checkpoint_"],
            "total_tokens": 300000,
            "error": "leak detected: stage2/audit_stderr.txt:test_checkpoint_",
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
