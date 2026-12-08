#!/usr/bin/env python3
"""Q4N2-01 / Q4N2-02 fixes (Q4-SMOKE-REVIEW-REVIEW-N2-FIX-1), offline: no network, no Luna spend.

Q4N2-01: snowball ordered its many tied 0-10 scores by OpenAlex id (the printed top 25 was a slice of a tie block); ties
now break by word overlap with the question (as rerank), and the note warns when most of the scored pool ties at the
top or when the printed cut falls inside a tie.
Q4N2-02: tool calls had no whole-call deadline under host load; Luna calls now run under the tool's deadline (calls not
started or killed at it leave their papers "not judged (time limit)"), fulltext-rag stops downloading / parsing in time,
and th117.py probes each launched tool's latency before any session and refuses to launch above a threshold.
Run under the benchmark .venv (needs paper-qa)."""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lit_search as ls  # noqa: E402
from mechanisms import llm, snowball  # noqa: E402
from mechanisms import cocite_ppr as cp  # noqa: E402
from mechanisms import fulltext_rag as ft  # noqa: E402
from test_mech_fulltext_rag import PAPERS, QUESTION, _args, _ctx, workspace  # noqa: E402,F401

SB_QUESTION = "alpha beta gamma retrieval of scientific papers"


# ------------------------------------------------------------------------------------------------ Q4N2-01 snowball

class _Api:
    @staticmethod
    def _reconstruct_abstract(x: Any) -> str:
        return str(x or "")

    @staticmethod
    def _summarize_openalex_work(w: Any, include_abstract: bool = False) -> dict:
        return {"openalex_id": w["id"].rsplit("/", 1)[-1], "arxiv_id": "", "doi": "", "title": w["display_name"], "year": 2024}


def _w(wid: str, title: str, abstract: str = "") -> dict:
    return {"id": f"https://openalex.org/{wid}", "display_name": title, "abstract_inverted_index": abstract}


class _Client:
    """Hop 1 = refs of the first seed (in the order given); every other lookup returns nothing."""

    def __init__(self, hop1: list[dict]) -> None:
        self.hop1, self.done = hop1, False

    def references(self, w: Any, n: int) -> list[dict]:
        if self.done:
            return []
        self.done = True
        return self.hop1

    def citers(self, w: Any, n: int) -> list[dict]:
        return []


def _tied_embed(question: str, docs: list[str]) -> tuple[list[float], float]:
    """Every paper gets the same Luna score (0.3), with embed.similarity's v2 incoming-order offset."""
    return [0.3 - i * 1e-7 for i in range(len(docs))], 0.0


SEEDS = [_w("W1", "seed one"), _w("W2", "seed two")]


def test_snowball_breaks_score_ties_by_word_overlap_not_openalex_id() -> None:
    # off-topic papers come first in pool order AND in W-id order, so either old tie-break printed them first
    hop1 = [_w(f"W10{i}", f"sourdough bread baking {i}") for i in range(5)]
    hop1 += [_w("W900", "alpha beta gamma retrieval", "scientific papers"), _w("W901", "alpha retrieval")]
    res = snowball.snowball(_Api, SEEDS, SB_QUESTION, embed=_tied_embed, client=_Client(hop1))
    ids = res["ranked_ids"]
    assert ids[:2] == ["W900", "W901"], ids
    assert ids[2:] == sorted(ids[2:])  # equal score and equal overlap: OpenAlex id, deterministic


def test_snowball_scores_still_decide_before_overlap() -> None:
    hop1 = [_w("W100", "alpha beta gamma retrieval scientific papers"), _w("W200", "bread")]

    def embed(q: str, docs: list[str]) -> tuple[list[float], float]:
        return [0.1 if "alpha" in d else 0.9 for d in docs], 0.0

    res = snowball.snowball(_Api, SEEDS, SB_QUESTION, embed=embed, client=_Client(hop1))
    assert res["ranked_ids"] == ["W200", "W100"]  # the tie-break never overrides a score difference


def test_snowball_note_warns_when_the_top_ties_and_when_the_printed_cut_is_inside_a_tie() -> None:
    hop1 = [_w(f"W{100 + i}", f"paper {i} alpha" if i % 3 == 0 else f"paper {i}") for i in range(40)]
    res = snowball.snowball(_Api, SEEDS, SB_QUESTION, embed=_tied_embed, client=_Client(hop1))
    c = res["counts"]
    assert c["top_tie_fraction"] == 1.0
    assert c["cut_tie"] == {"score": 0.3, "first_row": 1, "unprinted": 15}
    note = snowball.pool_note(c, snowball.TOP_PRINT)
    assert "WARNING: 100% of the scored pool tied at the top score" in note
    assert "ordered by word overlap with the question" in note
    assert "rows 1-25 share score 0.3 with 15 more scored papers that are NOT printed" in note


def test_snowball_note_has_no_tie_warning_when_scores_separate() -> None:
    hop1 = [_w(f"W{100 + i}", f"paper {i}") for i in range(40)]

    def embed(q: str, docs: list[str]) -> tuple[list[float], float]:
        return [1.0 - i / 100 for i in range(len(docs))], 0.0

    res = snowball.snowball(_Api, SEEDS, SB_QUESTION, embed=embed, client=_Client(hop1))
    note = snowball.pool_note(res["counts"], snowball.TOP_PRINT)
    assert res["counts"]["cut_tie"] is None and "WARNING" not in note and "NOT printed" not in note


def test_cocite_ppr_has_no_tie_problem_its_order_is_fused_rank_then_similarity() -> None:
    """Checked, not changed (Q4N2-01 asks to check cocite-ppr): PPR gives every graph node its own rank, so fused RRF
    scores rarely tie, and a remaining tie breaks on similarity before the id."""
    fused = cp.rrf_fuse({"ppr": {"a": 0.3, "b": 0.2, "c": 0.1}, "sim": {"a": 0.1, "b": 0.1, "c": 0.1}}, ["a", "b", "c"])
    assert len(set(round(v, 12) for v in fused.values())) == 3


# ------------------------------------------------------------------------------------------------ Q4N2-02 deadline

class _Caller:
    def __init__(self, reply: Any = None, sleep: float = 0.0, raise_for: Any = None) -> None:
        self.reply, self.sleep, self.raise_for, self.prompts, self.timeouts = reply, sleep, raise_for, [], []

    def __call__(self, prompt: str, cwd: str, timeout: float | None = None, **_: Any) -> dict[str, Any]:
        self.prompts.append(prompt)
        self.timeouts.append(timeout)
        if self.raise_for and self.raise_for(prompt):
            raise subprocess.TimeoutExpired("codex-vix", timeout or 0)
        time.sleep(self.sleep)
        r = self.reply(prompt) if callable(self.reply) else self.reply
        return {"reply": r, "usage": {"input_tokens": 100, "cached_input_tokens": 0, "output_tokens": 10}, "cost": 0.01}


def _listwise_reply(p: str) -> str:
    return json.dumps({m.group(1): 5 for m in re.finditer(r"^\[(\d+)\] ", p, re.M)})


def test_no_luna_call_starts_past_the_deadline_and_items_are_marked_time_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Caller(_listwise_reply)
    pool = llm.LunaPool("t", caller=fake)
    texts = [f"word{i} filler" for i in range(10)]
    with llm.deadline(0), llm.record_time_limited() as late, llm.record_unjudged() as unj:
        s = llm.listwise_scores("word3 filler", texts, pool)
    assert fake.prompts == []                      # nothing was started
    assert late == set(texts) and unj == set(texts)
    assert all(-1.0 <= x <= 0.0 for x in s) and s[3] == max(s)  # below any Luna score, ordered by word overlap
    assert pool.time_skipped >= 1


def test_a_running_luna_call_gets_the_time_left_and_is_killed_at_the_deadline() -> None:
    fake = _Caller(_listwise_reply, raise_for=lambda p: True)
    pool = llm.LunaPool("t", caller=fake)
    with llm.deadline(100):
        with pytest.raises(llm.TimeLimit):
            pool.one("prompt")
    assert len(fake.prompts) == 1 and 0 < fake.timeouts[0] <= 100  # no retry after a kill; timeout capped by the deadline
    assert pool.time_killed == 1 and pool.cost == pytest.approx(llm.KILLED_CALL_USD_EST)  # unmetered call: estimate
    assert pool.summary()["time_killed"] == 1


def test_without_a_deadline_luna_calls_are_unchanged() -> None:
    fake = _Caller(_listwise_reply)
    pool = llm.LunaPool("t", caller=fake)
    assert llm.remaining() is None
    assert llm.listwise_scores("word1", ["word1 a", "b"], pool) == [5.0, 5.0]
    assert fake.timeouts == [None]


def test_run_mechanism_opens_the_tools_deadline() -> None:
    seen: list[Any] = []

    class Mod:
        NAME, ARM, THEORY, DEADLINE_S = "fake", "fake", "TH-0", 240.0

        @staticmethod
        def run(args: Any, ctx: Any) -> dict:
            seen.append(llm.remaining())
            return {"ranked": []}

    with mock.patch.object(ls, "_task_context", return_value=("q", "t")), \
            mock.patch("mechanisms.trace.write_trace", return_value=(Path("/tmp/x.json"), "00000000")), \
            mock.patch("mechanisms.trace.render_output", return_value=""):
        assert ls.run_mechanism(Mod, argparse.Namespace(cmd="fake")) == 0
    assert seen and 200 < seen[0] <= 240
    for mod in (ft, snowball, cp):
        assert mod.DEADLINE_S == 240.0  # 3 calls fit the 1200 s session; far inside the 600 s Bash limit


def test_fulltext_rag_papers_cut_by_the_deadline_are_not_judged_time_limit(
        workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("Q4_MECH_MODELS", "v2")
    monkeypatch.setattr(llm, "_SHARED", None)
    # the judge call for the on-topic paper finishes; the others are killed at the deadline
    monkeypatch.setattr(llm, "call_luna", _Caller(_listwise_reply, raise_for=lambda p: any(k in p.lower() for k in ("sourdough", "force directed"))))
    with llm.deadline(500):
        res = ft.run(_args(",".join(PAPERS)), _ctx(workspace))
    by = {r["paper"]: r for r in res["ranked"]}
    assert by["2001.00001"]["status"] == "scored"
    for aid in ("2001.00002", "2001.00003"):
        r = by[aid]
        assert r["status"] == "not_judged" and r["time_limited"] and r["max_rcs_score"] is None
        assert r["reason"].startswith("time limit: the call's 240 s limit ran out before this paper was judged")
    d = res["display"]
    assert "2001.00002: not judged (time limit: the call's 240 s limit" in d
    assert "2 of the not judged were cut by the call's 240 s time limit" in d
    assert res["counts"]["papers_time_limited"] == 2 and res["counts"]["deadline_s"] == 240.0


def test_fulltext_rag_skips_new_downloads_when_the_deadline_is_near(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("Q4_MECH_MODELS", "v2")
    monkeypatch.setattr(llm, "_SHARED", None)
    monkeypatch.setattr(llm, "call_luna", _Caller(_listwise_reply))
    monkeypatch.setattr(ft, "_arxiv_id", lambda r, api: r)

    def no_download(aid: str, cache_dir: Path, api: Any, **k: Any) -> Path:
        if (cache_dir / f"{aid}.pdf").exists():
            return cache_dir / f"{aid}.pdf"  # the real fetch_pdf returns a cached PDF without a download
        raise AssertionError("downloaded with too little time left")

    monkeypatch.setattr(ft, "fetch_pdf", no_download)
    with llm.deadline(ft.DOWNLOAD_RESERVE_S - 10):  # cached PDFs are still used, an uncached one is not fetched
        res = ft.run(_args("2001.00001,2999.99999"), _ctx(workspace))
    by = {r["paper"]: r for r in res["ranked"]}
    assert by["2999.99999"]["time_limited"] and "before this paper was downloaded" in by["2999.99999"]["reason"]
    assert by["2001.00001"]["status"] in ("scored", "no_support", "not_judged")


def test_parse_stops_waiting_at_its_budget_and_reports_the_unparsed_papers() -> None:
    async def fake_parse(pdfs: dict, settings: Any, docs: Any, done: set, errors: dict) -> Any:
        done.add("fast")
        await asyncio.sleep(30)  # "slow" never finishes within the budget

    t0 = time.time()
    docs, chunks, errors, cut = ft._parse_until({"fast": Path("a"), "slow": Path("b")}, None, 0.3, parse=fake_parse)
    assert time.time() - t0 < 5 and cut == {"slow"} and errors == {}


# ------------------------------------------------------------------------------------------------ Q4N2-02 launch check

import th117  # noqa: E402


def _probe(walls: dict[str, float], late: int = 0):
    def probe(tool: str, work_dir: Path) -> dict[str, Any]:
        return {"tool": tool, "wall_s": walls[tool], "exit": 0, "cost_usd": 0.05, "time_limited": late, "tail": ""}
    return probe


def test_latency_check_refuses_a_slow_tool_and_reports_load(tmp_path: Path) -> None:
    arms = ["SONNET", "SONNET+TH-111", "SONNET+TH-114"]
    lc = th117.latency_check(arms, tmp_path, probe=_probe({"snowball": 60.0, "fulltext-rag": 95.0}),
                             loadavg=lambda: (31.3, 23.4, 17.9), cpus=32)
    text = "\n".join(lc["lines"])
    assert not lc["ok"] and "host load average 31.3 / 23.4 / 17.9 (1/5/15 min) on 32 CPUs" in text
    assert "fulltext-rag: probe 95.0 s (threshold 80 s)" in text and "TOO SLOW" in text and "FAILED" in text
    assert lc["cost_usd"] == pytest.approx(0.10)


def test_latency_check_passes_fast_tools_and_fails_a_deadline_cut(tmp_path: Path) -> None:
    arms = ["SONNET+TH-111", "SONNET+TH-112", "SONNET+TH-114", "SONNET+TH-115"]
    fast = {"snowball": 50.0, "cocite-ppr": 40.0, "fulltext-rag": 70.0, "rerank": 10.0}
    assert th117.latency_check(arms, tmp_path, probe=_probe(fast), loadavg=lambda: (4.0, 4.0, 4.0))["ok"]
    cut = th117.latency_check(arms, tmp_path, probe=_probe(fast, late=3), loadavg=lambda: (4.0, 4.0, 4.0))
    assert not cut["ok"] and "CUT BY ITS DEADLINE" in "\n".join(cut["lines"])


def test_launch_is_refused_before_any_session_when_the_latency_check_fails(tmp_path: Path,
                                                                            capsys: pytest.CaptureFixture) -> None:
    bad = {"ok": False, "lines": ["latency check: FAILED"], "cost_usd": 0.2, "probes": [], "load": [30, 30, 30]}
    with mock.patch.object(th117, "arm_readiness", lambda arms: {a: (True, "") for a in arms}), \
            mock.patch.object(th117, "launch_preflight", lambda *a, **k: "ok"), \
            mock.patch.object(th117, "latency_check", lambda arms, wd: bad), \
            mock.patch.object(th117, "run_all", side_effect=AssertionError("a session was launched")), \
            mock.patch.object(th117, "LedgerClient", side_effect=AssertionError("ledger opened")):
        rc = th117.main(["--arms", "SONNET+TH-114", "--max-usd", "90", "--work-dir", str(tmp_path),
                         "--out", str(tmp_path / "o.json")])
    assert rc == th117.EXIT_LATENCY_STOP
    assert "latency check: FAILED" in capsys.readouterr().out


def test_latency_probes_use_no_benchmark_gold() -> None:
    ids = set()
    for argv, _ in th117.LATENCY_PROBES.values():
        for a in argv:
            ids |= set(re.findall(r"\d{4}\.\d{4,5}", a))
    gold = set()
    for line in (ROOT / "tasks.jsonl").read_text().splitlines():
        if line.strip():
            t = json.loads(line)
            a = t.get("arxiv_id") or []
            gold |= set(a if isinstance(a, list) else [a])
    assert ids and not (ids & gold)
