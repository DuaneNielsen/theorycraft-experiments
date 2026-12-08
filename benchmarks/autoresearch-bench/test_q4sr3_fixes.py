#!/usr/bin/env python3
"""Q4-SMOKE-REVIEW-REVIEW-FIX-1: tests for the three major smoke-review findings and the wave spend stop.

  Q4SR3-01 fulltext-rag no_support says how much was read and that it is not evidence against the paper; the canary's
           gold >= best gate no longer passes a 0-vs-0 tie; the gate checker tracks no_support.
  Q4SR3-02 snowball says how many pool papers the model scored vs skipped; the trace keeps the full pool order and the
           canary records the gold's rank in the full pool (scored or not) and gates it.
  Q4SR3-03 a tool arm's workspace exposes only its own mechanism (the control none); the gate checker flags any call
           to another arm's tool.
  Q4SR3-08 / Q4-ASK-WAVE-BUDGET the spend stop starts from the $2.71 smoke and uses the Stage 2 v2 smoke costs.

Offline: Luna is a fake caller, OpenAlex a synthetic graph; no network, no spend. Run under the benchmark .venv.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lit_search as ls  # noqa: E402
import mechanisms  # noqa: E402
import stage2v2_gates as g  # noqa: E402
import th117  # noqa: E402
import tool_canary as T  # noqa: E402
from mechanisms import embed, llm  # noqa: E402
from mechanisms import fulltext_rag as ft  # noqa: E402
from mechanisms import snowball as sb  # noqa: E402
from mechanisms import trace as mt  # noqa: E402
from test_mech_fulltext_rag import PAPERS, _args, _ctx, workspace  # noqa: E402,F401
from test_mech_snowball import QUESTION as SB_QUESTION, graph  # noqa: E402,F401
from test_mech_v2 import _chunk_scorer, scripted  # noqa: E402,F401
from test_stage2v2_gates import OK, SUB, TASKS, session, stream  # noqa: E402

REAL_SIMILARITY = embed.similarity  # test_mech_snowball's graph fixture swaps in a word-overlap embedder


# --- Q4SR3-01: fulltext-rag partial read ------------------------------------------------------------------------
def test_partial_read_note_says_how_much_was_read_and_is_not_a_verdict() -> None:
    part = ft.partial_read_note(6, 23, 1.0)
    assert "read 6 of its 23 text chunks" in part and "17 chunk(s) were NOT read and may hold the answer" in part
    assert "NOT evidence against the paper" in part
    whole = ft.partial_read_note(4, 4, 0.0)
    assert "read 4 of its 4 text chunks" in whole and "the rest of the text may hold the answer" in whole


def test_fulltext_no_support_line_is_a_partial_read_not_a_negative_verdict(
        scripted: Any, workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scripted(_chunk_scorer)
    monkeypatch.setattr(ft, "PAPER_PREFILTER", 1)  # read 1 chunk per paper, so every paper has unread text
    res = ft.run(_args(",".join(PAPERS)), _ctx(workspace))
    d = res["display"]
    assert "judged: no supporting evidence" not in d
    bad = [r for r in res["ranked"] if r["status"] == "no_support"]
    assert bad, "fixture should give at least one no_support paper"
    for r in bad:
        assert r["chunks_read"] == 1 and r["chunks_total"] >= 1
        line = next(x for x in d.splitlines() if x.split(". ", 1)[-1].startswith(r["paper"] + ":"))
        assert "no supporting excerpt in the part read" in line and "NOT evidence against the paper" in line
        assert f"read 1 of its {r['chunks_total']} text chunks" in line
    assert "NOT evidence against it" in d.splitlines()[1]  # the header says it too


def test_gate_checker_reads_the_new_header_and_counts_gold_no_support(tmp_path: Path) -> None:
    hdr = ("3 papers requested: 1 with scored evidence, 1 with no supporting excerpt in the part read (only part of each "
           "paper is read: NOT evidence against it), 1 NOT judged (a not-judged paper says nothing about whether it matches)")
    m = g.HEADER_RE.search(hdr)
    assert m and m.groups() == ("3", "1", "1", "1")
    assert g.HEADER_RE.search("3 papers requested: 1 with scored evidence, 1 judged with no supporting evidence, 1 NOT judged")
    ranked = [{"paper": "2406.08255", "status": "no_support", "reason": "x"}, {"paper": "2001.00001", "status": "scored"}]
    session(tmp_path, "SONNET+TH-114", "arb-deep-014", stream(
        ("python3 lit_search.py fulltext-rag --papers a,b", "MECHANISM_OUTPUT 0badf00d\nx\nMECHANISM_OUTPUT 0badf00d", None), OK),
        SUB, traces=[{"cmd": "fulltext-rag", "result": {"ranked": ranked}}])
    agg = g.aggregate([g.analyse_session(x, TASKS) for x in g.discover(tmp_path)])
    a = agg["arms"]["SONNET+TH-114"]
    assert (a["no_support"], a["gold_no_support"]) == (1, 1)
    assert "1 of them a gold paper" in g.render_md(agg)


def _c(tool: str, **kw: Any) -> dict[str, Any]:
    return {"tool": tool, "task_id": kw.pop("task_id", "t"), "ok": True, "over_bash_timeout": False, "over_120s": False,
            "cost_usd": 0.0, "wall_s": 1.0, **kw}


def test_canary_zero_vs_zero_tie_is_not_gold_at_least_as_high() -> None:
    assert not T.gold_ge_best(0.0, 0.0)
    assert not T.gold_ge_best(0.0, None)
    assert not T.gold_ge_best(None, 3.0)
    assert T.gold_ge_best(2.0, 2.0) and T.gold_ge_best(5.0, 3.0) and T.gold_ge_best(1.0, None)
    assert not T.gold_ge_best(2.0, 3.0)
    ft_calls = [_c("fulltext-rag", task_id=f"t{i}", gold_pdf_fetched=True, gold_status="no_support", gold_score=0.0,
                   best_distractor_score=0.0) for i in range(18)]
    calls = [_c("rerank", gold_shown=True) for _ in range(18)] + ft_calls
    ev = T.evaluate(calls, 18)
    assert ev["gates"]["fulltext_gold_ge_best"]["k"] == 0 and "fulltext_gold_ge_best" in ev["failed_gates"]
    assert ev["reported"]["fulltext_gold_no_support"]["k"] == 18


# --- Q4SR3-02: snowball pool counts and the gold's full-pool rank -------------------------------------------------
class _ListwiseLuna:
    """Listwise fake: 9 for an item mentioning 'retrieval', else 1."""

    def __call__(self, prompt: str, cwd: str, **_: Any) -> dict[str, Any]:
        scores = {m.group(1): (9 if "retrieval" in m.group(2).lower() else 1)
                  for m in re.finditer(r"^\[(\d+)\] (.*)$", prompt, re.M)}
        return {"reply": json.dumps(scores), "usage": {}, "cost": 0.0}


def test_snowball_says_how_many_pool_papers_the_model_scored_and_keeps_the_full_pool(
        graph: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("Q4_MECH_MODELS", "v2")
    monkeypatch.setattr(embed, "similarity", REAL_SIMILARITY)
    monkeypatch.setattr(embed, "_CACHE", {})
    monkeypatch.setattr(llm, "_SHARED", None)
    monkeypatch.setattr(llm, "call_luna", _ListwiseLuna())
    monkeypatch.setattr(llm, "BUDGET_ITEMS_PER_CALL", 3)  # hop 1 (15 papers) can only send 2 x 3 = 6 to the model
    (tmp_path / "TASK.json").write_text(json.dumps({"task_id": "t1", "question": SB_QUESTION}))
    monkeypatch.chdir(tmp_path)
    assert ls.run_mechanism(sb, argparse.Namespace(cmd="snowball", seeds="W1,W2"), workdir=tmp_path) == 0
    out = capsys.readouterr().out.strip().splitlines()
    body = json.loads("\n".join(out[1:-1]))
    tr = mt.load_traces(tmp_path, "snowball")[0]["result"]
    c = tr["counts"]
    assert c["pool_unscored"] > 0 and c["pool_scored"] + c["pool_unscored"] == c["pool"]
    assert c["hop1_unscored"] == c["hop1_nodes"] - 6
    note = body["note"]
    assert f"Pool: {c['pool']} papers" in note and f"The model scored {c['pool_scored']} of them" in note
    assert f"{c['pool_unscored']} were NOT scored by the model" in note
    assert len(tr["ranked_ids"]) == c["pool"] and set(tr["unjudged_ids"]) <= set(tr["ranked_ids"])
    tail = tr["ranked_ids"][-len(tr["unjudged_ids"]):]
    assert set(tail) == set(tr["unjudged_ids"])  # every unscored paper ranks below every scored one


def test_canary_records_the_gold_rank_in_the_full_pool_not_the_printed_rows() -> None:
    res = {"ranked": [{"openalex_id": f"W{i}"} for i in range(25)],
           "ranked_ids": [f"W{i}" for i in range(400)], "unjudged_ids": [f"W{i}" for i in range(160, 400)]}
    assert T.graph_pool_stats(res, ["W36"]) == {"gold_in_pool": True, "gold_rank_full": 37, "gold_scored": True,
                                                "pool_size": 400, "pool_unscored": 240}
    s = T.graph_pool_stats(res, ["W300"])
    assert s["gold_rank_full"] == 301 and s["gold_scored"] is False
    assert T.graph_pool_stats(res, ["W9999"])["gold_in_pool"] is False
    assert T.graph_pool_stats({"ranked": []}, ["W1"])["gold_in_pool"] is None  # old trace: not measured


def test_canary_gates_snowball_gold_scored_when_in_pool() -> None:
    base = [_c("rerank", gold_shown=True) for _ in range(18)]
    base += [_c("fulltext-rag", gold_pdf_fetched=True, gold_status="scored", gold_score=5.0, best_distractor_score=3.0)
             for _ in range(18)]
    old = [_c("snowball", gold_shown=False, gold_in_pool=None) for _ in range(6)]
    g_old = T.evaluate(base + old, 18)["gates"]["snowball_gold_scored_in_pool"]
    assert g_old["passed"] is None and "not evaluated" in g_old["incomplete"]
    good = [_c("snowball", gold_shown=False, gold_in_pool=True, gold_scored=True) for _ in range(6)]
    assert T.evaluate(base + good, 18)["gates"]["snowball_gold_scored_in_pool"]["passed"] is True
    bad = good[:4] + [_c("snowball", gold_shown=False, gold_in_pool=True, gold_scored=False) for _ in range(2)]
    ev = T.evaluate(base + bad, 18)
    assert ev["gates"]["snowball_gold_scored_in_pool"]["passed"] is False and "snowball_gold_scored_in_pool" in ev["failed_gates"]


# --- Q4SR3-03: one tool per arm -------------------------------------------------------------------------------
TASK = {"task_id": "arb-deep-014", "type": "deep", "category": "x", "question": "q?", "arxiv_id": ["2406.08255"],
        "answer": "secret"}


def _help(ws: Path) -> str:
    p = subprocess.run([sys.executable, "lit_search.py", "--help"], cwd=ws, capture_output=True, text=True,
                       env={"PATH": "/usr/bin:/bin", "LIT_SEARCH_REEXEC": "1"})
    assert p.returncode == 0, p.stderr
    return p.stdout


@pytest.mark.parametrize("arm", sorted(th117.MECH_ARM_SPECS))
def test_tool_arm_workspace_exposes_only_its_own_mechanism(arm: str) -> None:
    own = th117.ARMS[arm]["mechanism"]
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "ws"
        th117.setup_workspace(arm, TASK, ws, 600)
        files = {p.stem for p in (ws / "mechanisms").glob("*.py")}
        assert files == {*mechanisms.SHARED_MODULES, mechanisms.module_name_of(own)}
        h = _help(ws)
        assert own in h
        for other in mechanisms.all_names():
            if other != own:
                assert not re.search(rf"\b{re.escape(other)}\b", h), f"{arm} workspace exposes {other}"
                p = subprocess.run([sys.executable, "lit_search.py", other, "--help"], cwd=ws, capture_output=True,
                                   text=True, env={"PATH": "/usr/bin:/bin", "LIT_SEARCH_REEXEC": "1"})
                assert p.returncode == 2 and "invalid choice" in p.stderr
        assert "secret" not in "".join(p.read_text(errors="ignore") for p in ws.rglob("*") if p.is_file())


def test_control_workspace_exposes_no_mechanism() -> None:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "ws"
        th117.setup_workspace("SONNET", TASK, ws, 600)
        h = _help(ws)
        assert not any(re.search(rf"\b{re.escape(n)}\b", h) for n in mechanisms.all_names())


def test_load_all_filters_by_the_arm_mechanism() -> None:
    assert list(mechanisms.load_all(only="rerank")) == ["rerank"]
    assert list(mechanisms.load_all()) == list(mechanisms.all_names())


def test_gate_flags_a_call_to_another_arms_tool(tmp_path: Path) -> None:
    own = ("python3 lit_search.py snowball --seeds a,b", "MECHANISM_OUTPUT deadbeef\n2406.08255\nMECHANISM_OUTPUT deadbeef", None)
    session(tmp_path, "SONNET+TH-111", "arb-deep-014", stream(own, OK), SUB)
    agg = g.aggregate([g.analyse_session(x, TASKS) for x in g.discover(tmp_path)])
    assert agg["verdict"]["foreign_tool"] == "pass"
    session(tmp_path, "SONNET+TH-111", "arb-wide-007", stream(
        own, ("cd . && python3 lit_search.py rerank --candidates-from-log | head", "usage: invalid choice", None), OK), SUB)
    session(tmp_path, "SONNET", "arb-deep-014", stream(("python3 lit_search.py cocite-ppr --anchors a", "x", None), OK), SUB)
    agg = g.aggregate([g.analyse_session(x, TASKS) for x in g.discover(tmp_path)])
    assert agg["verdict"]["foreign_tool"] == "fail"
    assert agg["gates"]["foreign_tool"]["arms"]["SONNET+TH-111"]["pass"] is False
    assert agg["arms"]["SONNET+TH-111"]["foreign_tool_sessions"] == ["arb-wide-007 s1"]
    assert agg["arms"]["SONNET"]["foreign_tool_sessions"] == ["arb-deep-014 s1"]
    assert "{'rerank': 1}" in agg["gates"]["foreign_tool"]["arms"]["SONNET+TH-111"]["detail"]


# --- Q4SR3-08 / Q4-ASK-WAVE-BUDGET: the spend stop counts the smoke, stops at $90 --------------------------------
def test_spend_stop_starts_from_the_smoke_and_stops_at_90() -> None:
    smoke = json.loads(th117.STAGE2V2_SMOKE.read_text())["spent_usd"]
    assert th117.prior_spend_usd(None, smoke=False) == pytest.approx(smoke) and smoke == pytest.approx(2.71, abs=0.01)
    assert th117.prior_spend_usd(None, smoke=True) == 0.0 and th117.prior_spend_usd(1.5, smoke=False) == 1.5
    assert th117.WAVE_CAP_USD == 90.0
    guard = th117.SpendGuard(90.0, {"SONNET": 1.0}, safety=1.0)
    guard.spent = guard.prior = th117.prior_spend_usd(None, smoke=False)
    n = 0
    while guard.reserve("SONNET") is not None:
        n += 1
        guard.settle(n, 1.0)
    assert n == 87 and guard.spent <= 90.0 and "90.00" in guard.tripped  # 2.71 + 87 x 1.00 <= 90 < 2.71 + 88


def test_tool_arm_cost_estimates_come_from_the_stage2v2_smoke() -> None:
    per = th117.smoke_per_arm()
    assert per["SONNET+TH-111"]["cost_usd"] == pytest.approx((0.411518 + 0.234941) / 2)
    assert per["SONNET"]["cost_usd"] == pytest.approx((0.235877 + 0.10173) / 2)
    assert "OPUS" in per and "SONNET-DR" in per  # from the TH-117 smoke, which the v2 smoke did not run
    assert th117.session_cost_estimate("SONNET+TH-114", None, per)[2] == "smoke"
