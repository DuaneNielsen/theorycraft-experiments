#!/usr/bin/env python3
"""TH-115 `lit_search.py rerank` tests (Q4-T8-BUILD-TH-115). Run with the benchmark venv (needs the reranker)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mechanisms import MechanismContext, rerank as mech  # noqa: E402
from mechanisms import trace as mtrace  # noqa: E402


def _paper(i: int, abstract: str = "") -> dict:
    return {"title": f"Paper {i}", "abstract": abstract, "arxiv_id": f"2401.{i:05d}", "doi": "", "openalex_id": f"W{i}"}


def test_framework_contract() -> None:
    assert mech.NAME == "rerank"
    assert mech.THEORY == "TH-115"
    p = argparse.ArgumentParser()
    mech.add_arguments(p)
    p.parse_args(["--candidates-from-log"])


def test_dedupe_merges_by_id_and_title_and_fills_fields() -> None:
    a = {"title": "Deep Nets", "arxiv_id": "2401.00001", "abstract": ""}
    b = {"title": "deep  nets!", "doi": "10.1/x", "abstract": "has abstract"}
    c = {"title": "Other", "arxiv_id": "2401.00002v3"}
    d = {"title": "Other again", "arxiv_id": "2401.00002"}
    out = mech.dedupe([a, b, c, d])
    assert [o["title"] for o in out] == ["Deep Nets", "Other"]
    assert out[0]["abstract"] == "has abstract" and out[0]["doi"] == "10.1/x"


def test_rerank_orders_by_score_with_stable_ties() -> None:
    cands = [_paper(i) for i in range(5)]
    fake = lambda q, docs: ([0.1, 0.9, 0.9, -1.0, 0.5], 0.0)  # noqa: E731
    ranked, _ = mech.rerank_candidates("q", cands, scorer=fake)
    assert [r["title"] for r in ranked] == ["Paper 1", "Paper 2", "Paper 4", "Paper 0", "Paper 3"]
    assert [r["rank"] for r in ranked] == [1, 2, 3, 4, 5]


def test_real_reranker_prefers_the_relevant_abstract() -> None:
    q = "Which method detects out-of-distribution inputs by pruning important neurons?"
    cands = [
        {"title": "Baking sourdough bread", "abstract": "A guide to flour, water, yeast and oven spring."},
        {"title": "LINe: Out-of-Distribution Detection by Leveraging Important Neurons",
         "abstract": "We propose a method that detects out-of-distribution data by selecting and shaping important neurons."},
        {"title": "Medieval castle architecture", "abstract": "Stone keeps, moats and curtain walls in the twelfth century."},
    ]
    ranked, secs = mech.rerank_candidates(q, cands)
    assert ranked[0]["title"].startswith("LINe")
    assert ranked[0]["score"] > ranked[1]["score"]
    assert secs >= 0


class _FakeApi:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def search_arxiv(self, query, max_results=10):
        self.calls.append(("arxiv", query))
        return [_paper(i, "x") for i in range(0, 20)]

    def search_openalex(self, query, max_results=10, **_):
        self.calls.append(("oa", query))
        return [_paper(i) for i in range(10, 40)]

    def cmd_citations(self, identifier, direction="both", max_results=25):
        self.calls.append(("cit", identifier))
        return {"backward": [_paper(100)], "forward": [_paper(101)]}

    def cmd_related(self, identifier, max_results=25):
        return {"related": [_paper(102)]}

    def cmd_author_works(self, author, max_results=20):
        return {"works": [_paper(103)]}


def _write_log(wd: Path, rows: list[dict]) -> None:
    (wd / ".lit_search_log.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_candidates_from_log_replays_each_distinct_call_once(tmp_path: Path) -> None:
    _write_log(tmp_path, [
        {"cmd": "search-arxiv", "query": "q1"}, {"cmd": "search-arxiv", "query": "q1"},
        {"cmd": "search-openalex", "query": "q1"},
        {"cmd": "citations", "identifier": "2401.00001", "direction": "both"},
        {"cmd": "related", "identifier": "2401.00001"}, {"cmd": "author-works", "author": "A1"},
        {"cmd": "verify-id", "identifier": "2401.00001"}, {"cmd": "submit"},
    ])
    api = _FakeApi()
    pool, info = mech.candidates_from_log(api, tmp_path)
    assert info["calls_replayed"] == 5
    assert len(pool) == 40 + 4  # 0..39 deduped across arxiv/openalex, plus 100..103
    assert [c[0] for c in api.calls] == ["arxiv", "oa", "cit"]  # the fake records only these three


def test_run_end_to_end_with_trace_and_structural_check(tmp_path: Path) -> None:
    _write_log(tmp_path, [{"cmd": "search-arxiv", "query": "q1"}, {"cmd": "search-openalex", "query": "q1"}])
    ctx = MechanismContext(workdir=tmp_path, api=_FakeApi(), question="out-of-distribution detection", task_id="t")
    out = mech.run(argparse.Namespace(candidates_from_log=True), ctx)
    assert out["counts"]["candidates_scored"] == 40 and out["counts"]["meets_min"]
    assert out["params"]["model"] == mech.RERANKER_ID
    assert len(out["ranked"]) == 40 and out["display"].count("\n") == mech.TOP_K_PRINTED
    path, sha8 = mtrace.write_trace("rerank", {"mechanism": "rerank", "result": out}, tmp_path)
    traces = mtrace.load_traces(tmp_path)
    top = out["ranked"][0]["arxiv_id"]
    (tmp_path / "submission.json").write_text(json.dumps({"state": "found", "papers": [{"arxiv_id": top}]}))
    assert mech.structural_check(traces, tmp_path) == []
    assert mtrace.SENTINEL_RE.search(mtrace.render_output("rerank", sha8, path, out)).group(1) == sha8


def test_structural_check_flags_missing_rerank_small_pool_and_unverified(tmp_path: Path) -> None:
    assert "no rerank call" in mech.structural_check([], tmp_path)[0]
    small = {"cmd": "rerank", "result": {"counts": {"candidates_scored": 12}, "params": {"model": mech.RERANKER_ID},
                                          "ranked": []}}
    assert "only 12" in mech.structural_check([small], tmp_path)[0]
    big = {"cmd": "rerank", "result": {"counts": {"candidates_scored": 40}, "params": {"model": mech.RERANKER_ID},
                                        "ranked": [{"arxiv_id": "2401.00001"}]}}
    (tmp_path / "submission.json").write_text(json.dumps({"papers": [{"arxiv_id": "2401.00001"}, {"arxiv_id": "2401.00009"}]}))
    miss = mech.structural_check([big], tmp_path)
    assert len(miss) == 1 and "2401.00009" in miss[0] and "2401.00001" not in miss[0]
    _write_log(tmp_path, [{"cmd": "verify-id", "identifier": "2401.00009"}])
    assert mech.structural_check([big], tmp_path) == []
    wrong_model = {"cmd": "rerank", "result": {"counts": {"candidates_scored": 40}, "params": {"model": "other"}, "ranked": []}}
    assert mech.structural_check([wrong_model], tmp_path)
