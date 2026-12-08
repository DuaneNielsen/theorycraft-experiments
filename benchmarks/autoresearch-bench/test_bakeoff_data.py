#!/usr/bin/env python3
"""Tests for build_bakeoff_data.py: pool merge, gold injection, hard-negative selection, chunk ranking (tiny fixtures)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import build_bakeoff_data as bd  # noqa: E402
import eval_submission as ev  # noqa: E402


def P(title, aid="", doi="", oa="", abstract=""):
    return {"title": title, "arxiv_id": aid, "doi": doi, "openalex_id": oa, "abstract": abstract, "year": 2024}


def gold(title="", aid="", doi=""):
    _, gs = ev.extract_gt_papers({"answer": [title] if title else [], "arxiv_id": [aid] if aid else [], "doi": [doi] if doi else []})
    return gs[0]


# --- merge_pool ---------------------------------------------------------------------------------
def test_merge_dedupes_across_sources_and_keeps_every_source():
    pool = bd.merge_pool({
        "sonnet_seed": [P("Graph Networks for Chemistry", aid="2401.00001")],
        "snowball": [P("Graph networks for chemistry.", aid="2401.00001v2", oa="W1", abstract="abs one"),
                     P("Other paper", oa="W2")],
        "lineage": [P("Other Paper", oa="W2")],
    })
    assert len(pool) == 2
    first = next(p for p in pool if p["arxiv_id"] == "2401.00001")
    assert first["sources"] == ["sonnet_seed", "snowball"]
    assert first["openalex_id"] == "W1" and first["abstract"] == "abs one"  # filled from the later source
    assert next(p for p in pool if p["title"] == "Other paper")["sources"] == ["snowball", "lineage"]


def test_merge_matches_by_doi_when_titles_differ():
    pool = bd.merge_pool({"a": [P("A title", doi="10.1234/abc")], "b": [P("Totally different wording", doi="10.1234/ABC")]})
    assert len(pool) == 1


def test_merge_skips_empty_records():
    assert bd.merge_pool({"a": [{"title": "", "arxiv_id": "", "doi": "", "openalex_id": ""}]}) == []


# --- gold injection -----------------------------------------------------------------------------
def test_gold_already_in_pool_is_not_injected():
    pool = bd.merge_pool({"a": [P("The Right Paper", aid="2402.00002")]})
    calls = []
    out, inj = bd.inject_gold(pool, [gold("The Right Paper", "2402.00002")], lambda g: calls.append(g) or None)
    assert inj == [] and len(out) == 1 and calls == []


def test_missing_gold_is_injected_with_resolved_title_and_abstract():
    pool = bd.merge_pool({"a": [P("Some other paper", aid="2402.00009")]})
    resolver = lambda g: P("The Gold Paper", aid=g["arxiv_id"], oa="W9", abstract="gold abstract")  # noqa: E731
    out, inj = bd.inject_gold(pool, [gold("The Gold Paper", "2402.00002")], resolver)
    assert len(out) == 2 and len(inj) == 1
    added = out[-1]
    assert added["title"] == "The Gold Paper" and added["abstract"] == "gold abstract" and added["arxiv_id"] == "2402.00002"
    assert inj[0]["resolved"] is True
    assert bd.gold_in_pool(gold("The Gold Paper", "2402.00002"), out) == 1


def test_unresolvable_gold_still_enters_the_pool_with_its_own_ids():
    out, inj = bd.inject_gold([], [gold("Lost Paper", "2402.00003")], lambda g: None)
    assert len(out) == 1 and out[0]["arxiv_id"] == "2402.00003" and out[0]["title"] == "Lost Paper"  # title identity is then satisfied
    assert len(inj) == 1 and inj[0]["resolved"] is False


def test_misaligned_title_and_id_inject_both_papers():
    # benchmark quirk: answer[i] and arxiv_id[i] name different papers; the scorer accepts either, so both must be present
    pool = bd.merge_pool({"a": [P("Paper One", aid="2401.00001")]})
    g = gold("Paper Two", "2401.00001")  # id matches Paper One, title names Paper Two
    ids = bd.split_identities([g])
    assert len(ids) == 2 and ids[0]["title"] == "" and ids[1]["arxiv_id"] == ""
    resolver = lambda x: P("Paper Two", aid="2401.00002", abstract="two") if x["title"] else None  # noqa: E731
    out, inj = bd.inject_gold(pool, [g], resolver)
    assert [p["title"] for p in out] == ["Paper One", "Paper Two"] and len(inj) == 1


def test_injected_gold_is_not_revealed_by_position_or_flag():
    pool = [P(f"Paper {i}", oa=f"W{i}") for i in range(30)]
    out, _ = bd.inject_gold(pool, [gold("Gold X", "2403.00001")], lambda g: P("Gold X", aid="2403.00001", oa="W999"))
    a = bd.shuffled(out, "arb-deep-001")
    assert a == bd.shuffled(list(reversed(out)), "arb-deep-001")  # order independent of input order
    assert all("gold" not in " ".join(p.keys()).lower() for p in a)
    # inject_gold tags the row; build_pools moves the tags to the harness-only pool_sources.json
    assert any(p.get("sources") == ["added"] for p in out)


# --- hard negatives -----------------------------------------------------------------------------
def test_negatives_prefer_sonnet_submissions_by_votes_then_keyword_rank():
    g = gold("The Gold Paper", "2402.00002")
    runs = [[P("Wrong A", aid="2401.00011"), P("The Gold Paper", aid="2402.00002")],
            [P("Wrong B", aid="2401.00012")],
            [P("wrong b", aid="2401.00012"), P("Wrong C", aid="2401.00013")]]
    ranked = [P("The Gold Paper", aid="2402.00002"), P("Rank 1", aid="2401.00021"), P("Rank 2", aid="2401.00022"),
              P("Wrong A", aid="2401.00011")]
    negs = bd.select_hard_negatives([g], runs, ranked)
    assert [n["title"] for n in negs] == ["Wrong B", "Wrong A", "Wrong C", "Rank 1"]  # B has 2 votes; gold never chosen
    assert [n["negative_tier"] for n in negs] == ["sonnet_submitted"] * 3 + ["ranked_highly"]


def test_negatives_skip_ineligible_and_never_repeat():
    g = gold("The Gold Paper", "2402.00002")
    runs = [[P("No PDF", aid="")], [P("Has PDF", aid="2401.00031")]]
    ranked = [P("Has PDF", aid="2401.00031"), P("R1", aid="2401.00041"), P("R2", aid="2401.00042")]
    negs = bd.select_hard_negatives([g], runs, ranked, eligible=lambda p: bool(p["arxiv_id"]), n=3)
    assert [n["title"] for n in negs] == ["Has PDF", "R1", "R2"]


def test_negatives_fewer_than_n_when_candidates_run_out():
    negs = bd.select_hard_negatives([gold("G", "2402.00002")], [[P("Only", aid="2401.00051")]], [], n=4)
    assert len(negs) == 1


# --- chunk ranking ------------------------------------------------------------------------------
def test_top_chunks_orders_by_score_with_stable_ties():
    chunks = [{"name": f"c{i}", "text": f"t{i}"} for i in range(5)]
    scorer = lambda q, texts: [0.1, 0.9, 0.5, 0.9, 0.2]  # noqa: E731
    top = bd.top_chunks("q", chunks, k=3, scorer=scorer)
    assert [t["chunk"] for t in top] == ["c1", "c3", "c2"]
    assert [t["rank"] for t in top] == [1, 2, 3]
