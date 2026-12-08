"""TH-111: `lit_search.py snowball` (Q4_FAIR_DESIGN.md section 4): 2-hop citation snowball with relevance ranking,
after Sahu et al. (arXiv 2605.29234) with the LLM reranker replaced by relevance scoring (GPT-6-Luna listwise under
Q4_MECH_MODELS=v2, nomic-embed-text-v1.5 under v1). Under v2 each hop's model budget (HOP1_CALLS / HOP2_CALLS calls of
llm.BUDGET_ITEMS_PER_CALL papers) caps how many pool papers the model scores; the rest are ranked below every scored
paper by word overlap alone. The output says how many were scored and skipped, and the trace keeps the full pool order
(ranked_ids, unjudged_ids) so the canary can find the gold anywhere in the pool (Q4SR3-02).

  Hop 1: references plus forward citations (newest first) of each seed, up to 50 each.
  Embed title + abstract of every hop-1 node, score by cosine similarity to the task question, keep the top 10
  as the hop-2 frontier.
  Hop 2: references plus citations of those 10, up to 50 each.
  Pool = hop 1 + hop 2 minus the seeds, ranked by similarity; the top 25 are printed.

Hops and widths are constants, so an agent cannot run a shallower version. About 3 OpenAlex calls per seed plus 2
per frontier node; every response goes through lit_search's shared cache.
"""
from __future__ import annotations

import argparse
import json
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable

NAME = "snowball"
ARM = "th111_snowball"
THEORY = "TH-111"
KEEP_LEGACY_RULE = False
RULE = "snowball on >= 2 seeds with >= 8 hop-2 expansions (or every hop-1 node) and a non-empty hop-2 pool"
PROMPT = (
    "Run `python3 lit_search.py snowball --seeds <id,...>` on 2-5 seed papers from your searches (2-hop citation expansion ranked against the question) and use its ranked output."
)

MIN_SEEDS = 2
MAX_SEEDS = 5
HOP1_WIDTH = 50        # references and forward citations kept per seed
HOP2_FRONTIER = 10     # hop-1 nodes (by similarity) expanded in hop 2
HOP2_WIDTH = 50        # references and forward citations kept per frontier node
TOP_PRINT = 25
DEADLINE_S = 240.0     # whole-call deadline (Q4N2-02): 3 calls fit a 1200 s session, far inside the 600 s Bash limit
HOP2_RESERVE_S = 90.0  # stop fetching hop-2 neighbours when less than this is left, so hop 2 can still be scored
TOP_TIE_WARN = 0.5     # WARNING when more than this share of the scored pool ties at the top score (as rerank)
HOP1_CALLS = 2         # v2: model calls to score hop 1 ...
HOP2_CALLS = 3         # ... and hop 2, so one snowball call makes at most 5
BATCH = 50             # OpenAlex ids per filter request
REQUEST_GAP_S = 0.25   # pause after each uncached OpenAlex call (<= 4 req/s; the key is shared)
MIN_HOP2_EXPANSIONS = 8
ABSTRACT_CHARS = 1200
SELECT = ("id,doi,display_name,title,publication_year,ids,locations,abstract_inverted_index,"
          "referenced_works,cited_by_count")

Embedder = Callable[[str, list[str]], "tuple[list[float], float]"]


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--seeds", required=True, help="2-5 comma-separated seed ids (arXiv id, DOI or OpenAlex W-id)")


def _wid(work: dict[str, Any]) -> str:
    return str(work.get("id") or "").rsplit("/", 1)[-1]


def _doc(api: Any, work: dict[str, Any]) -> str:
    title = str(work.get("display_name") or work.get("title") or "").strip()
    abstract = api._reconstruct_abstract(work.get("abstract_inverted_index"))[:ABSTRACT_CHARS]
    return f"{title}. {abstract}".strip()


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


class Client:
    """OpenAlex reads through lit_search's cached _http_get, paced after every uncached call."""

    def __init__(self, api: Any, gap_s: float = REQUEST_GAP_S) -> None:
        self.api = api
        self.gap_s = gap_s

    def _paced(self, fn: Callable[[], Any]) -> Any:
        before = self.api.HTTP_STATS["openalex_calls"]
        try:
            return fn()
        finally:
            if self.api.HTTP_STATS["openalex_calls"] > before and self.gap_s > 0:
                time.sleep(self.gap_s)

    def json(self, url: str) -> dict[str, Any]:
        return json.loads(self._paced(lambda: self.api._http_get(url)))

    def resolve(self, ident: str) -> dict[str, Any] | None:
        return self._paced(lambda: self.api.resolve_work(ident))

    def works_by_ids(self, ids: list[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for i in range(0, len(ids), BATCH):
            chunk = ids[i:i + BATCH]
            url = (f"{self.api.OPENALEX_API}/works?filter=openalex:{urllib.parse.quote('|'.join(chunk))}"
                   f"&per-page={len(chunk)}&select={SELECT}")
            out.extend(self.json(url).get("results") or [])
        return out

    def references(self, work: dict[str, Any], width: int) -> list[dict[str, Any]]:
        ids = [r.rsplit("/", 1)[-1] for r in (work.get("referenced_works") or [])[:width]]
        return self.works_by_ids(ids) if ids else []

    def citers(self, work: dict[str, Any], width: int) -> list[dict[str, Any]]:
        """Forward citations, newest first (not by cited_by_count)."""
        url = (f"{self.api.OPENALEX_API}/works?filter=cites:{_wid(work)}&sort=publication_date:desc"
               f"&per-page={width}&select={SELECT}")
        return self.json(url).get("results") or []


def resolve_seed(client: Client, paper: dict[str, Any] | str) -> dict[str, Any] | None:
    """An OpenAlex work for a seed given as an id string or a {arxiv_id, doi, openalex_id, title} dict.
    Falls back to a title search accepted only on a near-exact title match."""
    if isinstance(paper, str):
        return client.resolve(paper)
    for key in ("openalex_id", "arxiv_id", "doi"):
        val = str(paper.get(key) or "").strip()
        if val:
            w = client.resolve(val)
            if w:
                return w
    title = str(paper.get("title") or "").strip()
    if title:
        url = (f"{client.api.OPENALEX_API}/works?search={urllib.parse.quote(title)}&per-page=3&select={SELECT}")
        for w in client.json(url).get("results") or []:
            if _norm_title(str(w.get("display_name") or "")) == _norm_title(title):
                return w
    return None


def _row(api: Any, work: dict[str, Any], hop: int, score: float) -> dict[str, Any]:
    s = api._summarize_openalex_work(work, include_abstract=False)
    return {"openalex_id": s["openalex_id"], "arxiv_id": s["arxiv_id"], "doi": s["doi"], "title": s["title"],
            "year": s["year"], "hop": hop, "score": round(float(score), 4)}


def _embedder_id() -> str:
    from mechanisms import embed  # noqa: PLC0415

    return embed.model_id()


def snowball(api: Any, seeds: list[dict[str, Any]], question: str, *, embed: Embedder | None = None,
             client: Client | None = None, pinned: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Run the 2-hop snowball from resolved seed works. Returns the trace pieces plus the FULL ranked pool.

    pinned: extra works (e.g. the agent's own answer beyond the seeds) that are excluded from the pool like the
    seeds; their similarity to the question comes back as "pinned_rows" (hop 0)."""
    if embed is None:
        from mechanisms import embed as _embed  # noqa: PLC0415
        embed = _embed.similarity
    client = client or Client(api)
    gpu_s = 0.0
    seed_ids = {_wid(s) for s in seeds}
    excluded = set(seed_ids) | {_wid(p) for p in (pinned or [])}

    nodes: dict[str, dict[str, Any]] = {}   # openalex id -> {"work", "hop"}

    def add(works: list[dict[str, Any]], hop: int) -> list[str]:
        new: list[str] = []
        for w in works:
            wid = _wid(w)
            if wid and wid not in excluded and wid not in nodes:
                nodes[wid] = {"work": w, "hop": hop}
                new.append(wid)
        return new

    for s in seeds:
        add(client.references(s, HOP1_WIDTH), 1)
        add(client.citers(s, HOP1_WIDTH), 1)
    hop1 = list(nodes)

    scores: dict[str, float] = {}
    overlap: dict[str, float] = {}  # word overlap of each pool paper with the question: the tie-break (Q4N2-01)

    unjudged: set[str] = set()   # pool ids the model never scored (budget prefilter), ranked by word overlap only
    timed_out: set[str] = set()  # ... of those, the ones left unscored because the call's deadline ran out (Q4N2-02)

    def score(ids: list[str], max_calls: int) -> None:
        nonlocal gpu_s
        if not ids:
            return
        from mechanisms import llm as _llm  # noqa: PLC0415

        _llm.progress(f"snowball: scoring {len(ids)} candidates")
        docs = [_doc(api, nodes[i]["work"]) for i in ids]
        with _llm.call_budget(max_calls), _llm.record_unjudged() as skipped, _llm.record_time_limited() as late:
            sims, secs = embed(question, docs)  # v2: at most 5 model calls in total
        gpu_s += secs
        scores.update(zip(ids, sims))
        unjudged.update(i for i, d in zip(ids, docs) if d in skipped)
        timed_out.update(i for i, d in zip(ids, docs) if d in late)
        overlap.update((i, _llm.lexical_overlap(question, d)) for i, d in zip(ids, docs))

    from mechanisms import llm as _llm0  # noqa: PLC0415

    _llm0.progress(f"snowball: hop 1 has {len(hop1)} papers from {len(seeds)} seeds")
    score(hop1, HOP1_CALLS)
    frontier = sorted(hop1, key=lambda i: (-scores[i], i))[:HOP2_FRONTIER]
    hop2_new: list[str] = []
    expanded = 0
    for fid in frontier:
        left = _llm0.remaining()
        if left is not None and left < HOP2_RESERVE_S:  # deadline (Q4N2-02): keep the time to score what was fetched
            _llm0.progress(f"snowball: {left:.0f}s left of the call's deadline; hop 2 stops after {expanded} expansions")
            break
        expanded += 1
        w = nodes[fid]["work"]
        hop2_new += add(client.references(w, HOP2_WIDTH), 2)
        hop2_new += add(client.citers(w, HOP2_WIDTH), 2)
    _llm0.progress(f"snowball: hop 2 added {len(hop2_new)} papers")
    score(hop2_new, HOP2_CALLS)

    # Q4N2-01: the model's 0-10 scores tie in long runs; ties are ordered by word overlap with the question (as rerank),
    # then OpenAlex id, never by id alone. tie_key drops the tiny incoming-order offset embed.similarity adds under v2.
    ranked_ids = sorted(nodes, key=lambda i: (i in unjudged, -tie_key(scores[i]), -overlap.get(i, 0.0), i))
    ranked = [_row(api, nodes[i]["work"], nodes[i]["hop"], scores[i]) for i in ranked_ids]
    scored_keys = [tie_key(scores[i]) for i in ranked_ids if i not in unjudged]

    pin_rows: list[dict[str, Any]] = []
    if pinned:
        sims, secs = embed(question, [_doc(api, w) for w in pinned])
        gpu_s += secs
        pin_rows = [_row(api, w, 0, s) for w, s in zip(pinned, sims)]

    return {
        "seed_ids": sorted(seed_ids),
        "counts": {"seeds": len(seeds), "hop1_nodes": len(hop1), "hop2_expansions": expanded,
                   "hop2_nodes": len(hop2_new), "pool": len(nodes), "pool_scored": len(nodes) - len(unjudged),
                   "pool_unscored": len(unjudged),
                   "hop1_unscored": sum(1 for i in hop1 if i in unjudged),
                   "hop2_unscored": sum(1 for i in hop2_new if i in unjudged),
                   "pool_unscored_time": len(timed_out), "hop2_frontier_planned": len(frontier),
                   "top_tie_fraction": round(top_tie_fraction(scored_keys), 3),
                   "cut_tie": cut_tie(scored_keys, TOP_PRINT)},
        "ranked_full": ranked,
        "ranked_ids": ranked_ids,
        "unjudged_ids": sorted(unjudged),
        "time_limited_ids": sorted(timed_out),
        "pinned_rows": pin_rows,
        "gpu_s": round(gpu_s, 3),
    }


def run(args: argparse.Namespace, ctx: Any) -> dict[str, Any]:
    api = ctx.api
    ids = [x.strip() for x in str(args.seeds).split(",") if x.strip()]
    if not MIN_SEEDS <= len(ids) <= MAX_SEEDS:
        raise api.BadRequest(f"snowball takes {MIN_SEEDS}-{MAX_SEEDS} seeds, got {len(ids)}")
    if not (ctx.question or "").strip():
        raise api.BadRequest("snowball ranks against TASK.json 'question', which is missing or empty here")
    client = Client(api)
    seeds: list[dict[str, Any]] = []
    unresolved: list[str] = []
    for ident in ids:
        w = resolve_seed(client, ident)
        if w and _wid(w) not in {_wid(s) for s in seeds}:
            seeds.append(w)
        elif not w:
            unresolved.append(ident)
    if len(seeds) < MIN_SEEDS:
        raise api.BadRequest(f"only {len(seeds)} distinct seed(s) resolved in OpenAlex (unresolved: {unresolved}); need {MIN_SEEDS}")
    res = snowball(api, seeds, ctx.question, client=client)
    return {
        "note": pool_note(res["counts"], min(TOP_PRINT, len(res["ranked_full"]))),
        "inputs": {"seeds": ids, "seed_openalex_ids": res["seed_ids"], "unresolved": unresolved,
                   "question": ctx.question},
        "params": {"hop1_width": HOP1_WIDTH, "hop2_frontier": HOP2_FRONTIER, "hop2_width": HOP2_WIDTH,
                   "embedder": _embedder_id()},
        "counts": res["counts"],
        "ranked": res["ranked_full"][:TOP_PRINT],
        "ranked_ids": res["ranked_ids"],
        "unjudged_ids": res["unjudged_ids"],
        "time_limited_ids": res["time_limited_ids"],
        "gpu_s": res["gpu_s"],
    }


def tie_key(score: float) -> float:
    """The score ties are judged on: 3 decimals (v2 scores are Luna's 0-10 / 10 minus an incoming-order offset of
    1e-7 per item, so equal Luna scores share a key; v1 cosines differ in the first 3 decimals almost always)."""
    return round(float(score), 3)


def top_tie_fraction(keys: list[float]) -> float:
    """Share of the scored pool (keys best first) holding the top score (1.0 = every scored paper tied)."""
    if not keys:
        return 0.0
    return sum(1 for k in keys if k == keys[0]) / len(keys)


def cut_tie(keys: list[float], k: int) -> dict[str, Any] | None:
    """When the last printed row's score is shared by unprinted scored papers: {score, first_row, unprinted}."""
    if len(keys) <= k or k < 1 or keys[k - 1] != keys[k]:
        return None
    first = next(j for j in range(k) if keys[j] == keys[k - 1]) + 1
    return {"score": keys[k - 1] + 0.0, "first_row": first, "unprinted": sum(1 for x in keys[k:] if x == keys[k - 1])}


def pool_note(counts: dict[str, Any], shown: int) -> str:
    """The line the agent reads above the ranked rows: pool size, how many the model scored vs skipped (budget or the
    call's time limit), rows shown, and the tie warnings (Q4N2-01)."""
    pool, unscored = int(counts.get("pool") or 0), int(counts.get("pool_unscored") or 0)
    late = int(counts.get("pool_unscored_time") or 0)
    s = (f"Pool: {pool} papers (hop 1: {counts.get('hop1_nodes', 0)}, hop 2: {counts.get('hop2_nodes', 0)}). "
         f"The model scored {pool - unscored} of them")
    if unscored - late:
        s += (f"; {unscored - late} were NOT scored by the model (its budget only covers the papers sharing the most words "
              f"with the question) and rank below every scored paper by word overlap alone, so a good paper can be among them")
    if late:
        s += (f"; {late} were NOT scored because the call reached its {DEADLINE_S:g} s time limit (not judged: time limit); "
              f"they rank below every scored paper by word overlap alone, so a good paper can be among them")
    planned, done = int(counts.get("hop2_frontier_planned") or 0), int(counts.get("hop2_expansions") or 0)
    if planned > done:
        s += f"; time limit: hop 2 expanded {done} of {planned} planned papers"
    s += f". Showing the top {shown} of {pool}."
    tf = float(counts.get("top_tie_fraction") or 0.0)
    if tf > TOP_TIE_WARN:
        s += (f" WARNING: {tf:.0%} of the scored pool tied at the top score, so the scores barely separate papers; ties are "
              f"ordered by word overlap with the question. Do not read this order as relevance.")
    ct = counts.get("cut_tie")
    if ct:
        s += (f" Note: rows {ct['first_row']}-{shown} share score {ct['score']:g} with {ct['unprinted']} more scored papers "
              f"that are NOT printed; within a tie, papers are ordered by word overlap with the question, so the cut "
              f"between printed and unprinted is not a relevance judgement.")
    return s


def structural_check(traces: list[dict[str, Any]], workdir: Path) -> list[str]:
    """Missing structural steps over this task's snowball traces (empty = ok): at least one snowball call
    with >= 2 seeds, >= 8 hop-2 expansions (or every hop-1 node when fewer exist) and a non-empty hop-2 pool."""
    mine = [t for t in traces if t.get("cmd", t.get("mechanism")) == NAME]
    if not mine:
        return ["no snowball call (run: python3 lit_search.py snowball --seeds <id,...>)"]
    best: list[str] | None = None
    for t in mine:
        c = (t.get("result") or {}).get("counts") or {}
        problems: list[str] = []
        if int(c.get("seeds") or 0) < MIN_SEEDS:
            problems.append(f"needs >= {MIN_SEEDS} seeds (got {c.get('seeds', 0)})")
        need = max(min(MIN_HOP2_EXPANSIONS, int(c.get("hop1_nodes") or 0)), 1)
        if int(c.get("hop2_expansions") or 0) < need:
            problems.append(f"needs >= {need} hop-2 expansions (got {c.get('hop2_expansions', 0)})")
        if int(c.get("hop2_nodes") or 0) < 1:
            problems.append("hop-2 pool is empty")
        if not problems:
            return []
        if best is None or len(problems) < len(best):
            best = problems
    return best or []
