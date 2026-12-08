#!/usr/bin/env python3
"""Q4_MECH_MODELS=v2 tests (Luna does every model step), offline: the Luna calls are a fake caller, so no GPU, no network
and no spend. Run under the benchmark .venv (needs paper-qa)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import mechanisms  # noqa: E402
from mechanisms import embed, llm, rerank  # noqa: E402
from mechanisms import fulltext_rag as ft  # noqa: E402
from mechanisms import trace as mt  # noqa: E402
from test_mech_fulltext_rag import PAPERS, QUESTION, _args, _ctx, _wrap, make_pdf, workspace  # noqa: E402,F401
import lit_search as ls  # noqa: E402



@pytest.fixture()
def v2(monkeypatch: pytest.MonkeyPatch):
    """v2 model set with a fresh shared Luna pool, telemetry stubbed and call_luna replaced by FakeLuna."""
    monkeypatch.setenv("Q4_MECH_MODELS", "v2")
    monkeypatch.setattr(llm, "_SHARED", None)
    monkeypatch.setattr(embed, "_CACHE", {})
    fake = FakeLuna()
    monkeypatch.setattr(llm, "call_luna", fake)
    return fake


class FakeLuna:
    """codex-vix stand-in, 0.002 USD per call. A listwise prompt gets {index: 9 if the item mentions 'needle', else 1};
    an RCS prompt gets 9 when the excerpt mentions 'needle' or 'evidence summarization', else 1."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def listwise_calls(self) -> int:
        return sum("numbered candidates" in p for p in self.prompts)

    def __call__(self, prompt: str, cwd: str, **_: Any) -> dict[str, Any]:
        self.prompts.append(prompt)
        if "numbered candidates" in prompt:
            scores = {m.group(1): (9 if "needle" in m.group(2).lower() else 1)
                      for m in re.finditer(r"^\[(\d+)\] (.*)$", prompt, re.M)}
            reply = "Here you go: " + json.dumps(scores)
        else:
            head = prompt.lower().split("question:")[0]
            reply = "summary.\n" + ("9" if any(k in head for k in ("needle", "evidence summarization")) else "1")
        return {"reply": reply, "usage": {"input_tokens": 100, "cached_input_tokens": 20, "output_tokens": 10}, "cost": 0.002}


def test_models_switch_defaults_to_v2_and_rejects_junk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("Q4_MECH_MODELS", raising=False)
    assert mechanisms.models_version() == "v2"
    monkeypatch.setenv("Q4_MECH_MODELS", "v1")
    assert mechanisms.models_version() == "v1" and embed.model_id() == embed.MODEL_ID
    monkeypatch.setenv("Q4_MECH_MODELS", "v3")
    with pytest.raises(ValueError, match="v1 or v2"):
        mechanisms.models_version()


def test_embed_similarity_v2_is_luna_listwise_with_incoming_order_ties(v2: FakeLuna) -> None:
    docs = ["bread flour", "the needle paper", "castle moat", "another needle one"]
    scores, _ = embed.similarity("find the needle", docs)
    order = sorted(range(4), key=lambda i: -scores[i])
    assert order == [1, 3, 0, 2]  # 9, 9, 1, 1; ties keep the incoming order
    assert embed.model_id() == embed.V2_MODEL_ID and v2.listwise_calls() == 1
    embed.similarity("find the needle", docs)  # cached: no new call
    assert v2.listwise_calls() == 1
    assert embed.similarity("q", []) == ([], 0.0)


def test_listwise_uses_at_most_five_calls_and_batches_of_sixty(v2: FakeLuna) -> None:
    out = llm.listwise_scores("q needle", [f"doc {i}" + (" needle" if i % 50 == 0 else "") for i in range(130)])
    assert len(out) == 130 and v2.listwise_calls() == 3  # 60 + 60 + 10
    assert out[0] == 9 and out[1] == 1 and out[100] == 9
    v2.prompts.clear()
    llm.listwise_scores("q", [f"d{i}" for i in range(400)])
    assert v2.listwise_calls() == 5  # 400 items: batches of 80, not 7 calls


def test_parse_listwise_tolerates_prose_and_clamps() -> None:
    assert llm.parse_listwise('Sure! {"0": 3, "1": 12, "9": 5}', 3) == {0: 3.0, 1: 10.0}
    assert llm.parse_listwise('0: 4\n1: 7', 2) == {0: 4.0, 1: 7.0}
    assert llm.parse_listwise("no idea", 2) == {}


def test_luna_pool_sums_tokens_and_estimated_cost_retries_once_then_raises() -> None:
    def flaky(prompt: str, cwd: str) -> dict:
        if prompt == "boom":
            raise RuntimeError("codex exploded")
        return {"reply": "ok", "usage": {"input_tokens": 1000, "cached_input_tokens": 0, "output_tokens": 100}, "cost": 0.004}

    pool = llm.LunaPool("t", caller=flaky)
    assert [o["reply"] for o in pool.map(["a", "b"])] == ["ok", "ok"]
    s = pool.summary()
    assert s["model"] == "gpt-6-luna" and s["calls"] == 2 and s["tokens"]["input_tokens"] == 2000
    assert s["cost_usd"] == pytest.approx(0.008) and s["cost_is_estimate"] is True
    with pytest.raises(llm.LlmError, match="failed twice"):
        pool.one("boom")
    assert pool.calls == 4 and pool.failed == 2


def test_usd_estimate_uses_the_bakeoff_list_prices() -> None:
    u = {"input_tokens": 1_000_000, "cached_input_tokens": 400_000, "output_tokens": 100_000}
    assert llm.usd_estimate(u) == pytest.approx(0.6 * 2.5 + 0.4 * 0.25 + 0.1 * 15.0)


def test_listwise_retries_an_unparseable_reply_once_then_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    replies = iter(["no json here", '{"0": 7}'])
    monkeypatch.setattr(llm, "_SHARED", None)
    pool = llm.LunaPool("t", caller=lambda p, cwd: {"reply": next(replies), "usage": {}, "cost": 0.0})
    assert llm.listwise_scores("q", ["only"], pool) == [7.0]
    bad = llm.LunaPool("t", caller=lambda p, cwd: {"reply": "nope", "usage": {}, "cost": 0.0})
    with pytest.raises(llm.LlmError, match="unparseable twice"):
        llm.listwise_scores("q", ["only"], bad)


def _cands(n: int, needle_at: int) -> list[dict[str, Any]]:
    return [{"title": f"Paper {i}", "abstract": "needle retrieval" if i == needle_at else "common words",
             "arxiv_id": f"2401.{i:05d}"} for i in range(n)]


def test_rerank_v2_sorts_by_luna_listwise_score_ties_keep_pool_order(v2: FakeLuna) -> None:
    cands = _cands(45, needle_at=7)
    cands[20]["abstract"] = "needle too"
    ranked, _ = rerank.rerank_candidates("needle retrieval", cands)
    assert [r["title"] for r in ranked[:2]] == ["Paper 7", "Paper 20"] and ranked[0]["score"] == 9
    assert [r["rank"] for r in ranked] == list(range(1, 46))
    assert [r["title"] for r in ranked[2:5]] == ["Paper 0", "Paper 1", "Paper 2"]
    assert v2.listwise_calls() == 1  # 45 candidates in one call


def test_rerank_run_writes_cost_through_the_cli_trace(v2: FakeLuna, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                      capsys: pytest.CaptureFixture) -> None:
    import lit_search as ls

    monkeypatch.setattr(rerank, "candidates_from_log", lambda api, wd: (_cands(35, needle_at=3), {"calls_replayed": 1, "raw_papers": 35}))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "TASK.json").write_text(json.dumps({"task_id": "t", "question": "needle retrieval"}))
    import argparse
    rc = ls.run_mechanism(rerank, argparse.Namespace(candidates_from_log=True), tmp_path)
    assert rc == 0 and "Luna" not in capsys.readouterr().err
    tr = mt.load_traces(tmp_path, "rerank")[0]
    assert tr["result"]["cost_usd"] == pytest.approx(0.002) and tr["cost"]["llm_usd"] == pytest.approx(0.002)
    assert tr["result"]["llm"]["tokens"]["input_tokens"] == 100 and tr["result"]["llm"]["cost_is_estimate"]
    assert tr["result"]["params"]["model"] == rerank.V2_RERANKER_ID
    assert not any("rerank scored only" in m for m in rerank.structural_check([tr], tmp_path))


def _chunk_scorer(prompt: str) -> str:
    """A listwise reply scoring each excerpt 9 when it mentions 'evidence summarization', else 1."""
    scores = {m.group(1): (9 if "evidence summarization" in m.group(2).lower() else 1)
              for m in re.finditer(r"^\[(\d+)\] (.*)$", prompt, re.M)}
    return json.dumps(scores)


class ScriptedLuna:
    """codex-vix stand-in whose reply is reply_for(prompt); records prompts and the peak number of concurrent calls."""

    def __init__(self, reply_for: Any) -> None:
        import threading

        self.reply_for, self.prompts, self.live, self.peak = reply_for, [], 0, 0
        self._lock = threading.Lock()

    def __call__(self, prompt: str, cwd: str, **_: Any) -> dict[str, Any]:
        import time

        with self._lock:
            self.prompts.append(prompt)
            self.live += 1
            self.peak = max(self.peak, self.live)
        time.sleep(0.02)
        with self._lock:
            self.live -= 1
        return {"reply": self.reply_for(prompt), "usage": {"input_tokens": 100, "cached_input_tokens": 0, "output_tokens": 10},
                "cost": 0.002}


@pytest.fixture()
def scripted(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("Q4_MECH_MODELS", "v2")
    monkeypatch.setattr(llm, "_SHARED", None)

    def install(reply_for: Any) -> ScriptedLuna:
        fake = ScriptedLuna(reply_for)
        monkeypatch.setattr(llm, "call_luna", fake)
        return fake

    return install


def test_fulltext_rag_v2_judges_every_requested_paper_with_one_call_each(scripted: Any, workspace: Path) -> None:
    fake = scripted(_chunk_scorer)
    res = ft.run(_args(",".join(PAPERS)), _ctx(workspace))
    c = res["counts"]
    assert c["pdfs_parsed"] == 3 and c["papers_not_judged"] == 0
    assert len(fake.prompts) == 3  # one judge call per paper, none global
    assert all(sum(1 for line in p.splitlines() if re.match(r"^\[\d+\] ", line)) <= ft.PAPER_PREFILTER for p in fake.prompts)
    assert res["cost_usd"] == pytest.approx(0.006)
    assert res["params"]["models"] == "v2" and res["params"]["embedding"].startswith("none")
    top = res["ranked"][0]
    assert top["paper"] == "2001.00001" and top["status"] == "scored" and top["max_rcs_score"] == 9
    assert 1 <= len(top["evidence"]) <= ft.EVIDENCE_PER_PAPER and top["page"]
    assert {r["paper"]: r["status"] for r in res["ranked"]} == {
        "2001.00001": "scored", "2001.00002": "no_support", "2001.00003": "no_support"}
    assert c["rcs_scored"] >= 3 and len(c["rcs_scores"]) == c["rcs_scored"]


def test_fulltext_rag_v2_calls_scale_with_papers_not_a_global_top_ten(scripted: Any, workspace: Path) -> None:
    """The defect: evidence_k = 10 over pooled chunks left 45% of requested papers without a single judged chunk."""
    cache = ls.CACHE_DIR / "fulltext-pdfs"
    ids = [f"2002.{i:05d}" for i in range(12)]
    for aid in ids:
        make_pdf(cache / f"{aid}.pdf", [[f"Paper {aid}"], _wrap("Evidence summarization of scientific questions. " * 8)])
    fake = scripted(_chunk_scorer)
    res = ft.run(_args(",".join(ids)), _ctx(workspace))
    assert len(fake.prompts) == 12 and res["counts"]["papers_scored"] == 12 and res["counts"]["papers_not_judged"] == 0
    assert fake.peak <= 4
    assert all(r["max_rcs_score"] is not None for r in res["ranked"])


def test_fulltext_rag_output_tells_not_judged_from_judged_no_evidence_from_scored(
        scripted: Any, workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scripted(_chunk_scorer)

    def no_net(aid: str, cache_dir: Path, api: object) -> Path:
        if (cache_dir / f"{aid}.pdf").exists():
            return cache_dir / f"{aid}.pdf"
        raise OSError("pdf download failed: HTTP 404")

    monkeypatch.setattr(ft, "fetch_pdf", no_net)
    res = ft.run(_args("2001.00001,2001.00002,2999.99999,not-an-id"), _ctx(workspace))
    d = res["display"]
    assert "2001.00001: max RCS 9/10" in d
    assert "2001.00002: no supporting excerpt in the part read" in d and "NOT evidence against the paper" in d
    assert "2999.99999: not judged (PDF failed: pdf download failed: HTTP 404" in d
    assert "not-an-id: not judged (no arXiv id" in d
    assert "no scored evidence" not in d
    st = {r["paper"]: r["status"] for r in res["ranked"]}
    assert st["2999.99999"] == st["not-an-id"] == "not_judged" and st["2001.00002"] == "no_support"
    assert "2 NOT judged" in d and res["counts"]["papers_not_judged"] == 2


def test_fulltext_rag_unparseable_judge_reply_is_retried_once_then_not_judged(scripted: Any, workspace: Path) -> None:
    fake = scripted(lambda p: "I cannot score these, sorry.")
    res = ft.run(_args("2001.00001,2001.00002"), _ctx(workspace))
    assert len(fake.prompts) == 4  # two papers x (first try + one retry)
    for r in res["ranked"]:
        assert r["status"] == "not_judged" and r["max_rcs_score"] is None and "retry" in r["reason"]
    assert "not judged (the judge's reply could not be parsed" in res["display"]
    assert res["counts"]["rcs_scores"] == []  # no number was invented


def test_fulltext_rag_unparseable_then_good_reply_scores_the_paper(scripted: Any, workspace: Path) -> None:
    replies: dict[str, int] = {}

    def flaky(prompt: str) -> str:
        replies[prompt] = replies.get(prompt, 0) + 1
        return "no json" if replies[prompt] == 1 else _chunk_scorer(prompt)

    scripted(flaky)
    res = ft.run(_args("2001.00001"), _ctx(workspace))
    assert res["ranked"][0]["status"] == "scored" and res["ranked"][0]["max_rcs_score"] == 9


def test_judge_scores_are_clamped_to_0_10_and_nan_is_dropped() -> None:
    assert llm.parse_listwise('{"0": 202, "1": -4, "2": 7.5, "3": NaN}', 4) == {0: 10.0, 1: 0.0, 2: 7.5}
    pool = llm.LunaPool("t", caller=lambda p, cwd: {"reply": '{"0": 202, "1": -3}', "usage": {}, "cost": 0.0})
    assert llm.soft_listwise_scores("q", ["a", "b", "c"], pool) == [10.0, 0.0, None]  # an item the reply skips has no score


def test_soft_listwise_is_none_not_zero_when_the_reply_never_parses() -> None:
    n = {"calls": 0}

    def bad(prompt: str, cwd: str) -> dict:
        n["calls"] += 1
        return {"reply": "nope", "usage": {}, "cost": 0.0}

    assert llm.soft_listwise_scores("q", ["a", "b"], llm.LunaPool("t", caller=bad)) == [None, None]
    assert n["calls"] == 2  # one try + one retry

    def boom(prompt: str, cwd: str) -> dict:
        raise RuntimeError("codex down")

    assert llm.soft_listwise_scores("q", ["a"], llm.LunaPool("t", caller=boom)) == [None]


def _rerank_workspace(tmp_path: Path, n: int, queries: list[str], idents: list[str]) -> list[dict[str, Any]]:
    log = [{"cmd": "search-arxiv", "query": q} for q in queries] + [{"cmd": "verify-id", "identifier": i} for i in idents]
    (tmp_path / rerank.LOG_NAME).write_text("\n".join(json.dumps(r) for r in log), encoding="utf-8")
    return [{"title": f"Distinct title number {i} about things", "abstract": "needle" if i < 5 else "common",
             "arxiv_id": f"2401.{i:05d}"} for i in range(n)]


def test_rerank_prints_top_40_with_pool_size_and_the_rank_of_every_named_paper(tmp_path: Path) -> None:
    cands = _rerank_workspace(tmp_path, 94, ["Distinct title number 77 about things"], ["2401.00060", "arXiv:2401.00093", "2999.99999"])
    ranked, _ = rerank.rerank_candidates("needle", cands, scorer=lambda q, d: ([float(len(d) - i) for i in range(len(d))], 0.0))
    named, not_in_pool = rerank.named_papers(tmp_path, ranked)
    assert [r["arxiv_id"] for r in named] == ["2401.00060", "2401.00077", "2401.00093"]
    assert not_in_pool == ["2999.99999"]
    text = rerank._display(ranked, 94, rerank.TOP_K_PRINTED, "m", named, not_in_pool)
    assert rerank.TOP_K_PRINTED == 40 and "pool of 94" in text and "top 40 of 94" in text
    body = text.splitlines()
    assert any(l.startswith(" 40. ") for l in body) and not any(l.startswith(" 41. ") for l in body)
    # ranks 61, 78 and 94 are past the printed 40 but stay visible
    assert any(l.startswith(" 61. ") and "2401.00060" in l for l in body)
    assert any(l.startswith(" 78. ") and "2401.00077" in l for l in body)
    assert any(l.startswith(" 94. ") and "2401.00093" in l for l in body)
    assert "not in the pool" in text and "2999.99999" in text


def test_rerank_run_output_carries_named_papers_and_stays_a_single_listwise_pass(
        scripted: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = scripted(_chunk_scorer)
    cands = _rerank_workspace(tmp_path, 120, [], ["2401.00110"])
    monkeypatch.setattr(rerank, "candidates_from_log", lambda api, wd: (cands, {"calls_replayed": 2, "raw_papers": 120}))
    ctx = mechanisms.MechanismContext(workdir=tmp_path, api=None, question="needle", task_id="t")  # type: ignore[arg-type]
    res = rerank.run(None, ctx)  # type: ignore[arg-type]
    assert "pool of 120" in res["display"] and "2401.00110" in res["display"]
    assert res["named"] and res["named"][0]["arxiv_id"] == "2401.00110"
    assert res["params"]["top_k_printed"] == 40 and len(fake.prompts) <= 5


def test_call_budget_caps_a_scoring_pass_and_snowball_total_is_at_most_five(scripted: Any) -> None:
    fake = scripted(lambda p: json.dumps({m.group(1): 5 for m in re.finditer(r"^\[(\d+)\] ", p, re.M)}))
    docs = [f"word{i % 7} filler text number {i}" for i in range(1000)]
    with llm.call_budget(2):
        s = llm.listwise_scores("word3 filler", docs)
    assert len(s) == 1000 and len(fake.prompts) == 2 and all(-1.0 <= x <= 10.0 for x in s)
    with llm.call_budget(3):
        llm.listwise_scores("word3 filler", docs)
    assert len(fake.prompts) == 5
    assert s.count(5.0) == 160 and max(x for x in s if x != 5.0) < 0  # 2 calls x 80 scored by Luna, the rest lexical (<= 0.5)


def test_snowball_v2_scores_hop1_and_hop2_with_five_model_calls_at_most(scripted: Any) -> None:
    from mechanisms import snowball

    fake = scripted(lambda p: json.dumps({m.group(1): 5 for m in re.finditer(r"^\[(\d+)\] ", p, re.M)}))
    assert snowball.HOP1_CALLS + snowball.HOP2_CALLS <= 5

    class Api:
        @staticmethod
        def _reconstruct_abstract(x: Any) -> str:
            return "abstract words"

        @staticmethod
        def _summarize_openalex_work(w: Any, include_abstract: bool = False) -> dict:
            return {"openalex_id": w["id"], "arxiv_id": "", "doi": "", "title": w["display_name"], "year": 2024}

    class Client:
        def __init__(self, api: Any = None) -> None:
            self.k = 0

        def _works(self, tag: str, n: int) -> list[dict]:
            self.k += 1
            return [{"id": f"https://openalex.org/W{tag}{self.k}x{i}", "display_name": f"paper {tag} {self.k} {i}"} for i in range(n)]

        def references(self, w: Any, n: int) -> list[dict]:
            return self._works("r", n)

        def citers(self, w: Any, n: int) -> list[dict]:
            return self._works("c", n)

    seeds = [{"id": "https://openalex.org/W1"}, {"id": "https://openalex.org/W2"}]
    res = snowball.snowball(Api, seeds, "paper question", client=Client())
    assert res["counts"]["hop1_nodes"] == 200 and res["counts"]["hop2_nodes"] > 400
    assert 2 <= len(fake.prompts) <= 5


def test_tools_print_progress_to_the_real_stderr_even_inside_a_redirect(capfd: pytest.CaptureFixture) -> None:
    import contextlib
    import io

    with contextlib.redirect_stderr(io.StringIO()):
        llm.progress("hello from a tool")
    assert "hello from a tool" in capfd.readouterr().err


def test_luna_calls_report_progress_on_stderr(capfd: pytest.CaptureFixture) -> None:
    pool = llm.LunaPool("rerank", caller=lambda p, cwd: {"reply": "ok", "usage": {}, "cost": 0.0})
    pool.one("x")
    assert "rerank: model call 1 done" in capfd.readouterr().err


# --- Q4-T26 fixes: likelihood prompt for papers, separate excerpt wording, tie fallback and tie warning -------------
def test_listwise_prompt_paper_asks_likelihood_excerpt_asks_evidence() -> None:
    p = llm.listwise_prompt("the question", ["t1. abs", "t2"])
    assert "how LIKELY it is to be the paper described" in p and "NOT in its title or abstract" in p and "numbered candidates" in p
    assert "satisfies the question" not in p and "[0] t1. abs" in p
    e = llm.listwise_prompt("the question", ["chunk"], kind="excerpt")
    assert "likely this excerpt is evidence" in e and "numbered candidates" in e and "LIKELY it is to be the paper" not in e


def test_fulltext_judge_uses_the_excerpt_wording(v2: FakeLuna) -> None:
    llm.soft_listwise_scores("q", ["a"], None, kind="excerpt")
    assert "likely this excerpt is evidence" in v2.prompts[-1]
    llm.listwise_scores("q", ["a"])
    assert "LIKELY it is to be the paper described" in v2.prompts[-1]


def test_rerank_ties_ordered_by_lexical_overlap_not_pool_order(v2: FakeLuna) -> None:
    cands = [{"title": f"Paper {i}", "abstract": "alpha beta gamma" if i == 30 else ("alpha" if i == 12 else "zzz"),
              "arxiv_id": f"2401.{i:05d}"} for i in range(40)]
    ranked, _ = rerank.rerank_candidates("alpha beta gamma delta", cands)   # FakeLuna scores all 1 (no 'needle'): a full tie
    assert {r["score"] for r in ranked} == {1.0}
    assert [r["title"] for r in ranked[:2]] == ["Paper 30", "Paper 12"]       # overlap 3/4 then 1/4, then pool order
    assert [r["title"] for r in ranked[2:4]] == ["Paper 0", "Paper 1"]


def test_rerank_display_warns_when_most_of_the_pool_ties_at_the_top() -> None:
    tied = [{"rank": i, "score": 0.0, "title": f"P{i}", "arxiv_id": "", "doi": "", "openalex_id": "", "year": 2020} for i in range(1, 11)]
    assert rerank.top_tie_fraction(tied) == 1.0 and "WARNING: 100% of the pool tied" in rerank._display(tied, 10, 5)
    spread = [dict(r, score=float(10 - r["rank"])) for r in tied]
    assert "WARNING" not in rerank._display(spread, 10, 5)
