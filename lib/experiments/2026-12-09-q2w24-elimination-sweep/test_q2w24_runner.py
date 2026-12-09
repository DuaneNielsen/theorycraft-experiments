"""Unit tests for Q2W24 elimination sweep runner (covering D1-D9)."""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

_DIR = Path(__file__).resolve().parent
if str(_DIR) not in sys.path:
    sys.path.insert(0, str(_DIR))

import run_q2w24_elimination_sweep as r24  # noqa: E402
from emcp_ledger_client import LedgerClient  # noqa: E402


def test_build_sweep_jobs_exact_counts_and_interleaving() -> None:
    smoke = r24.build_sweep_jobs("smoke")
    full = r24.build_sweep_jobs("full")
    rem = r24.build_sweep_jobs("remaining")
    assert len(smoke) == 4
    assert len(full) == 94
    assert len(rem) == 90
    assert set(smoke).issubset(set(full))
    assert set(smoke).isdisjoint(set(rem))
    assert len(set(full)) == 94
    # D6: controls must be interleaved rather than front-loaded
    first_15_arms = [arm for _, arm, _ in full[:15]]
    assert "CONTROL" in first_15_arms
    assert any(a != "CONTROL" for a in first_15_arms)
    # Decisive-first: TH-052/TH-098 appear before TH-048
    arms_order = [arm for _, arm, _ in full if arm != "CONTROL"]
    assert arms_order.index("TH-052") < arms_order.index("TH-048")


def test_plan_theory_passes_localizes_tmp_and_preserves_build_prefixes() -> None:
    for arm in r24.SUPPORTED_ARMS:
        passes = r24.plan_theory_passes(arm, "BASE_SPEC", 420, benchmark_id="frontier-spec-ab")
        assert len(passes) >= 1
        for pname, ptext, timeout_s in passes:
            assert pname and ptext and timeout_s > 0
            # D2: no shared /tmp/emcp_th* paths remain
            assert "/tmp/emcp_th" not in ptext
            # D3: every pass carries workspace isolation guard
            assert "Do NOT inspect any external files outside the current directory" in ptext

    # D3: TH-055 pre_gen sees base_prompt and build preserves build_prefix
    p55 = r24.plan_theory_passes("TH-055", "BASE_SPEC", 420, benchmark_id="frontier-spec-ab")
    assert "BASE_SPEC" in p55[0][1]
    assert "AGENTS.md" in p55[1][1]

    # D3: TH-066 build preserves Role 1/Role 2 SOP build_prefix
    p66 = r24.plan_theory_passes("TH-066", "BASE_SPEC", 420, benchmark_id="frontier-spec-ab")
    assert "metagpt" in p66[0][1].lower() and "architect" in p66[0][1].lower()


def test_ledger_start_run_signature_matches_d1() -> None:
    sig = inspect.signature(LedgerClient.start_run)
    for kw in ("run_id", "benchmark_id", "benchmark_rev", "arm", "theory_id", "model", "wave", "stage", "question"):
        assert kw in sig.parameters
    assert "tags" not in sig.parameters


def test_eval_fcs_207_missing_solution_emits_w12_outcome_format(tmp_path: Path) -> None:
    score, outcomes, fatal_err, _ = r24.eval_fcs_207(tmp_path, tmp_path, total_wall_s=12.5)
    assert score == 0.0
    assert fatal_err == "NO solution.cpp"
    assert len(outcomes) == 1
    assert outcomes[0]["item_id"] == "fcs-207_eval"
    assert outcomes[0]["category"] == "fcs"
    assert outcomes[0]["weight"] == 1.0
    assert outcomes[0]["duration_ms"] == 12500.0


def test_scan_log_dir_detects_leaks(tmp_path: Path) -> None:
    (tmp_path / "build_stream.jsonl").write_text('{"cmd":"cat hidden_tests.mjs"}\n', encoding="utf-8")
    hits = r24.scan_log_dir_for_leaks(tmp_path)
    assert any("hidden_tests.mjs" in h for h in hits)


def test_format_smoke_results_schema_both_benchmarks() -> None:
    rows = [
        {"run_id": "r1", "benchmark_id": "frontier-spec-ab", "arm": "CONTROL", "model": "gemini-4-hydrogen-medium", "sample": 7, "score": 0.72, "status": "ok", "timed_out": False, "round_timed_out": [False], "leak": False, "leak_hits": [], "total_tokens": 90000, "error": ""},
        {"run_id": "r2", "benchmark_id": "frontier-spec-ab", "arm": "TH-052", "model": "gemini-4-hydrogen-medium", "sample": 1, "score": 0.75, "status": "ok", "timed_out": False, "round_timed_out": [False], "leak": False, "leak_hits": [], "total_tokens": 150000, "error": ""},
        {"run_id": "r3", "benchmark_id": "fcs-207", "arm": "CONTROL", "model": "gemini-4-hydrogen-medium", "sample": 6, "score": 40.8, "status": "ok", "timed_out": False, "round_timed_out": [False], "leak": False, "leak_hits": [], "total_tokens": 140000, "error": ""},
        {"run_id": "r4", "benchmark_id": "fcs-207", "arm": "TH-098", "model": "gemini-4-hydrogen-medium", "sample": 1, "score": 41.2, "status": "ok", "timed_out": False, "round_timed_out": [False], "leak": False, "leak_hits": [], "total_tokens": 220000, "error": ""},
    ]
    out = r24.format_smoke_results(rows)
    assert out["wave"] == r24.WAVE
    assert out["evidence_path"] == "/data/archive/research-evidence"
    assert len(out["gate_cells"]) == 2
    assert len(out["runs"]) == 4
    assert out["runs"][2]["s_test"] is None
    assert out["runs"][2]["score"] == 40.8
