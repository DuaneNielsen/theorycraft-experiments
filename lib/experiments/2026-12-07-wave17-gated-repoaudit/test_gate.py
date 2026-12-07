#!/usr/bin/env python3
"""Unit tests for TH-121 Public Regression Gate (`evaluate_regression_gate`)."""
from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run_w17_gated import PublicCheckResult, evaluate_regression_gate, select_bon2_winner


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
