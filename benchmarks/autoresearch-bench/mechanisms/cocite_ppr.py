"""TH-112: 'lit_search.py cocite-ppr' (Q4_FAIR_DESIGN.md section 4): bibliographic coupling + co-citation
personalised PageRank fused with semantic similarity.

Mechanism (classical bibliometrics: Kessler coupling, Small co-citation, PageRank with a personalisation vector):

  graph      anchors + their references + their citers (up to CITERS_PER_ANCHOR per anchor, most-cited first,
             fetched with select=referenced_works so the citers' own reference lists arrive in the same call)
             + co-cited papers (cited by >= 2 citers of the anchors, up to MAX_COCITED). Edges are the citations
             among those nodes, made symmetric.
  scores     per node: ppr (networkx.pagerank, alpha 0.85, personalisation uniform over the anchors),
             coupling (references shared with the other anchors' references), cocitation (citers of an anchor
             that also cite the node), sim (nomic-embed-text-v1.5 cosine to the question).
  ranking    reciprocal-rank fusion (k=60) of the four components. A node with a zero score in a component gets
             nothing from that component; remaining ties break on similarity, then OpenAlex id (deterministic).

Anchors are candidates too (flagged 'anchor'), so the tool can only reorder and add around what the caller
already has. --also-score adds more papers to the pool without making them anchors.

This module never reads benchmark gold or the verifier cache.
"""
from __future__ import annotations

import argparse
import json
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Sequence

NAME = "cocite-ppr"
ARM = "th112_cocitation"
THEORY = "TH-112"
KEEP_LEGACY_RULE = False
RULE = "cocite-ppr on >= 3 anchors, >= 200 graph nodes (or all available), PPR converged, non-zero co-citation"
PROMPT = (
    "Run 'python3 lit_search.py cocite-ppr --anchors <id,...>' on 3-5 anchor papers from your searches (co-citation / coupling personalised PageRank fused with similarity) and use its ranked output."
)

MAX_ANCHORS = 5
MIN_ANCHORS = 3  # structural-check floor (the CLI accepts 1..MAX_ANCHORS)
CITERS_PER_ANCHOR = 100
REFS_PER_ANCHOR = 100
MAX_COCITED = 100
MIN_COCITING = 2
TOP_K = 25
DEADLINE_S = 240.0  # whole-call deadline (Q4N2-02): papers the model could not score in time get no similarity credit
ALPHA = 0.85
PPR_MAX_ITER = 100
PPR_TOL = 1e-8
RRF_K = 60
MIN_GRAPH_NODES = 200
SELECT = "id,doi,display_name,publication_year,referenced_works,abstract_inverted_index,ids,locations,cited_by_count"
PACE_S = 0.22  # <= ~4.5 uncached requests/s; four builders share the OpenAlex key
COMPONENTS = ("ppr", "coupling", "cocitation", "sim")

_W_RE = re.compile(r"W\d+")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--anchors", required=True, help="3-5 comma-separated anchor ids (arXiv id, DOI or OpenAlex W id)")
    parser.add_argument("--also-score", default="", help="comma-separated extra paper ids scored in the pool, not used as anchors")
    parser.add_argument("--question", default="", help="question for the similarity component (default: TASK.json)")
    parser.add_argument("--top", type=int, default=TOP_K, help=f"rows printed (default {TOP_K})")


# ---------------------------------------------------------------------------------------------- helpers

def wid(x: Any) -> str:
    """Bare OpenAlex id (W123...) from a URL or id string; '' when there is none."""
    m = _W_RE.search(str(x or ""))
    return m.group(0) if m else ""


def _abstract(api: Any, rec: dict[str, Any]) -> str:
    return api._reconstruct_abstract(rec.get("abstract_inverted_index")) or ""


def _title(rec: dict[str, Any]) -> str:
    return str(rec.get("display_name") or rec.get("title") or "").strip()


def paper_row(api: Any, rec: dict[str, Any]) -> dict[str, Any]:
    doi = str(rec.get("doi") or "").replace("https://doi.org/", "").strip()
    return {"openalex_id": wid(rec.get("id")), "arxiv_id": api._extract_arxiv_from_work(rec), "doi": doi,
            "title": _title(rec), "year": rec.get("publication_year")}


def _get(api: Any, url: str) -> dict[str, Any]:
    """JSON GET through the shared cache; politely paced when the request is not already cached."""
    cached = api._cache_get(url) is not None
    data = json.loads(api._http_get(url))
    if not cached:
        time.sleep(PACE_S)
    return data


def _batch_records(api: Any, ids: Sequence[str], batch: int = 50) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    ids = list(ids)
    for i in range(0, len(ids), batch):
        chunk = ids[i:i + batch]
        url = (f"{api.OPENALEX_API}/works?filter=openalex:{urllib.parse.quote('|'.join(chunk))}"
               f"&per-page=100&select={SELECT}")
        out.extend(_get(api, url).get("results") or [])
    return out


def _citers(api: Any, anchor_wid: str, cap: int = CITERS_PER_ANCHOR) -> list[dict[str, Any]]:
    url = (f"{api.OPENALEX_API}/works?filter=cites:{anchor_wid}&sort=cited_by_count:desc"
           f"&per-page={cap}&select={SELECT}")
    return (_get(api, url).get("results") or [])[:cap]


def resolve_paper(api: Any, ident: str) -> dict[str, Any] | None:
    """Full OpenAlex record for an arXiv id, DOI or W id (None when OpenAlex has no such work)."""
    return api.resolve_work(ident)


# ---------------------------------------------------------------------------------------------- scoring core

def personalised_pagerank(edges: Sequence[tuple[str, str]], nodes: Sequence[str], anchors: Sequence[str],
                          alpha: float = ALPHA) -> tuple[dict[str, float], bool]:
    """networkx PageRank on the symmetrised citation graph, personalised uniformly on the anchors.
    Returns (scores, converged); converged is False when networkx hit PPR_MAX_ITER."""
    import networkx as nx

    g = nx.Graph()
    g.add_nodes_from(nodes)
    g.add_edges_from((a, b) for a, b in edges if a != b)
    pers = {n: (1.0 / len(anchors) if n in anchors else 0.0) for n in g.nodes}
    try:
        return nx.pagerank(g, alpha=alpha, personalization=pers, max_iter=PPR_MAX_ITER, tol=PPR_TOL), True
    except nx.PowerIterationFailedConvergence:
        return nx.pagerank(g, alpha=alpha, personalization=pers, max_iter=5000, tol=1e-6), False


def coupling_and_cocitation(refs: dict[str, set[str]], anchors: Sequence[str],
                            citers_of: dict[str, list[str]]) -> tuple[dict[str, int], dict[str, int]]:
    """coupling[c]  = |refs(c) & (union of the OTHER anchors' references)|;
    cocitation[c] = number of distinct citers of an anchor that cite c while also citing an anchor other
    than c. Both are 0 for nodes the data cannot speak for."""
    anchor_set = set(anchors)
    coupling: dict[str, int] = {}
    for c, rc in refs.items():
        others: set[str] = set()
        for a in anchor_set - {c}:
            others |= refs.get(a, set())
        coupling[c] = len(rc & others)
    cited_anchors: dict[str, set[str]] = {}
    for a, ps in citers_of.items():
        for p in ps:
            cited_anchors.setdefault(p, set()).add(a)
    cocitation: dict[str, int] = {}
    for p, as_ in cited_anchors.items():
        for r in refs.get(p, set()):
            if r == p:
                continue
            if as_ - {r}:
                cocitation[r] = cocitation.get(r, 0) + 1
    return coupling, cocitation


def _competition_ranks(values: dict[str, float]) -> dict[str, int]:
    """1-based competition ranks of the strictly positive values (equal values share the best rank)."""
    pos = sorted(((v, k) for k, v in values.items() if v > 0), key=lambda t: (-round(t[0], 12), t[1]))
    ranks: dict[str, int] = {}
    prev: float | None = None
    rank = 0
    for i, (v, k) in enumerate(pos, start=1):
        if prev is None or round(v, 12) != round(prev, 12):
            rank = i
            prev = v
        ranks[k] = rank
    return ranks


def rrf_fuse(components: dict[str, dict[str, float]], nodes: Sequence[str], rrf_k: int = RRF_K) -> dict[str, float]:
    fused = {n: 0.0 for n in nodes}
    for vals in components.values():
        for n, r in _competition_ranks(vals).items():
            if n in fused:
                fused[n] += 1.0 / (rrf_k + r)
    return fused


def compute(api: Any, anchors: list[dict[str, Any]], extras: list[dict[str, Any]], question: str,
            similarity: Callable[[str, list[str]], tuple[list[float], float]] | None,
            citers: dict[str, list[dict[str, Any]]] | None = None,
            neighbour_records: Callable[[list[str]], list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """The whole mechanism over resolved anchor/extra OpenAlex records. citers (anchor W id -> citer records)
    and neighbour_records (W ids -> records) are fetched through api when not given."""
    anchor_ids = [wid(a.get("id")) for a in anchors]
    extra_ids = [wid(e.get("id")) for e in extras if wid(e.get("id")) not in anchor_ids]
    recs: dict[str, dict[str, Any]] = {wid(r.get("id")): r for r in list(extras) + list(anchors)}
    fetch = neighbour_records or (lambda ids: _batch_records(api, ids))

    # citers of each anchor (their reference lists arrive with them)
    citers_by_anchor: dict[str, list[dict[str, Any]]] = {}
    for a in anchor_ids:
        citers_by_anchor[a] = citers[a] if citers is not None and a in citers else _citers(api, a)
    citers_of: dict[str, list[str]] = {a: [wid(c.get("id")) for c in cs if wid(c.get("id"))]
                                      for a, cs in citers_by_anchor.items()}
    citers_exhausted = all(len(cs) < CITERS_PER_ANCHOR for cs in citers_by_anchor.values())
    for cs in citers_by_anchor.values():
        for c in cs:
            if wid(c.get("id")):
                recs.setdefault(wid(c["id"]), c)

    # references of the anchors
    ref_ids: list[str] = []
    refs_exhausted = True
    for a in anchor_ids:
        rs = [wid(r) for r in (recs[a].get("referenced_works") or []) if wid(r)]
        if len(rs) > REFS_PER_ANCHOR:
            refs_exhausted = False
        ref_ids.extend(rs[:REFS_PER_ANCHOR])
    need = [r for r in dict.fromkeys(ref_ids) if r not in recs]
    for r in fetch(need):
        recs.setdefault(wid(r.get("id")), r)

    # co-cited papers: cited by >= MIN_COCITING citers of the anchors
    count: dict[str, int] = {}
    seen_citers: set[str] = set()
    for cs in citers_by_anchor.values():
        for c in cs:
            if wid(c.get("id")) in seen_citers:  # a paper citing two anchors counts once
                continue
            seen_citers.add(wid(c.get("id")))
            for r in set(wid(x) for x in (c.get("referenced_works") or [])):
                if r:
                    count[r] = count.get(r, 0) + 1
    cocited = [r for r, n in sorted(count.items(), key=lambda t: (-t[1], t[0]))
               if n >= MIN_COCITING and r not in recs][:MAX_COCITED]
    for r in fetch(cocited):
        recs.setdefault(wid(r.get("id")), r)

    nodes = sorted(recs)
    node_set = set(nodes)
    refs = {n: {wid(x) for x in (recs[n].get("referenced_works") or []) if wid(x)} for n in nodes}
    edges = sorted({(n, r) for n in nodes for r in refs[n] if r in node_set})

    ppr, converged = personalised_pagerank(edges, nodes, anchor_ids)
    coupling, cocitation = coupling_and_cocitation(refs, anchor_ids, citers_of)
    for n in nodes:
        coupling.setdefault(n, 0)
        cocitation.setdefault(n, 0)

    gpu_s = 0.0
    if question and similarity is not None:
        docs = [(_title(recs[n]) + ". " + _abstract(api, recs[n])[:1200]).strip() for n in nodes]
        sims_l, gpu_s = similarity(question, docs)
        sim = dict(zip(nodes, sims_l))
        sim_used = True
    else:
        sim = {n: 0.0 for n in nodes}
        sim_used = False

    comps = {"ppr": ppr, "coupling": {n: float(v) for n, v in coupling.items()},
             "cocitation": {n: float(v) for n, v in cocitation.items()}}
    if sim_used:
        comps["sim"] = sim  # only positive similarity earns rank credit, as for the other components
    fused = rrf_fuse(comps, nodes)
    order = sorted(nodes, key=lambda n: (-round(fused[n], 12), -sim[n], n))
    ranked_full = []
    for i, n in enumerate(order, start=1):
        row = paper_row(api, recs[n])
        row.update({"rank": i, "anchor": n in anchor_ids, "ppr": round(ppr[n], 8), "coupling": coupling[n],
                    "cocitation": cocitation[n], "sim": round(sim[n], 4), "rrf": round(fused[n], 8)})
        ranked_full.append(row)
    return {
        "anchors": anchor_ids, "extras": extra_ids, "ranked_full": ranked_full, "gpu_s": gpu_s,
        "counts": {
            "anchors": len(anchor_ids), "graph_nodes": len(nodes), "graph_edges": len(edges),
            "citers": sum(len(v) for v in citers_of.values()), "references": len(set(ref_ids)),
            "cocited_added": len(cocited), "ppr_converged": converged, "ppr_max_iter": PPR_MAX_ITER,
            "cocitation_nonzero": sum(1 for n in nodes if cocitation[n] > 0),
            "coupling_nonzero": sum(1 for n in nodes if coupling[n] > 0),
            "graph_exhausted": bool(citers_exhausted and refs_exhausted), "similarity_used": sim_used,
        },
    }


# ---------------------------------------------------------------------------------------------- framework hooks

def _split(s: str) -> list[str]:
    return [x.strip() for x in str(s or "").split(",") if x.strip()]


_DOC_VECS: dict[str, Any] = {}
SIM_MAX_TOKENS = 512


def similarity(question: str, docs: list[str], batch_size: int = 16) -> tuple[list[float], float]:
    """Cosine similarity of each doc to the question with the shared nomic model (same prefixes as
    embed.similarity), plus encode seconds. Docs are truncated to SIM_MAX_TOKENS tokens, their vectors are
    cached per process (neighbourhoods overlap between calls), and a CUDA out-of-memory (the GPU is shared)
    moves the model to the CPU and retries."""
    import numpy as np

    from mechanisms import embed  # lazy: needs the benchmark venv

    if not docs:
        return [], 0.0
    if embed.version() == "v2":  # Haiku listwise scoring, no embedder
        return embed.similarity(question, docs)
    m = embed.model()
    m.max_seq_length = SIM_MAX_TOKENS
    t0 = time.time()
    todo = [d for d in dict.fromkeys(docs) if d not in _DOC_VECS]
    for attempt in (0, 1):
        try:
            q = m.encode(["search_query: " + question], normalize_embeddings=True)
            if todo:
                vecs = m.encode(["search_document: " + (d or "") for d in todo], normalize_embeddings=True,
                                batch_size=batch_size)
                _DOC_VECS.update(zip(todo, vecs))
            break
        except Exception as exc:  # torch.OutOfMemoryError is a RuntimeError subclass
            if attempt or "out of memory" not in str(exc).lower():
                raise
            import torch

            torch.cuda.empty_cache()
            m.to("cpu")
    return [float(np.dot(_DOC_VECS[d], q[0])) for d in docs], round(time.time() - t0, 3)


def _similarity_fn(ctx: Any) -> Callable[[str, list[str]], tuple[list[float], float]]:
    fn = (getattr(ctx, "extra", None) or {}).get("similarity_fn")
    return fn if fn else similarity


def run(args: argparse.Namespace, ctx: Any) -> dict[str, Any]:
    api = ctx.api
    ids = _split(args.anchors)[:MAX_ANCHORS]
    if not ids:
        raise api.BadRequest("cocite-ppr needs at least one anchor id")
    anchors, unresolved = [], []
    for i in ids:
        rec = resolve_paper(api, i)
        if rec and wid(rec.get("id")):
            anchors.append(rec)
        else:
            unresolved.append(i)
    if not anchors:
        raise api.BadRequest(f"none of the anchors resolved in OpenAlex: {ids}")
    extras = []
    for i in _split(getattr(args, "also_score", "")):
        rec = resolve_paper(api, i)
        if rec and wid(rec.get("id")):
            extras.append(rec)
        else:
            unresolved.append(i)
    question = getattr(args, "question", "") or ctx.question
    from mechanisms import llm as _llm  # noqa: PLC0415

    with _llm.record_time_limited() as late:  # deadline (Q4N2-02): texts the model had no time to score
        out = compute(api, anchors, extras, question, _similarity_fn(ctx) if question else None)
    top = max(1, int(getattr(args, "top", TOP_K) or TOP_K))
    n_late = min(len(late), len(out["ranked_full"]))  # distinct paper texts left unscored for time
    counts = dict(out["counts"], unresolved=len(unresolved), candidates=len(out["ranked_full"]), sim_unscored_time=n_late)
    n = len(out["ranked_full"])
    note = (f"{n} candidates in the co-citation graph, every one scored; showing the top {min(top, n)} of {n}." if not n_late else
            f"{n} candidates in the co-citation graph; the model scored the similarity of {n - n_late}, and {n_late} were NOT "
            f"scored because the call reached its {DEADLINE_S:g} s time limit (not judged: time limit; they get no similarity "
            f"credit, only their citation-graph ranks); showing the top {min(top, n)} of {n}.")
    return {
        "note": note,
        "inputs": {"anchors": ids, "also_score": _split(getattr(args, "also_score", "")), "question": question,
                   "unresolved": unresolved},
        "params": {"alpha": ALPHA, "citers_per_anchor": CITERS_PER_ANCHOR, "max_cocited": MAX_COCITED,
                   "rrf_k": RRF_K, "fusion": list(COMPONENTS), "top": top},
        "counts": counts,
        "ranked": out["ranked_full"][:top],
        "ranked_ids": [r["openalex_id"] for r in out["ranked_full"]],
        "gpu_s": out["gpu_s"],
    }


def structural_check(traces: list[dict[str, Any]], workdir: Path) -> list[str]:
    """Missing structural steps. One cocite-ppr trace must satisfy all of: >= MIN_ANCHORS anchors,
    >= MIN_GRAPH_NODES graph nodes (or the whole available graph), PPR converged, non-zero co-citation."""
    calls = [t for t in traces if t.get("cmd", NAME) == NAME]
    if not calls:
        return ["no cocite-ppr call"]
    best: list[str] | None = None
    for t in calls:
        c = ((t.get("result") or {}).get("counts")) or {}
        miss = []
        if int(c.get("anchors") or 0) < MIN_ANCHORS:
            miss.append(f"anchors {c.get('anchors', 0)} < {MIN_ANCHORS}")
        if int(c.get("graph_nodes") or 0) < MIN_GRAPH_NODES and not c.get("graph_exhausted"):
            miss.append(f"graph_nodes {c.get('graph_nodes', 0)} < {MIN_GRAPH_NODES} and not the whole available graph")
        if not c.get("ppr_converged"):
            miss.append("PPR did not converge")
        if int(c.get("cocitation_nonzero") or 0) < 1:
            miss.append("no candidate with non-zero co-citation")
        if not miss:
            return []
        if best is None or len(miss) < len(best):
            best = miss
    return best or ["no cocite-ppr call"]
