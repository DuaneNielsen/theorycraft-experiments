#!/usr/bin/env python3
"""TH-112 'lit_search.py cocite-ppr' tests (Q4-T8-BUILD-TH-112). Offline: no network, no embedding model."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lit_search as ls  # noqa: E402
from mechanisms import MechanismContext  # noqa: E402
from mechanisms import cocite_ppr as mech  # noqa: E402
from mechanisms import trace as mt  # noqa: E402


def rec(n: int, refs=(), title=None, abstract=None, arxiv=None) -> dict:
    out = {"id": f"https://openalex.org/W{n}", "display_name": title or f"Paper {n}", "publication_year": 2020 + n % 5,
           "referenced_works": [f"https://openalex.org/W{r}" for r in refs], "cited_by_count": n, "doi": None}
    if abstract:
        out["abstract_inverted_index"] = {w: [i] for i, w in enumerate(abstract.split())}
    if arxiv:
        out["ids"] = {"arxiv": f"https://arxiv.org/abs/{arxiv}"}
    return out


def W(n: int) -> str:
    return f"W{n}"


def test_framework_contract() -> None:
    assert mech.NAME == "cocite-ppr"
    assert mech.THEORY == "TH-112"
    assert mech.ARM == "th112_cocitation"
    p = argparse.ArgumentParser()
    mech.add_arguments(p)
    a = p.parse_args(["--anchors", "a,b,c"])
    assert a.anchors == "a,b,c" and a.top == mech.TOP_K


def test_wid_extracts_bare_ids() -> None:
    assert mech.wid("https://openalex.org/W123") == "W123"
    assert mech.wid("W9") == "W9"
    assert mech.wid(None) == "" and mech.wid("2301.00001") == ""


def test_coupling_and_cocitation_hand_computed() -> None:
    # anchors A1=1, A2=2. refs: A1 -> {10,11,12}, A2 -> {11,12,13}. Citers: p=20 cites A1+A2 and 10,11,99;
    # p=21 cites A2 and 11,99; p=22 cites A1 and 99.
    refs = {"1": {"10", "11", "12"}, "2": {"11", "12", "13"}, "10": {"11"}, "11": set(), "12": set(), "13": set(),
            "20": {"1", "2", "10", "11", "99"}, "21": {"2", "11", "99"}, "22": {"1", "99"}, "99": {"12", "13"}}
    coupling, cocite = mech.coupling_and_cocitation(refs, ["1", "2"], {"1": ["20", "22"], "2": ["20", "21"]})
    # coupling: refs shared with the OTHER anchors' references. node 99 shares {12,13} with A1+A2 refs -> 2.
    assert coupling["99"] == 2
    assert coupling["10"] == 1          # {11} is in A2's refs
    assert coupling["1"] == 2           # A1's {10,11,12} vs A2's {11,12,13} -> {11,12}
    assert coupling["20"] == 2          # its refs {10,11} are both in the anchors' reference lists
    # co-citation: distinct citers that cite the node while also citing an anchor other than the node.
    assert cocite["99"] == 3            # 20 (cites A1,A2), 21 (A2), 22 (A1)
    assert cocite["11"] == 2            # 20 and 21
    assert cocite["10"] == 1            # only 20
    assert cocite["1"] == 1             # 20 cites A1 and A2: A1 is co-cited with A2 once
    assert cocite["2"] == 1


def test_ppr_is_personalised_and_converges() -> None:
    import networkx as nx

    nodes = [str(i) for i in range(8)]
    edges = [(str(i), str(i + 1)) for i in range(7)]  # a path 0-1-...-7
    ppr, converged = mech.personalised_pagerank(edges, nodes, ["0"])
    assert converged is True
    assert abs(sum(ppr.values()) - 1.0) < 1e-6
    assert ppr["0"] > ppr["7"] and ppr["1"] > ppr["2"] > ppr["3"] > ppr["7"]  # mass decays with distance from the anchor
    ref = nx.pagerank(nx.path_graph(8), alpha=0.85, personalization={i: float(i == 0) for i in range(8)})
    for i in range(8):
        assert ppr[str(i)] == pytest.approx(ref[i], abs=1e-6)
    # a different anchor moves the mass
    ppr7, _ = mech.personalised_pagerank(edges, nodes, ["7"])
    assert ppr7["7"] > ppr7["0"]


def test_rrf_zero_scores_earn_nothing_and_ties_share_a_rank() -> None:
    comps = {"a": {"x": 3.0, "y": 3.0, "z": 0.0}, "b": {"x": 0.0, "y": 0.0, "z": 5.0}}
    fused = mech.rrf_fuse(comps, ["x", "y", "z"])
    assert fused["x"] == fused["y"] == pytest.approx(1 / 61)
    assert fused["z"] == pytest.approx(1 / 61)  # rank 1 in b only
    assert mech._competition_ranks({"p": 2.0, "q": 2.0, "r": 1.0, "s": 0.0}) == {"p": 1, "q": 1, "r": 3}


def fake_world():
    """Anchors 1,2,3. refs: 1->{10,11,12}, 2->{11,12,13}, 3->{12,14}. Citers: 20 cites 1,2; 21 cites 2; 22 cites 3."""
    anchors = [rec(1, [10, 11, 12], "Anchor one", "graph neural networks for molecules", arxiv="2301.00001"),
               rec(2, [11, 12, 13], "Anchor two", "message passing"),
               rec(3, [12, 14], "Anchor three", "molecule property prediction")]
    citers = {"W1": [rec(20, [1, 2, 10, 11, 50, 51])], "W2": [rec(20, [1, 2, 10, 11, 50, 51]), rec(21, [2, 11, 50, 52])],
              "W3": [rec(22, [3, 50, 14])]}
    world = {n: rec(n, [], f"Ref {n}", f"abstract of {n}") for n in (10, 11, 12, 13, 14, 50, 51, 52)}
    fetched: list[list[str]] = []

    def neighbours(ids):
        fetched.append(list(ids))
        return [world[int(i[1:])] for i in ids if int(i[1:]) in world]

    return anchors, citers, neighbours, fetched


def sim_fn(question, docs):
    # deterministic fake embedding: similarity = share of question words found in the doc
    qw = set(question.lower().split())
    return [len(qw & set(d.lower().replace(".", " ").split())) / max(1, len(qw)) for d in docs], 0.01


def test_compute_end_to_end_small_graph() -> None:
    anchors, citers, neighbours, fetched = fake_world()
    out = mech.compute(ls, anchors, [], "graph neural networks molecules", sim_fn, citers=citers,
                       neighbour_records=neighbours)
    rows = {r["openalex_id"]: r for r in out["ranked_full"]}
    c = out["counts"]
    assert c["anchors"] == 3 and c["ppr_converged"] is True
    assert c["graph_nodes"] == len(rows) == 3 + 5 + 3 + 1  # anchors + refs(10..14) + citers(20,21,22) + co-cited(50)
    assert sorted(set(sum(fetched, []))) == ["W10", "W11", "W12", "W13", "W14", "W50"]
    assert [r["rank"] for r in out["ranked_full"]] == list(range(1, len(rows) + 1))
    assert all(rows[w]["anchor"] for w in ("W1", "W2", "W3")) and not rows["W50"]["anchor"]
    assert rows["W50"]["cocitation"] == 3          # cited by 20, 21 (both cite anchors) and 22
    assert "W51" not in rows and "W52" not in rows  # cited by one citer only: not co-cited enough to enter
    assert rows["W11"]["cocitation"] == 2          # 20 and 21
    assert rows["W1"]["coupling"] == 2          # {11,12} shared with the other anchors' references
    assert c["cocitation_nonzero"] >= 1
    assert out["gpu_s"] == 0.01
    # the co-cited, coupled hub outranks a one-off paper with no signal
    assert rows["W50"]["rank"] < rows["W13"]["rank"]
    # determinism
    again = mech.compute(ls, anchors, [], "graph neural networks molecules", sim_fn, citers=citers,
                         neighbour_records=neighbours)
    assert [r["openalex_id"] for r in again["ranked_full"]] == [r["openalex_id"] for r in out["ranked_full"]]


def test_extras_enter_the_pool_without_personalising() -> None:
    anchors, citers, neighbours, _ = fake_world()
    extra = rec(77, [12], "Extra paper", "unrelated")
    out = mech.compute(ls, anchors[:1], [extra], "", None, citers={"W1": citers["W1"]}, neighbour_records=neighbours)
    rows = {r["openalex_id"]: r for r in out["ranked_full"]}
    assert "W77" in rows and rows["W77"]["anchor"] is False
    assert out["anchors"] == ["W1"] and out["extras"] == ["W77"]
    assert out["counts"]["similarity_used"] is False and out["gpu_s"] == 0.0


def test_no_question_means_no_similarity_component() -> None:
    anchors, citers, neighbours, _ = fake_world()
    out = mech.compute(ls, anchors, [], "", sim_fn, citers=citers, neighbour_records=neighbours)
    assert out["counts"]["similarity_used"] is False
    assert all(r["sim"] == 0.0 for r in out["ranked_full"])


def good_counts(**kw):
    c = {"anchors": 3, "graph_nodes": 250, "graph_exhausted": False, "ppr_converged": True, "cocitation_nonzero": 12}
    c.update(kw)
    return c


def trace_with(counts):
    return {"cmd": "cocite-ppr", "n": 1, "result": {"counts": counts}}


def test_structural_check_passes_and_names_each_missing_step(tmp_path: Path) -> None:
    assert mech.structural_check([trace_with(good_counts())], tmp_path) == []
    assert mech.structural_check([trace_with(good_counts(graph_nodes=40, graph_exhausted=True))], tmp_path) == []
    assert mech.structural_check([], tmp_path) == ["no cocite-ppr call"]
    miss = mech.structural_check([trace_with(good_counts(anchors=2))], tmp_path)
    assert len(miss) == 1 and "anchors" in miss[0]
    assert "graph_nodes" in mech.structural_check([trace_with(good_counts(graph_nodes=40))], tmp_path)[0]
    assert "converge" in mech.structural_check([trace_with(good_counts(ppr_converged=False))], tmp_path)[0]
    assert "co-citation" in mech.structural_check([trace_with(good_counts(cocitation_nonzero=0))], tmp_path)[0]
    # one passing call among failing ones is enough
    assert mech.structural_check([trace_with(good_counts(anchors=1)), trace_with(good_counts())], tmp_path) == []


def test_run_through_the_framework_writes_trace_and_sentinel(tmp_path: Path, monkeypatch) -> None:
    anchors, citers, neighbours, _ = fake_world()
    by_id = {"2301.00001": anchors[0], "W2": anchors[1], "W3": anchors[2]}
    monkeypatch.setattr(ls, "resolve_work", lambda ident: by_id.get(ident))
    monkeypatch.setattr(mech, "PACE_S", 0.0)
    cites = {f"filter=cites:W{i}": citers[f"W{i}"] for i in (1, 2, 3)}

    def fake_get(url, *a, **k):
        for key, res in cites.items():
            if key + "&" in url:
                return json.dumps({"results": res})
        ids = [x for x in url.split("filter=openalex:")[1].split("&")[0].replace("%7C", "|").split("|")]
        world = {int(w[1:]): rec(int(w[1:]), [], f"Ref {w}", f"abstract of {w}") for w in ids}
        return json.dumps({"results": list(world.values())})

    monkeypatch.setattr(ls, "_http_get", fake_get)
    monkeypatch.setattr(ls, "_cache_get", lambda url: None)
    ctx = MechanismContext(workdir=tmp_path, api=ls, question="graph neural networks molecules",
                           extra={"similarity_fn": sim_fn})
    args = argparse.Namespace(anchors="2301.00001,W2,W3,W404", also_score="", question="", top=5)
    result = mech.run(args, ctx)
    assert len(result["ranked"]) == 5 and len(result["ranked_ids"]) == result["counts"]["candidates"]
    assert result["counts"]["unresolved"] == 1 and result["inputs"]["unresolved"] == ["W404"]
    assert {"ppr", "coupling", "cocitation", "sim", "rrf", "anchor"} <= set(result["ranked"][0])

    # and through lit_search's own runner: sentinel around the output, trace on disk, check reads it back
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = ls.run_mechanism(mech, args, tmp_path)
    assert rc == 0
    lines = buf.getvalue().strip().splitlines()
    assert lines[0] == lines[-1] and lines[0].startswith("MECHANISM_OUTPUT ")
    traces = mt.load_traces(tmp_path, "cocite-ppr")
    assert len(traces) == 1 and traces[0]["result"]["counts"]["anchors"] == 3
    assert mech.structural_check(traces, tmp_path) == []  # 12 nodes, but the whole available graph, 3 anchors


def test_run_rejects_unresolvable_anchors(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ls, "resolve_work", lambda ident: None)
    ctx = MechanismContext(workdir=tmp_path, api=ls)
    with pytest.raises(ls.BadRequest):
        mech.run(argparse.Namespace(anchors="nope"), ctx)


def test_similarity_caches_doc_vectors_and_falls_back_to_cpu_on_oom(monkeypatch) -> None:
    import numpy as np

    from mechanisms import embed

    calls = {"docs": 0, "cpu": False}

    class FakeModel:
        max_seq_length = 0

        def __init__(self):
            self.oom_once = True

        def encode(self, texts, normalize_embeddings=True, batch_size=32):
            if texts[0].startswith("search_document: "):
                if self.oom_once:
                    self.oom_once = False
                    raise RuntimeError("CUDA out of memory. Tried to allocate 86 MiB")
                calls["docs"] += len(texts)
            return np.array([[1.0, 0.0] if "alpha" in t else [0.0, 1.0] for t in texts])

        def to(self, dev):
            calls["cpu"] = dev == "cpu"

    fake = FakeModel()
    monkeypatch.setattr(embed, "model", lambda: fake)
    monkeypatch.setattr(mech, "_DOC_VECS", {})
    import sys as _s
    import types as _t

    monkeypatch.setitem(_s.modules, "torch", _t.SimpleNamespace(cuda=_t.SimpleNamespace(empty_cache=lambda: None)))
    sims, secs = mech.similarity("alpha question", ["alpha doc", "beta doc", "alpha doc"])
    assert sims == [1.0, 0.0, 1.0] and calls["cpu"] is True and calls["docs"] == 2  # duplicate text encoded once
    assert fake.max_seq_length == mech.SIM_MAX_TOKENS
    mech.similarity("alpha question", ["alpha doc"])
    assert calls["docs"] == 2  # second call served from the doc-vector cache
    assert mech.similarity("q", []) == ([], 0.0)


def test_offline_citation_graph_of_a_fixed_world_matches_networkx_pagerank() -> None:
    """The graph the mechanism builds is the citation graph among its nodes: PPR on it equals networkx's own."""
    import networkx as nx

    anchors, citers, neighbours, _ = fake_world()
    out = mech.compute(ls, anchors, [], "", None, citers=citers, neighbour_records=neighbours)
    rows = {r["openalex_id"]: r for r in out["ranked_full"]}
    g = nx.Graph()
    for a in anchors:
        g.add_node(mech.wid(a["id"]))
    recs = {mech.wid(r["id"]): r for r in anchors + [c for v in citers.values() for c in v]}
    recs.update({f"W{n}": rec(n) for n in (10, 11, 12, 13, 14, 50, 51, 52)})
    recs = {n: r for n, r in recs.items() if n in rows}  # only the nodes the mechanism put in its graph
    for n, r in recs.items():
        g.add_node(n)
        for x in r.get("referenced_works") or []:
            if mech.wid(x) in recs:
                g.add_edge(n, mech.wid(x))
    ref = nx.pagerank(g, alpha=0.85, personalization={n: (1 / 3 if n in ("W1", "W2", "W3") else 0.0) for n in g}, max_iter=100, tol=1e-8)
    for n, v in ref.items():
        if n in rows:
            assert rows[n]["ppr"] == pytest.approx(v, abs=1e-7)
