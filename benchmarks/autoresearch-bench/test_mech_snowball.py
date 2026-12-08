#!/usr/bin/env python3
"""TH-111 `lit_search.py snowball` tests (Q4-T8-BUILD-TH-111).

OpenAlex is replaced by a small synthetic citation graph served through lit_search._http_get, and the nomic
embedder by a word-overlap similarity, so the hop logic, ranking, trace and structural check run offline."""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lit_search  # noqa: E402
from mechanisms import MechanismContext, snowball as mech  # noqa: E402
from mechanisms import trace as mtrace  # noqa: E402

QUESTION = "alpha beta gamma retrieval"


def _work(wid: str, title: str, refs: list[str] | None = None, abstract: str = "") -> dict:
    inv: dict[str, list[int]] = {}
    for i, w in enumerate(abstract.split()):
        inv.setdefault(w, []).append(i)
    return {"id": f"https://openalex.org/{wid}", "display_name": title, "title": title, "publication_year": 2024,
            "doi": None, "ids": {"openalex": f"https://openalex.org/{wid}"}, "locations": [],
            "abstract_inverted_index": inv or None, "cited_by_count": 1,
            "referenced_works": [f"https://openalex.org/{r}" for r in (refs or [])]}


def build_graph() -> tuple[dict[str, dict], dict[str, list[str]]]:
    """Seeds W1, W2. 12 refs of W1 (W10..W21; W10 and W11 on topic), citer W30 of W1, ref W11 shared by W2,
    citer W31 of W2. Hop 2: W10 cites W40 (on topic); W11 is cited by W41; W40 cites nothing."""
    works: dict[str, dict] = {}
    cites: dict[str, list[str]] = {}
    works["W1"] = _work("W1", "seed one", [f"W{n}" for n in range(10, 22)], "alpha beta")
    works["W2"] = _work("W2", "seed two", ["W11", "W22"], "gamma")
    for n in range(10, 23):
        on = n in (10, 11)
        refs = ["W40"] if n == 10 else []
        works[f"W{n}"] = _work(f"W{n}", f"paper {n}", refs, "alpha beta gamma retrieval" if on else "unrelated cooking")
    works["W30"] = _work("W30", "citer of one", [], "alpha retrieval")
    works["W31"] = _work("W31", "citer of two", [], "off topic")
    works["W40"] = _work("W40", "deep ref", [], "alpha beta gamma retrieval")
    works["W41"] = _work("W41", "deep citer", [], "beta")
    cites["W1"] = ["W30"]
    cites["W2"] = ["W31"]
    cites["W11"] = ["W41"]
    return works, cites


@pytest.fixture()
def graph(monkeypatch: pytest.MonkeyPatch) -> dict:
    works, cites = build_graph()
    calls: list[str] = []

    def fake_get(url: str, timeout: float = 20.0, arxiv_max_queue_s: float = 0.0) -> str:
        calls.append(url)
        path = urllib.parse.urlparse(url)
        q = urllib.parse.unquote(url)
        m = re.search(r"/works/(W\d+)$", path.path)
        if m:
            return json.dumps(works[m.group(1)])
        m = re.search(r"filter=openalex:([^&]+)", q)
        if m:
            return json.dumps({"results": [works[i] for i in m.group(1).split("|") if i in works]})
        m = re.search(r"filter=cites:(W\d+)", q)
        if m:
            assert "sort=publication_date:desc" in q, "forward citations must be requested by date"
            return json.dumps({"results": [works[i] for i in cites.get(m.group(1), [])]})
        raise AssertionError(f"unexpected url {url}")

    def fake_embed(question: str, docs: list[str]) -> tuple[list[float], float]:
        qw = set(question.split())
        return [len(qw & set(d.lower().split())) / len(qw) for d in docs], 0.0

    monkeypatch.setattr(lit_search, "_http_get", fake_get)
    monkeypatch.setattr(mech, "REQUEST_GAP_S", 0.0)
    import mechanisms.embed as embed_mod
    monkeypatch.setattr(embed_mod, "similarity", fake_embed)
    return {"calls": calls, "works": works}


def _client() -> mech.Client:
    return mech.Client(lit_search, gap_s=0.0)


def test_framework_contract() -> None:
    assert mech.NAME == "snowball"
    assert mech.THEORY == "TH-111"
    p = argparse.ArgumentParser()
    mech.add_arguments(p)
    assert p.parse_args(["--seeds", "a,b"]).seeds == "a,b"


def test_two_hops_exclude_seeds_and_rank_by_similarity(graph: dict) -> None:
    client = _client()
    seeds = [client.resolve("W1"), client.resolve("W2")]
    res = mech.snowball(lit_search, seeds, QUESTION, client=client)
    ids = [r["openalex_id"] for r in res["ranked_full"]]
    assert "W1" not in ids and "W2" not in ids
    hops = {r["openalex_id"]: r["hop"] for r in res["ranked_full"]}
    assert hops["W10"] == 1 and hops["W30"] == 1 and hops["W31"] == 1
    assert hops["W40"] == 2 and hops["W41"] == 2
    scores = [r["score"] for r in res["ranked_full"]]
    assert scores == sorted(scores, reverse=True)
    # on-topic hop-1 and hop-2 papers lead the pool
    assert set(ids[:3]) == {"W10", "W11", "W40"}
    c = res["counts"]
    assert c["seeds"] == 2 and c["hop1_nodes"] == 15 and c["hop2_nodes"] == 2 and c["pool"] == 17


def test_hop2_frontier_is_the_top_ten_hop1_nodes(graph: dict) -> None:
    client = _client()
    seeds = [client.resolve("W1"), client.resolve("W2")]
    res = mech.snowball(lit_search, seeds, QUESTION, client=client)
    assert res["counts"]["hop2_expansions"] == 10          # 15 hop-1 nodes, capped at the top 10
    # W10 and W11 are on topic so they are in the frontier: their hop-2 neighbours were fetched
    fetched = " ".join(graph["calls"])
    assert "cites:W11" in fetched
    assert "W40" in [r["openalex_id"] for r in res["ranked_full"]]


def test_forward_citations_requested_newest_first(graph: dict) -> None:
    client = _client()
    mech.snowball(lit_search, [client.resolve("W1"), client.resolve("W2")], QUESTION, client=client)
    cite_calls = [u for u in graph["calls"] if "filter=cites:" in urllib.parse.unquote(u)]
    assert cite_calls and all("sort=publication_date:desc" in urllib.parse.unquote(u) for u in cite_calls)
    assert not any("sort=cited_by_count" in u for u in cite_calls)


def test_pinned_works_are_excluded_from_pool_and_scored(graph: dict) -> None:
    client = _client()
    seeds = [client.resolve("W1"), client.resolve("W2")]
    pinned = [graph["works"]["W10"]]
    res = mech.snowball(lit_search, seeds, QUESTION, client=client, pinned=pinned)
    assert "W10" not in [r["openalex_id"] for r in res["ranked_full"]]
    assert res["pinned_rows"][0]["openalex_id"] == "W10" and res["pinned_rows"][0]["hop"] == 0
    assert res["pinned_rows"][0]["score"] == 1.0


def test_resolve_seed_by_title_needs_a_near_exact_match(graph: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client()
    real = lit_search._http_get

    def with_search(url: str, *a, **k) -> str:
        if "search=" in url:
            return json.dumps({"results": [graph["works"]["W30"]]})
        return real(url, *a, **k)

    monkeypatch.setattr(lit_search, "_http_get", with_search)
    assert mech.resolve_seed(client, {"title": "Citer of one"})["id"].endswith("W30")
    assert mech.resolve_seed(client, {"title": "A different title"}) is None
    assert mech.resolve_seed(client, {"arxiv_id": "", "doi": "", "title": ""}) is None


def test_cli_runs_traces_and_passes_structural_check(graph: dict, tmp_path: Path,
                                                    monkeypatch: pytest.MonkeyPatch,
                                                    capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "TASK.json").write_text(json.dumps({"task_id": "t1", "question": QUESTION}))
    monkeypatch.chdir(tmp_path)
    args = argparse.Namespace(cmd="snowball", seeds="W1,W2")
    assert lit_search.run_mechanism(mech, args, workdir=tmp_path) == 0
    out = capsys.readouterr().out
    lines = out.strip().splitlines()
    assert lines[0] == lines[-1] and lines[0].startswith(mtrace.SENTINEL)
    body = json.loads("\n".join(lines[1:-1]))
    assert len(body["ranked"]) == 17 and body["ranked"][0]["openalex_id"] in {"W10", "W11", "W40"}
    traces = mtrace.load_traces(tmp_path, "snowball")
    assert len(traces) == 1 and traces[0]["result"]["counts"]["hop2_expansions"] == 10
    assert mech.structural_check(traces, tmp_path) == []


def test_run_rejects_a_single_seed_and_a_missing_question(graph: dict, tmp_path: Path) -> None:
    ctx = MechanismContext(workdir=tmp_path, api=lit_search, question=QUESTION)
    with pytest.raises(lit_search.BadRequest):
        mech.run(argparse.Namespace(seeds="W1"), ctx)
    with pytest.raises(lit_search.BadRequest):
        mech.run(argparse.Namespace(seeds="W1,W2,W10,W11,W30,W31"), ctx)
    with pytest.raises(lit_search.BadRequest):
        mech.run(argparse.Namespace(seeds="W1,W2"), MechanismContext(workdir=tmp_path, api=lit_search, question=""))


def _trace(seeds: int, hop1: int, exp: int, hop2: int) -> dict:
    return {"cmd": "snowball", "result": {"counts": {"seeds": seeds, "hop1_nodes": hop1, "hop2_expansions": exp,
                                                       "hop2_nodes": hop2}}}


def test_structural_check(tmp_path: Path) -> None:
    assert "no snowball call" in mech.structural_check([], tmp_path)[0]
    assert mech.structural_check([_trace(2, 40, 10, 100)], tmp_path) == []
    assert mech.structural_check([_trace(2, 5, 5, 3)], tmp_path) == []          # fewer than 8 hop-1 nodes: all expanded
    assert any("seeds" in m for m in mech.structural_check([_trace(1, 40, 10, 100)], tmp_path))
    assert any("hop-2 expansions" in m for m in mech.structural_check([_trace(3, 40, 4, 100)], tmp_path))
    assert any("pool is empty" in m for m in mech.structural_check([_trace(3, 40, 10, 0)], tmp_path))
    # one good call among bad ones is enough
    assert mech.structural_check([_trace(1, 40, 10, 100), _trace(3, 40, 10, 9)], tmp_path) == []
