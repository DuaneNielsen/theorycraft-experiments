#!/usr/bin/env python3
"""
Deterministic evaluator for `frontier-ai-lit-2026`.

Canonicalizes submitted papers (arXiv ID, DOI, OpenAlex ID, URL, or normalized
title), verifies every submitted paper against the local verification cache and
(unless `--offline`) live OpenAlex + arXiv APIs, flags hallucinated IDs, and
computes per-task and aggregate scores + Theorycraft-compatible `outcomes[]`.

Scoring formula per task:
  - recall_gold        = |matched_gold| / |gold_papers|
  - lineage_coverage   = |roles_covered_by_matched_gold| / |present_gold_roles|
  - verified_precision = |verified_submitted| / |unique_submitted|   (0.0 if empty)
  - hallucination_rate = |unverified_submitted| / |unique_submitted| (0.0 if empty)
  - raw_composite      = 0.5 * recall_gold + 0.3 * lineage_coverage + 0.2 * verified_precision
  - composite_score    = 0.0 if hallucination_rate > 0.5 else raw_composite

Usage:
  python3 eval_submission.py submission.json [--tasks tasks.jsonl] [--cache verified_cache.json] [--offline] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_TASKS = ROOT / "tasks.jsonl"
DEFAULT_CACHE = ROOT / "verified_cache.json"
DEFAULT_PASS_THRESHOLD = 0.50
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
USER_AGENT = "frontier-ai-lit-2026-eval/1.0 (mailto:emcp-bench@example.org)"

ARXIV_ID_RE = re.compile(r"\b(\d{4}\.\d{4,5})(?:v\d+)?\b")
OPENALEX_ID_RE = re.compile(r"\b(W\d{6,})\b", re.I)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>]+)", re.I)


def norm_title(title: str) -> str:
    t = title.lower().strip()
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def canonical_arxiv_id(raw: str) -> str | None:
    s = raw.strip()
    if not s:
        return None
    s = re.sub(r"^https?://arxiv\.org/(abs|pdf)/", "", s, flags=re.I)
    s = re.sub(r"^https?://doi\.org/10\.48550/arxiv\.", "", s, flags=re.I)
    s = re.sub(r"^10\.48550/arxiv\.", "", s, flags=re.I)
    s = re.sub(r"^arxiv:", "", s, flags=re.I)
    s = re.sub(r"\.pdf$", "", s, flags=re.I)
    m = ARXIV_ID_RE.search(s)
    if m:
        return m.group(1)
    return None


def canonical_openalex_id(raw: str) -> str | None:
    s = raw.strip()
    if not s:
        return None
    m = OPENALEX_ID_RE.search(s)
    return m.group(1).upper() if m else None


def canonical_doi(raw: str) -> str | None:
    s = raw.strip()
    if not s:
        return None
    s = re.sub(r"^https?://(dx\.)?doi\.org/", "", s, flags=re.I)
    s = re.sub(r"^doi:", "", s, flags=re.I).strip()
    m = DOI_RE.search(s)
    if m:
        return m.group(1).rstrip(".,;)").lower()
    return None


def parse_submitted_item(item: Any) -> dict[str, str | None]:
    """Extract canonical identifiers from a dict or string paper reference."""
    arxiv_id: str | None = None
    openalex_id: str | None = None
    doi: str | None = None
    title: str | None = None

    if isinstance(item, str):
        raw = item.strip()
        arxiv_id = canonical_arxiv_id(raw)
        openalex_id = canonical_openalex_id(raw)
        doi = canonical_doi(raw)
        if not (arxiv_id or openalex_id or doi) and raw:
            title = raw
    elif isinstance(item, dict):
        for k in ("arxiv_id", "arxiv", "id", "url", "pdf_url"):
            if item.get(k) and not arxiv_id:
                arxiv_id = canonical_arxiv_id(str(item[k]))
        for k in ("openalex_id", "openalex", "id", "url"):
            if item.get(k) and not openalex_id:
                openalex_id = canonical_openalex_id(str(item[k]))
        for k in ("doi", "url", "id"):
            if item.get(k) and not doi:
                doi = canonical_doi(str(item[k]))
        if doi and "10.48550/arxiv." in doi and not arxiv_id:
            arxiv_id = canonical_arxiv_id(doi)
        if item.get("title"):
            title = str(item["title"]).strip() or None

    return {
        "arxiv_id": arxiv_id,
        "openalex_id": openalex_id,
        "doi": doi,
        "title": title,
        "title_norm": norm_title(title) if title else None,
    }


class PaperVerifier:
    """Verifies paper identifiers against a local cache + optional live OpenAlex/arXiv APIs."""

    def __init__(self, cache_path: Path | None = None, *, offline: bool = False, save_cache: bool = False) -> None:
        self.cache_path = cache_path
        self.offline = offline
        self.save_cache = save_cache
        self.by_arxiv: dict[str, dict[str, Any]] = {}
        self.by_openalex: dict[str, str] = {}
        self.by_doi: dict[str, str] = {}
        self.by_title: dict[str, str] = {}
        self.negative_cache: dict[str, bool] = {}
        self._dirty = False
        self.max_attempts = 4
        self.retry_base_s = 2.0

        if cache_path and cache_path.exists():
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            self.by_arxiv = dict(data.get("by_arxiv") or {})
            self.by_openalex = {k.upper(): v for k, v in (data.get("by_openalex") or {}).items()}
            self.by_doi = {k.lower(): v for k, v in (data.get("by_doi") or {}).items()}
            self.by_title = dict(data.get("by_title") or {})
            self.negative_cache = dict(data.get("negative_cache") or {})

    def _record_positive(self, entry: dict[str, Any]) -> str:
        key = entry.get("arxiv_id") or entry.get("openalex_id") or entry.get("doi") or norm_title(entry.get("title") or "")
        assert key
        self.by_arxiv[key] = entry
        if entry.get("arxiv_id"):
            self.by_arxiv[entry["arxiv_id"]] = entry
        if entry.get("openalex_id"):
            self.by_openalex[entry["openalex_id"].upper()] = key
        if entry.get("doi"):
            self.by_doi[entry["doi"].lower()] = key
        if entry.get("title"):
            self.by_title[norm_title(entry["title"])] = key
        self._dirty = True
        return key

    def _lookup_cache(self, parsed: dict[str, str | None]) -> tuple[bool | None, dict[str, Any] | None]:
        aid = parsed["arxiv_id"]
        oid = parsed["openalex_id"]
        doi = parsed["doi"]
        tn = parsed["title_norm"]

        if aid and aid in self.by_arxiv:
            return True, self.by_arxiv[aid]
        if oid and oid in self.by_openalex:
            k = self.by_openalex[oid]
            return True, self.by_arxiv.get(k)
        if doi and doi in self.by_doi:
            k = self.by_doi[doi]
            return True, self.by_arxiv.get(k)
        if tn and tn in self.by_title:
            k = self.by_title[tn]
            return True, self.by_arxiv.get(k)

        for neg_key in filter(None, [
            f"arxiv:{aid}" if aid else None,
            f"openalex:{oid}" if oid else None,
            f"doi:{doi}" if doi else None,
            f"title:{tn}" if tn else None,
        ]):
            if neg_key in self.negative_cache:
                return False, None
        return None, None

    def _http_get(self, url: str) -> bytes | None:
        """None only when the API answers 404 (not found). A refusal (429/budget/5xx/network) is retried and
        then raises VerificationUnavailable: an API outage must never be scored as a hallucination."""
        headers = {"User-Agent": USER_AGENT}
        key = os.environ.get("OPENALEX_API_KEY", "").strip()
        if key and url.startswith("https://api.openalex.org"):
            headers["Authorization"] = f"Bearer {key}"
        last = ""
        for attempt in range(self.max_attempts):
            req = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    return resp.read()
            except urllib.error.HTTPError as exc:
                if exc.code in (400, 404, 410):
                    return None
                body = ""
                try:
                    body = exc.read().decode("utf-8", errors="replace")[:200]
                except Exception:
                    pass
                last = f"HTTP {exc.code} {body}".strip()
                if "daily_budget" in body or "Insufficient budget" in body:
                    break
            except Exception as exc:
                last = f"network: {exc}"
            time.sleep(self.retry_base_s * (2 ** attempt))
        raise VerificationUnavailable(f"{url.split('?')[0]}: {last}")

    def _live_verify_openalex(self, parsed: dict[str, str | None]) -> dict[str, Any] | None:
        url: str | None = None
        if parsed["openalex_id"]:
            url = f"https://api.openalex.org/works/{parsed['openalex_id']}?mailto=emcp-bench@example.org"
        elif parsed["doi"]:
            enc = urllib.parse.quote(f"https://doi.org/{parsed['doi']}", safe="")
            url = f"https://api.openalex.org/works/{enc}?mailto=emcp-bench@example.org"
        elif parsed["arxiv_id"]:
            enc = urllib.parse.quote(f"https://doi.org/10.48550/arxiv.{parsed['arxiv_id']}", safe="")
            url = f"https://api.openalex.org/works/{enc}?mailto=emcp-bench@example.org"
        elif parsed["title"]:
            params = urllib.parse.urlencode({
                "search": parsed["title"],
                "per-page": 3,
                "select": "id,doi,title,publication_year,locations",
                "mailto": "emcp-bench@example.org",
            })
            url = f"https://api.openalex.org/works?{params}"

        if not url:
            return None
        raw = self._http_get(url)
        if not raw:
            return None
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return None

        work: dict[str, Any] | None = None
        if "results" in data:
            target_tn = parsed["title_norm"]
            for w in data.get("results") or []:
                if target_tn and norm_title(w.get("title") or "") == target_tn:
                    work = w
                    break
        elif data.get("id"):
            work = data

        if not work:
            return None

        oa_id = (work.get("id") or "").replace("https://openalex.org/", "").upper() or None
        w_doi = canonical_doi(work.get("doi") or "")
        w_aid = parsed["arxiv_id"] or (canonical_arxiv_id(w_doi) if w_doi and "10.48550/arxiv." in w_doi else None)
        if not w_aid:
            for loc in work.get("locations") or []:
                for k in ("landing_page_url", "pdf_url"):
                    cand = canonical_arxiv_id(loc.get(k) or "")
                    if cand:
                        w_aid = cand
                        break
                if w_aid:
                    break
        return {
            "arxiv_id": w_aid,
            "openalex_id": oa_id,
            "doi": w_doi,
            "title": " ".join((work.get("title") or "").split()),
            "year": work.get("publication_year"),
            "verified": True,
            "verified_sources": ["openalex"],
        }

    def _live_verify_arxiv(self, arxiv_id: str) -> dict[str, Any] | None:
        params = urllib.parse.urlencode({"id_list": arxiv_id, "max_results": 1})
        raw = self._http_get(f"https://export.arxiv.org/api/query?{params}")
        if not raw:
            return None
        try:
            root = ET.fromstring(raw)
        except Exception:
            return None
        for entry in root.findall("atom:entry", ATOM_NS):
            id_url = (entry.findtext("atom:id", "", ATOM_NS) or "").strip()
            aid = canonical_arxiv_id(id_url)
            title = " ".join((entry.findtext("atom:title", "", ATOM_NS) or "").split())
            if aid == arxiv_id and title and title.lower() != "error":
                pub = (entry.findtext("atom:published", "", ATOM_NS) or "")[:4]
                return {
                    "arxiv_id": aid,
                    "openalex_id": None,
                    "doi": f"10.48550/arxiv.{aid}",
                    "title": title,
                    "year": int(pub) if pub.isdigit() else None,
                    "verified": True,
                    "verified_sources": ["arxiv"],
                }
        return None

    def verify(self, parsed: dict[str, str | None]) -> tuple[bool, dict[str, Any] | None]:
        """Return (is_verified, resolved_metadata_or_None)."""
        if not any(parsed.get(k) for k in ("arxiv_id", "openalex_id", "doi", "title_norm")):
            return False, None

        cached_ok, cached_entry = self._lookup_cache(parsed)
        if cached_ok is not None:
            return cached_ok, cached_entry

        if self.offline:
            return False, None

        # Live check: OpenAlex first (fast, higher rate limit), then arXiv fallback
        resolved = self._live_verify_openalex(parsed)
        if not resolved and parsed["arxiv_id"]:
            time.sleep(0.2)
            resolved = self._live_verify_arxiv(parsed["arxiv_id"])

        if resolved:
            self._record_positive(resolved)
            return True, resolved

        # Record negative result
        for neg_key in filter(None, [
            f"arxiv:{parsed['arxiv_id']}" if parsed["arxiv_id"] else None,
            f"openalex:{parsed['openalex_id']}" if parsed["openalex_id"] else None,
            f"doi:{parsed['doi']}" if parsed["doi"] else None,
            f"title:{parsed['title_norm']}" if parsed["title_norm"] else None,
        ]):
            self.negative_cache[neg_key] = True
            self._dirty = True
        return False, None

    def flush(self) -> None:
        if not (self.save_cache and self.cache_path and self._dirty):
            return
        payload = {
            "by_arxiv": self.by_arxiv,
            "by_openalex": self.by_openalex,
            "by_doi": self.by_doi,
            "by_title": self.by_title,
            "negative_cache": self.negative_cache,
        }
        self.cache_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self._dirty = False


def load_tasks(tasks_path: Path) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    with tasks_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if s:
                tasks.append(json.loads(s))
    return tasks


def load_submissions(sub_data: Any) -> dict[str, list[Any]]:
    """Normalize submission payload into {task_id: [paper_items...]}."""
    if isinstance(sub_data, dict):
        if "submissions" in sub_data and isinstance(sub_data["submissions"], dict):
            return {str(k): list(v or []) for k, v in sub_data["submissions"].items()}
        if "tasks" in sub_data and isinstance(sub_data["tasks"], list):
            return {str(t["task_id"]): list(t.get("papers") or []) for t in sub_data["tasks"] if "task_id" in t}
        return {str(k): list(v or []) for k, v in sub_data.items() if isinstance(v, list)}
    if isinstance(sub_data, list):
        out: dict[str, list[Any]] = {}
        for row in sub_data:
            if isinstance(row, dict) and "task_id" in row:
                out[str(row["task_id"])] = list(row.get("papers") or [])
        return out
    raise ValueError("Unsupported submission JSON structure")


def canonical_dedup_key(parsed: dict[str, str | None], resolved: dict[str, Any] | None) -> str:
    if resolved:
        if resolved.get("arxiv_id"):
            return f"arxiv:{resolved['arxiv_id']}"
        if resolved.get("openalex_id"):
            return f"openalex:{resolved['openalex_id'].upper()}"
        if resolved.get("doi"):
            return f"doi:{resolved['doi'].lower()}"
        if resolved.get("title"):
            return f"title:{norm_title(resolved['title'])}"
    if parsed["arxiv_id"]:
        return f"arxiv:{parsed['arxiv_id']}"
    if parsed["openalex_id"]:
        return f"openalex:{parsed['openalex_id']}"
    if parsed["doi"]:
        return f"doi:{parsed['doi']}"
    if parsed["title_norm"]:
        return f"title:{parsed['title_norm']}"
    return "empty"


def match_gold_paper(
    parsed: dict[str, str | None],
    resolved: dict[str, Any] | None,
    gold_index: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any] | None:
    """Match a verified submission against the task's gold set by arXiv ID, OpenAlex ID, DOI, or normalized title."""
    candidates_arxiv = [x for x in (parsed["arxiv_id"], (resolved or {}).get("arxiv_id")) if x]
    for aid in candidates_arxiv:
        if aid in gold_index["arxiv"]:
            return gold_index["arxiv"][aid]

    candidates_oa = [x.upper() for x in (parsed["openalex_id"], (resolved or {}).get("openalex_id")) if x]
    for oid in candidates_oa:
        if oid in gold_index["openalex"]:
            return gold_index["openalex"][oid]

    candidates_doi = [x.lower() for x in (parsed["doi"], (resolved or {}).get("doi")) if x]
    for doi in candidates_doi:
        if doi in gold_index["doi"]:
            return gold_index["doi"][doi]

    candidates_title = [
        norm_title(x) for x in (parsed["title"], (resolved or {}).get("title")) if x
    ]
    for tn in candidates_title:
        if tn in gold_index["title"]:
            return gold_index["title"][tn]

    return None


def score_task(
    task: dict[str, Any],
    submitted_items: list[Any],
    verifier: PaperVerifier,
    *,
    pass_threshold: float = DEFAULT_PASS_THRESHOLD,
) -> dict[str, Any]:
    gold_papers = task["papers"]
    present_roles = {p["role"] for p in gold_papers}

    gold_index: dict[str, dict[str, dict[str, Any]]] = {
        "arxiv": {},
        "openalex": {},
        "doi": {},
        "title": {},
    }
    for gp in gold_papers:
        gold_index["arxiv"][gp["arxiv_id"]] = gp
        if gp.get("openalex_id"):
            gold_index["openalex"][gp["openalex_id"].upper()] = gp
        if gp.get("doi"):
            gold_index["doi"][gp["doi"].lower()] = gp
        gold_index["title"][norm_title(gp["title"])] = gp

    seen_keys: set[str] = set()
    verified_papers: list[str] = []
    hallucinated_papers: list[dict[str, Any]] = []
    matched_gold_ids: set[str] = set()
    covered_roles: set[str] = set()

    for raw_item in submitted_items:
        parsed = parse_submitted_item(raw_item)
        is_verified, resolved = verifier.verify(parsed)
        dedup_key = canonical_dedup_key(parsed, resolved)
        if dedup_key == "empty" or dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        if is_verified:
            verified_papers.append(dedup_key)
            matched = match_gold_paper(parsed, resolved, gold_index)
            if matched:
                matched_gold_ids.add(matched["arxiv_id"])
                covered_roles.add(matched["role"])
        else:
            hallucinated_papers.append({
                "key": dedup_key,
                "raw": raw_item,
            })

    n_submitted = len(seen_keys)
    n_gold = len(gold_papers)
    recall_gold = len(matched_gold_ids) / max(1, n_gold)
    lineage_coverage = len(covered_roles) / max(1, len(present_roles))
    verified_precision = len(verified_papers) / n_submitted if n_submitted > 0 else 0.0
    hallucination_rate = len(hallucinated_papers) / n_submitted if n_submitted > 0 else 0.0

    raw_composite = 0.5 * recall_gold + 0.3 * lineage_coverage + 0.2 * verified_precision
    hallucination_penalty_applied = hallucination_rate > 0.5
    composite_score = 0.0 if hallucination_penalty_applied else raw_composite
    passed = composite_score >= pass_threshold

    error_msg: str | None = None
    if not passed:
        if hallucination_penalty_applied:
            error_msg = f"hallucination_penalty (rate={hallucination_rate:.2f} > 0.50, unverified={len(hallucinated_papers)}/{n_submitted})"
        else:
            error_msg = (
                f"composite={composite_score:.3f} < {pass_threshold:.2f} "
                f"(recall={recall_gold:.2f}, lineage={lineage_coverage:.2f}, prec={verified_precision:.2f})"
            )

    return {
        "task_id": task["task_id"],
        "domain": task["domain"],
        "n_gold": n_gold,
        "n_submitted": n_submitted,
        "n_verified": len(verified_papers),
        "n_hallucinated": len(hallucinated_papers),
        "matched_gold_ids": sorted(matched_gold_ids),
        "present_roles": sorted(present_roles),
        "covered_roles": sorted(covered_roles),
        "missing_roles": sorted(present_roles - covered_roles),
        "hallucinated": hallucinated_papers,
        "recall_gold": round(recall_gold, 4),
        "lineage_coverage": round(lineage_coverage, 4),
        "verified_precision": round(verified_precision, 4),
        "hallucination_rate": round(hallucination_rate, 4),
        "raw_composite": round(raw_composite, 4),
        "hallucination_penalty_applied": hallucination_penalty_applied,
        "composite_score": round(composite_score, 4),
        "passed": passed,
        "error": error_msg,
    }


def evaluate_submissions(
    tasks: list[dict[str, Any]],
    submissions: dict[str, list[Any]],
    verifier: PaperVerifier,
    *,
    pass_threshold: float = DEFAULT_PASS_THRESHOLD,
) -> dict[str, Any]:
    task_results: list[dict[str, Any]] = []
    outcomes: list[dict[str, Any]] = []

    for task in tasks:
        tid = task["task_id"]
        sub_items = submissions.get(tid) or []
        res = score_task(task, sub_items, verifier, pass_threshold=pass_threshold)
        task_results.append(res)
        outcomes.append({
            "item_id": tid,
            "split": "post_cutoff",
            "category": task["domain"],
            "status": "passed" if res["passed"] else "failed",
            # The ledger stores and scores numeric_value/weight (lit_discovery_eval).
            "numeric_value": res["composite_score"],
            "weight": 1.0,
            "score": res["composite_score"],
            "duration_ms": 0.0,
            "error": res["error"],
        })

    verifier.flush()

    n = len(task_results)
    passed_count = sum(1 for r in task_results if r["passed"])
    by_domain: dict[str, dict[str, Any]] = {}
    for dom in sorted({r["domain"] for r in task_results}):
        rows = [r for r in task_results if r["domain"] == dom]
        by_domain[dom] = {
            "tasks": len(rows),
            "passed": sum(1 for r in rows if r["passed"]),
            "mean_composite": round(statistics.mean(r["composite_score"] for r in rows), 4),
            "mean_recall_gold": round(statistics.mean(r["recall_gold"] for r in rows), 4),
            "mean_lineage_coverage": round(statistics.mean(r["lineage_coverage"] for r in rows), 4),
            "mean_verified_precision": round(statistics.mean(r["verified_precision"] for r in rows), 4),
        }

    aggregate = {
        "total_tasks": n,
        "passed": passed_count,
        "pass_rate": round(passed_count / max(1, n), 4),
        "pass_threshold": pass_threshold,
        "mean_composite": round(statistics.mean(r["composite_score"] for r in task_results), 4) if n else 0.0,
        "mean_recall_gold": round(statistics.mean(r["recall_gold"] for r in task_results), 4) if n else 0.0,
        "mean_lineage_coverage": round(statistics.mean(r["lineage_coverage"] for r in task_results), 4) if n else 0.0,
        "mean_verified_precision": round(statistics.mean(r["verified_precision"] for r in task_results), 4) if n else 0.0,
        "mean_hallucination_rate": round(statistics.mean(r["hallucination_rate"] for r in task_results), 4) if n else 0.0,
        "by_domain": by_domain,
    }

    return {
        "benchmark_id": "frontier-ai-lit-2026",
        "aggregate": aggregate,
        "tasks": task_results,
        "outcomes": outcomes,
    }


class VerificationUnavailable(RuntimeError):
    """Live verification could not run (rate limit, budget, outage)."""


def main() -> int:
    parser = argparse.ArgumentParser(description="Score a frontier-ai-lit-2026 literature discovery submission.")
    parser.add_argument("submission", type=Path, help="Path to submission JSON file.")
    parser.add_argument("--tasks", type=Path, default=DEFAULT_TASKS, help="Path to tasks.jsonl.")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="Path to verified_cache.json.")
    parser.add_argument("--offline", action="store_true", help="Disable live OpenAlex/arXiv lookups (cache-only).")
    parser.add_argument("--save-cache", action="store_true", help="Persist newly verified IDs back to cache file.")
    parser.add_argument("--pass-threshold", type=float, default=DEFAULT_PASS_THRESHOLD, help="Composite score pass threshold (default: 0.50).")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")
    args = parser.parse_args()

    tasks = load_tasks(args.tasks)
    raw_sub = json.loads(args.submission.read_text(encoding="utf-8"))
    submissions = load_submissions(raw_sub)
    verifier = PaperVerifier(args.cache, offline=args.offline, save_cache=args.save_cache)
    try:
        report = evaluate_submissions(tasks, submissions, verifier, pass_threshold=args.pass_threshold)
    except VerificationUnavailable as exc:
        print(json.dumps({"error": "verification_unavailable", "detail": str(exc)}), file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        agg = report["aggregate"]
        print(
            f"frontier-ai-lit-2026: composite={agg['mean_composite']:.3f} "
            f"pass={agg['passed']}/{agg['total_tasks']} ({agg['pass_rate']*100:.1f}%) "
            f"recall={agg['mean_recall_gold']:.3f} lineage={agg['mean_lineage_coverage']:.3f} "
            f"prec={agg['mean_verified_precision']:.3f} hallu={agg['mean_hallucination_rate']:.3f}"
        )
        for t in report["tasks"]:
            mark = "PASS" if t["passed"] else "FAIL"
            print(
                f"  [{mark}] {t['task_id']:<28} comp={t['composite_score']:.3f} "
                f"rec={t['recall_gold']:.2f} lin={t['lineage_coverage']:.2f} "
                f"prec={t['verified_precision']:.2f} hallu={t['n_hallucinated']}/{t['n_submitted']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
