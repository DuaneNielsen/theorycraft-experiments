"""Unit tests for Wave 21 promql v2 runner helpers."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_w21_promql_v2 as w21


def test_parse_agy_stream_detects_tokens_and_print_timeout() -> None:
    stream = "\n".join([
        json.dumps({"type": "turn_end", "usage": {"input_tokens": 12000, "output_tokens": 3000}}),
        json.dumps({"type": "result", "finished_reason": "print_timeout", "usage": {"input_tokens": 25000, "output_tokens": 5000}}),
    ])
    parsed = w21.parse_agy_stream(stream)
    assert parsed["total_tokens"] == 30000
    assert parsed["finished_reason"] == "print_timeout"


def test_select_bon2_winner_prefers_valid_binary_and_more_cargo_tests() -> None:
    p1 = {"has_bin": True, "cargo_ok": True, "cargo_passed": 42}
    p2 = {"has_bin": True, "cargo_ok": True, "cargo_passed": 55}
    assert w21.select_bon2_winner(p1, p2) == 2
    p3 = {"has_bin": False, "cargo_ok": True, "cargo_passed": 100}
    assert w21.select_bon2_winner(p1, p3) == 1


def test_cases_to_outcomes_maps_statuses_and_truncates_error() -> None:
    cases = [
        {"test_name": "q1", "category": "Subqueries", "status": "passed", "duration_s": 0.012},
        {"test_name": "q2", "category": "Matching", "status": "failed", "duration_s": 0.034, "message": "x" * 700},
    ]
    outs = w21.cases_to_outcomes(cases)
    assert len(outs) == 2
    assert outs[0]["status"] == "passed"
    assert outs[0]["duration_ms"] == 12.0
    assert outs[1]["status"] == "failed"
    assert len(outs[1]["error"]) == 500
