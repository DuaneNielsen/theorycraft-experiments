"""TH-114: `lit_search.py fulltext-rag` (Q4_FAIR_DESIGN.md section 4): PaperQA2 full-text evidence.

Downloads the arXiv PDFs of up to 12 candidate papers and parses and chunks them with paper-qa. Models by
Q4_MECH_MODELS: v2 (default) = no local model: EVERY requested paper is judged on its own - a lexical prefilter picks its
PAPER_PREFILTER best chunks (best window of each), ONE GPT-6-Luna listwise call per paper (at most 4 at a time) scores
them 0-10, the top EVIDENCE_PER_PAPER are its evidence, so the Luna calls scale with the papers, never with a global
top 10. Scores are parsed and clamped to 0-10; an unparseable reply is retried once and then the paper is reported as
NOT JUDGED, never given a number. v1 = nomic-embed-text-v1.5, PaperQA2 evidence_k = 10 over the pooled chunks and a
local llama-server (Qwen3.5-9B) as the RCS summary_llm.
Prints, per paper, one of three states: scored evidence (the score, page, snippets and the question constraints they
match), "no supporting excerpt in the part read" (status no_support: says how much of the paper was read and that the
unread text may hold the answer, so it is never a verdict against the paper; Q4SR3-01), or "not judged (reason)" (PDF
failed, no text, judge failed).

Faithfulness gap (v1): published PaperQA2 runs RCS on a frontier LLM; v1 swaps in a local 9B, so a negative result
is about "PaperQA2 with a 9B summariser". v2 uses a small frontier-family model (Luna) with the same RCS prompt.

Needs the benchmark venv (paper-qa, sentence-transformers). Never reads gold or the verifier cache.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import json
import re
import time
import urllib.request
from pathlib import Path
from typing import Any

NAME = "fulltext-rag"
ARM = "th114_rag_refine"
THEORY = "TH-114"
KEEP_LEGACY_RULE = True
RULE = "fulltext-rag with >= 3 PDFs parsed into >= 1 chunk each and >= 10 scored RCS calls (plus the Q4 query-refinement rule)"
PROMPT = (
    "Run `python3 lit_search.py fulltext-rag --papers <id,...> --question-file TASK.json` on up to 12 candidate papers (PaperQA2 full-text evidence, at most 3 times) and use its per-paper evidence."
)

# Served by the local llama-server (see mechanisms.llm_base_url()); PaperQA2 summary_llm.
SUMMARY_LLM = "openai/qwen3.5-9b"  # v1
EMBEDDING = "st-nomic-ai/nomic-embed-text-v1.5"  # v1
V2_SUMMARY_LLM = "gpt-6-luna"
V2_EMBEDDING = "none: lexical prefilter + Luna listwise"
PAPER_PREFILTER = 6          # v2: chunks of one paper sent to the judge (lexical top)
EVIDENCE_PER_PAPER = 3       # v2: judged chunks kept as that paper's evidence
WINDOW_CHARS = 1500          # v2: the judge sees the best window of each chunk, not its first 700 characters
SUPPORT_MIN = 3.0            # v2: best excerpt score below this = "no supporting excerpt in the part read" (no_support)
JUDGE_PARALLEL = 4
DEADLINE_S = 240.0           # whole-call deadline (Q4N2-02): 3 calls (the prompt's maximum) fit a 1200 s session, each far
                             # inside the 600 s Bash limit; papers not finished by then are "not judged (time limit)"
DOWNLOAD_RESERVE_S = 120.0   # no new PDF download with less than this left (parsing and judging still need the time)
JUDGE_RESERVE_S = 60.0       # parsing stops waiting with less than this left, so the parsed papers can still be judged
EVIDENCE_K = 10              # v1 only

MAX_PAPERS = 12
MAX_CALLS_PER_TASK = 3
MIN_PDFS_PARSED = 3
MIN_RCS_SCORED = 10
PDF_URL = "https://arxiv.org/pdf/{aid}"
PDF_MAX_BYTES = 40 * 1024 * 1024
PDF_QUEUE_S = 90.0
SNIPPET_CHARS = 420
_ARXIV_ONLY = re.compile(r"^(?:arxiv:)?(\d{4}\.\d{4,5})(?:v\d+)?$", re.I)
_STOP = frozenset("a an the of in on for to and or with by from at as is are be that this which using use "
                  "based via into over under between their its it than then not no".split())


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--papers", required=True, help="up to 12 comma-separated candidate ids")
    parser.add_argument("--question-file", default="TASK.json", help="JSON file whose 'question' is asked")


# --- inputs ------------------------------------------------------------------------------------
def _question(args: argparse.Namespace, ctx: Any) -> str:
    wd = Path(getattr(ctx, "workdir", "."))
    p = Path(args.question_file)
    p = p if p.is_absolute() else wd / p
    try:
        q = str(json.loads(p.read_text(encoding="utf-8")).get("question") or "")
    except (OSError, ValueError, AttributeError):
        q = ""
    return q.strip() or str(getattr(ctx, "question", "") or "").strip()


def _arxiv_id(raw: str, api: Any) -> str:
    """arXiv id for a candidate: an arXiv id as given, else the arXiv id OpenAlex lists for a DOI / W-id."""
    s = str(raw or "").strip()
    m = _ARXIV_ONLY.match(s)
    if m:
        return m.group(1)
    if "arxiv.org/" in s.lower():
        m2 = re.search(r"(\d{4}\.\d{4,5})", s)
        return m2.group(1) if m2 else ""
    work = api.resolve_work(s)
    return str(api._extract_arxiv_from_work(work) or "") if work else ""


def fetch_pdf(aid: str, cache_dir: Path, api: Any, queue_s: float = PDF_QUEUE_S, timeout_s: float = 60.0) -> Path:
    """The arXiv PDF for aid, downloaded once (paced by the shared arXiv slot) into cache_dir."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{aid}.pdf"
    if path.exists() and path.stat().st_size > 1000:
        return path
    api._arxiv_pace(queue_s)
    req = urllib.request.Request(PDF_URL.format(aid=aid), headers={"User-Agent": "lit-search-fulltext-rag/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body = resp.read(PDF_MAX_BYTES + 1)
    except Exception as exc:  # network, HTTP 4xx/5xx
        raise OSError(f"pdf download failed: {exc}") from exc
    if len(body) > PDF_MAX_BYTES or not body.startswith(b"%PDF"):
        raise OSError("not a PDF (or too large)")
    tmp = path.with_suffix(f".{time.time_ns()}.tmp")
    tmp.write_bytes(body)
    tmp.replace(path)
    return path


# --- constraints -------------------------------------------------------------------------------
def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9][a-z0-9\-]+", text.lower()) if t not in _STOP and len(t) > 2}


def constraints(question: str) -> list[str]:
    """The question split into its clauses (the constraints a paper must satisfy)."""
    parts = re.split(r"[;,.:]|\band\b|\bwhich\b|\bthat\b|\bwhere\b", question)
    out = [p.strip() for p in parts if len(_tokens(p)) >= 2]
    return out or ([question.strip()] if question.strip() else [])


def matched_constraints(cons: list[str], text: str) -> list[str]:
    have = _tokens(text)
    hit = []
    for c in cons:
        toks = _tokens(c)
        if toks and len(toks & have) / len(toks) >= 0.5:
            hit.append(c)
    return hit


# --- PaperQA2 ----------------------------------------------------------------------------------
def make_settings(llm_base: str) -> Any:
    from paperqa import Settings
    from paperqa.settings import AnswerSettings, MultimodalOptions, ParsingSettings, PromptSettings

    cfg = {"model_list": [{"model_name": SUMMARY_LLM,
                           "litellm_params": {"model": SUMMARY_LLM, "api_base": llm_base, "api_key": "local",
                                              "temperature": 0.0, "max_tokens": 700}}]}
    return Settings(
        llm=SUMMARY_LLM, llm_config=cfg, summary_llm=SUMMARY_LLM, summary_llm_config=cfg,
        embedding=EMBEDDING, temperature=0.0,
        answer=AnswerSettings(evidence_k=EVIDENCE_K, max_concurrent_requests=4),
        parsing=ParsingSettings(use_doc_details=False, multimodal=MultimodalOptions.OFF),
        prompts=PromptSettings(use_json=False),
    )


_CPU: Any = None


def _cpu_model() -> Any:
    """CPU copy of the embedding model, the fallback when the shared GPU has no memory left."""
    global _CPU
    if _CPU is None:
        from sentence_transformers import SentenceTransformer

        from mechanisms import embed

        _CPU = SentenceTransformer(embed.MODEL_ID, trust_remote_code=True, device="cpu")
    return _CPU


def make_embedding_model() -> Any:
    """PaperQA2's embedding model slot backed by the shared nomic-embed-text-v1.5 (it needs trust_remote_code
    and search_query / search_document prefixes, which paper-qa's own st- wrapper supports neither of)."""
    from lmi.embeddings import EmbeddingModel, EmbeddingModes

    from mechanisms import embed as embed_mod

    if embed_mod.version() == "v2":
        class LexicalEmbedding(EmbeddingModel):
            """PaperQA2 wants an embedding slot to store chunks; v2 retrieves by lexical prefilter + Luna listwise
            (see _retrieve_v2), so these hashed term vectors are never searched."""

            name: str = "lexical-hash"

            async def embed_documents(self, texts: list[str]) -> list[list[float]]:
                import hashlib

                out = []
                for t in texts:
                    v = [0.0] * 16
                    for w in _tokens(t or ""):
                        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 16] += 1.0
                    out.append(v)
                return out

        return LexicalEmbedding()

    class NomicEmbedding(EmbeddingModel):
        name: str = EMBEDDING
        mode: str = "document"

        def set_mode(self, mode: Any) -> None:
            self.mode = "query" if mode == EmbeddingModes.QUERY else "document"

        async def embed_documents(self, texts: list[str]) -> list[list[float]]:
            from mechanisms import embed

            prefix = "search_query: " if self.mode == "query" else "search_document: "

            def enc() -> list[list[float]]:
                docs = [prefix + (t or "") for t in texts]
                for batch in (16, 4, 1):  # the GPU is shared with other tenants: shrink on OOM
                    try:
                        return embed.model().encode(docs, normalize_embeddings=True, batch_size=batch,
                                                    show_progress_bar=False).tolist()
                    except RuntimeError as exc:
                        if "out of memory" not in str(exc).lower():
                            raise
                        import torch

                        torch.cuda.empty_cache()
                return _cpu_model().encode(docs, normalize_embeddings=True, batch_size=4,
                                           show_progress_bar=False).tolist()

            return await asyncio.to_thread(enc)

    return NomicEmbedding()


def best_window(question: str, text: str, size: int = WINDOW_CHARS) -> str:
    """The size-character window of text (stride size/2) sharing the most question terms."""
    t = " ".join(str(text or "").split())
    if len(t) <= size:
        return t
    qt = _tokens(question)
    best, best_s = t[:size], -1.0
    for i in range(0, len(t) - size // 2, size // 2):
        w = t[i:i + size]
        s = len(qt & _tokens(w)) / (len(qt) or 1)
        if s > best_s:
            best, best_s = w, s
    return best


def judge_paper(aid: str, texts: list[Any], question: str, cons: list[str], pool: Any) -> dict[str, Any]:
    """One paper's verdict (v2): lexical prefilter of its chunks, one Luna listwise call, top EVIDENCE_PER_PAPER kept.
    status is "scored" (best excerpt >= SUPPORT_MIN), "no_support" (judged, below it) or "not_judged" (with a reason)."""
    from mechanisms import llm  # noqa: PLC0415

    base = {"paper": aid, "max_rcs_score": None, "evidence": [], "matched_constraints": [], "page": "", "snippet": ""}
    if not texts:
        return {**base, "status": "not_judged", "reason": "no text could be extracted from the PDF", "chunks_total": 0,
                "chunks_read": 0}
    qt = _tokens(question)
    order = sorted(range(len(texts)), key=lambda i: (-len(qt & _tokens(texts[i].text)), i))[:PAPER_PREFILTER]
    cand = [texts[i] for i in order]
    windows = [best_window(question, t.text) for t in cand]
    try:
        scores = llm.soft_listwise_scores(question, windows, pool, WINDOW_CHARS, kind="excerpt")
    except llm.TimeLimit:
        return {**base, **time_limited(aid, "judged"), "chunks_sent": len(cand), "chunks_total": len(texts), "chunks_read": 0}
    judged = [i for i, s in enumerate(scores) if s is not None]
    if not judged:
        return {**base, "status": "not_judged", "reason": "the judge's reply could not be parsed after one retry (or its call failed)",
                "chunks_sent": len(cand), "chunks_total": len(texts), "chunks_read": 0}
    keep = sorted(judged, key=lambda i: (-scores[i], i))[:EVIDENCE_PER_PAPER]
    ev = [{"score": scores[i], "page": _page(cand[i].name), "snippet": windows[i][:SNIPPET_CHARS],
           "matched_constraints": matched_constraints(cons, windows[i])} for i in keep]
    best = ev[0]
    out = {**base, "max_rcs_score": best["score"], "evidence": ev, "page": best["page"], "snippet": best["snippet"],
           "matched_constraints": best["matched_constraints"], "evidence_chunks": len(ev),
           "chunks_judged": len(judged), "chunk_scores": [scores[i] for i in judged],
           "chunks_total": len(texts), "chunks_read": len(judged)}
    if best["score"] >= SUPPORT_MIN:
        return {**out, "status": "scored"}
    return {**out, "status": "no_support", "reason": partial_read_note(len(judged), len(texts), best["score"])}


def time_limited(aid: str, stage: str) -> dict[str, Any]:
    """The verdict of a paper the call's deadline cut off (Q4N2-02): not judged, no score, the stage it did not reach."""
    return {"paper": aid, "status": "not_judged", "time_limited": True, "max_rcs_score": None,
            "reason": (f"time limit: the call's {DEADLINE_S:g} s limit ran out before this paper was {stage}; this says "
                       f"nothing about whether it matches (run fulltext-rag again on it if it matters)")}


def partial_read_note(read: int, total: int, best: float) -> str:
    """Why a no_support paper is NOT evidence against it (Q4SR3-01): how much was read, and that the rest was not."""
    unread = max(0, total - read)
    part = (f"read {read} of its {total} text chunks (the ones sharing the most words with the question), "
            f"one {WINDOW_CHARS}-character window of each; best scored {best:g}/10")
    tail = (f"; the other {unread} chunk(s) were NOT read and may hold the answer" if unread else
            "; only one window of each chunk was read, so the rest of the text may hold the answer")
    return part + tail + ". This is NOT evidence against the paper"


async def _parse(pdfs: dict[str, Path], settings: Any, docs: Any = None, done: set[str] | None = None,
                 parse_errors: dict[str, str] | None = None) -> tuple[Any, Any, dict[str, int], dict[str, str]]:
    """(Docs, embedding model, chunks per paper, parse errors): every PDF parsed and chunked by paper-qa (4 at a time).
    done (when given) collects each paper id as soon as its parse finished or failed (_parse_until reads it)."""
    from paperqa import Docs

    docs = Docs() if docs is None else docs
    emb = make_embedding_model()
    parse_errors = {} if parse_errors is None else parse_errors
    sem = asyncio.Semaphore(4)

    async def add(aid: str, path: Path) -> None:
        async with sem:
            try:
                await docs.aadd(path, citation=f"arXiv:{aid}", docname=aid, dockey=aid, title=f"arXiv:{aid}",
                                settings=settings, embedding_model=emb)
            except Exception as exc:  # an unparseable PDF costs that paper only
                parse_errors[aid] = str(exc)[:120]
            if done is not None:
                done.add(aid)
            _progress(f"parsed {aid}" + (f" (failed: {parse_errors[aid][:60]})" if aid in parse_errors else ""))

    await asyncio.gather(*(add(a, p) for a, p in pdfs.items()))
    chunks: dict[str, int] = {}
    for t in docs.texts:
        chunks[t.doc.dockey] = chunks.get(t.doc.dockey, 0) + 1
    return docs, emb, chunks, parse_errors


def _parse_until(pdfs: dict[str, Path], settings: Any, budget_s: float | None,
                 parse: Any = None) -> tuple[Any, dict[str, int], dict[str, str], set[str]]:
    """v2: parse in a daemon thread, waiting at most budget_s (None: until done). Returns (docs, chunks per paper, parse
    errors, papers whose parse had not finished when the wait ended: these are cut by the deadline, Q4N2-02). A daemon
    thread, so a parse still running when the call returns never holds the process open."""
    import threading

    from paperqa import Docs

    parse = parse or _parse
    docs, done, errors, box = Docs(), set(), {}, {}

    def work() -> None:
        try:
            box["res"] = asyncio.run(parse(pdfs, settings, docs, done, errors))
        except BaseException as exc:  # noqa: BLE001
            box["err"] = exc

    th = threading.Thread(target=work, daemon=True, name="fulltext-parse")
    th.start()
    th.join(None if budget_s is None else max(0.0, budget_s))
    if "err" in box:
        raise box["err"]
    finished = set(done)
    cut = {a for a in pdfs if a not in finished}
    chunks: dict[str, int] = {}
    for t in list(docs.texts):
        if t.doc.dockey in finished:
            chunks[t.doc.dockey] = chunks.get(t.doc.dockey, 0) + 1
    return docs, chunks, {k: v for k, v in dict(errors).items() if k in finished}, cut


def _progress(msg: str) -> None:
    from mechanisms import llm  # noqa: PLC0415

    llm.progress("fulltext-rag: " + msg)


async def _evidence(pdfs: dict[str, Path], question: str, settings: Any) -> tuple[Any, dict[str, int], list[dict[str, Any]], dict[str, str]]:
    """v1: (session, chunks per paper, one record per RCS call, parse errors) - PaperQA2 evidence_k over the pooled chunks."""
    import paperqa.docs as pq_docs

    docs, emb, chunks, parse_errors = await _parse(pdfs, settings)
    calls: list[dict[str, Any]] = []
    orig = pq_docs.map_fxn_summary

    async def counting(*a: Any, **kw: Any) -> Any:
        ctx_, llm_results = await orig(*a, **kw)
        text = kw.get("text")
        calls.append({"chunk": getattr(text, "name", ""), "paper": getattr(getattr(text, "doc", None), "dockey", ""),
                      "scored": ctx_ is not None, "score": float(ctx_.score) if ctx_ is not None else None})
        return ctx_, llm_results

    pq_docs.map_fxn_summary = counting
    try:
        session = await docs.aget_evidence(question, settings=settings, embedding_model=emb)
    finally:
        pq_docs.map_fxn_summary = orig
    return session, chunks, calls, parse_errors


def judge_all(docs: Any, order: list[str], question: str, cons: list[str], pool: Any) -> list[dict[str, Any]]:
    """v2: one verdict per paper in order, at most JUDGE_PARALLEL Luna calls at a time (one call per paper)."""
    import concurrent.futures as cf

    by_paper: dict[str, list[Any]] = {}
    for t in list(docs.texts) if docs is not None else []:
        by_paper.setdefault(t.doc.dockey, []).append(t)

    def one(aid: str) -> dict[str, Any]:
        v = judge_paper(aid, by_paper.get(aid, []), question, cons, pool)
        _progress(f"judged {aid}: {v['status'].replace('_', ' ')}")
        return v

    with cf.ThreadPoolExecutor(JUDGE_PARALLEL) as ex:
        return list(ex.map(one, order))


def _page(chunk_name: str) -> str:
    m = re.search(r"pages? ([\d\-]+)", chunk_name or "")
    return m.group(1) if m else ""


def rank_papers(order: list[str], contexts: list[Any], cons: list[str]) -> list[dict[str, Any]]:
    """Papers by max RCS score (desc), then by evidence chunks; papers with no scored chunk last, input order."""
    best: dict[str, Any] = {}
    n_ctx: dict[str, int] = {}
    for c in contexts:
        pid = c.text.doc.dockey
        n_ctx[pid] = n_ctx.get(pid, 0) + 1
        if pid not in best or c.score > best[pid].score:
            best[pid] = c
    scored = sorted((p for p in order if p in best), key=lambda p: (-best[p].score, -n_ctx[p], order.index(p)))
    out: list[dict[str, Any]] = []
    for p in scored + [p for p in order if p not in best]:
        c = best.get(p)
        if c is None:
            out.append({"paper": p, "status": "not_judged", "max_rcs_score": None, "page": "", "snippet": "",
                        "matched_constraints": [], "evidence": [],
                        "reason": "none of its chunks reached the top evidence chunks, so none was scored"})
            continue
        snippet = re.sub(r"\s+", " ", str(c.context or "")).strip()[:SNIPPET_CHARS]
        out.append({"paper": p, "status": "scored", "max_rcs_score": c.score, "evidence_chunks": n_ctx[p], "page": _page(c.text.name),
                    "snippet": snippet,
                    "matched_constraints": matched_constraints(cons, f"{c.context} {c.text.text}")})
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out


def _display(question: str, ranked: list[dict[str, Any]]) -> str:
    """Three distinct states per paper: scored evidence, "judged: no supporting evidence", "not judged (reason)"."""
    n = {s: sum(1 for r in ranked if r["status"] == s) for s in ("scored", "no_support", "not_judged")}
    late = sum(1 for r in ranked if r.get("time_limited"))
    lines = [f"fulltext-rag evidence for: {question[:300]}",
             f"{len(ranked)} papers requested: {n['scored']} with scored evidence, {n['no_support']} with no supporting "
             f"excerpt in the part read (only part of each paper is read: NOT evidence against it), {n['not_judged']} NOT "
             f"judged (a not-judged paper says nothing about whether it matches)"
             + (f"; {late} of the not judged were cut by the call's {DEADLINE_S:g} s time limit" if late else "")]
    for r in ranked:
        if r["status"] == "not_judged":
            lines.append(f"{r['rank']}. {r['paper']}: not judged ({r['reason']})")
        elif r["status"] == "no_support":
            lines.append(f"{r['rank']}. {r['paper']}: no supporting excerpt in the part read ({r['reason']})")
            if r.get("snippet"):
                lines.append(f"   best excerpt p.{r['page'] or '?'}: {r['snippet']}")
        else:
            lines.append(f"{r['rank']}. {r['paper']}: max RCS {r['max_rcs_score']:g}/10, p.{r['page'] or '?'}, "
                         f"matches {len(r['matched_constraints'])} constraint(s)")
            for e in (r.get("evidence") or [{"score": r["max_rcs_score"], "page": r["page"], "snippet": r["snippet"]}]):
                lines.append(f"   evidence ({e['score']:g}/10, p.{e['page'] or '?'}): {e['snippet']}")
            if r["matched_constraints"]:
                lines.append("   matched: " + " | ".join(x[:80] for x in r["matched_constraints"]))
    return "\n".join(lines)


def _quiet() -> None:
    """Keep library chatter (pypdf font warnings, litellm banners) out of the agent-facing output."""
    import logging
    import warnings

    warnings.filterwarnings("ignore")
    for name in ("pypdf", "litellm", "LiteLLM", "httpx", "paperqa", "lmi", "sentence_transformers"):
        logging.getLogger(name).setLevel(logging.ERROR)
    try:
        import litellm

        litellm.suppress_debug_info = True
    except ImportError:
        pass


def run(args: argparse.Namespace, ctx: Any) -> dict[str, Any]:
    from mechanisms import llm, llm_base_url, models_version

    v2 = models_version() == "v2"
    api, wd = ctx.api, Path(ctx.workdir)
    raw = [p.strip() for p in str(args.papers).split(",") if p.strip()]
    if not raw:
        raise api.BadRequest("--papers needs at least one id")
    if len(raw) > MAX_PAPERS:
        raise api.BadRequest(f"at most {MAX_PAPERS} papers per call (got {len(raw)})")
    prior = len(list((wd / ".mechanism").glob(f"{NAME}-*.json")))
    if prior >= MAX_CALLS_PER_TASK:
        raise api.BadRequest(f"fulltext-rag runs at most {MAX_CALLS_PER_TASK} times per task")
    question = _question(args, ctx)
    if not question:
        raise api.BadRequest("no question: --question-file has no 'question'")
    pool = llm.shared_pool() if v2 else None

    t0 = time.time()
    cache = api.CACHE_DIR / "fulltext-pdfs"
    pdfs: dict[str, Path] = {}
    failed: dict[str, str] = {}
    late: dict[str, str] = {}  # paper -> the stage the call's deadline cut it at (Q4N2-02)
    requested: list[str] = []  # one entry per distinct requested paper, in the agent's order (arXiv id when known)
    for r in raw:
        aid = _arxiv_id(r, api)
        if not aid:
            failed[r] = "no arXiv id, so no full text"
            requested.append(r)
            continue
        if aid in pdfs or aid in failed or aid in late:
            continue
        requested.append(aid)
        left = llm.remaining()
        if left is not None and left < DOWNLOAD_RESERVE_S and not (cache / f"{aid}.pdf").exists():
            late[aid] = "downloaded"
            continue
        _progress(f"downloading {aid} ({len(requested)}/{len(raw)})")
        kw = ({} if left is None else {"queue_s": max(1.0, min(PDF_QUEUE_S, left - DOWNLOAD_RESERVE_S)),
                                       "timeout_s": max(5.0, min(60.0, left - DOWNLOAD_RESERVE_S))})
        try:
            pdfs[aid] = fetch_pdf(aid, cache, api, **kw)
        except OSError as exc:
            failed[aid] = f"PDF failed: {str(exc)[:100]}"
        except api.ArxivBusy:
            if left is None:
                raise
            late[aid] = "downloaded"
    _quiet()
    docs = None
    session = None
    calls: list[dict[str, Any]] = []
    chunks: dict[str, int] = {}
    parse_errors: dict[str, str] = {}
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        if pdfs and v2:
            left = llm.remaining()
            docs, chunks, parse_errors, cut = _parse_until(pdfs, make_settings(llm_base_url()),
                                                           None if left is None else left - JUDGE_RESERVE_S)
            for aid in cut:
                late[aid] = "parsed"
                pdfs.pop(aid, None)
        elif pdfs:
            session, chunks, calls, parse_errors = asyncio.run(_evidence(pdfs, question, make_settings(llm_base_url())))
    failed.update({k: f"PDF could not be parsed: {v}" for k, v in parse_errors.items()})
    cons = constraints(question)
    if v2:
        _progress(f"judging {len([a for a in requested if a in pdfs and a not in parse_errors])} papers with Luna")
        verdicts = judge_all(docs, [a for a in requested if a in pdfs and a not in parse_errors], question, cons, pool)
        vmap = {v["paper"]: v for v in verdicts}
        ranked = [vmap[a] for a in requested if a in vmap]
        ranked.sort(key=lambda v: ({"scored": 0, "no_support": 1, "not_judged": 2}[v["status"]],
                                   -(v["max_rcs_score"] if v["max_rcs_score"] is not None else 0.0)))
        ranked += [{"paper": a, "status": "not_judged", "reason": failed[a], "max_rcs_score": None, "evidence": [],
                    "matched_constraints": [], "page": "", "snippet": ""} for a in requested if a in failed]
        ranked += [{**time_limited(a, late[a]), "evidence": [], "matched_constraints": [], "page": "", "snippet": ""}
                   for a in requested if a in late]
        for k, v in enumerate(ranked, 1):
            v["rank"] = k
        scores = [s for v in ranked for s in (v.get("chunk_scores") or [])]
        rcs_calls = rcs_scored = len(scores)
    else:
        ranked = rank_papers([a for a in requested if a in pdfs], list(session.contexts) if session else [], cons)
        ranked += [{"paper": a, "status": "not_judged", "reason": failed[a], "max_rcs_score": None, "evidence": [],
                    "matched_constraints": [], "page": "", "snippet": "", "rank": len(ranked) + k}
                   for k, a in enumerate((a for a in requested if a in failed), 1)]
        ranked += [{**time_limited(a, late[a]), "evidence": [], "matched_constraints": [], "page": "", "snippet": "",
                    "rank": len(ranked) + k} for k, a in enumerate((a for a in requested if a in late), 1)]
        scores = [c["score"] for c in calls if c["scored"]]
        rcs_calls, rcs_scored = len(calls), len(scores)
    return {
        "inputs": {"papers": raw, "question": question, "arxiv_ids": list(pdfs)},
        "params": ({"models": "v2", "summary_llm": V2_SUMMARY_LLM, "embedding": V2_EMBEDDING,
                    "judge": f"per paper: top {PAPER_PREFILTER} chunks by lexical overlap, one Luna listwise call, "
                             f"top {EVIDENCE_PER_PAPER} kept", "support_min": SUPPORT_MIN,
                    "llm_base": "codex-vix", "constraints": cons} if v2 else
                   {"models": "v1", "summary_llm": SUMMARY_LLM, "embedding": EMBEDDING, "evidence_k": EVIDENCE_K,
                    "llm_base": llm_base_url(), "constraints": cons}),
        "counts": {"papers_requested": len(requested), "pdfs_downloaded": len(pdfs),
                   "pdfs_parsed": sum(1 for v in chunks.values() if v >= 1), "chunks_per_paper": chunks,
                   "rcs_calls": rcs_calls, "rcs_scored": rcs_scored, "rcs_scores": scores,
                   "papers_scored": sum(1 for r in ranked if r["status"] == "scored"),
                   "papers_no_support": sum(1 for r in ranked if r["status"] == "no_support"),
                   "papers_not_judged": sum(1 for r in ranked if r["status"] == "not_judged"),
                   "papers_time_limited": sum(1 for r in ranked if r.get("time_limited")),
                   "deadline_s": DEADLINE_S if llm.remaining() is not None else None,
                   "failed": failed},
        "ranked": ranked,
        "display": _display(question, ranked),
        "gpu_s": round(time.time() - t0, 3),
        **({"cost_usd": round(pool.cost, 6), "llm": pool.summary()} if pool is not None else {}),
    }


def structural_check(traces: list[dict[str, Any]], workdir: Path) -> list[str]:
    """Missing structural steps: >= 3 PDFs parsed into >= 1 chunk each and >= 10 scored RCS calls (summed over calls)."""
    parsed: set[str] = set()
    scored = 0
    for t in traces:
        counts = (t.get("result") or {}).get("counts") or {}
        for pid, n in (counts.get("chunks_per_paper") or {}).items():
            if n >= 1:
                parsed.add(pid)
        scored += int(counts.get("rcs_scored") or 0)
    missing = []
    if len(parsed) < MIN_PDFS_PARSED:
        missing.append(f"fulltext-rag parsed {len(parsed)} PDF(s) into chunks; need >= {MIN_PDFS_PARSED} "
                       f"(pass more candidate arXiv ids)")
    if scored < MIN_RCS_SCORED:
        missing.append(f"fulltext-rag made {scored} scored RCS call(s); need >= {MIN_RCS_SCORED}")
    return missing
