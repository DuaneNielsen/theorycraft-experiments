"""Tests for mechbench.py: the QR1 query rule, the blind task loader, fusion and the CONTROL scorer.

No network: the search step is not exercised here (it needs OPENALEX_API_KEY); the committed seeds file is
checked structurally instead.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import mechbench as mb

ROOT = Path(__file__).resolve().parent


def task(tid="t1", ttype="wide", answers=("Alpha Beta Gamma Delta Study One", "Second Paper About Things"),
         arxiv=("2101.00001", "2102.00002"), none=False):
    return {"task_id": tid, "type": ttype, "category": "x", "question": "q", "answer": list(answers),
            "arxiv_id": list(arxiv), "is_none": none}


def cand(i, arxiv="", title=None, doi=""):
    return {"title": title or f"Unrelated paper number {i}", "arxiv_id": arxiv, "doi": doi, "openalex_id": f"W{i}"}


# ---- query rule ----------------------------------------------------------------------------------
def test_query_lowercases_drops_stopwords_and_short_tokens():
    q = mb.build_query("Which paper uses the Transformer for speech?")
    assert q == "transformer speech"


def test_query_dedupes_keeping_first_occurrence():
    assert mb.build_query("graph neural graph networks neural") == "graph neural networks"


def test_query_splits_hyphens_and_folds_accents():
    assert mb.build_query("Self-supervised détection") == "self supervised detection"


def test_query_caps_at_24_tokens():
    q = mb.build_query(" ".join(f"word{i}" for i in range(60)))
    assert q.split() == [f"word{i}" for i in range(24)]


def test_query_is_deterministic_and_same_rule_for_every_task():
    text = "A University team published a framework for hidden neurons and concept hierarchy."
    assert mb.build_query(text) == mb.build_query(text)
    assert mb.build_query("") == ""


def test_openalex_query_or_joins():
    assert mb.openalex_query("a1b c2d e3f") == "a1b OR c2d OR e3f"


def test_every_real_task_gets_a_nonempty_query_within_cap():
    for t in mb.load_public_tasks():
        toks = mb.build_query(t["question"]).split()
        assert 1 <= len(toks) <= mb.QUERY_TOKENS


# ---- blindness -----------------------------------------------------------------------------------
def test_public_tasks_carry_no_gold_fields():
    pub = mb.load_public_tasks()
    assert len(pub) == 40
    for t in pub:
        assert set(t) == {"task_id", "type", "question"}


def test_seeds_file_has_no_gold_fields_and_matches_rule():
    seeds = json.loads((ROOT / "data" / "mechbench_seeds.json").read_text(encoding="utf-8"))
    pub = {t["task_id"]: t for t in mb.load_public_tasks()}
    assert set(seeds["tasks"]) == set(pub)
    for tid, s in seeds["tasks"].items():
        assert s["query"] == mb.build_query(pub[tid]["question"])
        assert len(s["ranked"]) <= mb.TOP_N
        assert {"answer", "gold", "is_none"}.isdisjoint(s)


# ---- fusion --------------------------------------------------------------------------------------
def test_fuse_dedupes_across_sources_and_boosts_agreement():
    oa = [cand(1, arxiv="2101.00001", title="Shared Paper"), cand(2)]
    ax = [{"title": "shared paper", "arxiv_id": "2101.00001"}, {"title": "Only arXiv", "arxiv_id": "2103.00003"}]
    out = mb.fuse({"openalex": oa, "arxiv": ax})
    assert [c["title"] for c in out][0] == "Shared Paper"
    assert len(out) == 3 and out[0]["source_ranks"] == {"arxiv": 1, "openalex": 1}
    assert [c["rank"] for c in out] == [1, 2, 3]


def test_fuse_dedupes_by_title_and_doi_and_caps_top_n():
    oa = [cand(1, title="Same Title", doi="10.1/x"), cand(2, title="Other", doi="10.1/X"), cand(3, title="same title!")]
    out = mb.fuse({"openalex": oa})
    assert len(out) == 2
    many = mb.fuse({"openalex": [cand(i) for i in range(150)]}, top_n=100)
    assert len(many) == 100 and many[0]["title"] == "Unrelated paper number 0"


def test_fuse_is_deterministic():
    oa = [cand(i) for i in range(20)]
    assert mb.fuse({"openalex": oa}) == mb.fuse({"openalex": list(oa)})


# ---- scorer --------------------------------------------------------------------------------------
def ranked_with(gold_positions: dict[int, dict], n=100):
    out = [cand(i) for i in range(1, n + 1)]
    for pos, c in gold_positions.items():
        out[pos - 1] = c
    return out


def test_wide_recall_at_k_first_rank_and_official_iou():
    t = task()
    ranked = ranked_with({3: cand(0, arxiv="2101.00001"), 30: cand(0, title="Second Paper About Things")})
    r = mb.score_ranking(t, ranked)
    assert (r["recall@10"], r["recall@25"], r["recall@50"], r["recall@100"]) == (0.5, 0.5, 1.0, 1.0)
    assert r["first_hit_rank"] == 3 and r["rr"] == round(1 / 3, 6)
    # k = 2 gold papers: top-2 contains no gold hit (gold at ranks 3 and 30) -> IoU 0
    assert r["official_k"] == 2 and r["official"] == 0.0


def test_wide_official_iou_of_top_k():
    t = task()
    ranked = ranked_with({1: cand(0, arxiv="2101.00001")})
    r = mb.score_ranking(t, ranked)
    assert r["official"] == pytest.approx(1 / 3)  # hits 1, union 2 + 2 - 1


def test_deep_hit_at_1_and_10_and_acc1():
    t = task("d1", "deep", answers=("Unique Deep Target Paper Title Here",), arxiv=("2201.00009",))
    at1 = mb.score_ranking(t, ranked_with({1: cand(0, arxiv="2201.00009")}))
    assert (at1["hit@1"], at1["hit@10"], at1["official"]) == (1.0, 1.0, 1.0)
    at7 = mb.score_ranking(t, ranked_with({7: cand(0, title="Unique Deep Target Paper Title Here")}))
    assert (at7["hit@1"], at7["hit@10"], at7["official"], at7["first_hit_rank"]) == (0.0, 1.0, 0.0, 7)
    miss = mb.score_ranking(t, ranked_with({}))
    assert miss["first_hit_rank"] is None and miss["recall@100"] == 0.0 and miss["rr"] == 0.0


def test_none_task_counts_zero_and_is_excluded_from_recall():
    t = task("d2", "deep", answers=("None",), arxiv=(), none=True)
    r = mb.score_ranking(t, ranked_with({}))
    assert r["is_none"] and r["official"] == 0.0 and r["recall"] is None


def test_aggregate_by_split():
    deep_hit = mb.score_ranking(task("d1", "deep", ("Unique Deep Target Paper Title Here",), ("2201.00009",)),
                                ranked_with({1: cand(0, arxiv="2201.00009")}))
    deep_none = mb.score_ranking(task("d2", "deep", ("None",), (), True), ranked_with({}))
    wide = mb.score_ranking(task(), ranked_with({}))
    agg = mb.aggregate([deep_hit, deep_none, wide])
    assert agg["deep"]["n_positive"] == 1 and agg["deep"]["n_none"] == 1
    assert agg["deep"]["hit@1"] == 1.0 and agg["deep"]["official_acc1_all_tasks"] == 0.5
    assert agg["deep"]["official_acc1_positive_only"] == 1.0
    assert agg["wide"]["recall@100"] == 0.0 and agg["all"]["n_tasks"] == 3


def test_compare_seeds_flags_a_ranking_change(tmp_path):
    base = {"tasks": {"t": {"query": "q", "ranked": [cand(1), cand(2)]}}}
    swapped = {"tasks": {"t": {"query": "q", "ranked": [cand(2), cand(1)]}}}
    (tmp_path / "a.json").write_text(json.dumps(base))
    (tmp_path / "b.json").write_text(json.dumps(base))
    (tmp_path / "c.json").write_text(json.dumps(swapped))
    assert mb.compare_seeds(tmp_path / "a.json", tmp_path / "b.json")["identical"]
    assert mb.compare_seeds(tmp_path / "a.json", tmp_path / "c.json")["tasks_differing"] == ["t"]
