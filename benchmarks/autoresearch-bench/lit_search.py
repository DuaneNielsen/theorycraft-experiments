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
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

USER_AGENT = "AutoResearchBench-LitSearch/1.0 (mailto:research-eval@localhost)"
ARXIV_API = "https://export.arxiv.org/api/query"
OPENALEX_API = "https://api.openalex.org"

_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
_ARXIV_ID_RE = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?")


def _http_get(url: str, timeout: float = 20.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, application/atom+xml"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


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


def _summarize_openalex_work(work: dict[str, Any], include_abstract: bool = True) -> dict[str, Any]:
    oa_id = str(work.get("id") or "").rsplit("/", 1)[-1]
    doi = str(work.get("doi") or "").replace("https://doi.org/", "").strip()
    authors = [
        (a.get("author") or {}).get("display_name", "")
        for a in (work.get("authorships") or [])[:8]
    ]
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
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            return search_openalex(query, max_results=max_results)
        raise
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
                "authors": [a for a in authors if a][:8],
                "categories": [c for c in cats if c][:5],
                "abstract": abstract[:1200],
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
    except urllib.error.HTTPError:
        return None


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
            xml_text = _http_get(f"{ARXIV_API}?id_list={urllib.parse.quote(aid)}")
            root = ET.fromstring(xml_text)
            entries = root.findall("atom:entry", _ATOM_NS)
            if entries:
                title = " ".join((entries[0].findtext("atom:title", "", _ATOM_NS) or "").split())
                if title and not title.lower().startswith("error"):
                    return {"verified": True, "source": "arxiv", "arxiv_id": aid, "title": title}
        except Exception as exc:
            return {"verified": False, "source": "arxiv", "arxiv_id": aid, "error": str(exc)}
        return {"verified": False, "source": "arxiv", "arxiv_id": aid, "title": ""}

    return {"verified": False, "source": "openalex", "identifier": identifier}


def main() -> int:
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

    args = parser.parse_args()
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
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
