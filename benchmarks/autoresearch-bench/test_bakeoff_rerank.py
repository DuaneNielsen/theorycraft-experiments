"""Tiny-fixture tests for bakeoff_rerank.py (ordering, ceiling, pick rule, LLM item queue, report rendering)."""
import json

import numpy as np

import bakeoff_rerank as br


def test_first_stage_scores_is_cosine_of_query_row_against_docs():
    m = np.array([[1, 0], [0, 1], [1, 0], [0.6, 0.8]], dtype=np.float32)
    assert br.first_stage_scores(m) == [0.0, 1.0, np.float32(0.6)]


def test_compose_order_sorts_scored_head_and_keeps_tail():
    first = [4, 2, 0, 1, 3]
    # score the top 3 of first-stage: 4->0.1, 2->0.9, 0->0.5; tail 1, 3 keep first-stage order
    assert br.compose_order(first, [4, 2, 0], [0.1, 0.9, 0.5]) == [2, 0, 4, 1, 3]


def test_compose_order_ties_keep_first_stage_order():
    first = [7, 3, 5, 1]
    assert br.compose_order(first, [7, 3, 5], [2, 2, 2]) == [7, 3, 5, 1]


def test_compose_order_is_a_permutation():
    first = list(range(10))[::-1]
    out = br.compose_order(first, first[:4], [0.2, 0.9, 0.2, 0.7])
    assert sorted(out) == list(range(10)) and out[:4] == [8, 6, 9, 7]


def test_recall_at():
    assert br.recall_at([5, 1, 2, 3], {1, 3, 9}, 2) == 1 / 3
    assert br.recall_at([5, 1, 2, 3], {1, 3}, 4) == 1.0


def _cand(mrr, ndcg, usd, s):
    return {"deep": {"mrr": {"mean": mrr}}, "wide": {"ndcg@50": {"mean": ndcg}}, "usd_per_task": usd, "s_per_task": s}


def test_pick_prefers_cheaper_then_faster_within_tolerance():
    c = {"a": _cand(0.50, 0.50, 0.0, 9.0), "b": _cand(0.49, 0.50, 0.0, 3.0), "c": _cand(0.51, 0.51, 0.5, 1.0), "d": _cand(0.2, 0.2, 0.0, 1.0)}
    name, within = br.pick(c)
    assert name == "b" and set(within) == {"a", "b", "c"}


def test_llm_items_primary_first_then_openscholar_extras(tmp_path, monkeypatch):
    monkeypatch.setattr(br, "RC", tmp_path)
    monkeypatch.setattr(br, "LLM_K", 2)
    pl = {"t": {"question": "q", "papers": [{"title": f"T{i}", "abstract": "", "arxiv_id": str(i)} for i in range(5)]}}
    first = {"t": [0, 1, 2, 3, 4]}
    assert [i["idx"] for i in br.llm_items(first, pl)] == [0, 1]
    (tmp_path / "openscholar.json").write_text(json.dumps({"tasks": {"t": {"idx": [0, 1, 2, 3, 4], "scores": [0, 0, 5, 4, 0]}}}))
    items = br.llm_items(first, pl)
    assert [(i["idx"], i["prio"]) for i in items] == [(0, 0), (1, 0), (2, 1), (3, 1)]
    assert items[0]["text"] == "T0" and items[0]["key"] == "t|0"


def test_render_md_marks_real_diffs_and_lists_not_run():
    e = lambda m, d=None: {"mean": m, "ci90": [m - 0.1, m + 0.1], **({"diff_vs_openscholar": d} if d else {})}
    real = {"mean": 0.1, "ci90": [0.02, 0.2], "real": True}
    cand = lambda lab, d=None: {"label": lab, "n_tasks": 1, "load_s": 1.0, "s_per_task": 2.0, "usd_per_task": 0.0, "usd_total": 0.0,
                                "fom": 0.35, "deep": {m: e(0.3, d) for m in ("mrr", "recall@1", "recall@10")},
                                "wide": {m: e(0.4, d) for m in ("recall@10", "recall@50", "ndcg@50")}}
    res = {"top_k": 100, "llm_k": 30, "n_boot": 10, "seed": 1, "tasks": {"deep": ["d"], "wide": ["w"]}, "excluded_is_none": ["x"],
           "first_stage_ceiling": {k: {"deep_any_gold": [0.5, 0.4, 0.6], "wide_recall": [0.7, 0.6, 0.8]} for k in ("@30", "@100")},
           "candidates": {"openscholar": cand("Base"), "new": cand("New", real)}, "pick": "new", "pick_contenders": ["new"],
           "not_run": br.NOT_RUN}
    md = br.render_md(res)
    assert "**real**" in md and "GPT-6-Luna" in md and "**New**" in md
