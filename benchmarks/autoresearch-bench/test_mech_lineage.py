#!/usr/bin/env python3
"""TH-113 `lit_search.py lineage` tests (Q4-T8-BUILD-TH-113). Offline: a fake OpenAlex api, a fake similarity."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mechanisms import lineage as mech  # noqa: E402
import lit_search  # noqa: E402


def au(i, name=None):
    return {"author": {"id": f"https://openalex.org/A{i}", "display_name": name or f"Author {i}"},
            "institutions": [{"id": "https://openalex.org/I1", "display_name": "Uni One"}]}


def work(i, authors, date="2025-01-01", title=None, topic="T9"):
    return {"id": f"https://openalex.org/W{i}", "display_name": title or f"Paper {i}", "publication_year": int(date[:4]),
            "publication_date": date, "authorships": [au(a) for a in authors],
            "primary_topic": {"id": f"https://openalex.org/{topic}"}, "abstract_inverted_index": {"about": [0], "x": [1]}}


class FakeApi:
    """Serves author / institution work lists and the seed record; records every URL."""
    HTTP_STATS = {"openalex_calls": 0, "arxiv_calls": 0, "cache_hits": 0}
    _reconstruct_abstract = staticmethod(lit_search._reconstruct_abstract)
    _summarize_openalex_work = staticmethod(lit_search._summarize_openalex_work)

    def __init__(self):
        self.urls = []
        self.seed = work(100, [1, 2, 3, 4, 5, 6], title="Seed")

    def resolve_work(self, ident):
        return self.seed if ident == "seed" else None

    def _http_get(self, url):
        self.urls.append(url)
        if "author.id:A1" in url or "author.id:A2" in url:
            res = [work(200 + i, [1, 2, 7, 8, 9]) for i in range(3)] + [work(210, [1, 7, 8])]
        elif "author.id:" in url:
            res = [work(300 + len(self.urls), [7])]
        else:
            res = [work(400, [50])]
        return json.dumps({"results": res})

    def _cache_get(self, url):
        return None


def fake_sim(question, docs):
    # titles that contain "Paper 3" rank first
    return [1.0 if "Paper 3" in d else 0.1 for d in docs], 0.0


def ctx(api):
    return SimpleNamespace(api=api, question="what is it", workdir=Path("."), task_id="t")


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(mech, "MIN_INTERVAL_S", 0.0)
    monkeypatch.setattr(mech, "_similarity", fake_sim)


def test_framework_contract() -> None:
    assert mech.NAME == "lineage"
    assert mech.THEORY == "TH-113"
    p = argparse.ArgumentParser()
    mech.add_arguments(p)
    assert p.parse_args(["--seeds", "a,b"]).seeds == "a,b"


def test_seed_authors_first_two_and_last_two_by_id() -> None:
    got = mech.seed_authors(work(1, [1, 2, 3, 4, 5, 6]))
    assert [a["id"] for a in got] == ["A1", "A2", "A5", "A6"]
    assert [a["id"] for a in mech.seed_authors(work(1, [1, 2]))] == ["A1", "A2"]


def test_top_coauthors_by_cooccurrence_excludes_seed_authors() -> None:
    ws = [work(1, [1, 7, 8]), work(2, [1, 7, 9]), work(3, [1, 7]), work(4, [1, 8])]
    got = mech.top_coauthors(ws, exclude={"A1"}, k=2)
    assert [(c["id"], c["count"]) for c in got] == [("A7", 3), ("A8", 2)]


def test_seed_institutions_most_frequent_first() -> None:
    w = work(1, [1, 2])
    w["authorships"][1]["institutions"] = [{"id": "https://openalex.org/I2", "display_name": "Two"}]
    w["authorships"].append(au(3))
    assert [i["id"] for i in mech.seed_institutions(w)] == ["I1", "I2"]


def test_build_tree_expands_authors_coauthors_and_institution_newest_first() -> None:
    api = FakeApi()
    tree = mech.build_tree(api, ["seed"])
    c = tree["counts"]
    assert c["seeds_resolved"] == 1 and c["authors_resolved"] == 4
    assert c["author_fetches"] == 4
    assert c["coauthor_expansions"] == 3            # A7, A8, A9 co-occur with the seed authors
    assert c["institution_fetches"] == 1
    assert c["recency_sorted_fetches"] == 4 + c["coauthor_expansions"] + 1
    assert all("sort=publication_date:desc" in u for u in api.urls)
    assert any("institutions.id:I1" in u for u in api.urls)
    paths = {n["path"].split(" > ")[-1].split(" ")[0] for n in tree["nodes"].values()}
    assert {"author", "coauthor", "institution"} <= paths | {"seed"}
    assert tree["nodes"]["W100"]["depth"] == 0


def test_unresolved_seed_is_counted_not_fatal() -> None:
    api = FakeApi()
    tree = mech.build_tree(api, ["nope", "seed"])
    assert tree["counts"]["seeds_unresolved"] == 1 and tree["counts"]["seeds_resolved"] == 1


def test_run_ranks_by_similarity_and_prints_path() -> None:
    api = FakeApi()
    out = mech.run(argparse.Namespace(seeds="seed"), ctx(api))
    scores = [r["score"] for r in out["ranked"]]
    assert scores == sorted(scores, reverse=True)
    assert len(out["ranked"]) <= mech.PRINT_TOP
    assert "via seed" in out["display"]
    assert out["counts"]["pool"] >= 5


def test_run_rejects_bad_seed_lists() -> None:
    api = FakeApi()
    with pytest.raises(ValueError):
        mech.run(argparse.Namespace(seeds="a,b,c,d"), ctx(api))
    with pytest.raises(ValueError):
        mech.run(argparse.Namespace(seeds="nope"), ctx(api))


def test_rank_tree_full_list_when_top_is_none() -> None:
    api = FakeApi()
    tree = mech.build_tree(api, ["seed"])
    rows, _ = mech.rank_tree(api, tree, "q", top=None, similarity=fake_sim)
    assert len(rows) == len(tree["nodes"])


def test_structural_check_passes_a_real_trace_and_flags_a_thin_one(tmp_path: Path) -> None:
    api = FakeApi()
    good = {"result": mech.run(argparse.Namespace(seeds="seed"), ctx(api))}
    assert mech.structural_check([good], tmp_path) == []
    thin = {"result": {"counts": {"authors_resolved": 1, "coauthor_expansions": 0, "recency_sorted_fetches": 0},
                       "ranked": []}}
    missing = mech.structural_check([thin], tmp_path)
    assert len(missing) == 4
    assert mech.structural_check([], tmp_path)  # no trace at all is also missing steps
