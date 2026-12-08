"""Unit tests of the tool canary's pure parts (no network, no Luna): set shape, gold-in-output parsing, gate evaluation."""
import json
import tool_canary as T


def test_sets_shape():
    sets = json.loads(T.SETS.read_text())["tasks"]
    assert len(sets) == 18
    for tid, rec in sets.items():
        ids = [T.aid_of(p) for p in rec["candidates"]]
        assert len(ids) == 12 and len(set(ids)) == 12 and all(ids), tid
        assert ids.count(rec["gold_arxiv"]) == 1, tid
        gold = next(p for p in rec["candidates"] if T.aid_of(p) == rec["gold_arxiv"])
        assert gold["abstract"], tid
        assert len(rec["pool"]) >= 100
        assert {p["cid"] for p in rec["candidates"]} <= {p["cid"] for p in rec["pool"]}


def test_printed_rank():
    out = "Reranked ...\n  1. [0.000] 2303.1 | Other (2020)\n 12. [0.000] 2303.13995 | LINe: Out-of-Distribution (2023)\n"
    assert T.printed_rank_rerank(out, ["2303.13995"], "LINe: Out-of-Distribution") == 12
    assert T.printed_rank_rerank(out, ["9999.99999"], "Not here at all") is None
    assert T.in_printed(out, ["2303.13995"], "x") and not T.in_printed(out, ["1.1"], "zzz zzz zzz zzz")


def _c(tool, **kw):
    return {"tool": tool, "task_id": "t", "ok": True, "over_bash_timeout": False, "over_120s": False, "cost_usd": 0.0, "wall_s": 1.0, **kw}


def test_gate_evaluation():
    calls = [_c("rerank", gold_shown=i < 17) for i in range(18)]
    calls += [_c("fulltext-rag", gold_pdf_fetched=True, gold_status="scored", gold_score=5.0, best_distractor_score=3.0) for _ in range(18)]
    ev = T.evaluate(calls, 18)
    assert ev["failed_gates"] == [] and ev["gates"]["rerank_gold_shown"]["value"] > 0.9
    calls[0]["gold_shown"] = False
    calls[1]["gold_shown"] = False
    assert T.evaluate(calls, 18)["failed_gates"] == ["rerank_gold_shown"]
    calls[20]["gold_status"] = "not_judged"
    assert "fulltext_gold_judged" in T.evaluate(calls, 18)["failed_gates"]
    calls[5]["over_bash_timeout"] = True
    assert "no_call_over_bash_timeout" in T.evaluate(calls, 18)["failed_gates"]


def test_incomplete_gate_not_failed():
    calls = [_c("rerank", gold_shown=True)] * 18 + [_c("fulltext-rag", gold_pdf_fetched=True, gold_status="scored", gold_score=1.0, best_distractor_score=2.0)]
    ev = T.evaluate(calls, 18)
    assert ev["gates"]["fulltext_gold_ge_best"]["passed"] is None and ev["failed_gates"] == []
