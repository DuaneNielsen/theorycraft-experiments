"""TH-113: `lit_search.py lineage` (Q4_FAIR_DESIGN.md section 4): author / co-author / institution tree.

From 1-3 seed papers: resolve each seed's authors by OpenAlex author id (read off the work record, never a name
search), fetch each author's works newest first (publication_date:desc, up to 50), take the top co-authors by
co-occurrence and fetch their works (up to 30 each, newest first), add recent works from the seed's institutions
filtered to the seed's primary topic (up to 50), then rank the whole tree by nomic similarity to the question.
Every node keeps the path that reached it.

Faithfulness gap (stated limit of the test): advisor/student edges have no open data source for ML, so
co-authorship plus shared institution stands in for the lab tree.
"""
from __future__ import annotations

import argparse
import time
import urllib.parse
from collections import Counter
from pathlib import Path
from typing import Any

NAME = "lineage"
ARM = "th113_genealogy"
THEORY = "TH-113"
KEEP_LEGACY_RULE = False
RULE = "lineage with >= 2 resolved author ids, >= 3 co-author expansions and a recency-sorted fetch"
PROMPT = (
    "Run `python3 lit_search.py lineage --seeds <id,...>` on 1-3 seed papers from your searches (author / co-author / institution tree, newest first) and use its ranked output."
)

MAX_SEEDS = 3
AUTHORS_PER_SEED = 4        # first two and last two authors (the lab head is usually last)
AUTHOR_WORKS = 50
COAUTHORS_PER_SEED = 5
COAUTHOR_WORKS = 30
INSTITUTION_WORKS = 50
INSTITUTIONS_PER_SEED = 2
PRINT_TOP = 25
MIN_INTERVAL_S = 0.25       # <= 4 uncached OpenAlex requests per second per process (4 builders share the key)
RECENCY_SORT = "publication_date:desc"
SELECT = ("id,doi,display_name,title,publication_year,publication_date,ids,locations,authorships,"
          "abstract_inverted_index,cited_by_count,primary_topic")

_LAST_CALL = [0.0]


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--seeds", required=True, help="1-3 comma-separated seed paper ids")


def _short(oa_id: str) -> str:
    return str(oa_id or "").rsplit("/", 1)[-1]


def _get_json(api: Any, url: str) -> dict[str, Any]:
    """api._http_get (shared cache) + a politeness pause after every uncached OpenAlex request."""
    import json  # noqa: PLC0415

    before = api.HTTP_STATS["openalex_calls"]
    wait = _LAST_CALL[0] + MIN_INTERVAL_S - time.time()
    if wait > 0 and not _is_cached(api, url):
        time.sleep(wait)
    body = api._http_get(url)
    if api.HTTP_STATS["openalex_calls"] > before:
        _LAST_CALL[0] = time.time()
    return json.loads(body)


def _is_cached(api: Any, url: str) -> bool:
    try:
        return api._cache_get(url) is not None
    except Exception:
        return False


def seed_authors(work: dict[str, Any], limit: int = AUTHORS_PER_SEED) -> list[dict[str, str]]:
    """Authors of a work record with an OpenAlex author id: first two and last two, in order, deduplicated."""
    auths = [a for a in (work.get("authorships") or []) if (a.get("author") or {}).get("id")]
    if len(auths) > limit:
        half = limit // 2
        auths = auths[:half] + auths[-(limit - half):]
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for a in auths:
        aid = _short(a["author"]["id"])
        if aid in seen:
            continue
        seen.add(aid)
        out.append({"id": aid, "name": str(a["author"].get("display_name") or "")})
    return out


def top_coauthors(works: list[dict[str, Any]], exclude: set[str], k: int = COAUTHORS_PER_SEED) -> list[dict[str, Any]]:
    """Authors co-occurring most often across works, excluding `exclude` ids. Ties break by first appearance."""
    counts: Counter[str] = Counter()
    names: dict[str, str] = {}
    order: dict[str, int] = {}
    for w in works:
        for a in (w.get("authorships") or []):
            au = a.get("author") or {}
            aid = _short(au.get("id") or "")
            if not aid or aid in exclude:
                continue
            counts[aid] += 1
            names.setdefault(aid, str(au.get("display_name") or ""))
            order.setdefault(aid, len(order))
    ranked = sorted(counts, key=lambda x: (-counts[x], order[x]))
    return [{"id": a, "name": names[a], "count": counts[a]} for a in ranked[:k]]


def seed_institutions(work: dict[str, Any], k: int = INSTITUTIONS_PER_SEED) -> list[dict[str, str]]:
    counts: Counter[str] = Counter()
    names: dict[str, str] = {}
    order: dict[str, int] = {}
    for a in (work.get("authorships") or []):
        for inst in (a.get("institutions") or []):
            iid = _short(inst.get("id") or "")
            if iid:
                counts[iid] += 1
                names.setdefault(iid, str(inst.get("display_name") or ""))
                order.setdefault(iid, len(order))
    ranked = sorted(counts, key=lambda x: (-counts[x], order[x]))
    return [{"id": i, "name": names[i]} for i in ranked[:k]]


def _works_url(filt: str, per_page: int) -> str:
    q = urllib.parse.urlencode({"filter": filt, "sort": RECENCY_SORT, "per-page": per_page, "select": SELECT},
                               safe=":,|")
    return f"{OPENALEX}/works?{q}"


OPENALEX = "https://api.openalex.org"


def _results(api: Any, url: str) -> list[dict[str, Any]]:
    return list(_get_json(api, url).get("results") or [])


def build_tree(api: Any, seed_ids: list[str]) -> dict[str, Any]:
    """Expand the seeds into the lineage tree. Returns {"nodes": {oa_id: node}, "counts": {...}, "seeds": [...]}.

    A node is {"work": <openalex work>, "path": "<how it was reached>", "depth": int}."""
    nodes: dict[str, dict[str, Any]] = {}
    counts = {"seeds_resolved": 0, "seeds_unresolved": 0, "authors_resolved": 0, "author_fetches": 0,
              "coauthor_expansions": 0, "institution_fetches": 0, "recency_sorted_fetches": 0, "pool": 0}
    seeds_out: list[dict[str, Any]] = []

    def add(work: dict[str, Any], path: str, depth: int) -> None:
        wid = _short(work.get("id") or "")
        if wid and wid not in nodes:
            nodes[wid] = {"work": work, "path": path, "depth": depth}

    seed_authors_all: set[str] = set()
    resolved: list[dict[str, Any]] = []
    for sid in seed_ids[:MAX_SEEDS]:
        w = api.resolve_work(sid)
        if not w:
            counts["seeds_unresolved"] += 1
            continue
        counts["seeds_resolved"] += 1
        resolved.append(w)
        add(w, f"seed {sid}", 0)

    for w in resolved:
        wid = _short(w.get("id") or "")
        authors = seed_authors(w)
        counts["authors_resolved"] += len(authors)
        seed_authors_all.update(a["id"] for a in authors)
        seeds_out.append({"seed": wid, "authors": [a["id"] for a in authors]})
        author_works: list[dict[str, Any]] = []
        for a in authors:
            rows = _results(api, _works_url(f"author.id:{a['id']}", AUTHOR_WORKS))
            counts["author_fetches"] += 1
            counts["recency_sorted_fetches"] += 1
            author_works.extend(rows)
            for r in rows:
                add(r, f"seed {wid} > author {a['name'] or a['id']}", 1)
        for c in top_coauthors(author_works, exclude=set(seed_authors_all)):
            rows = _results(api, _works_url(f"author.id:{c['id']}", COAUTHOR_WORKS))
            counts["coauthor_expansions"] += 1
            counts["recency_sorted_fetches"] += 1
            for r in rows:
                add(r, f"seed {wid} > coauthor {c['name'] or c['id']} (x{c['count']})", 2)
        insts = seed_institutions(w)
        topic = _short((w.get("primary_topic") or {}).get("id") or "")
        if insts and topic:
            filt = f"institutions.id:{'|'.join(i['id'] for i in insts)},primary_topic.id:{topic}"
            rows = _results(api, _works_url(filt, INSTITUTION_WORKS))
            counts["institution_fetches"] += 1
            counts["recency_sorted_fetches"] += 1
            for r in rows:
                add(r, f"seed {wid} > institution {insts[0]['name'] or insts[0]['id']}", 2)
    counts["pool"] = len(nodes)
    return {"nodes": nodes, "counts": counts, "seeds": seeds_out}


def _similarity(question: str, docs: list[str]) -> tuple[list[float], float]:
    from mechanisms import embed  # noqa: PLC0415

    # The 24 GB GPU is shared with other tenants: on a CUDA OOM, shrink the batch and wait for memory.
    batch = 32
    for attempt in range(6):
        try:
            return embed.similarity(question, docs, batch_size=batch)
        except Exception as exc:  # torch.OutOfMemoryError (torch is imported lazily by embed)
            if "out of memory" not in str(exc).lower() or attempt == 5:
                raise
            import torch  # noqa: PLC0415

            torch.cuda.empty_cache()
            batch = max(2, batch // 2)
            time.sleep(15)
    raise RuntimeError("unreachable")


def rank_tree(api: Any, tree: dict[str, Any], question: str, top: int | None = PRINT_TOP,
              similarity: Any = None) -> tuple[list[dict[str, Any]], float]:
    """Rank the tree's nodes by similarity of title + abstract to the question. Returns (rows, gpu_s)."""
    items = list(tree["nodes"].items())
    docs = []
    for _, n in items:
        w = n["work"]
        title = str(w.get("display_name") or w.get("title") or "")
        abstract = api._reconstruct_abstract(w.get("abstract_inverted_index"))
        docs.append(f"{title}. {abstract}"[:2000])
    sims, gpu_s = (similarity or _similarity)(question, docs)
    rows = []
    for (wid, n), s in zip(items, sims):
        summ = api._summarize_openalex_work(n["work"], include_abstract=False)
        rows.append({"openalex_id": summ["openalex_id"], "arxiv_id": summ["arxiv_id"], "doi": summ["doi"],
                     "title": summ["title"], "year": summ["year"], "score": round(float(s), 4),
                     "path": n["path"], "depth": n["depth"]})
    rows.sort(key=lambda r: (-r["score"], r["openalex_id"]))
    return (rows if top is None else rows[:top]), gpu_s


def run(args: argparse.Namespace, ctx: Any) -> dict[str, Any]:
    seed_ids = [s.strip() for s in str(args.seeds).split(",") if s.strip()]
    if not seed_ids:
        raise ValueError("--seeds needs 1-3 paper ids")
    if len(seed_ids) > MAX_SEEDS:
        raise ValueError(f"--seeds takes at most {MAX_SEEDS} ids (got {len(seed_ids)})")
    question = ctx.question
    if not question:
        raise ValueError("no TASK.json question in the workspace to rank against")
    tree = build_tree(ctx.api, seed_ids)
    if not tree["nodes"]:
        raise ValueError("none of the seeds resolved in OpenAlex")
    ranked, gpu_s = rank_tree(ctx.api, tree, question)
    lines = [f"{NAME}: {tree['counts']['pool']} papers in the tree, top {len(ranked)} by similarity to the question"]
    for i, r in enumerate(ranked, 1):
        ident = r["arxiv_id"] or r["doi"] or r["openalex_id"]
        lines.append(f"{i:>2}. [{ident}] {r['title']} ({r['year']}) score={r['score']} via {r['path']}")
    return {"inputs": {"seeds": seed_ids, "question": question[:200]},
            "params": {"sort": RECENCY_SORT, "author_works": AUTHOR_WORKS, "coauthors": COAUTHORS_PER_SEED,
                       "coauthor_works": COAUTHOR_WORKS, "institution_works": INSTITUTION_WORKS},
            "counts": tree["counts"], "seed_authors": tree["seeds"], "ranked": ranked,
            "gpu_s": gpu_s, "display": "\n".join(lines)}


def structural_check(traces: list[dict[str, Any]], workdir: Path) -> list[str]:
    """Missing structural steps over this task's lineage traces (empty = ok)."""
    def total(key: str) -> int:
        return sum(int(((t.get("result") or {}).get("counts") or {}).get(key) or 0) for t in traces)

    missing = []
    if total("authors_resolved") < 2:
        missing.append("lineage resolved fewer than 2 author ids (use seeds that resolve in OpenAlex)")
    if total("coauthor_expansions") < 3:
        missing.append("lineage made fewer than 3 co-author expansions")
    if total("recency_sorted_fetches") < 1:
        missing.append("lineage made no recency-sorted fetch")
    if not any((t.get("result") or {}).get("ranked") for t in traces):
        missing.append("lineage printed no ranked output")
    return missing
