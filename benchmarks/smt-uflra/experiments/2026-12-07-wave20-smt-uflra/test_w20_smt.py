#!/usr/bin/env python3
"""Unit tests for Wave 20 smt-uflra runner."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import run_w20_smt_uflra as w20


def test_public_checks_on_stub_and_missing(tmp_path: Path) -> None:
    assert w20.eval_public_smt_uflra(tmp_path)["valid"] is False
    dist = tmp_path / "dist"
    dist.mkdir()
    bench_dir = w20.find_benchmark_dir()
    shutil.copy2(bench_dir / "stub_unknown.py", dist / "smt-uflra")
    res = w20.eval_public_smt_uflra(tmp_path)
    assert res["valid"] is True
    assert res["passed"] == 0
    assert res["total"] == len(w20.PUBLIC_SMT_CHECKS)


def test_bon2_selector() -> None:
    r1 = {"valid": True, "score": 0.5}
    r2 = {"valid": True, "score": 0.875}
    assert w20.select_bon2_winner(r1, r2) == 2
    assert w20.select_bon2_winner(r2, r1) == 1
    assert w20.select_bon2_winner({"valid": False, "score": 0.0}, r1) == 2


def test_parse_agent_usage_print_timeout() -> None:
    cut = '{"event":"result","result":{"status":"ERROR","finished_reason":"print_timeout","usage":{"input_tokens":10,"output_tokens":5,"total_tokens":15}}}'
    u = w20.parse_agent_usage(cut, "agy")
    assert u["finished_reason"] == "print_timeout"
    assert u["total_tokens"] == 15
