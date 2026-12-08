"""stage2v2_gates: each gate passes on a clean session and fails on the defect it exists to catch."""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest

import stage2v2_gates as g

FIX = Path(__file__).resolve().parent / "fixtures" / "stage2_v1_th115_s1_arb-deep-014.jsonl"
TASKS = {
    "arb-deep-014": {"task_id": "arb-deep-014", "type": "deep", "arxiv_id": ["2406.08255"]},
    "arb-wide-007": {"task_id": "arb-wide-007", "type": "wide", "arxiv_id": ["2205.09579", "2309.02031"]},
}


def stream(*calls: tuple[str, str, dict | None]) -> str:
    """calls: (command, result text, extra tool_use input). One assistant + one user event per call, then a result."""
    lines = []
    for i, (cmd, res, extra) in enumerate(calls):
        lines.append(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": cmd, **(extra or {})}}]}}))
        lines.append(json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": res, "is_error": False}]}}))
    lines.append(json.dumps({"type": "result", "total_cost_usd": 0.25, "num_turns": 3,
                             "usage": {"input_tokens": 10, "output_tokens": 5}}))
    return "\n".join(lines) + "\n"


def session(root: Path, arm: str, task: str, text: str, submission: dict | None = None, traces: list | None = None) -> Path:
    d = root / f"{arm}-s1" / task
    d.mkdir(parents=True)
    (d / "agent_stream.jsonl").write_text(text, encoding="utf-8")
    if submission is not None:
        (d / "submission.json").write_text(json.dumps(submission), encoding="utf-8")
    for i, t in enumerate(traces or [], 1):
        (d / ".mechanism").mkdir(exist_ok=True)
        (d / ".mechanism" / f"{t['cmd']}-{i}.json").write_text(json.dumps(t), encoding="utf-8")
    return d


SUB = {"state": "found", "papers": [{"arxiv_id": "2406.08255"}]}
OK = ('python3 lit_search.py submit 2406.08255', '{"ok": true}', None)


@pytest.fixture()
def root():
    with tempfile.TemporaryDirectory() as td:
        yield Path(td)


def run(root: Path, max_usd: float | None = None) -> dict:
    return g.aggregate([g.analyse_session(d, TASKS) for d in g.discover(root)], max_usd)


def test_clean_tool_session_passes_every_gate(root) -> None:
    session(root, "SONNET+TH-111", "arb-deep-014", stream(
        ("python3 lit_search.py snowball --seeds 1", "MECHANISM_OUTPUT deadbeef\n2406.08255 x\nMECHANISM_OUTPUT deadbeef", None), OK), SUB)
    agg = run(root, 5.0)
    assert agg["all_passed"], agg["verdict"]
    a = agg["arms"]["SONNET+TH-111"]
    assert a["tool_output_pct"] == 100.0
    s = a["sessions"][0]
    assert (s["gold_in_tool_output"], s["gold_submitted"], s["gold_seen_not_submitted"]) == (1, 1, 0)
    assert s["measured_usd"] == 0.25


def test_backgrounded_fails_both_forms(root) -> None:
    session(root, "SONNET", "arb-deep-014", stream(
        ("python3 lit_search.py rerank > /tmp/o 2>&1", "Command running in background with ID: b1.", {"run_in_background": True}),
        ("python3 lit_search.py search-arxiv q", "x\nCommand did not complete within its 120s timeout and was moved to the background (ID: b2).", None),
        OK), SUB)
    agg = run(root)
    assert agg["verdict"]["backgrounded"] == "fail" and agg["arms"]["SONNET"]["backgrounded"] == 2


def test_real_v1_transcript_has_three_backgrounded_calls(root) -> None:
    d = root / "SONNET+TH-115-s1" / "arb-deep-014"
    d.mkdir(parents=True)
    shutil.copy(FIX, d / "agent_stream.jsonl")
    (d / "submission.json").write_text(json.dumps({"state": "none", "papers": []}), encoding="utf-8")
    s = g.analyse_session(d, TASKS)
    assert s["backgrounded"] == 3 and s["lit_search_calls"] == 31 and not s["no_submit"]


def test_tool_output_missing_fails_the_gate(root) -> None:
    session(root, "SONNET+TH-112", "arb-deep-014", stream(
        ("python3 lit_search.py cocite-ppr --seeds 1", '{"error": "bad_request"}', None), OK), SUB)
    agg = run(root)
    assert agg["verdict"]["tool_output"] == "fail"
    assert agg["arms"]["SONNET+TH-112"]["tool_output_pct"] == 0.0


def test_api_unavailable_share_over_five_percent_fails(root) -> None:
    session(root, "SONNET", "arb-deep-014", stream(
        ("python3 lit_search.py search-arxiv q", '{"error": "api_unavailable", "marker": "LIT_SEARCH_OUTAGE"}', None),
        OK), SUB)
    agg = run(root)
    assert agg["verdict"]["api_error"] == "fail"
    assert agg["arms"]["SONNET"]["error_names"] == {"api_unavailable": 1}


def test_session_without_submit_fails(root) -> None:
    session(root, "SONNET", "arb-deep-014", stream(("python3 lit_search.py search-arxiv q", "[]", None)), None)
    agg = run(root)
    assert agg["verdict"]["submit"] == "fail" and agg["arms"]["SONNET"]["no_submit"] == ["arb-deep-014 s1"]


def test_fulltext_not_judged_share_and_reasons(root) -> None:
    ranked = [{"status": "scored"}, {"status": "not_judged", "reason": "PDF failed"},
              {"status": "not_judged", "reason": "PDF failed"}, {"status": "no_support", "reason": "x"}]
    session(root, "SONNET+TH-114", "arb-deep-014", stream(
        ("python3 lit_search.py fulltext-rag --papers a,b,c,d", "MECHANISM_OUTPUT 0badf00d\nx\nMECHANISM_OUTPUT 0badf00d", None), OK),
        SUB, traces=[{"cmd": "fulltext-rag", "result": {"ranked": ranked}}])
    agg = run(root)
    a = agg["arms"]["SONNET+TH-114"]
    assert agg["verdict"]["fulltext_not_judged"] == "fail"
    assert a["not_judged_pct"] == 50.0 and a["not_judged_reasons"] == {"PDF failed": 2}


def test_spend_cap_and_bash_errors_reported(root) -> None:
    session(root, "SONNET", "arb-deep-014", stream(OK), SUB)
    assert run(root, 0.1)["verdict"]["spend"] == "fail"
    assert run(root, 5.0)["verdict"]["spend"] == "pass"


def test_gold_seen_but_not_submitted_is_counted(root) -> None:
    session(root, "SONNET", "arb-deep-014", stream(
        ("python3 lit_search.py search-arxiv q", '[{"arxiv_id":"2406.08255"}]', None),
        ("python3 lit_search.py submit 1111.11111", "{}", None)), {"state": "found", "papers": [{"arxiv_id": "1111.11111"}]})
    s = run(root)["arms"]["SONNET"]["sessions"][0]
    assert (s["gold_in_search_output"], s["gold_submitted"], s["gold_seen_not_submitted"]) == (1, 0, 1)


def test_arm_names_from_wave_prefixed_and_plain_dirs() -> None:
    assert g.arm_of(Path("/x/th117-stage2-SONNET-TH-115-s2-claude-sonnet-5-5/arb-deep-004")) == ("SONNET+TH-115", 2)
    assert g.arm_of(Path("/x/SONNET+TH-111-s3/arb-deep-004")) == ("SONNET+TH-111", 3)
    assert g.arm_of(Path("/x/th117-stage2-aa-SONNET-s3-claude-sonnet-5-5/arb-deep-004")) == ("SONNET", 3)
