#!/usr/bin/env python3
"""Tests for the TH-112 Stage 1 runner's fixed rules (stage1_cocite_ppr.py). Offline, no gold."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import stage1_cocite_ppr as s1  # noqa: E402

RANKED = [{"title": f"P{i}", "arxiv_id": f"2401.{i:05d}", "doi": "", "openalex_id": f"W{i}"} for i in range(1, 8)]


def orig(tid, papers, state="found"):
    return {"task_id": tid, "state": state, "papers": papers, "seed_run": "control-s2"}


def test_deep_takes_top1_and_keeps_none() -> None:
    sub = s1.build_submission(orig("d", [{"title": "old"}]), RANKED, "deep")
    assert sub["state"] == "found" and [p["title"] for p in sub["papers"]] == ["P1"]
    none = s1.build_submission(orig("d", [], state="none"), RANKED, "deep")
    assert none["state"] == "none" and none["papers"] == []
    # the rule never invents an answer for an answer-less original even if the ranking is non-empty
    assert s1.build_submission(orig("d", []), RANKED, "deep")["state"] == "none"


def test_wide_takes_top_k_with_k_the_original_length() -> None:
    sub = s1.build_submission(orig("w", [{"title": "a"}, {"title": "b"}, {"title": "c"}]), RANKED, "wide")
    assert [p["title"] for p in sub["papers"]] == ["P1", "P2", "P3"]
    short = s1.build_submission(orig("w", [{"title": "a"}] * 9), RANKED[:4], "wide")
    assert len(short["papers"]) == 4  # fewer ranked than k: all of them, nothing invented


def test_append_keeps_the_answer_and_adds_new_wide_candidates_only() -> None:
    new = RANKED[:6]
    wide = s1.append_submission(orig("w", [{"title": "a"}, {"title": "b"}]), new, "wide", 5)
    assert [p["title"] for p in wide["papers"]] == ["a", "b", "P1", "P2", "P3", "P4", "P5"]
    deep = s1.append_submission(orig("d", [{"title": "a"}]), new, "deep", 10)
    assert [p["title"] for p in deep["papers"]] == ["a"]  # Deep never changes
    none = s1.append_submission(orig("d", [], state="none"), new, "deep", 10)
    assert none["state"] == "none" and none["papers"] == []
    assert len(s1.append_submission(orig("w", [{"title": "a"}]), new[:2], "wide", 10)["papers"]) == 3


def test_paper_view_keeps_scorer_fields() -> None:
    v = s1.paper_view({"title": "T", "arxiv_id": None, "doi": "10.1/x", "openalex_id": "W1", "ppr": 0.3})
    assert v == {"title": "T", "arxiv_id": "", "doi": "10.1/x", "openalex_id": "W1"}


def test_verdict_rule() -> None:
    assert s1.verdict(0.01, 0.2) == "SIGNIFICANT_GAIN"
    assert s1.verdict(-0.2, -0.01) == "SIGNIFICANT_HARM"
    assert s1.verdict(-0.1, 0.1) == "NOISE"
    assert s1.verdict(0.0, 0.2) == "NOISE"  # lower bound must be strictly > 0


def test_paired_bootstrap_detects_a_clear_gain_a_clear_harm_and_noise() -> None:
    gain = s1.paired_bootstrap([0.3] * 20, [0.2] * 20)
    assert gain["composite"]["mean_diff"] == pytest.approx(0.25)
    assert gain["composite"]["verdict"] == "SIGNIFICANT_GAIN" and gain["deep"]["ci90"][0] > 0
    harm = s1.paired_bootstrap([-0.2] * 20, [-0.1] * 20)
    assert harm["composite"]["verdict"] == "SIGNIFICANT_HARM"
    noise = s1.paired_bootstrap([1.0, -1.0] * 10, [0.5, -0.5] * 10)
    assert noise["composite"]["verdict"] == "NOISE"
    # reproducible: fixed seed
    assert s1.paired_bootstrap([1.0, -1.0, 0.0] * 7, [0.1] * 21) == s1.paired_bootstrap([1.0, -1.0, 0.0] * 7, [0.1] * 21)
