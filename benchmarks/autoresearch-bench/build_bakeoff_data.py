#!/usr/bin/env python3
"""Q4-T19-BAKEOFF dataset builder: fixed pools + judge chunks for the local-model bake-off (autoresearch-bench-s42).

Two stages (python build_bakeoff_data.py pools | chunks | all):

  pools   per task (40: 20 Deep + 20 Wide) the candidate pool = union of the Stage 1 pools (Sonnet seeds, keyword
          seeds, snowball / co-citation / lineage expansions), title + abstract per paper, with the gold paper(s) added
          where the pools miss them so every slot is scored on where the right paper lands. Writes
          data/bakeoff/pools.json (NO gold marker: the pools are what the slots read), data/bakeoff/labels.json
          (gold and hard-negative ids) and pool_sources.json (which source listed each paper; "added" marks
          injected gold), both scoring harness only, plus data/bakeoff/manifest.json.
  chunks  per Deep task (non-None) the judge set = the gold paper + 4 hard negatives (wrong papers Sonnet submitted,
          else ranked highly); each PDF is downloaded and chunked as fulltext-rag does (paper-qa), and the top-10 chunks
          by the CURRENT embedder (mechanisms/embed.py) are kept so every judge reads identical chunks. Writes
          data/bakeoff/judge_chunks.json (no gold marker either).

Gold is read here and only here (plus the scoring harness); agents under test never see it. The pure helpers
(merge_pool, inject_gold, select_hard_negatives, ...) are covered by test_bakeoff_data.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import eval_submission as ev  # noqa: E402

BENCH_ID = "autoresearch-bench-s42"
OUT_DIR = ROOT / "data" / "bakeoff"
N_NEG = 4
TOP_CHUNKS = 10
SEED_SALT = "bakeoff-v1:"
SOURCES = ("sonnet_seed", "keyword_seed", "snowball", "cocite_ppr", "lineage")


# --- paper identity ----------------------------------------------------------------------------
def canon(p: dict[str, Any]) -> dict[str, str]:
    """eval_submission's canonical form (arxiv id / doi / title), the identity the scorer uses."""
    return ev.canonicalize_paper({k: p.get(k) for k in ("title", "arxiv_id", "doi", "openalex_id")})


def same_paper(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return ev.papers_match(canon(a), canon(b))


def cid_of(p: dict[str, Any]) -> str:
    """Stable candidate id: OpenAlex W-id, else arxiv:<id>, else doi:<doi>, else t:<sha of title>."""
    oa = ev.normalize_openalex_id(p.get("openalex_id"))
    if oa:
        return oa
    aid = ev.normalize_arxiv_id(p.get("arxiv_id"))
    if aid:
        return "arxiv:" + aid
    doi = ev.normalize_doi(p.get("doi"))
    if doi:
        return "doi:" + doi
    return "t:" + hashlib.sha256(ev.normalize_title(p.get("title")).encode()).hexdigest()[:16]


# --- pool merge / gold injection (pure) ---------------------------------------------------------
def merge_pool(sources: dict[str, Iterable[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Union of source lists, deduped by identity (arxiv id, doi, openalex id, or title). Each row keeps the
    union of the sources that listed it and the first non-empty value of every field."""
    rows: list[dict[str, Any]] = []
    index: dict[str, int] = {}

    def keys(p: dict[str, Any]) -> list[str]:
        c = canon(p)
        ks = []
        if c["openalex_id"]:
            ks.append("o:" + c["openalex_id"])
        if c["arxiv_id"]:
            ks.append("a:" + c["arxiv_id"])
        if c["doi"]:
            ks.append("d:" + c["doi"])
        if c["norm_title"]:
            ks.append("t:" + c["norm_title"])
        return ks

    for name, papers in sources.items():
        for p in papers:
            if not (p.get("title") or p.get("arxiv_id") or p.get("doi") or p.get("openalex_id")):
                continue
            ks = keys(p)
            hit = next((index[k] for k in ks if k in index), None)
            if hit is None:
                rows.append({"title": "", "abstract": "", "arxiv_id": "", "doi": "", "openalex_id": "", "year": None,
                             "sources": []})
                hit = len(rows) - 1
            row = rows[hit]
            for f in ("title", "abstract", "arxiv_id", "doi", "openalex_id", "year"):
                if not row[f] and p.get(f):
                    row[f] = p[f]
            if name not in row["sources"]:
                row["sources"].append(name)
            for k in keys(row):
                index.setdefault(k, hit)
    return rows


def gold_in_pool(gold: dict[str, str], pool: Sequence[dict[str, Any]]) -> int | None:
    for i, p in enumerate(pool):
        if ev.papers_match(gold, canon(p)):
            return i
    return None


def split_identities(golds: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    """The scorer accepts a paper that matches a gold's title OR its arXiv id / DOI, and the benchmark's answer and
    arxiv_id lists are not always aligned (answer[i] and arxiv_id[i] can name different papers). So a gold with both
    a title and an id is checked, and injected, as two identities: id first (resolved exactly), then title."""
    out: list[dict[str, str]] = []
    for g in golds:
        has_id = bool(g.get("arxiv_id") or g.get("doi"))
        if has_id and g.get("title"):
            out.append(dict(g, title="", norm_title="", full_title=g["title"]))
            out.append(dict(g, arxiv_id="", doi=""))
        else:
            out.append(g)
    return out


def inject_gold(pool: list[dict[str, Any]], golds: Sequence[dict[str, str]],
                resolve: Callable[[dict[str, str]], dict[str, Any] | None]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Add each gold paper the pool misses (resolve(gold) -> a paper record with title/abstract, or None when it
    cannot be resolved; then the gold's own title/ids with no abstract are used). Returns (pool, injected rows).
    Injected rows carry sources == ["gold_injected"] only in the returned list, never in the pool, so the pool
    does not reveal which rows were added."""
    pool = list(pool)
    injected: list[dict[str, Any]] = []
    for g in split_identities(golds):
        if gold_in_pool(g, pool) is not None:
            continue
        rec = resolve(g) or {}
        row = {"title": rec.get("title") or g.get("title") or g.get("full_title", ""), "abstract": rec.get("abstract", ""),
               "arxiv_id": rec.get("arxiv_id") or g.get("arxiv_id", ""), "doi": rec.get("doi") or g.get("doi", ""),
               "openalex_id": rec.get("openalex_id", ""), "year": rec.get("year"), "sources": ["added"]}
        pool.append(row)
        injected.append(dict(row, resolved=bool(rec)))
    return pool, injected


def shuffled(pool: Sequence[dict[str, Any]], task_id: str) -> list[dict[str, Any]]:
    """Deterministic order that does not depend on source order, so an appended gold is not recognisable by position."""
    return sorted(pool, key=lambda p: hashlib.sha256((SEED_SALT + task_id + cid_of(p)).encode()).hexdigest())


# --- hard negatives (pure) -----------------------------------------------------------------------
def select_hard_negatives(golds: Sequence[dict[str, str]], sonnet_runs: Sequence[Sequence[dict[str, Any]]],
                          ranked: Iterable[dict[str, Any]], eligible: Callable[[dict[str, Any]], bool] = lambda p: True,
                          n: int = N_NEG) -> list[dict[str, Any]]:
    """n wrong papers: first those Sonnet actually submitted (most runs first, then first-seen order), then the
    highest-ranked papers (keyword ranking, then the current embedder's ranking of the pool). Gold matches are never chosen; each paper once;
    papers failing eligible() (no arXiv id / PDF) are skipped."""
    seen: list[dict[str, Any]] = []
    votes: list[int] = []
    for run in sonnet_runs:
        for p in run:
            for i, q in enumerate(seen):
                if same_paper(p, q):
                    votes[i] += 1
                    break
            else:
                seen.append(p)
                votes.append(1)
    order = sorted(range(len(seen)), key=lambda i: (-votes[i], i))
    chosen: list[dict[str, Any]] = []
    for tier, cands in (("sonnet_submitted", [seen[i] for i in order]), (None, ranked)):  # ranked may be a lazy iterable
        for p in cands:
            if len(chosen) >= n:
                return chosen
            if any(ev.papers_match(g, canon(p)) for g in golds) or any(same_paper(p, c) for c in chosen):
                continue
            if not eligible(p):
                continue
            chosen.append(dict(p, negative_tier=tier or p.get("tier") or "ranked_highly"))
    return chosen


# --- loading the Stage 1 pools ------------------------------------------------------------------
def load_tasks(path: Path = ROOT / "tasks.jsonl") -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _paper(p: dict[str, Any]) -> dict[str, Any]:
    return {"title": p.get("title") or "", "arxiv_id": p.get("arxiv_id") or "", "doi": p.get("doi") or "",
            "openalex_id": p.get("openalex_id") or "", "year": p.get("year")}


def load_sources(task_ids: Sequence[str], root: Path = ROOT) -> tuple[dict[str, dict[str, list[dict[str, Any]]]], dict[str, dict[str, list[dict[str, Any]]]]]:
    """(per task -> source -> papers, per task -> sonnet run -> submitted papers)."""
    out: dict[str, dict[str, list[dict[str, Any]]]] = {t: {s: [] for s in SOURCES} for t in task_ids}
    sonnet: dict[str, dict[str, list[dict[str, Any]]]] = {t: {} for t in task_ids}

    def put(t: str, src: str, papers: Iterable[dict[str, Any]]) -> None:
        if t in out:
            out[t][src].extend(_paper(p) for p in papers)

    for s in json.loads((root / "data/sonnet_control_seeds.json").read_text())["submissions"]:
        put(s["task_id"], "sonnet_seed", s["papers"])
        if s["task_id"] in sonnet:
            sonnet[s["task_id"]][s["seed_run"]] = [_paper(p) for p in s["papers"]]
    for t, d in json.loads((root / "data/mechbench_seeds.json").read_text())["tasks"].items():
        put(t, "keyword_seed", d["ranked"])
    for key, d in json.loads((root / "data/mechbench_cache/snowball_stage1_rows.json").read_text()).items():
        put(key.split("|")[1], "snowball", d.get("revised") or [])
    co = json.loads((root / "results/stage1_cocite_ppr_submissions.json").read_text())
    for lst in [co["submissions"], *co["submissions_append"].values()]:
        for s in lst:
            put(s["task_id"], "cocite_ppr", s["papers"])
    for lst in json.loads((root / "results/stage1_lineage_submissions.json").read_text()).values():
        for s in lst:
            put(s["task_id"], "lineage", s["papers"])
    return out, sonnet


def abstract_of(work: dict[str, Any]) -> str:
    import lit_search as api
    return api._reconstruct_abstract(work.get("abstract_inverted_index")) or ""


def work_record(work: dict[str, Any]) -> dict[str, Any]:
    import lit_search as api
    return {"title": work.get("title") or work.get("display_name") or "", "abstract": abstract_of(work),
            "arxiv_id": api._extract_arxiv_from_work(work), "doi": ev.normalize_doi(work.get("doi")),
            "openalex_id": ev.normalize_openalex_id(work.get("id")), "year": work.get("publication_year")}


def scan_cache_works(cache_dirs: Sequence[Path], wanted_oa: set[str], wanted_arxiv: set[str]) -> dict[str, dict[str, Any]]:
    """Stream every cached OpenAlex response (one file at a time) and keep the work records of wanted papers,
    keyed by openalex id. Memory stays at the wanted set."""
    found: dict[str, dict[str, Any]] = {}
    for d in cache_dirs:
        for f in sorted(d.rglob("*")):
            if not f.is_file() or f.suffix in (".lock", ".last"):
                continue
            try:
                doc = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            works = doc.get("results") if isinstance(doc, dict) and "results" in doc else [doc]
            for w in works or []:
                if not isinstance(w, dict) or not str(w.get("id", "")).startswith("https://openalex.org/W"):
                    continue
                oa = ev.normalize_openalex_id(w["id"])
                if oa in found and found[oa]["abstract"]:
                    continue
                if oa in wanted_oa or (wanted_arxiv and ev.normalize_arxiv_id((w.get("ids") or {}).get("arxiv")) in wanted_arxiv):
                    rec = work_record(w)
                    if oa not in found or rec["abstract"]:
                        found[oa] = rec
    return found


# --- gold / missing-abstract resolution (network, cached by lit_search) --------------------------
ABSTRACT_CHARS = 1200
FETCH_BATCH = 50


def _clip(rec: dict[str, Any]) -> dict[str, Any]:
    rec["abstract"] = (rec.get("abstract") or "")[:ABSTRACT_CHARS]
    return rec


def fetch_openalex_batch(oa_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Work records for OpenAlex ids, FETCH_BATCH per request (lit_search's cached, key-authenticated GET)."""
    import urllib.parse

    import lit_search as api
    out: dict[str, dict[str, Any]] = {}
    for i in range(0, len(oa_ids), FETCH_BATCH):
        chunk = list(oa_ids[i:i + FETCH_BATCH])
        params = {"filter": "openalex:" + "|".join(chunk), "per-page": FETCH_BATCH,
                  "select": "id,display_name,title,abstract_inverted_index,ids,doi,publication_year,locations"}
        data = json.loads(api._http_get(f"{api.OPENALEX_API}/works?{urllib.parse.urlencode(params)}"))
        for w in data.get("results") or []:
            rec = work_record(w)
            out[rec["openalex_id"]] = rec
    return out


def resolve_title(title: str) -> dict[str, Any] | None:
    """Title-only gold identity: the first OpenAlex search hit whose title matches (the scorer's titles_match)."""
    import urllib.parse

    import lit_search as api
    if not title:
        return None
    try:
        params = {"search": title, "per-page": 5,
                  "select": "id,display_name,title,abstract_inverted_index,ids,doi,publication_year,locations"}
        for w in json.loads(api._http_get(f"{api.OPENALEX_API}/works?{urllib.parse.urlencode(params)}")).get("results") or []:
            rec = work_record(w)
            if ev.titles_match(title, rec["title"]):
                return rec
    except Exception as exc:
        print(f"  gold title {title[:40]!r}: unresolved ({exc})", file=sys.stderr)
    return None


def resolve_gold(g: dict[str, str]) -> dict[str, Any] | None:
    """Title + abstract for a gold paper: OpenAlex by arXiv DOI, then by arXiv landing page, then the arXiv API."""
    import urllib.parse

    import lit_search as api
    aid = g.get("arxiv_id") or ""
    if not aid:
        return resolve_title(g.get("title", ""))
    try:
        w = api.resolve_work(aid)
        if w:
            return work_record(w)
        params = {"filter": f"locations.landing_page_url:https://arxiv.org/abs/{aid}", "per-page": 1}
        res = json.loads(api._http_get(f"{api.OPENALEX_API}/works?{urllib.parse.urlencode(params)}")).get("results") or []
        if res:
            return work_record(res[0])
        hits = api.search_arxiv(f"id:{aid}", max_results=1)
        if hits:
            h = hits[0]
            return {"title": h.get("title", ""), "abstract": h.get("abstract", ""), "arxiv_id": aid, "doi": "",
                    "openalex_id": "", "year": None}
    except Exception as exc:  # network / API refusal: the gold keeps its own title and ids
        print(f"  gold {aid}: unresolved ({exc})", file=sys.stderr)
    return None


def git_head() -> str:
    return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def write_json(path: Path, doc: Any, indent: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=indent, separators=(",", ":") if indent is None else None) + "\n",
                    encoding="utf-8")


# --- stage: pools ---------------------------------------------------------------------------------
def build_pools(out_dir: Path = OUT_DIR, root: Path = ROOT) -> dict[str, Any]:
    tasks = load_tasks(root / "tasks.jsonl")
    ids = [t["task_id"] for t in tasks]
    srcs, _ = load_sources(ids, root)
    pools = {t: merge_pool(srcs[t]) for t in ids}

    wanted = {p["openalex_id"] for ps in pools.values() for p in ps if p["openalex_id"]}
    caches = [root / "data/mechbench_cache", root / "data/mechbench_cache_a", root / "data/mechbench_cache_b"]
    recs = scan_cache_works(caches, wanted, set())
    need = sorted(o for o in wanted if not (recs.get(o) or {}).get("abstract"))
    print(f"abstracts from caches: {len(wanted) - len(need)}/{len(wanted)}; fetching {len(need)} from OpenAlex", file=sys.stderr)
    fetched = fetch_openalex_batch(need)
    for o, r in fetched.items():
        if r["abstract"] or o not in recs:
            recs[o] = r
    for ps in pools.values():
        for p in ps:
            r = recs.get(p["openalex_id"])
            if r:
                for f in ("title", "abstract", "arxiv_id", "doi", "year"):
                    if not p[f] and r.get(f):
                        p[f] = r[f]
            _clip(p)

    out_pools: dict[str, Any] = {}
    pool_sources: dict[str, dict[str, list[str]]] = {}  # harness-only: which Stage 1 source listed a paper ("added" = injected gold)
    labels: dict[str, Any] = {}
    n_inj = 0
    for t in tasks:
        tid = t["task_id"]
        is_none, golds = ev.extract_gt_papers(t)
        pool, injected = inject_gold(pools[tid], golds, resolve_gold)
        for p in pool:
            _clip(p)
        pool = shuffled(pool, tid)
        for p in pool:
            p["cid"] = cid_of(p)
        gold_cids = [p["cid"] for p in pool if any(ev.papers_match(g, canon(p)) for g in golds)]
        n_inj += bool(injected)
        out_pools[tid] = {"type": t["type"], "question": t["question"], "n_papers": len(pool),
                          "papers": [{"cid": p["cid"], "title": p["title"], "abstract": p["abstract"],
                                      "arxiv_id": p["arxiv_id"], "year": p["year"]} for p in pool]}
        pool_sources[tid] = {p["cid"]: p["sources"] for p in pool}
        ranks = {c: i for i, c in enumerate(p["cid"] for p in pool)}
        labels[tid] = {"type": t["type"], "is_none": is_none, "n_gold": len(golds), "gold_cids": gold_cids,
                       "gold_injected": [{"title": r["title"], "arxiv_id": r["arxiv_id"], "resolved": r["resolved"]} for r in injected],
                       "gold_identities": len(split_identities(golds)),
                       "gold_identities_in_pool_before_injection": len(split_identities(golds)) - len(injected)}
        print(f"{tid}: pool {len(pool)}, gold {len(golds)}, injected {len(injected)}", file=sys.stderr)
    write_json(out_dir / "pools.json", {"benchmark_id": BENCH_ID, "abstract_chars": ABSTRACT_CHARS, "tasks": out_pools})
    write_json(out_dir / "pool_sources.json", {"note": "scoring harness only: which source listed each pool paper ('added' = injected gold, 'arxiv_query' = judge-set negative from an arXiv search)", "tasks": pool_sources})
    write_json(out_dir / "labels.json", {"note": "scoring harness only: gold and hard-negative ids; never given to agents/slots",
                                         "benchmark_id": BENCH_ID, "tasks": labels}, indent=1)
    return {"n_tasks": len(tasks), "pool_sizes": {t: v["n_papers"] for t, v in out_pools.items()},
            "tasks_with_gold_injected": n_inj,
            "gold_injected_total": sum(len(v["gold_injected"]) for v in labels.values()),
            "gold_unresolved": sum(1 for v in labels.values() for g in v["gold_injected"] if not g["resolved"]),
            "papers_without_abstract": sum(1 for v in out_pools.values() for p in v["papers"] if not p["abstract"]),
            "papers_total": sum(v["n_papers"] for v in out_pools.values())}


# --- stage: judge chunks ---------------------------------------------------------------------------
def gpu_free_mib() -> int | None:
    r = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"], capture_output=True, text=True)
    try:
        return int(r.stdout.strip().splitlines()[0])
    except (ValueError, IndexError):
        return None


def parse_pdf_chunks(pdf: Path, aid: str) -> list[dict[str, str]]:
    """The paper's chunks exactly as fulltext-rag makes them (paper-qa Docs.aadd with the same Settings and the
    shared nomic embedding slot). A fresh Docs per paper, so nothing accumulates across papers."""
    import asyncio
    import contextlib
    import io

    from paperqa import Docs

    from mechanisms import fulltext_rag as fr
    from mechanisms import llm_base_url

    async def go() -> list[dict[str, str]]:
        docs = Docs()
        await docs.aadd(pdf, citation=f"arXiv:{aid}", docname=aid, dockey=aid, title=f"arXiv:{aid}",
                        settings=fr.make_settings(llm_base_url()), embedding_model=fr.make_embedding_model())
        return [{"name": t.name, "text": t.text} for t in docs.texts]

    fr._quiet()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return asyncio.run(go())


def top_chunks(question: str, chunks: Sequence[dict[str, str]], k: int = TOP_CHUNKS,
               scorer: Callable[[str, list[str]], list[float]] | None = None) -> list[dict[str, Any]]:
    """The k chunks most similar to the question by the current embedder (stable on ties: earlier chunk first)."""
    if scorer is None:
        scorer = embedder_scores
    scores = scorer(question, [c["text"] for c in chunks])
    order = sorted(range(len(chunks)), key=lambda i: (-scores[i], i))[:k]
    return [{"rank": r + 1, "chunk": chunks[i]["name"], "similarity": round(scores[i], 5), "text": chunks[i]["text"]}
            for r, i in enumerate(order)]


def embedder_scores(question: str, texts: list[str]) -> list[float]:
    from mechanisms import embed

    try:
        return embed.similarity(question, texts, batch_size=16)[0]
    except RuntimeError as exc:  # the GPU is shared with another tenant: fall back to CPU, same model
        if "out of memory" not in str(exc).lower():
            raise
        import torch

        from mechanisms import fulltext_rag as fr

        torch.cuda.empty_cache()
        m = fr._cpu_model()
        q = m.encode(["search_query: " + question], normalize_embeddings=True)
        d = m.encode(["search_document: " + (x or "") for x in texts], normalize_embeddings=True, batch_size=4)
        return [float(s) for s in (d @ q[0]).tolist()]


def build_chunks(out_dir: Path = OUT_DIR, root: Path = ROOT) -> dict[str, Any]:
    import lit_search as api
    from mechanisms import fulltext_rag as fr

    free = gpu_free_mib()
    print(f"GPU free before loading the embedder: {free} MiB", file=sys.stderr)
    if free is not None and free < 3000:
        raise SystemExit(f"only {free} MiB GPU free; need ~3 GiB for the embedder (shared GPU), try later")
    tasks = [t for t in load_tasks(root / "tasks.jsonl") if t["type"] == "deep"]
    srcs, sonnet = load_sources([t["task_id"] for t in tasks], root)
    pools = json.loads((out_dir / "pools.json").read_text())["tasks"]
    labels = json.loads((out_dir / "labels.json").read_text())
    pdf_dir = api.CACHE_DIR / "fulltext-pdfs"
    chunk_cache = api.CACHE_DIR / "bakeoff-chunks"
    chunk_cache.mkdir(parents=True, exist_ok=True)

    def paper_chunks(aid: str) -> list[dict[str, str]] | None:
        """All chunks of an arXiv paper (cached on disk), None when the PDF cannot be fetched or parsed."""
        f = chunk_cache / f"{aid}.json"
        if f.exists():
            return json.loads(f.read_text())
        try:
            pdf = fr.fetch_pdf(aid, pdf_dir, api)
            chunks = parse_pdf_chunks(pdf, aid)
        except Exception as exc:
            print(f"    {aid}: no chunks ({str(exc)[:100]})", file=sys.stderr)
            return None
        if not chunks:
            return None
        f.write_text(json.dumps(chunks), encoding="utf-8")
        return chunks

    out: dict[str, Any] = {}
    skipped: dict[str, str] = {}
    extra_pool: dict[str, list[dict[str, Any]]] = {}
    for t in tasks:
        tid = t["task_id"]
        lab = labels["tasks"][tid]
        if lab["is_none"]:
            skipped[tid] = "is_none task: no gold paper"
            continue
        pool_rows = pools[tid]["papers"]
        by_cid = {p["cid"]: p for p in pool_rows}
        gold_row = by_cid[lab["gold_cids"][0]]
        print(f"{tid}: gold {gold_row['arxiv_id']}", file=sys.stderr)
        if not gold_row["arxiv_id"] or paper_chunks(gold_row["arxiv_id"]) is None:
            skipped[tid] = "gold PDF unavailable"
            continue
        _, golds = ev.extract_gt_papers(t)

        def with_pool_ids(p: dict[str, Any]) -> dict[str, Any]:
            for row in pool_rows:
                if same_paper(p, row):
                    return dict(p, arxiv_id=row["arxiv_id"] or p.get("arxiv_id", ""), cid=row["cid"], abstract=row["abstract"])
            return dict(p, cid=cid_of(p), abstract="")

        runs = [[with_pool_ids(p) for p in papers] for papers in sonnet[tid].values()]
        def ranked() -> Iterable[dict[str, Any]]:
            """Highly ranked wrong papers: the plain keyword ranking first, then (only if that runs out of papers
            with a parseable PDF) the pool ranked by the current embedder on title + abstract."""
            for q in srcs[tid]["keyword_seed"]:
                yield dict(with_pool_ids(q), tier="keyword_rank")
            usable = [r for r in pool_rows if r["arxiv_id"] and r["abstract"] and r["cid"] != gold_row["cid"]]
            sims = embedder_scores(t["question"], [f"{r['title']}. {r['abstract']}" for r in usable])
            for i in sorted(range(len(usable)), key=lambda i: (-sims[i], i)):
                yield dict(usable[i], tier="embedder_rank")
            # last resort for pools of mostly non-arXiv papers (e.g. tasks Sonnet left blank): the pool papers closest
            # to the question that have no arXiv id yet, looked up on arXiv by title (at most 30 lookups)
            rest = [r for r in pool_rows if not r["arxiv_id"] and r["title"] and r["cid"] != gold_row["cid"]]
            rs = embedder_scores(t["question"], [f"{r['title']}. {r['abstract']}" for r in rest])
            for i in sorted(range(len(rest)), key=lambda i: (-rs[i], i))[:30]:
                try:
                    hits = api.search_arxiv(rest[i]["title"], max_results=3)
                except Exception:
                    continue
                hit = next((h for h in hits if h.get("arxiv_id") and ev.titles_match(rest[i]["title"], h.get("title", ""))), None)
                if hit:
                    yield dict(rest[i], arxiv_id=hit["arxiv_id"], tier="embedder_rank_arxiv_lookup")
            # still short: the pool has no on-topic arXiv papers (the keyword seeds of these tasks are off-topic), so use
            # what a search on the task's own query returns; these papers are added to the pool as well
            import mechbench

            for h in api.search_arxiv(mechbench.build_query(t["question"]), max_results=20):
                if h.get("arxiv_id") and h.get("abstract") and not same_paper(h, gold_row):
                    row = {"title": h["title"], "abstract": h["abstract"][:ABSTRACT_CHARS], "arxiv_id": h["arxiv_id"],
                           "year": (h.get("published") or "")[:4] and int(h["published"][:4]), "sources": ["arxiv_query"]}
                    row["cid"] = cid_of(row)
                    extra_pool.setdefault(tid, []).append(row)
                    yield dict(row, tier="arxiv_query_search")

        negs = select_hard_negatives(golds, runs, ranked(),
                                     eligible=lambda p: bool(p.get("arxiv_id")) and paper_chunks(p["arxiv_id"]) is not None)
        if len(negs) < N_NEG:
            skipped[tid] = f"only {len(negs)} hard negatives with a parseable PDF"
            continue
        members = [(dict(gold_row, cid=gold_row["cid"]), "gold")] + [(n, n["negative_tier"]) for n in negs]
        papers_out = []
        for p, role in members:
            chunks = paper_chunks(p["arxiv_id"])
            papers_out.append({"cid": p["cid"], "title": p["title"], "arxiv_id": p["arxiv_id"], "n_chunks_total": len(chunks),
                               "chunks": top_chunks(t["question"], chunks), "_role": role})
        papers_out.sort(key=lambda x: hashlib.sha256((SEED_SALT + tid + x["cid"]).encode()).hexdigest())
        lab["judge_set"] = {"gold_cid": gold_row["cid"],
                            "negatives": [{"cid": x["cid"], "tier": x["_role"]} for x in papers_out if x["_role"] != "gold"]}
        for x in papers_out:
            x.pop("_role")
        out[tid] = {"question": t["question"], "n_chunks_kept": TOP_CHUNKS, "papers": papers_out}
        print(f"  {tid}: judge set of {len(papers_out)}; negative tiers {[n['tier'] for n in lab['judge_set']['negatives']]}", file=sys.stderr)
    added = 0
    pools_doc = json.loads((out_dir / "pools.json").read_text())
    psrc = json.loads((out_dir / "pool_sources.json").read_text())["tasks"]
    for tid, rows in extra_pool.items():
        used = {x["cid"] for x in out.get(tid, {}).get("papers", [])}
        have = pools_doc["tasks"][tid]["papers"]
        for row in rows:
            if row["cid"] in used and not any(same_paper(row, q) for q in have):
                have.append({k: row[k] for k in ("cid", "title", "abstract", "arxiv_id", "year")})
                psrc[tid][row["cid"]] = row["sources"]
                added += 1
        have.sort(key=lambda q: hashlib.sha256((SEED_SALT + tid + q["cid"]).encode()).hexdigest())
        pools_doc["tasks"][tid]["n_papers"] = len(have)
    if added:
        write_json(out_dir / "pools.json", pools_doc)
        write_json(out_dir / "pool_sources.json", dict(json.loads((out_dir / "pool_sources.json").read_text()), tasks=psrc))
    write_json(out_dir / "judge_chunks.json", {"benchmark_id": BENCH_ID, "embedder": "nomic-ai/nomic-embed-text-v1.5",
                                               "chunker": "paper-qa Docs.aadd via mechanisms.fulltext_rag (same Settings)",
                                               "top_chunks_per_paper": TOP_CHUNKS, "tasks": out})
    write_json(out_dir / "labels.json", labels, indent=1)
    return {"judge_sets": len(out), "skipped": skipped, "pool_papers_added_from_arxiv_query": added}


def build_manifest(out_dir: Path = OUT_DIR, root: Path = ROOT) -> dict[str, Any]:
    pools = json.loads((out_dir / "pools.json").read_text())
    chunks = json.loads((out_dir / "judge_chunks.json").read_text())
    labels = json.loads((out_dir / "labels.json").read_text())["tasks"]
    inputs = ["tasks.jsonl", "data/sonnet_control_seeds.json", "data/mechbench_seeds.json", "results/stage1_cocite_ppr_submissions.json",
              "results/stage1_lineage_submissions.json", "data/mechbench_cache/snowball_stage1_rows.json"]
    tiers: dict[str, int] = {}
    for v in labels.values():
        for n in (v.get("judge_set") or {}).get("negatives", []):
            tiers[n["tier"]] = tiers.get(n["tier"], 0) + 1
    src_counts: dict[str, int] = {}
    for v in json.loads((out_dir / "pool_sources.json").read_text())["tasks"].values():
        for srcs_ in v.values():
            for s in srcs_:
                src_counts[s] = src_counts.get(s, 0) + 1
    man = {
        "dataset": "bakeoff-v1", "benchmark_id": BENCH_ID, "task": "Q4-T19-BAKEOFF", "builder": "build_bakeoff_data.py",
        "builder_git_head": git_head(),
        "inputs_sha256": {f: hashlib.sha256((root / f).read_bytes()).hexdigest() for f in inputs},
        "files": {f: {"bytes": (out_dir / f).stat().st_size, "sha256": hashlib.sha256((out_dir / f).read_bytes()).hexdigest()}
                  for f in ("pools.json", "judge_chunks.json", "labels.json", "pool_sources.json")},
        "pools": {"tasks": len(pools["tasks"]), "papers_total": sum(v["n_papers"] for v in pools["tasks"].values()),
                  "papers_without_abstract": sum(1 for v in pools["tasks"].values() for q in v["papers"] if not q["abstract"]),
                  "abstract_chars": pools["abstract_chars"], "rows_by_source": src_counts,
                  "tasks_with_gold_injected": sum(1 for v in labels.values() if v["gold_injected"]),
                  "gold_rows_injected": sum(len(v["gold_injected"]) for v in labels.values()),
                  "gold_rows_injected_unresolved_no_abstract": sum(1 for v in labels.values() for g in v["gold_injected"] if not g["resolved"])},
        "judge_chunks": {"deep_tasks_with_judge_set": len(chunks["tasks"]),
                         "excluded": {t: "is_none: no gold paper" for t, v in labels.items() if v["is_none"]},
                         "papers_per_set": N_NEG + 1, "chunks_per_paper": TOP_CHUNKS, "embedder": chunks["embedder"],
                         "chunker": chunks["chunker"], "negative_tiers": tiers},
        "notes": ["pools.json and judge_chunks.json carry no gold marker and are shuffled by a fixed hash; gold and hard-negative ids are in labels.json (scoring harness only)",
                  "the benchmark's answer and arxiv_id lists are not always index-aligned, so both identities of a gold are injected (the scorer accepts either)",
                  "not recorded in Theorycraft: this is tool selection, not a test of TH-111..115"],
    }
    write_json(out_dir / "manifest.json", man, indent=1)
    return man


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["pools", "chunks", "manifest", "all"])
    args = ap.parse_args()
    t0 = time.time()
    summary: dict[str, Any] = {}
    if args.stage in ("pools", "all"):
        summary["pools"] = build_pools()
    if args.stage in ("chunks", "all"):
        summary["chunks"] = build_chunks()
    if args.stage in ("manifest", "chunks", "all"):
        summary["manifest"] = build_manifest()
    summary["wall_s"] = round(time.time() - t0, 1)
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
