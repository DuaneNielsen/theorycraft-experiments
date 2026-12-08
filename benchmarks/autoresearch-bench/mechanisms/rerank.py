"""TH-115: `lit_search.py rerank` (Q4_FAIR_DESIGN.md section 4).

Rerank of every candidate paper returned by this task's earlier search calls against the task question.
Q4_MECH_MODELS=v2 (default): no local model. GPT-6-Luna LISTWISE scores the candidates (title + 300 chars of
abstract, batches of 60, at most 5 codex-vix calls, telemetry on, measured cost in the trace) 0-10 for the question; rows
sort by that score, ties keep pool order. v1: cross-encoder OpenSciLM/OpenScholar_Reranker (bge-reranker-large
fine-tune shipped with OpenScholar), fp16. The audit half of TH-115 (verify-id on every submitted paper) is the existing verify-id
command; structural_check requires it.

The call log (.lit_search_log.jsonl) records the queries but not their results, so the pool is rebuilt by
replaying each logged search / citations / related / author-works call through lit_search's shared response
cache (a replay of what the agent already ran is a cache hit, so it costs no extra API calls).

Pure ranking is in `rerank_candidates`, which the Stage 1 runner reuses on an explicit pool.
Never reads gold or the verifier cache.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Any

NAME = "rerank"
ARM = "th115_rerank_audit"
THEORY = "TH-115"
KEEP_LEGACY_RULE = True
RULE = "rerank over >= 30 logged candidates with the OpenScholar reranker (plus verify-id on every submitted paper)"
PROMPT = (
    "Run `python3 lit_search.py rerank --candidates-from-log` after your searches (cross-encoder rerank of every paper they returned, at least 30) and use its ranked output."
)

RERANKER_ID = "OpenSciLM/OpenScholar_Reranker"  # v1
V2_RERANKER_ID = "gpt-6-luna listwise"
RERANKER_IDS = (RERANKER_ID, V2_RERANKER_ID)
MIN_CANDIDATES = 30
TOP_K_PRINTED = 40
MAX_NAMED_PRINTED = 30
MAX_LENGTH = 512
LOG_NAME = ".lit_search_log.jsonl"

_ARXIV_RE = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?")
_MODEL: Any = None


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--candidates-from-log", action="store_true", required=True,
                        help="rerank every paper returned by this task's earlier search calls")


# ------------------------------------------------------------------------------------ pool + ids

def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def _norm_doi(d: str) -> str:
    d = (d or "").strip().lower()
    for p in ("https://doi.org/", "http://doi.org/", "doi:"):
        if d.startswith(p):
            d = d[len(p):]
    return d


def paper_keys(c: dict[str, Any]) -> list[str]:
    keys = []
    aid = str(c.get("arxiv_id") or "")
    m = _ARXIV_RE.search(aid)
    if m:
        keys.append("a:" + m.group(1))
    if c.get("doi"):
        keys.append("d:" + _norm_doi(str(c["doi"])))
    if c.get("openalex_id"):
        keys.append("w:" + str(c["openalex_id"]).upper())
    nt = _norm_title(str(c.get("title") or ""))
    if nt:
        keys.append("t:" + nt)
    return keys


def dedupe(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge duplicate papers (same arXiv id / DOI / OpenAlex id / title), first occurrence order,
    filling empty fields (identifiers, abstract) from later duplicates."""
    out: list[dict[str, Any]] = []
    by_key: dict[str, int] = {}
    for c in cands:
        ks = paper_keys(c)
        if not ks:
            continue
        idx = next((by_key[k] for k in ks if k in by_key), None)
        if idx is None:
            idx = len(out)
            out.append({f: c.get(f) or "" for f in ("title", "abstract", "arxiv_id", "doi", "openalex_id")}
                       | {"year": c.get("year") or (str(c.get("published") or "")[:4] or None)})
        else:
            for f in ("title", "abstract", "arxiv_id", "doi", "openalex_id"):
                if not out[idx][f] and c.get(f):
                    out[idx][f] = c[f]
        for k in ks + paper_keys(out[idx]):
            by_key.setdefault(k, idx)
    return out


def _read_log(workdir: Path) -> list[dict[str, Any]]:
    p = Path(workdir) / LOG_NAME
    rows = []
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        pass
    return rows


def candidates_from_log(api: Any, workdir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Replay the logged retrieval calls (through the shared cache) and pool every paper they returned.
    Returns (deduped pool, {"calls_replayed": n, "raw_papers": n})."""
    raw: list[dict[str, Any]] = []
    calls = 0
    seen_calls: set[tuple] = set()
    for rec in _read_log(workdir):
        cmd = rec.get("cmd")
        key = (cmd, rec.get("query"), rec.get("identifier"), rec.get("author"), rec.get("direction"))
        if cmd not in ("search-arxiv", "search-openalex", "citations", "related", "author-works") or key in seen_calls:
            continue
        seen_calls.add(key)
        try:
            if cmd == "search-arxiv":
                out: Any = api.search_arxiv(rec["query"])
            elif cmd == "search-openalex":
                out = api.search_openalex(rec["query"])
            elif cmd == "citations":
                r = api.cmd_citations(rec["identifier"], direction=rec.get("direction") or "both")
                out = list(r.get("backward") or []) + list(r.get("forward") or [])
            elif cmd == "related":
                out = api.cmd_related(rec["identifier"]).get("related") or []
            else:
                out = api.cmd_author_works(rec["author"]).get("works") or []
        except (KeyError, TypeError):
            continue
        calls += 1
        raw.extend(x for x in out if isinstance(x, dict))
    return dedupe(raw), {"calls_replayed": calls, "raw_papers": len(raw)}


# ------------------------------------------------------------------------------------ the reranker

def _model() -> Any:
    global _MODEL
    if _MODEL is None:
        import torch
        from sentence_transformers import CrossEncoder

        cuda = torch.cuda.is_available()
        _MODEL = CrossEncoder(
            RERANKER_ID, max_length=MAX_LENGTH, device="cuda" if cuda else "cpu",
            activation_fn=torch.nn.Identity(),  # raw logits: no sigmoid saturation, same order
            model_kwargs={"torch_dtype": torch.float16 if cuda else torch.float32},
        )
    return _MODEL


def doc_text(c: dict[str, Any]) -> str:
    title = str(c.get("title") or "").strip()
    abstract = str(c.get("abstract") or "").strip()
    return f"{title}. {abstract}" if abstract else title


def score_pairs(question: str, docs: list[str], batch_size: int = 16) -> tuple[list[float], float]:
    """Cross-encoder scores of (question, doc) for each doc, and seconds spent."""
    if not docs:
        return [], 0.0
    t0 = time.time()
    scores = _model().predict([(question, d) for d in docs], batch_size=batch_size, show_progress_bar=False)
    return [float(s) for s in scores], round(time.time() - t0, 3)


def listwise_doc(c: dict[str, Any]) -> str:
    """Title + the first 300 characters of the abstract."""
    t, a = str(c.get("title") or "").strip(), " ".join(str(c.get("abstract") or "").split())[:300]
    return f"{t}. {a}" if a else t


def rerank_candidates(question: str, cands: list[dict[str, Any]], scorer: Any = None,
                      v2_pool: Any = None) -> tuple[list[dict[str, Any]], float]:
    """Rank cands best first (ties keep pool order). Returns (ranked rows with rank/score, seconds). With no
    scorer the active model set decides (Q4_MECH_MODELS): v2 = Luna listwise 0-10 (row score), v1 = the OpenScholar
    cross-encoder."""
    from mechanisms import models_version  # noqa: PLC0415

    if scorer is None and models_version() == "v2":
        from mechanisms import llm  # noqa: PLC0415

        t0 = time.time()
        scores = llm.listwise_scores(question, [listwise_doc(c) for c in cands], v2_pool)
        secs = round(time.time() - t0, 3)
        # ties (Luna often gives many papers the same score) are ordered by lexical overlap with the question, then pool order
        tie = [llm.lexical_overlap(question, listwise_doc(c)) for c in cands]
        order = sorted(range(len(cands)), key=lambda i: (-scores[i], -tie[i], i))
        return _rows(cands, scores, order), secs
    else:
        scorer = scorer or score_pairs
        scores, secs = scorer(question, [doc_text(c) for c in cands])
    order = sorted(range(len(cands)), key=lambda i: (-scores[i], i))
    return _rows(cands, scores, order), secs


def top_tie_fraction(ranked: list[dict[str, Any]]) -> float:
    """Share of the pool holding the top score (1.0 = every paper tied)."""
    if not ranked:
        return 0.0
    return sum(1 for r in ranked if r["score"] == ranked[0]["score"]) / len(ranked)


def _rows(cands: list[dict[str, Any]], scores: list[float], order: list[int]) -> list[dict[str, Any]]:
    ranked = []
    for r, i in enumerate(order, start=1):
        c = cands[i]
        ranked.append({"rank": r, "score": round(scores[i], 4), "title": c.get("title") or "",
                       "arxiv_id": c.get("arxiv_id") or "", "doi": c.get("doi") or "",
                       "openalex_id": c.get("openalex_id") or "", "year": c.get("year")})
    return ranked


def _row_ids(r: dict[str, Any]) -> set[str]:
    return {x for x in (_norm_id(str(r.get(f) or "")) for f in ("arxiv_id", "doi", "openalex_id")) if x}


def named_papers(workdir: Path, ranked: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """The papers the agent itself searched for or named: an --identifier of any logged call (verify-id, citations,
    related, get-work...), an id in submission.json, or a pool paper whose title the agent typed into a search query.
    Returns (ranked rows of those found in the pool, in rank order; the named identifiers that are not in the pool)."""
    named: list[str] = []
    queries: list[str] = []
    for rec in _read_log(workdir):
        if rec.get("identifier"):
            named.append(str(rec["identifier"]))
        if rec.get("cmd") in ("search-arxiv", "search-openalex") and rec.get("query"):
            queries.append(_norm_title(str(rec["query"])))
    named += _submitted_ids(workdir)
    want = {_norm_id(n) for n in named if _norm_id(n)}
    found: dict[int, dict[str, Any]] = {}
    hit: set[str] = set()
    for r in ranked:
        nt = _norm_title(r.get("title") or "")
        by_id = _row_ids(r) & want
        by_title = len(nt.split()) >= 3 and any(nt in q for q in queries)
        if by_id or by_title:
            found[r["rank"]] = r
            hit |= by_id
    missing = list(dict.fromkeys(n for n in named if _norm_id(n) and _norm_id(n) not in hit))
    return [found[k] for k in sorted(found)], missing


def _line(r: dict[str, Any]) -> str:
    ident = r["arxiv_id"] or r["doi"] or r["openalex_id"] or "no-id"
    return f"{r['rank']:>3}. [{r['score']:.3f}] {ident} | {r['title'][:110]} ({r['year']})"


def _display(ranked: list[dict[str, Any]], n_pool: int, k: int, model_id: str = RERANKER_ID,
             named: list[dict[str, Any]] | None = None, not_in_pool: list[str] | None = None) -> str:
    lines = [f"Reranked a pool of {n_pool} candidates with {model_id}; top {min(k, len(ranked))} of {n_pool} "
             f"(verify-id every paper you submit):"]
    tf = top_tie_fraction(ranked)
    if tf > 0.5:
        lines.append(f"WARNING: {tf:.0%} of the pool tied at the top score ({ranked[0]['score']:g}), so the scores barely separate "
                     f"papers; ties are ordered by word overlap with the question. Do not read this order as relevance.")
    lines += [_line(r) for r in ranked[:k]]
    if len(ranked) > k:
        lines.append(f"... ranks {k + 1}-{len(ranked)} not printed")
    if named:
        lines.append(f"Papers you searched for or named, with their rank in the pool of {n_pool}:")
        lines += [_line(r) + ("" if r["rank"] > k else "  (also in the top list)") for r in named[:MAX_NAMED_PRINTED]]
    if not_in_pool:
        lines.append("Named by you but not in the pool (never returned by your searches): " + ", ".join(not_in_pool[:15]))
    return "\n".join(lines)


def run(args: argparse.Namespace, ctx: Any) -> dict[str, Any]:
    if not ctx.question:
        raise ValueError("rerank needs the task question (TASK.json in the workspace)")
    from mechanisms import llm, models_version  # noqa: PLC0415

    v2 = models_version() == "v2"
    hp = llm.shared_pool() if v2 else None
    pool, info = candidates_from_log(ctx.api, ctx.workdir)
    if not pool:
        raise ValueError("no logged search calls found; run search-arxiv / search-openalex first")
    from mechanisms import llm as _llm  # noqa: PLC0415

    _llm.progress(f"rerank: pool of {len(pool)} candidates from {info['calls_replayed']} logged search calls")
    ranked, secs = rerank_candidates(ctx.question, pool, v2_pool=hp)
    named, not_in_pool = named_papers(ctx.workdir, ranked)
    model_id = V2_RERANKER_ID if v2 else RERANKER_ID
    return {
        "inputs": {"question": ctx.question, "n_candidates": len(pool), **info},
        "params": ({"models": "v2", "model": model_id, "llm": "gpt-6-luna", "top_k_printed": TOP_K_PRINTED} if v2 else
                   {"models": "v1", "model": model_id, "max_length": MAX_LENGTH, "dtype": "fp16",
                    "top_k_printed": TOP_K_PRINTED}),
        "counts": {"candidates_scored": len(pool), "meets_min": len(pool) >= MIN_CANDIDATES,
                   "top_tie_fraction": round(top_tie_fraction(ranked), 3),
                   **({"llm_calls": hp.calls, "llm_failed": hp.failed} if hp is not None else {})},
        "ranked": ranked,
        "gpu_s": secs,
        "display": _display(ranked, len(pool), TOP_K_PRINTED, model_id, named, not_in_pool),
        "named": [{"rank": r["rank"], "title": r["title"], "arxiv_id": r["arxiv_id"]} for r in named],
        **({"cost_usd": round(hp.cost, 6), "llm": hp.summary()} if hp is not None else {}),
    }


# ------------------------------------------------------------------------------------ fidelity

def _submitted_ids(workdir: Path) -> list[str]:
    try:
        sub = json.loads((Path(workdir) / "submission.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    ids = []
    for p in sub.get("papers") or []:
        if isinstance(p, dict):
            ids.append(str(p.get("arxiv_id") or p.get("doi") or p.get("title") or ""))
        else:
            ids.append(str(p))
    return [i for i in ids if i and i.lower() != "none"]


def _norm_id(raw: str) -> str:
    s = str(raw or "").strip().lower()
    m = _ARXIV_RE.search(s)
    return m.group(1) if m else _norm_doi(s).replace("https://openalex.org/", "")


def structural_check(traces: list[dict[str, Any]], workdir: Path) -> list[str]:
    """Missing structural steps: a rerank trace with >= 30 candidates scored by the OpenScholar reranker,
    and every submitted paper either in that rerank output or verified by a verify-id call."""
    missing: list[str] = []
    rr = [t for t in traces if t.get("cmd") == NAME or t.get("mechanism") == NAME]
    good = []
    for t in rr:
        res = t.get("result") or {}
        n = int((res.get("counts") or {}).get("candidates_scored") or 0)
        model = (res.get("params") or {}).get("model")
        if n >= MIN_CANDIDATES and model in RERANKER_IDS:
            good.append(t)
    if not rr:
        missing.append("no rerank call (lit_search.py rerank --candidates-from-log)")
    elif not good:
        n = max(int(((t.get("result") or {}).get("counts") or {}).get("candidates_scored") or 0) for t in rr)
        missing.append(f"rerank scored only {n} candidates with the reranker (need >= {MIN_CANDIDATES})")
    ranked_ids: set[str] = set()
    for t in good:
        for r in (t.get("result") or {}).get("ranked") or []:
            for f in ("arxiv_id", "doi", "openalex_id"):
                if r.get(f):
                    ranked_ids.add(_norm_id(r[f]))
    verified = {_norm_id(rec.get("identifier", "")) for rec in _read_log(workdir) if rec.get("cmd") == "verify-id"}
    unverified = [i for i in _submitted_ids(workdir) if _norm_id(i) not in verified and _norm_id(i) not in ranked_ids]
    if unverified:
        missing.append("submitted but neither in the rerank output nor verify-id'd: " + ", ".join(unverified))
    return missing
