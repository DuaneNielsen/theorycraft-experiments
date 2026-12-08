#!/usr/bin/env python3
"""Deterministic evaluator for AutoResearchBench (Deep + Wide literature discovery).

Matches AutoResearchBench's official scoring rules without requiring an LLM judge:
  - Deep tasks: single-paper target (or explicit 'none' for unanswerable queries).
    Uses canonical arXiv ID / DOI / normalized-title matching (including official
    truncated-title prefix handling and high-threshold fuzzy title matching).
    Primary per-task score follows official Accuracy@1 (top-1 candidate, or exact
    abstention on 'none' tasks).
  - Wide tasks: multi-paper set retrieval.
    Computes IoU (Jaccard, the official AutoResearchBench Wide metric), Recall,
    Precision, and F1 over deduplicated canonical paper matches.
  - Verified ID rate: fraction of submitted papers carrying a structurally valid
    canonical identifier (arXiv ID with valid YYMM, DOI, or OpenAlex Work ID),
    with optional `--verify-online` check against arXiv/OpenAlex APIs.
  - Emits per-task `outcomes[]` compatible with Theorycraft's `overall_pass_rate`
    and `lit_discovery_eval` scorers.

Usage:
  python3 eval_submission.py --tasks tasks.jsonl --submission preds.jsonl [--json] [--out report.json]
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parent
DEFAULT_TASKS = ROOT / "tasks.jsonl"

# New-style arXiv IDs started April 2007 (0704.xxxx)
_NEW_ARXIV_RE = re.compile(r"(?:arxiv:\s*)?(\d{4}\.\d{4,5})(?:v\d+)?", re.IGNORECASE)
_OLD_ARXIV_RE = re.compile(
    r"(?:arxiv:\s*)?([a-z-]+(?:\.[a-z-]+)?/\d{7})(?:v\d+)?",
    re.IGNORECASE,
)
_DOI_RE = re.compile(r"(?:https?://(?:dx\.)?doi\.org/|doi:\s*)?(10\.\d{4,9}/[^\s\"'<>]+)", re.IGNORECASE)
_OPENALEX_RE = re.compile(r"(?:https?://openalex\.org/)?(W\d{6,12})\b", re.IGNORECASE)

_PUNCT_RE = re.compile(r"[^a-z0-9\s]+")
_SPACE_RE = re.compile(r"\s+")
_LATEX_CMD_RE = re.compile(r"\\[a-zA-Z]+\{([^}]*)\}")


def normalize_arxiv_id(raw: str | None) -> str:
    """Extract canonical arXiv ID (stripping URL prefix, 'arXiv:', and version suffix)."""
    if not raw or not isinstance(raw, str):
        return ""
    s = raw.strip()
    if not s:
        return ""
    m = _NEW_ARXIV_RE.search(s)
    if m:
        return m.group(1)
    m_old = _OLD_ARXIV_RE.search(s)
    if m_old:
        return m_old.group(1).lower()
    return ""


def is_valid_arxiv_id(arxiv_id: str) -> bool:
    """Validate structural & date plausibility of a normalized arXiv ID."""
    if not arxiv_id:
        return False
    m = re.fullmatch(r"(\d{2})(\d{2})\.(\d{4,5})", arxiv_id)
    if m:
        yy, mm = int(m.group(1)), int(m.group(2))
        # Valid arXiv new-style range: 2007-04 through 2029-12
        if yy < 7 or yy > 29:
            return False
        if mm < 1 or mm > 12:
            return False
        if yy == 7 and mm < 4:
            return False
        return True
    if re.fullmatch(r"[a-z-]+(?:\.[a-z-]+)?/\d{7}", arxiv_id):
        return True
    return False


def normalize_doi(raw: str | None) -> str:
    """Extract canonical lowercased DOI."""
    if not raw or not isinstance(raw, str):
        return ""
    m = _DOI_RE.search(raw.strip())
    if not m:
        return ""
    return m.group(1).rstrip(".,;:)").lower()


def normalize_openalex_id(raw: str | None) -> str:
    """Extract canonical OpenAlex Work ID (e.g. W2741809807)."""
    if not raw or not isinstance(raw, str):
        return ""
    m = _OPENALEX_RE.search(raw.strip())
    return m.group(1).upper() if m else ""


def normalize_title(raw: str | None) -> str:
    """Canonicalize an academic paper title for deterministic comparison."""
    if not raw or not isinstance(raw, str):
        return ""
    s = unicodedata.normalize("NFKD", raw)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = _LATEX_CMD_RE.sub(r"\1", s)
    s = s.lower()
    s = _PUNCT_RE.sub(" ", s)
    s = _SPACE_RE.sub(" ", s).strip()
    return s


def titles_match(gt_title: str, cand_title: str) -> bool:
    """Deterministic title equivalence matching AutoResearchBench judge rules."""
    gt_norm = normalize_title(gt_title)
    cand_norm = normalize_title(cand_title)
    if not gt_norm or not cand_norm:
        return False
    if gt_norm == cand_norm:
        return True

    # Truncated candidate title ending in '...' or Unicode ellipsis (official judge rule)
    raw_cand = (cand_title or "").strip()
    if raw_cand.endswith("...") or raw_cand.endswith("\u2026"):
        if len(cand_norm) >= 24 and gt_norm.startswith(cand_norm):
            return True

    # Subtitle-omission rule: if candidate matches the main title before ':' (when >= 20 chars)
    if ":" in gt_title:
        main_gt = normalize_title(gt_title.split(":", 1)[0])
        if len(main_gt) >= 20 and cand_norm == main_gt:
            return True

    # High-confidence fuzzy match for minor typos/hyphenation/punctuation differences
    seq_ratio = difflib.SequenceMatcher(None, gt_norm, cand_norm).ratio()
    if seq_ratio >= 0.92:
        gt_tokens = set(gt_norm.split())
        cand_tokens = set(cand_norm.split())
        if gt_tokens and cand_tokens:
            tok_jaccard = len(gt_tokens & cand_tokens) / len(gt_tokens | cand_tokens)
            if tok_jaccard >= 0.85:
                return True
    return False


def canonicalize_paper(item: Any) -> dict[str, str]:
    """Normalize a candidate paper entry (dict or raw string) into canonical fields."""
    if isinstance(item, str):
        s = item.strip()
        aid = normalize_arxiv_id(s)
        doi = normalize_doi(s)
        oa = normalize_openalex_id(s)
        # If the entire string is just an ID/URL, leave title empty
        is_id_only = bool(aid and len(s) <= len(aid) + 32 and ("arxiv" in s.lower() or s == aid))
        title = "" if (is_id_only or doi == s.lower()) else s
        return {
            "title": title,
            "norm_title": normalize_title(title),
            "arxiv_id": aid,
            "doi": doi,
            "openalex_id": oa,
            "raw_id": aid or doi or oa,
        }

    if not isinstance(item, dict):
        return {"title": "", "norm_title": "", "arxiv_id": "", "doi": "", "openalex_id": "", "raw_id": ""}

    meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    title = str(item.get("title") or meta.get("title") or "").strip()
    raw_arxiv = str(
        item.get("arxiv_id")
        or meta.get("arxiv_id")
        or item.get("url")
        or meta.get("url")
        or item.get("id")
        or ""
    )
    raw_doi = str(item.get("doi") or meta.get("doi") or item.get("url") or "")
    raw_oa = str(item.get("openalex_id") or meta.get("openalex_id") or item.get("id") or "")

    aid = normalize_arxiv_id(raw_arxiv)
    doi = normalize_doi(raw_doi)
    oa = normalize_openalex_id(raw_oa)

    return {
        "title": title,
        "norm_title": normalize_title(title),
        "arxiv_id": aid,
        "doi": doi,
        "openalex_id": oa,
        "raw_id": str(item.get("arxiv_id") or item.get("doi") or item.get("openalex_id") or "").strip(),
    }


def has_valid_identifier(paper: dict[str, str], *, verify_online: bool = False, _cache: dict[str, bool] | None = None) -> bool:
    """Return True iff the candidate carries a valid canonical paper identifier."""
    aid = paper.get("arxiv_id", "")
    doi = paper.get("doi", "")
    oa = paper.get("openalex_id", "")

    if aid:
        if not is_valid_arxiv_id(aid):
            return False
        if verify_online:
            return _verify_arxiv_online(aid, _cache)
        return True

    if doi:
        if verify_online:
            return _verify_openalex_online(f"https://doi.org/{doi}", _cache)
        return True

    if oa:
        if verify_online:
            return _verify_openalex_online(oa, _cache)
        return True

    return False


def _verify_arxiv_online(arxiv_id: str, cache: dict[str, bool] | None) -> bool:
    key = f"arxiv:{arxiv_id}"
    if cache is not None and key in cache:
        return cache[key]
    # Try OpenAlex first (avoids arXiv 429 rate-limiting)
    if _verify_openalex_online(f"https://doi.org/10.48550/arXiv.{arxiv_id}", cache):
        if cache is not None:
            cache[key] = True
        return True
    url = f"https://export.arxiv.org/api/query?id_list={urllib.parse.quote(arxiv_id)}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "AutoResearchBench-Eval/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            ok = "<entry>" in body and "<title>" in body and "Error" not in body[:400]
    except Exception:
        ok = False
    if cache is not None:
        cache[key] = ok
    return ok


def _verify_openalex_online(identifier: str, cache: dict[str, bool] | None) -> bool:
    key = f"oa:{identifier}"
    if cache is not None and key in cache:
        return cache[key]
    url = f"https://api.openalex.org/works/{urllib.parse.quote(identifier, safe=':/')}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "AutoResearchBench-Eval/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            ok = resp.status == 200
    except Exception:
        ok = False
    if cache is not None:
        cache[key] = ok
    return ok


def dedupe_papers(papers: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    """Deduplicate canonicalized papers while preserving order."""
    seen_arxiv: set[str] = set()
    seen_doi: set[str] = set()
    seen_title: set[str] = set()
    out: list[dict[str, str]] = []
    for p in papers:
        if not (p["arxiv_id"] or p["doi"] or p["openalex_id"] or p["norm_title"]):
            continue
        if p["arxiv_id"] and p["arxiv_id"] in seen_arxiv:
            continue
        if p["doi"] and p["doi"] in seen_doi:
            continue
        if p["norm_title"] and p["norm_title"] in seen_title:
            continue
        if p["arxiv_id"]:
            seen_arxiv.add(p["arxiv_id"])
        if p["doi"]:
            seen_doi.add(p["doi"])
        if p["norm_title"]:
            seen_title.add(p["norm_title"])
        out.append(p)
    return out


def papers_match(gt: dict[str, str], cand: dict[str, str]) -> bool:
    """Return True iff candidate paper refers to the same paper as ground-truth."""
    if gt["arxiv_id"] and cand["arxiv_id"] and gt["arxiv_id"] == cand["arxiv_id"]:
        return True
    if gt["doi"] and cand["doi"] and gt["doi"] == cand["doi"]:
        return True
    if gt["title"] and cand["title"] and titles_match(gt["title"], cand["title"]):
        return True
    return False


def extract_gt_papers(task: dict[str, Any]) -> tuple[bool, list[dict[str, str]]]:
    """Extract (is_none, gt_papers[]) from a benchmark task record."""
    answers = task.get("answer") or []
    arxiv_ids = task.get("arxiv_id") or []
    dois = task.get("doi") or []

    norm_answers = [str(a).strip() for a in answers if str(a).strip()]
    is_none = bool(task.get("is_none")) or (
        bool(norm_answers) and all(a.lower() == "none" for a in norm_answers)
    )
    if is_none:
        return True, []

    n = max(len(answers), len(arxiv_ids), len(dois))
    gt_papers: list[dict[str, str]] = []
    for i in range(n):
        title = str(answers[i]).strip() if i < len(answers) and answers[i] else ""
        aid = normalize_arxiv_id(str(arxiv_ids[i])) if i < len(arxiv_ids) and arxiv_ids[i] else ""
        doi = normalize_doi(str(dois[i])) if i < len(dois) and dois[i] else ""
        if not (title or aid or doi):
            continue
        gt_papers.append(
            {
                "title": title,
                "norm_title": normalize_title(title),
                "arxiv_id": aid,
                "doi": doi,
                "openalex_id": "",
                "raw_id": aid or doi,
            }
        )
    return False, gt_papers


def extract_submission_papers(sub: dict[str, Any] | None) -> tuple[str, list[dict[str, str]]]:
    """Extract (state, deduplicated_papers[]) from a submission record."""
    if not sub:
        return "empty", []

    raw_state = str(
        sub.get("state")
        or sub.get("final_candidate_state")
        or ""
    ).strip().lower()

    raw_list = sub.get("papers")
    if raw_list is None:
        raw_list = sub.get("final_candidates")
    if raw_list is None:
        raw_list = sub.get("candidates")
    if raw_list is None:
        raw_list = []

    if isinstance(raw_list, str):
        if raw_list.strip().lower() == "none":
            return "none", []
        raw_list = [raw_list]

    # Check if the list explicitly encodes ["None"]
    if (
        isinstance(raw_list, list)
        and len(raw_list) == 1
        and isinstance(raw_list[0], str)
        and raw_list[0].strip().lower() == "none"
    ):
        return "none", []

    if raw_state == "none":
        return "none", []

    papers = dedupe_papers([canonicalize_paper(x) for x in raw_list])
    if not papers:
        return raw_state or "empty", []
    return raw_state or "found", papers


def score_task(
    task: dict[str, Any],
    submission: dict[str, Any] | None,
    *,
    wide_pass_threshold: float = 0.5,
    verify_online: bool = False,
    _verify_cache: dict[str, bool] | None = None,
) -> dict[str, Any]:
    """Score a single AutoResearchBench task deterministically."""
    task_id = str(task.get("task_id") or "")
    task_type = str(task.get("type") or "deep").strip().lower()
    category = str(task.get("category") or "Unknown")

    gt_is_none, gt_papers = extract_gt_papers(task)
    pred_state, pred_papers = extract_submission_papers(submission)

    # Verified ID rate over all predicted papers
    if pred_papers:
        verified_count = sum(
            1
            for p in pred_papers
            if has_valid_identifier(p, verify_online=verify_online, _cache=_verify_cache)
        )
        verified_id_rate = verified_count / len(pred_papers)
    else:
        verified_count = 0
        # If abstaining cleanly on a None task, no hallucinated IDs; otherwise 0.0 if empty on positive task
        verified_id_rate = 1.0 if (gt_is_none and pred_state == "none") else 0.0

    # Match predicted papers against ground-truth papers (1-to-1 greedy matching)
    matched_gt_indices: set[int] = set()
    matched_pred_indices: set[int] = set()
    for pi, cand in enumerate(pred_papers):
        for gi, gt in enumerate(gt_papers):
            if gi in matched_gt_indices:
                continue
            if papers_match(gt, cand):
                matched_gt_indices.add(gi)
                matched_pred_indices.add(pi)
                break

    hits = len(matched_gt_indices)
    n_gt = len(gt_papers)
    n_pred = len(pred_papers)

    if gt_is_none:
        is_exact_none = pred_state == "none" and n_pred == 0
        recall = 1.0 if is_exact_none else 0.0
        precision = 1.0 if is_exact_none else 0.0
        f1 = 1.0 if is_exact_none else 0.0
        iou = 1.0 if is_exact_none else 0.0
        task_score = 1.0 if is_exact_none else 0.0
        passed = is_exact_none
    else:
        recall = hits / n_gt if n_gt > 0 else 0.0
        precision = hits / n_pred if n_pred > 0 else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        union = n_gt + n_pred - hits
        iou = hits / union if union > 0 else 0.0

        if task_type == "deep":
            # Official Deep rule: Accuracy@1 (top-1 candidate matches GT)
            top1_hit = bool(pred_papers) and any(papers_match(gt, pred_papers[0]) for gt in gt_papers)
            task_score = 1.0 if top1_hit else 0.0
            passed = top1_hit
        else:
            # Official Wide rule: IoU (Jaccard)
            task_score = iou
            passed = task_score >= wide_pass_threshold

    duration_ms = float((submission or {}).get("duration_ms") or 0.0)
    error_msg = (submission or {}).get("error")
    if not passed and not error_msg:
        if submission is None:
            error_msg = "missing_submission"
        elif gt_is_none:
            error_msg = f"expected_none_got_{n_pred}_papers"
        elif n_pred == 0:
            error_msg = f"empty_submission_gt_{n_gt}"
        else:
            error_msg = f"hits={hits}/{n_gt}_pred={n_pred}_iou={iou:.3f}"

    return {
        "task_id": task_id,
        "type": task_type,
        "category": category,
        "is_none": gt_is_none,
        "pred_state": pred_state,
        "gt_count": n_gt,
        "pred_count": n_pred,
        "hit_count": hits,
        "verified_id_count": verified_count,
        "verified_id_rate": round(verified_id_rate, 6),
        "recall": round(recall, 6),
        "precision": round(precision, 6),
        "f1": round(f1, 6),
        "iou": round(iou, 6),
        "task_score": round(task_score, 6),
        "passed": passed,
        "duration_ms": round(duration_ms, 2),
        "error": None if passed else error_msg,
    }


def evaluate_submissions(
    tasks: Sequence[dict[str, Any]],
    submissions: Sequence[dict[str, Any]],
    *,
    wide_pass_threshold: float = 0.5,
    verify_online: bool = False,
) -> dict[str, Any]:
    """Evaluate a batch of submissions against benchmark tasks."""
    sub_by_id: dict[str, dict[str, Any]] = {}
    sub_by_question: dict[str, dict[str, Any]] = {}
    for s in submissions:
        tid = str(s.get("task_id") or "").strip()
        if tid:
            sub_by_id[tid] = s
        q = str(s.get("question") or (s.get("input_data") or {}).get("question") or "").strip()
        if q:
            sub_by_question[q] = s

    verify_cache: dict[str, bool] = {}
    per_task: list[dict[str, Any]] = []
    outcomes: list[dict[str, Any]] = []

    for task in tasks:
        tid = str(task.get("task_id") or "")
        q = str(task.get("question") or "").strip()
        sub = sub_by_id.get(tid) or sub_by_question.get(q)
        res = score_task(
            task,
            sub,
            wide_pass_threshold=wide_pass_threshold,
            verify_online=verify_online,
            _verify_cache=verify_cache,
        )
        per_task.append(res)
        outcomes.append(
            {
                "item_id": tid,
                "split": res["type"],
                "category": res["category"],
                "status": "passed" if res["passed"] else "failed",
                "numeric_value": res["task_score"],
                "weight": 1.0,
                "duration_ms": res["duration_ms"],
                "error": res["error"],
            }
        )

    def _mean(vals: Sequence[float]) -> float:
        return sum(vals) / len(vals) if vals else 0.0

    deep_rows = [r for r in per_task if r["type"] == "deep"]
    wide_rows = [r for r in per_task if r["type"] == "wide"]

    deep_score = _mean([r["task_score"] for r in deep_rows])
    wide_score = _mean([r["task_score"] for r in wide_rows])

    if deep_rows and wide_rows:
        composite_score = 0.5 * deep_score + 0.5 * wide_score
    elif deep_rows:
        composite_score = deep_score
    else:
        composite_score = wide_score

    overall_pass_rate = _mean([1.0 if r["passed"] else 0.0 for r in per_task])
    total_pred_papers = sum(r["pred_count"] for r in per_task)
    total_verified_papers = sum(r["verified_id_count"] for r in per_task)
    # Micro verified_id_rate over submitted papers (1.0 if all tasks were correctly abstained None)
    if total_pred_papers > 0:
        verified_id_rate = total_verified_papers / total_pred_papers
    else:
        verified_id_rate = _mean([r["verified_id_rate"] for r in per_task])

    metrics = {
        "total_tasks": len(per_task),
        "deep_tasks": len(deep_rows),
        "wide_tasks": len(wide_rows),
        "passed_tasks": sum(1 for r in per_task if r["passed"]),
        "overall_pass_rate": round(overall_pass_rate, 6),
        "recall": round(_mean([r["recall"] for r in per_task]), 6),
        "precision": round(_mean([r["precision"] for r in per_task]), 6),
        "f1": round(_mean([r["f1"] for r in per_task]), 6),
        "iou": round(_mean([r["iou"] for r in per_task]), 6),
        "verified_id_rate": round(verified_id_rate, 6),
        "deep_score": round(deep_score, 6),
        "wide_score": round(wide_score, 6),
        "wide_f1": round(_mean([r["f1"] for r in wide_rows]), 6),
        "wide_recall": round(_mean([r["recall"] for r in wide_rows]), 6),
        "wide_precision": round(_mean([r["precision"] for r in wide_rows]), 6),
        "composite_score": round(composite_score, 6),
    }

    return {
        "metrics": metrics,
        "outcomes": outcomes,
        "per_task": per_task,
    }


def load_jsonl_or_json(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("[") or text.startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, list):
                return obj
            if isinstance(obj, dict):
                if isinstance(obj.get("submissions"), list):
                    return obj["submissions"]
                return [obj]
        except json.JSONDecodeError:
            pass
    rows: list[dict[str, Any]] = []
    for line in text.splitlines():
        s = line.strip()
        if s:
            rows.append(json.loads(s))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Score AutoResearchBench submissions deterministically.")
    parser.add_argument("--tasks", type=Path, default=DEFAULT_TASKS, help="Path to tasks.jsonl.")
    parser.add_argument("--submission", type=Path, required=True, help="Path to submission JSON/JSONL.")
    parser.add_argument("--wide-pass-threshold", type=float, default=0.5, help="IoU pass threshold for Wide tasks.")
    parser.add_argument("--verify-online", action="store_true", help="Verify submitted arXiv/OpenAlex IDs live.")
    parser.add_argument("--json", action="store_true", help="Print full JSON report to stdout.")
    parser.add_argument("--out", type=Path, default=None, help="Optional output JSON report path.")
    args = parser.parse_args()

    tasks = load_jsonl_or_json(args.tasks)
    submissions = load_jsonl_or_json(args.submission)
    report = evaluate_submissions(
        tasks,
        submissions,
        wide_pass_threshold=args.wide_pass_threshold,
        verify_online=args.verify_online,
    )

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        m = report["metrics"]
        print(
            f"AutoResearchBench Eval: composite={m['composite_score']:.4f} "
            f"(deep={m['deep_score']:.4f} [{m['deep_tasks']}], wide={m['wide_score']:.4f} [{m['wide_tasks']}]) "
            f"F1={m['f1']:.4f} P={m['precision']:.4f} R={m['recall']:.4f} "
            f"verified_id={m['verified_id_rate']:.4f} pass={m['passed_tasks']}/{m['total_tasks']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
