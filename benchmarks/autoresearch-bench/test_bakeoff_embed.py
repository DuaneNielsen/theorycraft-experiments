"""Tiny-fixture tests for bakeoff_embed.py (metrics, ranking, bootstrap, document text)."""
import math

import bakeoff_embed as be


def test_doc_text_title_only_without_abstract():
    assert be.doc_text({"title": " T ", "abstract": ""}) == "T"
    assert be.doc_text({"title": "T", "abstract": "A"}) == "T\n\nA"


def test_rank_order_ties_keep_pool_order():
    assert be.rank_order([0.5, 0.9, 0.5, 0.1]) == [1, 0, 2, 3]


def test_deep_metrics():
    order = [3, 1, 0, 2]
    assert be.deep_metrics(order, {3}) == {"mrr": 1.0, "recall@1": 1.0, "recall@10": 1.0}
    m = be.deep_metrics(order, {0})
    assert m["mrr"] == 1 / 3 and m["recall@1"] == 0.0 and m["recall@10"] == 1.0
    assert be.deep_metrics(list(range(30)), {20})["recall@10"] == 0.0


def test_deep_best_of_duplicate_gold_rows():
    assert be.deep_metrics([0, 1, 2], {1, 2})["mrr"] == 0.5


def test_wide_metrics_perfect_and_partial():
    p = be.wide_metrics([0, 1, 2, 3], {0, 1})
    assert p == {"recall@10": 1.0, "recall@50": 1.0, "ndcg@50": 1.0}
    order = list(range(100))
    m = be.wide_metrics(order, {0, 60})
    assert m["recall@10"] == 0.5 and m["recall@50"] == 0.5
    assert math.isclose(m["ndcg@50"], 1.0 / (1.0 + 1 / math.log2(3)))


def test_bootstrap_deterministic_and_paired():
    v = [1.0, 0.0, 1.0, 1.0]
    a = be.bootstrap_ci(v, n=500)
    assert a == be.bootstrap_ci(v, n=500)
    assert a[0] == 0.75 and a[1] <= a[0] <= a[2]
    m, lo, hi = be.bootstrap_ci([1, 1, 1, 1], [0, 0, 0, 0], n=500)
    assert (m, lo, hi) == (1.0, 1.0, 1.0)


def test_models_have_documented_prompts():
    assert be.MODELS["nemotron-8b"]["query"] == "query: " and be.MODELS["nemotron-8b"]["doc"] == "passage: "
    assert be.MODELS["nomic"]["query"].startswith("search_query")
    assert be.MODELS["qwen3-8b"]["query"].startswith("Instruct:") and be.MODELS["qwen3-8b"]["doc"] == ""
