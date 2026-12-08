#!/usr/bin/env python3
"""Unit tests for TH-121 Public Regression Gate (`evaluate_regression_gate`)."""
from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run_w17_gated import (
    PublicCheckResult,
    ReproducerCheckResult,
    SelfTestGateResult,
    evaluate_regression_gate,
    parse_agent_usage,
    resolve_stage2_config,
    run_stage1_self_tests,
    select_adaptive_gate_regime,
    select_bon2_winner,
    verify_reproducer_and_diff,
)


def test_accepts_discrete_improvement() -> None:
    s1 = PublicCheckResult(
        valid=True,
        score=9 / 11,
        passed_items=frozenset({f"c{i}" for i in range(9)}),
        total_items=11,
    )
    s2 = PublicCheckResult(
        valid=True,
        score=11 / 11,
        passed_items=frozenset({f"c{i}" for i in range(11)}),
        total_items=11,
    )
    res = evaluate_regression_gate(s1, s2)
    assert res.decision == "accepted_stage2"
    assert res.winner_stage == 2
    assert res.reason == "improved"
    assert res.regressed_items == []
    assert sorted(res.improved_items) == ["c10", "c9"]


def test_accepts_tie_with_zero_regressions() -> None:
    items = frozenset({"t1", "t2", "t3"})
    s1 = PublicCheckResult(valid=True, score=0.75, passed_items=items, total_items=4)
    s2 = PublicCheckResult(valid=True, score=0.75, passed_items=items, total_items=4)
    res = evaluate_regression_gate(s1, s2)
    assert res.decision == "accepted_stage2"
    assert res.winner_stage == 2
    assert res.reason == "tie_zero_regressions"
    assert res.regressed_items == []


def test_reverts_on_any_public_regression_even_on_tie_or_higher_score() -> None:
    s1 = PublicCheckResult(
        valid=True,
        score=2 / 4,
        passed_items=frozenset({"t1", "t2"}),
        total_items=4,
    )
    # Net higher score (3/4 > 2/4), but t1 regressed!
    s2 = PublicCheckResult(
        valid=True,
        score=3 / 4,
        passed_items=frozenset({"t2", "t3", "t4"}),
        total_items=4,
    )
    res = evaluate_regression_gate(s1, s2)
    assert res.decision == "reverted_to_stage1"
    assert res.winner_stage == 1
    assert res.regressed_items == ["t1"]


def test_reverts_on_score_drop_without_item_list() -> None:
    s1 = PublicCheckResult(valid=True, score=0.90, passed_items=frozenset(), total_items=10)
    s2 = PublicCheckResult(valid=True, score=0.80, passed_items=frozenset(), total_items=10)
    res = evaluate_regression_gate(s1, s2)
    assert res.decision == "reverted_to_stage1"
    assert res.winner_stage == 1


def test_reverts_on_stage2_invalid_or_crash() -> None:
    s1 = PublicCheckResult(
        valid=True,
        score=1.0,
        passed_items=frozenset({"t1", "t2"}),
        total_items=2,
    )
    s2_crash = PublicCheckResult(
        valid=False,
        score=0.0,
        passed_items=frozenset(),
        total_items=2,
        error="SyntaxError: unexpected token",
    )
    res = evaluate_regression_gate(s1, s2_crash)
    assert res.decision == "reverted_to_stage1"
    assert res.winner_stage == 1
    assert "stage2 invalid" in res.reason

    s2_nan = PublicCheckResult(valid=True, score=math.nan, passed_items=frozenset({"t1", "t2"}), total_items=2)
    res_nan = evaluate_regression_gate(s1, s2_nan)
    assert res_nan.decision == "reverted_to_stage1"
    assert res_nan.winner_stage == 1


def test_accepts_valid_stage2_when_stage1_invalid() -> None:
    s1 = PublicCheckResult(valid=False, score=0.0, error="NO frontier_slice.mjs")
    s2 = PublicCheckResult(valid=True, score=0.5, passed_items=frozenset({"t1"}), total_items=2)
    res = evaluate_regression_gate(s1, s2)
    assert res.decision == "accepted_stage2"
    assert res.winner_stage == 2


def test_continuous_lossy_dna_gate() -> None:
    s1 = PublicCheckResult(
        valid=True,
        score=1.42,
        passed_items=frozenset({"public_valid"}),
        total_items=1,
        lower_is_better=True,
    )
    s2_better = PublicCheckResult(
        valid=True,
        score=1.35,
        passed_items=frozenset({"public_valid"}),
        total_items=1,
        lower_is_better=True,
    )
    s2_tie = PublicCheckResult(
        valid=True,
        score=1.42,
        passed_items=frozenset({"public_valid"}),
        total_items=1,
        lower_is_better=True,
    )
    s2_worse = PublicCheckResult(
        valid=True,
        score=1.48,
        passed_items=frozenset({"public_valid"}),
        total_items=1,
        lower_is_better=True,
    )
    s2_invalid = PublicCheckResult(
        valid=False,
        score=1.10,
        passed_items=frozenset(),
        total_items=1,
        lower_is_better=True,
        error="window Hamming > 5.0%",
    )

    assert evaluate_regression_gate(s1, s2_better).decision == "accepted_stage2"
    assert evaluate_regression_gate(s1, s2_tie).decision == "accepted_stage2"
    assert evaluate_regression_gate(s1, s2_worse).decision == "reverted_to_stage1"
    assert evaluate_regression_gate(s1, s2_invalid).decision == "reverted_to_stage1"


def test_bon2_selector() -> None:
    r1 = PublicCheckResult(valid=True, score=0.75, passed_items=frozenset({"a", "b", "c"}), total_items=4)
    r2 = PublicCheckResult(valid=True, score=1.0, passed_items=frozenset({"a", "b", "c", "d"}), total_items=4)
    assert select_bon2_winner(r1, r2) == 2
    assert select_bon2_winner(r2, r1) == 1


def test_reverts_on_stage1_self_test_regression_even_when_public_ties() -> None:
    pub = PublicCheckResult(valid=True, score=1.0, passed_items=frozenset({"p1", "p2"}), total_items=2)
    st = SelfTestGateResult(
        test_files=["test_app.py"],
        stage1_passed=frozenset({"test_app.py::test_a", "test_app.py::test_b"}),
        stage2_passed=frozenset({"test_app.py::test_a"}),
    )
    repro = ReproducerCheckResult(
        code_modified=True,
        modified_files=["app.py"],
        reproducer_file="_th121_reproducer.py",
        fails_on_stage1=True,
        passes_on_stage2=True,
        stage1_rc=1,
        stage2_rc=0,
    )
    res = evaluate_regression_gate(pub, pub, self_tests=st, reproducer=repro)
    assert res.decision == "reverted_to_stage1"
    assert res.winner_stage == 1
    assert res.self_test_regressed == ["test_app.py::test_b"]


def test_reverts_unproven_edit_to_passing_code_on_saturated_public_tie() -> None:
    pub = PublicCheckResult(valid=True, score=1.0, passed_items=frozenset({"p1", "p2"}), total_items=2)
    st = SelfTestGateResult(
        test_files=["test_app.py"],
        stage1_passed=frozenset({"test_app.py::test_a"}),
        stage2_passed=frozenset({"test_app.py::test_a"}),
    )
    no_repro = ReproducerCheckResult(
        code_modified=True,
        modified_files=["app.py"],
        reproducer_file=None,
        error="code modified without _th121_reproducer file",
    )
    res = evaluate_regression_gate(pub, pub, self_tests=st, reproducer=no_repro)
    assert res.decision == "reverted_to_stage1"
    assert res.winner_stage == 1
    assert "unproven edit" in res.reason
    assert res.code_modified is True
    assert res.valid_reproducer is False


def test_accepts_edit_with_valid_reproducer_and_zero_self_test_regressions() -> None:
    pub = PublicCheckResult(valid=True, score=1.0, passed_items=frozenset({"p1", "p2"}), total_items=2)
    st = SelfTestGateResult(
        test_files=["test_app.py"],
        stage1_passed=frozenset({"test_app.py::test_a"}),
        stage2_passed=frozenset({"test_app.py::test_a"}),
    )
    repro = ReproducerCheckResult(
        code_modified=True,
        modified_files=["app.py"],
        reproducer_file="_th121_reproducer.py",
        fails_on_stage1=True,
        passes_on_stage2=True,
        stage1_rc=1,
        stage2_rc=0,
    )
    res = evaluate_regression_gate(pub, pub, self_tests=st, reproducer=repro)
    assert res.decision == "accepted_stage2"
    assert res.winner_stage == 2
    assert res.reason == "reproducer_verified_zero_regressions"


def test_accepts_no_code_changes_without_reproducer() -> None:
    pub = PublicCheckResult(valid=True, score=1.0, passed_items=frozenset({"p1"}), total_items=1)
    repro = ReproducerCheckResult(code_modified=False, modified_files=[])
    res = evaluate_regression_gate(pub, pub, reproducer=repro)
    assert res.decision == "accepted_stage2"
    assert res.reason == "no_code_changes"


def test_accepts_strict_public_improvement_without_separate_reproducer() -> None:
    s1 = PublicCheckResult(valid=True, score=0.5, passed_items=frozenset({"p1"}), total_items=2)
    s2 = PublicCheckResult(valid=True, score=1.0, passed_items=frozenset({"p1", "p2"}), total_items=2)
    repro = ReproducerCheckResult(code_modified=True, modified_files=["app.py"], reproducer_file=None)
    res = evaluate_regression_gate(s1, s2, reproducer=repro)
    assert res.decision == "accepted_stage2"
    assert res.reason == "improved"


def test_filesystem_self_test_overlay_catches_deleted_or_weakened_stage1_tests(tmp_path: Path) -> None:
    s1 = tmp_path / "stage1"
    s2 = tmp_path / "stage2"
    s1.mkdir()
    s2.mkdir()
    (s1 / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (s1 / "test_app.py").write_text(
        "from app import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    # Stage 2 breaks add() AND weakens test_app.py to hide it!
    (s2 / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (s2 / "test_app.py").write_text("def test_add():\n    assert True\n", encoding="utf-8")

    st = run_stage1_self_tests(s1, s2, "scb-dag_execution")
    assert st.test_files == ["test_app.py"]
    assert "test_app.py::test_add" in st.stage1_passed
    assert "test_app.py::test_add" in st.regressed_items


def test_filesystem_reproducer_verification_end_to_end(tmp_path: Path) -> None:
    s1 = tmp_path / "stage1"
    s2 = tmp_path / "stage2"
    s1.mkdir()
    s2.mkdir()
    (s1 / "app.py").write_text("def f(x):\n    return x\n", encoding="utf-8")
    (s2 / "app.py").write_text("def f(x):\n    return x * 2\n", encoding="utf-8")
    (s2 / "_th121_reproducer.py").write_text(
        "from app import f\nassert f(3) == 6, f'got {f(3)}'\n",
        encoding="utf-8",
    )

    repro = verify_reproducer_and_diff(s1, s2, "scb-dag_execution")
    assert repro.code_modified is True
    assert repro.modified_files == ["app.py"]
    assert repro.reproducer_file == "_th121_reproducer.py"
    assert repro.fails_on_stage1 is True
    assert repro.passes_on_stage2 is True
    assert repro.valid_reproducer is True

    # Now test a bogus reproducer that passes on BOTH stage1 and stage2
    (s2 / "_th121_reproducer.py").write_text("assert True\n", encoding="utf-8")
    repro_bad = verify_reproducer_and_diff(s1, s2, "scb-dag_execution")
    assert repro_bad.code_modified is True
    assert repro_bad.fails_on_stage1 is False
    assert repro_bad.valid_reproducer is False


def test_adaptive_gate_router_regimes() -> None:
    # Saturated discrete public checks -> strict_reproducer_gate
    sat_disc = PublicCheckResult(valid=True, score=1.0, passed_items=frozenset({"c1", "c2"}), total_items=2, lower_is_better=False)
    assert select_adaptive_gate_regime(sat_disc) == "strict_reproducer_gate"

    # Non-saturated discrete public checks -> monotonic_public_gate
    nonsat_disc = PublicCheckResult(valid=True, score=0.75, passed_items=frozenset({"c1", "c2", "c3"}), total_items=4, lower_is_better=False)
    assert select_adaptive_gate_regime(nonsat_disc) == "monotonic_public_gate"

    # Invalid Stage 1 -> monotonic_public_gate
    invalid_s1 = PublicCheckResult(valid=False, score=0.0, total_items=4, lower_is_better=False, error="crash")
    assert select_adaptive_gate_regime(invalid_s1) == "monotonic_public_gate"

    # Continuous objective (lossy-dna bpb) -> monotonic_public_gate
    cont = PublicCheckResult(valid=True, score=1.22, passed_items=frozenset({"public_valid"}), total_items=1, lower_is_better=True)
    assert select_adaptive_gate_regime(cont) == "monotonic_public_gate"


def test_monotonic_public_gate_accepts_edit_without_reproducer_but_still_blocks_regressions() -> None:
    s1 = PublicCheckResult(valid=True, score=0.75, passed_items=frozenset({"p1", "p2", "p3"}), total_items=4)
    s2 = PublicCheckResult(valid=True, score=0.75, passed_items=frozenset({"p1", "p2", "p3"}), total_items=4)
    st_ok = SelfTestGateResult(
        test_files=["test_app.py"],
        stage1_passed=frozenset({"test_app.py::test_a"}),
        stage2_passed=frozenset({"test_app.py::test_a"}),
    )
    st_reg = SelfTestGateResult(
        test_files=["test_app.py"],
        stage1_passed=frozenset({"test_app.py::test_a"}),
        stage2_passed=frozenset(),
    )
    no_repro = ReproducerCheckResult(code_modified=True, modified_files=["app.py"], reproducer_file=None)

    # Under require_reproducer=False (monotonic_public_gate), edit with zero regressions is accepted
    res_ok = evaluate_regression_gate(s1, s2, self_tests=st_ok, reproducer=no_repro, require_reproducer=False)
    assert res_ok.decision == "accepted_stage2"
    assert res_ok.winner_stage == 2

    # Self-test regression is STILL blocked even under monotonic_public_gate!
    res_reg = evaluate_regression_gate(s1, s2, self_tests=st_reg, reproducer=no_repro, require_reproducer=False)
    assert res_reg.decision == "reverted_to_stage1"
    assert res_reg.winner_stage == 1


def test_parse_agent_usage_detects_agy_print_timeout() -> None:
    cut = '{"event":"result","result":{"status":"ERROR","finished_reason":"print_timeout","usage":{"input_tokens":10,"output_tokens":5,"total_tokens":15}}}'
    done = '{"event":"result","result":{"status":"OK","finished_reason":"stop","usage":{"input_tokens":10,"output_tokens":5,"total_tokens":15}}}'
    assert parse_agent_usage(cut, "agy")["finished_reason"] == "print_timeout"
    assert parse_agent_usage(done, "agy")["finished_reason"] == "stop"


def test_resolve_stage2_config_cross_family_and_fallback() -> None:
    assert resolve_stage2_config(stage1_runner="agy", stage1_model="gemini-4-hydrogen-medium") == (
        "agy",
        "gemini-4-hydrogen-medium",
    )
    assert resolve_stage2_config(
        stage1_runner="agy",
        stage1_model="gemini-4-hydrogen-medium",
        stage2_runner="claude",
        stage2_model="claude-sonnet-5-5",
    ) == ("claude", "claude-sonnet-5-5")
