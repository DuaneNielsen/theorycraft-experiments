#!/usr/bin/env python3
"""Zero-dependency academic literature search CLI backed by arXiv and OpenAlex APIs.

Does NOT use unauthenticated Semantic Scholar (which is 429 rate-limited).
Used by AutoResearchBench agent workspaces across control and TH-111..TH-115 arms.

Subcommands:
  search-arxiv <query> [--max 10]
  search-openalex <query> [--max 10] [--from-year Y] [--to-year Y]
  get-work <id>
  citations <openalex_id_or_arxiv_id> [--direction both|forward|backward] [--max 25]
  related <openalex_id_or_arxiv_id> [--max 25]
  author-works <author_name_or_id> [--max 20]
  verify-id <id>
  submit <id> [<id> ...] | submit --none     write submission.json (TH-117 lean harness)

Set LIT_SEARCH_LEAN=1 for lean output (300-char abstracts, at most 8 rows, compact JSON).

Mechanism subcommands (Q4 fair re-test, one module each in mechanisms/): snowball, cocite-ppr,
lineage, fulltext-rag, rerank. Each writes a .mechanism/<cmd>-<n>.json trace and prints its output
between two `MECHANISM_OUTPUT <sha8>` lines.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

USER_AGENT = "AutoResearchBench-LitSearch/1.0 (mailto:research-eval@localhost)"
ARXIV_API = "https://export.arxiv.org/api/query"
OPENALEX_API = "https://api.openalex.org"

_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
_ARXIV_ID_RE = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?")


# Shared response cache and arXiv pacing live OUTSIDE every agent sandbox (default
# ~/.cache/lit-search) so concurrent agents reuse each other's API responses instead of
# spending the per-IP / per-key budget again. Only successful responses are cached.
CACHE_DIR = Path(os.environ.get("LIT_SEARCH_CACHE") or Path.home() / ".cache" / "lit-search")
CACHE_TTL_S = 7 * 24 * 3600
ARXIV_MIN_INTERVAL_S = 3.1  # arXiv API terms: at most one request every 3 seconds
# A caller never queues longer than this for an arXiv slot: search falls back to OpenAlex instead,
# so search latency does not grow with the number of concurrent agents (an arm-vs-arm confound).
ARXIV_MAX_QUEUE_S = 8.0
ARXIV_VERIFY_MAX_QUEUE_S = 60.0
MAX_ATTEMPTS = 4
MAX_RETRY_SLEEP_S = 30.0

# Per-process HTTP counters, recorded in mechanism traces (OpenAlex calls spent per mechanism call).
HTTP_STATS = {"openalex_calls": 0, "arxiv_calls": 0, "cache_hits": 0}


# Printed only when an API actually refuses; built at runtime so this source file (which agents
# may read) never contains the marker the runners scan transcripts for.
OUTAGE_MARKER = "LIT_SEARCH" + "_OUTAGE"


class ApiUnavailable(RuntimeError):
    """The API refused or failed (rate limit, budget, 5xx, network): NOT evidence a paper is absent."""


class BadRequest(RuntimeError):
    """The API rejected the request as malformed (HTTP 4xx other than 404/429): a caller error, not an outage."""


class ArxivBusy(ApiUnavailable):
    """The shared arXiv slot queue is longer than the caller's limit (local pacing, not an API refusal)."""


def _cache_path(url: str) -> Path:
    return CACHE_DIR / hashlib.sha256(url.encode("utf-8")).hexdigest()[:40]


def _cache_get(url: str) -> str | None:
    p = _cache_path(url)
    try:
        if time.time() - p.stat().st_mtime > CACHE_TTL_S:
            return None
        return p.read_text(encoding="utf-8")
    except OSError:
        return None


def _cache_put(url: str, body: str) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        p = _cache_path(url)
        tmp = p.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def _arxiv_pace(max_queue_s: float = ARXIV_MAX_QUEUE_S) -> None:
    """Reserve the next arXiv slot (>= ARXIV_MIN_INTERVAL_S after the last one reserved by ANY process)
    and sleep until it, holding the lock only to reserve. Raise ArxivBusy rather than wait > max_queue_s."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = CACHE_DIR / "arxiv.last"
    with open(CACHE_DIR / "arxiv.lock", "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            try:
                last = float(stamp.read_text() or 0)
            except (OSError, ValueError):
                last = 0.0
            now = time.time()
            slot = max(now, last + ARXIV_MIN_INTERVAL_S)
            if slot - now > max_queue_s:
                raise ArxivBusy(f"arXiv slot queue {slot - now:.0f}s > {max_queue_s:.0f}s")
            stamp.write_text(str(slot))
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    wait = slot - time.time()
    if wait > 0:
        time.sleep(wait)


def _headers(url: str) -> dict[str, str]:
    h = {"User-Agent": USER_AGENT, "Accept": "application/json, application/atom+xml"}
    key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if key and url.startswith(OPENALEX_API):
        h["Authorization"] = f"Bearer {key}"
    return h


def _http_get(url: str, timeout: float = 20.0, arxiv_max_queue_s: float = ARXIV_MAX_QUEUE_S) -> str:
    """GET with shared cache, arXiv pacing and retry. 404 raises HTTPError; refusals raise ApiUnavailable."""
    cached = _cache_get(url)
    if cached is not None:
        HTTP_STATS["cache_hits"] += 1
        return cached
    last_err = ""
    for attempt in range(MAX_ATTEMPTS):
        HTTP_STATS["arxiv_calls" if url.startswith(ARXIV_API) else "openalex_calls"] += 1
        if url.startswith(ARXIV_API):
            _arxiv_pace(arxiv_max_queue_s)
        req = urllib.request.Request(url, headers=_headers(url))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
            _cache_put(url, body)
            return body
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            last_err = f"HTTP {exc.code} {detail}".strip()
            if 400 <= exc.code < 500 and exc.code != 429:
                raise BadRequest(last_err) from exc
            if exc.code not in (429, 500, 502, 503, 504):
                raise ApiUnavailable(last_err) from exc
            if "daily_budget" in detail or "Insufficient budget" in detail:
                raise ApiUnavailable(f"OpenAlex daily budget exhausted: {last_err}") from exc
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            try:
                delay = float(retry_after) if retry_after else 2.0 * (2 ** attempt)
            except ValueError:
                delay = 2.0 * (2 ** attempt)
            if delay > MAX_RETRY_SLEEP_S:
                raise ApiUnavailable(last_err) from exc
            time.sleep(delay)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = f"network: {exc}"
            time.sleep(2.0 * (2 ** attempt))
    raise ApiUnavailable(f"gave up after {MAX_ATTEMPTS} attempts: {last_err}")


def _reconstruct_abstract(inv_idx: dict[str, list[int]] | None) -> str:
    if not isinstance(inv_idx, dict) or not inv_idx:
        return ""
    max_pos = max((max(v) for v in inv_idx.values() if v), default=-1)
    if max_pos < 0:
        return ""
    words = [""] * (max_pos + 1)
    for word, positions in inv_idx.items():
        for pos in positions:
            if 0 <= pos <= max_pos:
                words[pos] = word
    return " ".join(w for w in words if w)


def _extract_arxiv_from_work(work: dict[str, Any]) -> str:
    ids = work.get("ids") or {}
    for key in ("arxiv", "doi", "openalex"):
        val = str(ids.get(key) or "")
        m = _ARXIV_ID_RE.search(val)
        if m and ("arxiv" in val.lower() or "10.48550" in val.lower()):
            return m.group(1)
    for loc in (work.get("locations") or []):
        for field in ("landing_page_url", "pdf_url"):
            val = str(loc.get(field) or "")
            if "arxiv.org" in val.lower():
                m = _ARXIV_ID_RE.search(val)
                if m:
                    return m.group(1)
    return ""


# Lean output mode (LIT_SEARCH_LEAN=1, set by the TH-117 runner): short abstracts, fewer rows, no indentation.
# It only trims what the agent reads; the API calls, cache and logging are the same.
LEAN_ENV = "LIT_SEARCH_LEAN"
LEAN_ABSTRACT_CHARS = 300
LEAN_MAX_ROWS = 8
LEAN_AUTHORS = 3


def lean_mode() -> bool:
    return os.environ.get(LEAN_ENV, "").strip() not in ("", "0")


def _summarize_openalex_work(work: dict[str, Any], include_abstract: bool = True) -> dict[str, Any]:
    oa_id = str(work.get("id") or "").rsplit("/", 1)[-1]
    doi = str(work.get("doi") or "").replace("https://doi.org/", "").strip()
    authors = [
        (a.get("author") or {}).get("display_name", "")
        for a in (work.get("authorships") or [])[:8]
    ]
    if lean_mode():
        lean: dict[str, Any] = {
            "openalex_id": oa_id,
            "arxiv_id": _extract_arxiv_from_work(work),
            "doi": doi,
            "title": str(work.get("display_name") or work.get("title") or "").strip(),
            "year": work.get("publication_year"),
            "authors": [a for a in authors if a][:LEAN_AUTHORS],
            "cited_by_count": work.get("cited_by_count", 0),
        }
        if include_abstract:
            lean["abstract"] = _reconstruct_abstract(work.get("abstract_inverted_index"))[:LEAN_ABSTRACT_CHARS]
        return lean
    out: dict[str, Any] = {
        "openalex_id": oa_id,
        "arxiv_id": _extract_arxiv_from_work(work),
        "doi": doi,
        "title": str(work.get("display_name") or work.get("title") or "").strip(),
        "year": work.get("publication_year"),
        "authors": [a for a in authors if a],
        "cited_by_count": work.get("cited_by_count", 0),
        "referenced_works_count": len(work.get("referenced_works") or []),
    }
    if include_abstract:
        abstract = _reconstruct_abstract(work.get("abstract_inverted_index"))
        out["abstract"] = abstract[:1200]
    return out


def search_arxiv(query: str, max_results: int = 10) -> list[dict[str, Any]]:
    params = urllib.parse.urlencode(
        {
            "search_query": f"all:{query}",
            "start": 0,
            "max_results": max_results,
            "sortBy": "relevance",
            "sortOrder": "descending",
        }
    )
    try:
        xml_text = _http_get(f"{ARXIV_API}?{params}")
    except ApiUnavailable:
        return search_openalex(query, max_results=max_results)
    root = ET.fromstring(xml_text)
    results: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", _ATOM_NS):
        raw_id = (entry.findtext("atom:id", "", _ATOM_NS) or "").strip()
        m = _ARXIV_ID_RE.search(raw_id)
        aid = m.group(1) if m else raw_id.rsplit("/", 1)[-1]
        title = " ".join((entry.findtext("atom:title", "", _ATOM_NS) or "").split())
        abstract = " ".join((entry.findtext("atom:summary", "", _ATOM_NS) or "").split())
        published = (entry.findtext("atom:published", "", _ATOM_NS) or "")[:10]
        authors = [
            (a.findtext("atom:name", "", _ATOM_NS) or "").strip()
            for a in entry.findall("atom:author", _ATOM_NS)
        ]
        cats = [c.attrib.get("term", "") for c in entry.findall("atom:category", _ATOM_NS)]
        results.append(
            {
                "arxiv_id": aid,
                "title": title,
                "published": published,
                "authors": [a for a in authors if a][:(LEAN_AUTHORS if lean_mode() else 8)],
                "categories": [c for c in cats if c][:5],
                "abstract": abstract[:(LEAN_ABSTRACT_CHARS if lean_mode() else 1200)],
            }
        )
    return results


def search_openalex(
    query: str,
    max_results: int = 10,
    from_year: int | None = None,
    to_year: int | None = None,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"search": query, "per-page": max_results}
    filters: list[str] = []
    if from_year is not None:
        filters.append(f"from_publication_date:{from_year}-01-01")
    if to_year is not None:
        filters.append(f"to_publication_date:{to_year}-12-31")
    if filters:
        params["filter"] = ",".join(filters)
    url = f"{OPENALEX_API}/works?{urllib.parse.urlencode(params)}"
    data = json.loads(_http_get(url))
    return [_summarize_openalex_work(w) for w in (data.get("results") or [])]


def resolve_work(identifier: str) -> dict[str, Any] | None:
    ident = identifier.strip()
    if ident.upper().startswith("W") and ident[1:].isdigit():
        url = f"{OPENALEX_API}/works/{ident.upper()}"
    elif ident.lower().startswith("10.") or "doi.org/" in ident.lower():
        doi = ident.lower().split("doi.org/")[-1]
        url = f"{OPENALEX_API}/works/https://doi.org/{urllib.parse.quote(doi, safe='/')}"
    else:
        m = _ARXIV_ID_RE.search(ident)
        if m:
            aid = m.group(1)
            # Try OpenAlex via arXiv DOI (10.48550/arXiv.<id>)
            url = f"{OPENALEX_API}/works/https://doi.org/10.48550/arXiv.{aid}"
        else:
            return None
    try:
        return json.loads(_http_get(url))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def cmd_citations(identifier: str, direction: str = "both", max_results: int = 25) -> dict[str, Any]:
    work = resolve_work(identifier)
    if not work:
        return {"error": f"Could not resolve work '{identifier}' in OpenAlex", "backward": [], "forward": []}

    oa_id = str(work.get("id") or "").rsplit("/", 1)[-1]
    out: dict[str, Any] = {"seed": _summarize_openalex_work(work, include_abstract=False), "backward": [], "forward": []}

    if direction in ("both", "backward"):
        ref_ids = [r.rsplit("/", 1)[-1] for r in (work.get("referenced_works") or [])[:max_results]]
        if ref_ids:
            filt = "|".join(ref_ids)
            url = f"{OPENALEX_API}/works?filter=openalex:{urllib.parse.quote(filt)}&per-page={len(ref_ids)}"
            data = json.loads(_http_get(url))
            out["backward"] = [_summarize_openalex_work(w, include_abstract=False) for w in (data.get("results") or [])]

    if direction in ("both", "forward"):
        url = f"{OPENALEX_API}/works?filter=cites:{oa_id}&sort=cited_by_count:desc&per-page={max_results}"
        data = json.loads(_http_get(url))
        out["forward"] = [_summarize_openalex_work(w, include_abstract=False) for w in (data.get("results") or [])]

    return out


def cmd_related(identifier: str, max_results: int = 25) -> dict[str, Any]:
    work = resolve_work(identifier)
    if not work:
        return {"error": f"Could not resolve work '{identifier}' in OpenAlex", "related": []}
    rel_ids = [r.rsplit("/", 1)[-1] for r in (work.get("related_works") or [])[:max_results]]
    related: list[dict[str, Any]] = []
    if rel_ids:
        filt = "|".join(rel_ids)
        url = f"{OPENALEX_API}/works?filter=openalex:{urllib.parse.quote(filt)}&per-page={len(rel_ids)}"
        data = json.loads(_http_get(url))
        related = [_summarize_openalex_work(w, include_abstract=False) for w in (data.get("results") or [])]
    return {"seed": _summarize_openalex_work(work, include_abstract=False), "related": related}


def cmd_author_works(author: str, max_results: int = 20) -> dict[str, Any]:
    a = author.strip()
    if a.upper().startswith("A") and a[1:].isdigit():
        author_id = a.upper()
        author_name = author_id
    else:
        url = f"{OPENALEX_API}/authors?search={urllib.parse.quote(a)}&per-page=3"
        data = json.loads(_http_get(url))
        results = data.get("results") or []
        if not results:
            return {"error": f"No author found for '{author}'", "works": []}
        author_id = str(results[0].get("id") or "").rsplit("/", 1)[-1]
        author_name = str(results[0].get("display_name") or a)

    w_url = f"{OPENALEX_API}/works?filter=author.id:{author_id}&sort=cited_by_count:desc&per-page={max_results}"
    w_data = json.loads(_http_get(w_url))
    return {
        "author_id": author_id,
        "author_name": author_name,
        "works": [_summarize_openalex_work(w, include_abstract=False) for w in (w_data.get("results") or [])],
    }


_DOI_RE = re.compile(r"(10\.\d{4,9}/\S+)", re.IGNORECASE)


def paper_from_id(raw: str, resolver: Any = None) -> dict[str, str]:
    """One submission paper entry from an arXiv ID, DOI or OpenAlex W-ID. A W-ID is resolved through
    OpenAlex (the scorer cannot match it otherwise); arXiv IDs and DOIs are used as given."""
    s = str(raw or "").strip()
    m = _DOI_RE.search(s)
    if m and "arxiv" not in s.lower():
        # DOI suffixes such as 3292500.3330701 look like arXiv IDs, so DOIs are matched first.
        return {"title": "", "arxiv_id": "", "doi": m.group(1).rstrip(".,;)")}
    m = _ARXIV_ID_RE.search(s)
    if m:
        return {"title": "", "arxiv_id": m.group(1), "doi": ""}
    if s.upper().startswith("W") and s[1:].isdigit():
        work = (resolver or resolve_work)(s)
        if work:
            summ = _summarize_openalex_work(work, include_abstract=False)
            if summ["arxiv_id"] or summ["doi"]:
                return {"title": summ["title"], "arxiv_id": summ["arxiv_id"], "doi": summ["doi"]}
        raise ValueError(f"{s}: OpenAlex has no arXiv ID or DOI for it; submit a paper that has one")
    raise ValueError(f"{s!r} is not an arXiv ID, DOI or OpenAlex W-ID")


def build_submission(task: dict[str, Any], ids: list[str], none: bool = False,
                     resolver: Any = None) -> dict[str, Any]:
    """The submission.json content for a task (TASK.json) and the agent's final IDs. Raises ValueError
    on a malformed call (no IDs without --none, --none with IDs, more than one ID for a Deep task)."""
    task_id = str(task.get("task_id") or "")
    if none:
        if ids:
            raise ValueError("--none takes no IDs")
        if task.get("type") != "deep":
            raise ValueError("--none is only valid for a Deep task")
        return {"task_id": task_id, "state": "none", "papers": []}
    papers: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in ids:
        p = paper_from_id(raw, resolver)
        key = p["arxiv_id"] or p["doi"].lower()
        if key not in seen:
            seen.add(key)
            papers.append(p)
    if not papers:
        raise ValueError("give at least one ID (or --none on a Deep task)")
    if task.get("type") == "deep" and len(papers) > 1:
        raise ValueError(f"a Deep task has at most one target paper; got {len(papers)}")
    return {"task_id": task_id, "state": "found", "papers": papers}


def cmd_submit(ids: list[str], none: bool = False, workdir: Path | str = ".") -> int:
    wd = Path(workdir)
    try:
        task = json.loads((wd / "TASK.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(json.dumps({"error": "no_task", "detail": "TASK.json is missing or unreadable here"}))
        return 1
    try:
        sub = build_submission(task, ids, none=none)
    except ValueError as exc:
        print(json.dumps({"error": "bad_submit", "detail": str(exc)}))
        return 2
    except ApiUnavailable as exc:
        print(json.dumps({"error": "api_unavailable", "marker": OUTAGE_MARKER, "detail": str(exc)}))
        return 2
    (wd / "submission.json").write_text(json.dumps(sub, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "wrote": "submission.json", "state": sub["state"], "papers": len(sub["papers"])}))
    return 0


def cmd_verify_id(identifier: str) -> dict[str, Any]:
    # Prefer OpenAlex first (fast, reliable, avoids arXiv 429 throttling)
    work = resolve_work(identifier)
    if work:
        s = _summarize_openalex_work(work, include_abstract=False)
        return {"verified": True, "source": "openalex", **s}

    m = _ARXIV_ID_RE.search(identifier.strip())
    if m:
        aid = m.group(1)
        try:
            xml_text = _http_get(f"{ARXIV_API}?id_list={urllib.parse.quote(aid)}",
                                 arxiv_max_queue_s=ARXIV_VERIFY_MAX_QUEUE_S)
            root = ET.fromstring(xml_text)
            entries = root.findall("atom:entry", _ATOM_NS)
            if entries:
                title = " ".join((entries[0].findtext("atom:title", "", _ATOM_NS) or "").split())
                if title and not title.lower().startswith("error"):
                    return {"verified": True, "source": "arxiv", "arxiv_id": aid, "title": title}
        except ApiUnavailable:
            raise
        except Exception as exc:
            return {"verified": False, "source": "arxiv", "arxiv_id": aid, "error": str(exc)}
        return {"verified": False, "source": "arxiv", "arxiv_id": aid, "title": ""}

    return {"verified": False, "source": "openalex", "identifier": identifier}


# --- Protocol log + gate -------------------------------------------------------------------
# Every CLI call is appended to .lit_search_log.jsonl in the working directory (the agent's
# sandbox). A treatment arm's sandbox carries .protocol.json naming its arm; protocol-check
# reports whether that arm's required steps genuinely ran. The runners apply the same check.
LOG_NAME = ".lit_search_log.jsonl"
PROTOCOL_NAME = ".protocol.json"
CONTRAST_RE = re.compile(r"critique|limitation|fail|rethink|ablation|revisit|negative|pitfall|challenge|myth|illusion|does not|doesn't", re.I)

PROTOCOL_RULES: dict[str, str] = {
    "th111_snowball": "citations --direction both on >= 2 distinct seed papers and >= 4 distinct papers in total (hop 1 + hop 2)",
    "th112_cocitation": "related on >= 2 distinct anchors and citations (backward or both) on >= 2 distinct anchors",
    "th113_genealogy": "author-works on >= 2 distinct authors and citations (forward or both) on >= 1 paper",
    "th114_rag_refine": ">= 6 distinct search queries, at least one of them a contrast/negative-result query",
    "th115_rerank_audit": "verify-id on every paper in submission.json",
}


def _mechanisms():
    """The mechanisms package next to this file (also present in every agent workspace), or None."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import mechanisms  # noqa: PLC0415
    except ImportError:
        return None
    return mechanisms


def _log_call(args: argparse.Namespace, mechanism: str | None = None) -> None:
    rec: dict[str, Any] = {"cmd": args.cmd, "ts": time.time()}
    for k in ("query", "identifier", "author", "direction"):
        if getattr(args, k, None) is not None:
            rec[k] = getattr(args, k)
    if mechanism:
        rec["mechanism"] = mechanism
        rec["args"] = {k: v for k, v in vars(args).items()
                       if k != "cmd" and isinstance(v, (str, int, float, bool, type(None)))}
    try:
        with open(LOG_NAME, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
    except OSError:
        pass


def _norm_id(raw: str) -> str:
    s = str(raw or "").strip().lower()
    m = _ARXIV_ID_RE.search(s)
    if m:
        return m.group(1)
    return s.replace("https://doi.org/", "").replace("https://openalex.org/", "")


def check_mechanism(mechanism: str, workdir: Path | str = ".") -> dict[str, Any]:
    """The mechanism's structural check over this workspace's .mechanism/ traces.

    Returns {"mechanism", "traces", "missing"}. A stubbed check reports itself as missing."""
    mechs = _mechanisms()
    if mechs is None:
        return {"mechanism": mechanism, "traces": 0, "missing": ["mechanisms package not available"]}
    from mechanisms import trace as mtrace  # noqa: PLC0415

    mod = mechs.get(mechanism)
    traces = mtrace.load_traces(workdir, mod.NAME)
    if not traces:
        return {"mechanism": mod.NAME, "traces": 0,
                "missing": [f"run `python3 lit_search.py {mod.NAME} ...` (no trace in {mtrace.TRACE_DIR}/)"]}
    try:
        missing = list(mod.structural_check(traces, Path(workdir)))
    except NotImplementedError:
        missing = [f"structural check for {mod.NAME} is not implemented"]
    return {"mechanism": mod.NAME, "traces": len(traces), "missing": missing}


def _protocol_marker(workdir: Path | str) -> dict[str, Any]:
    try:
        data = json.loads((Path(workdir) / PROTOCOL_NAME).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def check_protocol(arm: str, workdir: Path | str = ".", mechanism: str | None = None) -> dict[str, Any]:
    """Whether the arm's required lit_search steps ran in workdir (reads its call log and submission).

    A mechanism arm (mechanism given, or named in .protocol.json) is checked by its mechanism's
    structural check over the .mechanism/ traces, plus its Q4 rule when the mechanism keeps it."""
    if mechanism is None:
        mechanism = _protocol_marker(workdir).get("mechanism") or None
    if mechanism:
        mech = check_mechanism(mechanism, workdir)
        mod = _mechanisms().get(mechanism) if _mechanisms() else None
        missing = list(mech["missing"])
        rule = getattr(mod, "RULE", "none")
        calls = 0
        if mod is not None and getattr(mod, "KEEP_LEGACY_RULE", False):
            legacy = _check_legacy(arm, workdir)
            missing += legacy["missing"]
            calls = legacy["calls"]
            rule = f"{rule}; {legacy['rule']}"
        else:
            calls = _check_legacy(arm, workdir)["calls"]
        return {"arm": arm, "ok": not missing, "missing": missing, "rule": rule, "calls": calls,
                "mechanism": mech["mechanism"], "traces": mech["traces"]}
    return _check_legacy(arm, workdir)


def _check_legacy(arm: str, workdir: Path | str = ".") -> dict[str, Any]:
    """The Q4 call-count rules (PROTOCOL_RULES) over the call log and submission."""
    wd = Path(workdir)
    calls: list[dict[str, Any]] = []
    try:
        for line in (wd / LOG_NAME).read_text(encoding="utf-8").splitlines():
            if line.strip():
                calls.append(json.loads(line))
    except (OSError, ValueError):
        pass

    def ids(cmd: str, directions: tuple[str, ...] | None = None) -> set[str]:
        return {_norm_id(c.get("identifier") or c.get("author") or "") for c in calls
                if c.get("cmd") == cmd and (directions is None or c.get("direction", "both") in directions)}

    missing: list[str] = []
    if arm == "th111_snowball":
        both = ids("citations", ("both",))
        if len(both) < 2:
            missing.append(f"citations --direction both on >= 2 seed papers (have {len(both)})")
        if len(ids("citations")) < 4:
            missing.append(f"citations on >= 4 distinct papers incl. hop 2 (have {len(ids('citations'))})")
    elif arm == "th112_cocitation":
        if len(ids("related")) < 2:
            missing.append(f"related on >= 2 anchors (have {len(ids('related'))})")
        back = ids("citations", ("backward", "both"))
        if len(back) < 2:
            missing.append(f"citations --direction backward on >= 2 anchors (have {len(back)})")
    elif arm == "th113_genealogy":
        authors = {(c.get("author") or "").strip().lower() for c in calls if c.get("cmd") == "author-works"}
        if len(authors) < 2:
            missing.append(f"author-works on >= 2 authors (have {len(authors)})")
        if len(ids("citations", ("forward", "both"))) < 1:
            missing.append("citations --direction forward on >= 1 paper")
    elif arm == "th114_rag_refine":
        queries = {(c.get("query") or "").strip().lower() for c in calls if c.get("cmd") in ("search-arxiv", "search-openalex")}
        if len(queries) < 6:
            missing.append(f">= 6 distinct search queries (have {len(queries)})")
        if not any(CONTRAST_RE.search(q) for q in queries):
            missing.append("a contrast/negative-result search query (critique, limitation, fails, rethinking, ablation, ...)")
    elif arm == "th115_rerank_audit":
        verified = ids("verify-id")
        try:
            sub = json.loads((wd / "submission.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            sub = None
        papers: list[Any] = []
        if isinstance(sub, dict):
            if isinstance(sub.get("papers"), list):
                papers = sub["papers"]
            elif isinstance(sub.get("submissions"), dict):
                for v in sub["submissions"].values():
                    papers.extend(v or [])
        unverified = []
        for p in papers:
            pid = _norm_id((p or {}).get("arxiv_id") or (p or {}).get("doi") or "") if isinstance(p, dict) else _norm_id(p)
            if pid and pid not in verified:
                unverified.append(pid)
        if sub is None:
            missing.append("submission.json not written yet (verify-id every paper, then write it)")
        elif unverified:
            missing.append(f"verify-id not run on {len(unverified)} submitted papers: {unverified[:6]}")
    return {"arm": arm, "ok": not missing, "missing": missing, "rule": PROTOCOL_RULES.get(arm, "none"),
            "calls": len(calls)}


def _reexec_under_mech_python(argv: list[str]) -> None:
    """Re-run a mechanism subcommand under the benchmark venv's Python (LIT_SEARCH_MECH_PYTHON) when set,
    so agents keep calling plain `python3 lit_search.py <mechanism>`."""
    mechs = _mechanisms()
    if mechs is None or len(argv) < 2 or os.environ.get("LIT_SEARCH_REEXEC") == "1":
        return
    if argv[1] not in mechs.names():
        return
    py = os.environ.get(mechs.MECH_PYTHON_ENV, "").strip()
    if not py or not os.path.exists(py) or os.path.realpath(py) == os.path.realpath(sys.executable):
        return
    os.environ["LIT_SEARCH_REEXEC"] = "1"
    sys.stdout.flush()
    os.execv(py, [py, str(Path(__file__).resolve()), *argv[1:]])


def _task_context() -> tuple[str, str]:
    """(question, task_id) from the workspace's public TASK.json."""
    try:
        t = json.loads(Path("TASK.json").read_text(encoding="utf-8"))
        return str(t.get("question") or ""), str(t.get("task_id") or "")
    except (OSError, ValueError, AttributeError):
        return "", ""


def run_mechanism(mod: Any, args: argparse.Namespace, workdir: Path | str = ".") -> int:
    """Run one mechanism subcommand: call its run(), write the trace, print output between sentinels."""
    from mechanisms import MechanismContext  # noqa: PLC0415
    from mechanisms import trace as mtrace  # noqa: PLC0415

    question, task_id = _task_context()
    ctx = MechanismContext(workdir=Path(workdir), api=sys.modules[__name__], question=question, task_id=task_id)
    before = dict(HTTP_STATS)
    t0 = time.time()
    try:
        from mechanisms import llm as _mech_llm  # noqa: PLC0415

        call_deadline = _mech_llm.deadline(getattr(mod, "DEADLINE_S", None))  # whole-call deadline (Q4N2-02)
    except ImportError:
        import contextlib  # noqa: PLC0415

        call_deadline = contextlib.nullcontext()
    try:
        with call_deadline:
            result = mod.run(args, ctx)
    except NotImplementedError as exc:
        print(json.dumps({"error": "not_implemented", "mechanism": mod.NAME, "detail": str(exc)}))
        return 3
    except BadRequest as exc:
        print(json.dumps({"error": "bad_request", "mechanism": mod.NAME, "detail": str(exc)}))
        return 2
    except ArxivBusy as exc:
        print(json.dumps({"error": "arxiv_busy", "mechanism": mod.NAME, "detail": str(exc)}))
        return 2
    except ApiUnavailable as exc:
        print(json.dumps({"error": "api_unavailable", "marker": OUTAGE_MARKER, "mechanism": mod.NAME,
                          "detail": str(exc),
                          "note": "The API refused the request; this says nothing about whether the paper exists."}))
        return 2
    except Exception as exc:
        print(json.dumps({"error": str(exc), "mechanism": mod.NAME}))
        return 1
    if not isinstance(result, dict):
        result = {"ranked": result}
    try:  # nested Claude Haiku calls of this invocation (Q4_MECH_MODELS=v2): measured cost into the trace result
        from mechanisms import llm as mech_llm  # noqa: PLC0415

        used = mech_llm.shared_summary()
        if used:
            result["cost_usd"] = used["cost_usd"]
            result["llm"] = used
    except ImportError:
        pass
    cost = {k: HTTP_STATS[k] - before.get(k, 0) for k in HTTP_STATS}
    cost["wall_s"] = round(time.time() - t0, 3)
    cost["gpu_s"] = float(result.get("gpu_s") or 0.0)
    cost["llm_usd"] = float(result.get("cost_usd") or 0.0)  # nested Claude calls (Q4_MECH_MODELS=v2), measured
    record = {
        "mechanism": mod.NAME,
        "arm": mod.ARM,
        "theory": mod.THEORY,
        "task_id": task_id,
        "args": {k: v for k, v in vars(args).items() if k != "cmd"},
        "cost": cost,
        "result": result,
    }
    path, sha8 = mtrace.write_trace(mod.NAME, record, workdir)
    print(mtrace.render_output(mod.NAME, sha8, path.relative_to(Path(workdir)) if not path.is_absolute() else path,
                               result))
    return 0


def main() -> int:
    _reexec_under_mech_python(sys.argv)
    parser = argparse.ArgumentParser(description="Academic literature search CLI (arXiv + OpenAlex).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ax = sub.add_parser("search-arxiv")
    p_ax.add_argument("query")
    p_ax.add_argument("--max", type=int, default=10)

    p_oa = sub.add_parser("search-openalex")
    p_oa.add_argument("query")
    p_oa.add_argument("--max", type=int, default=10)
    p_oa.add_argument("--from-year", type=int, default=None)
    p_oa.add_argument("--to-year", type=int, default=None)

    p_gw = sub.add_parser("get-work")
    p_gw.add_argument("identifier")

    p_cit = sub.add_parser("citations")
    p_cit.add_argument("identifier")
    p_cit.add_argument("--direction", choices=("both", "forward", "backward"), default="both")
    p_cit.add_argument("--max", type=int, default=25)

    p_rel = sub.add_parser("related")
    p_rel.add_argument("identifier")
    p_rel.add_argument("--max", type=int, default=25)

    p_au = sub.add_parser("author-works")
    p_au.add_argument("author")
    p_au.add_argument("--max", type=int, default=20)

    p_ver = sub.add_parser("verify-id")
    p_ver.add_argument("identifier")

    sub.add_parser("protocol-check")

    mechs = _mechanisms()
    # a tool arm's workspace registers only its own mechanism (.protocol.json), never another arm's (Q4SR3-03)
    only = _protocol_marker(".").get("mechanism") or None
    mech_mods = (mechs.load_all(only=only) if only else mechs.load_all()) if mechs else {}
    for name, mod in mech_mods.items():
        mod.add_arguments(sub.add_parser(name, help=mod.RULE))

    p_sub = sub.add_parser("submit", help="write submission.json from the final paper IDs")
    p_sub.add_argument("ids", nargs="*", help="arXiv IDs, DOIs or OpenAlex W-IDs of the papers to submit")
    p_sub.add_argument("--none", action="store_true", help="Deep task only: no paper satisfies the constraints")

    args = parser.parse_args()
    if lean_mode() and hasattr(args, "max") and args.max:
        args.max = min(args.max, LEAN_MAX_ROWS)
    if args.cmd == "submit":
        _log_call(args)
        return cmd_submit(args.ids, none=args.none)
    if args.cmd == "protocol-check":
        marker = _protocol_marker(".")
        if not marker.get("arm"):
            print(json.dumps({"ok": True, "note": "no protocol for this run"}))
            return 0
        res = check_protocol(marker["arm"])
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd in mech_mods:
        _log_call(args, mechanism=args.cmd)
        return run_mechanism(mech_mods[args.cmd], args)
    _log_call(args)
    try:
        if args.cmd == "search-arxiv":
            out: Any = search_arxiv(args.query, max_results=args.max)
        elif args.cmd == "search-openalex":
            out = search_openalex(args.query, max_results=args.max, from_year=args.from_year, to_year=args.to_year)
        elif args.cmd == "get-work":
            w = resolve_work(args.identifier)
            out = _summarize_openalex_work(w, include_abstract=True) if w else {"error": "not_found"}
        elif args.cmd == "citations":
            out = cmd_citations(args.identifier, direction=args.direction, max_results=args.max)
        elif args.cmd == "related":
            out = cmd_related(args.identifier, max_results=args.max)
        elif args.cmd == "author-works":
            out = cmd_author_works(args.author, max_results=args.max)
        elif args.cmd == "verify-id":
            out = cmd_verify_id(args.identifier)
        else:
            raise ValueError(args.cmd)
        if lean_mode():
            print(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
        else:
            print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    except BadRequest as exc:
        print(json.dumps({"error": "bad_request", "detail": str(exc)}))
        return 2
    except ArxivBusy as exc:
        print(json.dumps({"error": "arxiv_busy", "detail": str(exc),
                          "note": "Local arXiv pacing is saturated; retry shortly or use search-openalex."}))
        return 2
    except ApiUnavailable as exc:
        print(json.dumps({"error": "api_unavailable", "marker": OUTAGE_MARKER, "detail": str(exc),
                          "note": "The API refused the request; this says nothing about whether the paper exists."}))
        return 2
    except Exception as exc:
        print(json.dumps({"error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
