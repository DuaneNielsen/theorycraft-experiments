#!/usr/bin/env python3
"""mechbench: the Stage 1 CONTROL for the Q4 lit-discovery re-test. Deterministic, LLM-free retrieval.

Theories TH-111..TH-115 are retrieval mechanisms, so Stage 1 measures retrieval directly:

  seeds  Build one query per task from the task text (QUERY RULE below), run plain keyword search through
         lit_search (OpenAlex + arXiv, the two sources the agent CONTROL prompt names), fuse the two rankings,
         and write the top-100 deduped list per task to data/mechbench_seeds.json. BLIND TO GOLD: this step
         only ever sees task_id, type and question (load_public_tasks drops every other field).
  score  Score that ranking (CONTROL = the plain search ranking itself) against gold with eval_submission's
         own matching code. Gold is read ONLY here.
  compare  Diff the rankings of two seeds files (determinism check).

No claude -p, no LLM, no Theorycraft. verified_cache.json is never read.

QUERY RULE (QR1, identical for every task, fixed before any gold was looked at):
  1. text = task question; NFKD-fold to ASCII, lowercase.
  2. tokens = maximal runs of [a-z0-9] (so hyphens/apostrophes split a word).
  3. drop tokens shorter than 3 characters and tokens in STOPWORDS (fixed list below).
  4. drop repeated tokens, keeping the first occurrence.
  5. keep the first QUERY_TOKENS (24) tokens, joined by single spaces.
  6. OpenAlex query = the tokens joined with " OR " (OpenAlex search is conjunctive: the plain 24-word string
     returns 0-9 hits; OR-joined it returns a full relevance-ranked page). Sent through
     lit_search.search_openalex, per-page 100, no year filter.

SOURCES: the agent CONTROL prompt names both search-openalex and search-arxiv. This host's arXiv API access is
  throttled to roughly one request then HTTP 429 with minutes of backoff, after which lit_search silently falls
  back to OpenAlex. An arXiv leg would be slow, non-reproducible and silently mixed, so the CONTROL seed set is
  OPENALEX ONLY (default --sources openalex). The arXiv leg exists behind --sources openalex,arxiv (same
  tokens, space-joined, all:, relevance, 100) and fails loudly rather than falling back; it is not used here.

FUSION: reciprocal-rank fusion (k=60) of the two source rankings; candidates are the same paper when they
  share an arXiv id, a DOI or a normalized title. Ties: better single-source rank, then OpenAlex before arXiv,
  then normalized title. Output: the top 100.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parent
DEFAULT_TASKS = ROOT / "tasks.jsonl"
DEFAULT_SEEDS = ROOT / "data" / "mechbench_seeds.json"
DEFAULT_RESULT = ROOT / "results" / "mechbench_control.json"
DEFAULT_CACHE = ROOT / "data" / "mechbench_cache"

QUERY_RULE_ID = "QR1"
QUERY_TOKENS = 24
TOP_N = 100
RRF_K = 60
KS = (10, 25, 50, 100)
SOURCES = ("openalex", "arxiv")

STOPWORDS = frozenset("""
a about above after again against all also although among an and any are as at be because been before being
below between both but by can could did do does doing down during each either else etc even ever every few
for from further had has have having he her here hers him his how however i if in into is it its itself just
like made make many may me might more most much must my no nor not now of off on once one only or other our
ours out over own per perhaps rather same she should since so some such than that the their theirs them then
there these they this those though through thus to too under until up upon us use used uses using very via
was we were what when where whether which while who whom whose why will with within without would yet you your
paper papers research researchers researcher work works study studies title titles published publication
publications introduced propose proposed proposes present presents presented describe describes described
recent looking find found identify show shows shown subsequent specific specifically particular several
including include includes included related relevant approach approaches method methods
""".split())

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def load_public_tasks(path: Path = DEFAULT_TASKS) -> list[dict[str, str]]:
    """The only view of tasks the search step gets: id, type, question. Gold fields are dropped here."""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            t = json.loads(line)
            out.append({"task_id": str(t["task_id"]), "type": str(t.get("type") or ""), "question": str(t["question"])})
    return out


def build_query(question: str, max_tokens: int = QUERY_TOKENS) -> str:
    """QR1 steps 1-5: deterministic keyword string from the task text (see module docstring)."""
    s = unicodedata.normalize("NFKD", question or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).encode("ascii", "ignore").decode("ascii").lower()
    seen: set[str] = set()
    toks: list[str] = []
    for tok in _TOKEN_RE.findall(s):
        if len(tok) < 3 or tok in STOPWORDS or tok in seen:
            continue
        seen.add(tok)
        toks.append(tok)
        if len(toks) >= max_tokens:
            break
    return " ".join(toks)


def openalex_query(keywords: str) -> str:
    """QR1 step 6: OR-join the keyword string for OpenAlex."""
    return " OR ".join(keywords.split())


# ---------------------------------------------------------------------------------------------- fusion

def _norm_title(title: str) -> str:
    import eval_submission as ev  # noqa: PLC0415
    return ev.normalize_title(title)


def fuse(source_lists: dict[str, list[dict[str, Any]]], top_n: int = TOP_N, rrf_k: int = RRF_K) -> list[dict[str, Any]]:
    """Reciprocal-rank fusion of per-source rankings into one deduped top_n list (deterministic)."""
    import eval_submission as ev  # noqa: PLC0415

    cands: list[dict[str, Any]] = []
    by_key: dict[str, int] = {}

    def keys(c: dict[str, Any]) -> list[str]:
        k = []
        aid = ev.normalize_arxiv_id(str(c.get("arxiv_id") or ""))
        doi = ev.normalize_doi(str(c.get("doi") or ""))
        nt = _norm_title(str(c.get("title") or ""))
        if aid:
            k.append("a:" + aid)
        if doi:
            k.append("d:" + doi)
        if nt:
            k.append("t:" + nt)
        return k

    for si, src in enumerate(SOURCES):
        for rank, rec in enumerate(source_lists.get(src, []), start=1):
            ks = keys(rec)
            if not ks:
                continue
            idx = next((by_key[k] for k in ks if k in by_key), None)
            if idx is None:
                idx = len(cands)
                cands.append({"title": "", "arxiv_id": "", "doi": "", "openalex_id": "", "year": None,
                              "ranks": {}, "rrf": 0.0, "_si": si})
            c = cands[idx]
            if src in c["ranks"]:  # same paper twice in one source list: keep its best rank only
                for k in ks:
                    by_key.setdefault(k, idx)
                continue
            c["ranks"][src] = rank
            c["rrf"] += 1.0 / (rrf_k + rank)
            for field in ("title", "arxiv_id", "doi", "openalex_id"):
                if not c[field] and rec.get(field):
                    c[field] = str(rec[field])
            if c["year"] is None:
                c["year"] = rec.get("year") or (int(str(rec["published"])[:4]) if rec.get("published") else None)
            for k in ks + keys(c):
                by_key.setdefault(k, idx)

    def sort_key(c: dict[str, Any]):
        return (-round(c["rrf"], 12), min(c["ranks"].values()), c["_si"], _norm_title(c["title"]))

    cands.sort(key=sort_key)
    out = []
    for i, c in enumerate(cands[:top_n], start=1):
        out.append({"rank": i, "title": c["title"], "arxiv_id": c["arxiv_id"], "doi": c["doi"],
                    "openalex_id": c["openalex_id"], "year": c["year"],
                    "source_ranks": dict(sorted(c["ranks"].items())), "rrf": round(c["rrf"], 8)})
    return out


# ---------------------------------------------------------------------------------------------- search step

def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=False).stdout.strip()
    except OSError:
        return ""


def run_seeds(tasks_path: Path, out_path: Path, cache_dir: Path, limit: int | None = None,
              sources: Sequence[str] = ("openalex",)) -> dict[str, Any]:
    os.environ["LIT_SEARCH_CACHE"] = str(cache_dir)  # must be set before lit_search is imported
    sys.path.insert(0, str(ROOT))
    import lit_search as ls  # noqa: PLC0415

    if not os.environ.get("OPENALEX_API_KEY", "").strip():
        raise SystemExit("OPENALEX_API_KEY is not set: unkeyed OpenAlex shares an exhausted free budget. "
                         "export OPENALEX_API_KEY=\"$(secret get example.openalex-api-key)\"")
    tasks = load_public_tasks(tasks_path)
    if limit:
        tasks = tasks[:limit]
    per_task: dict[str, Any] = {}
    t0 = time.time()
    for i, t in enumerate(tasks, start=1):
        q = build_query(t["question"])
        oa = ls.search_openalex(openalex_query(q), max_results=TOP_N)
        ax: list[dict[str, Any]] = []
        if "arxiv" in sources:
            for attempt in range(4):
                ax = ls.search_arxiv(q, max_results=TOP_N)
                if not ax or "published" in ax[0]:  # a fallback record is an OpenAlex summary, not an arXiv entry
                    break
                time.sleep(20)
            else:
                raise SystemExit(f"{t['task_id']}: arXiv kept falling back to OpenAlex; rerun later (successes are cached)")
        ranked = fuse({"openalex": oa, "arxiv": ax})
        per_task[t["task_id"]] = {"type": t["type"], "query": q, "openalex_query": openalex_query(q),
                                  "n_openalex": len(oa), "n_arxiv": len(ax),
                                  "ranked": ranked}
        print(f"[{i}/{len(tasks)}] {t['task_id']} oa={len(oa)} arxiv={len(ax)} fused={len(ranked)}", file=sys.stderr)
    status = _git("status", "--porcelain", "--", ".")
    doc = {
        "meta": {
            "what": "Stage 1 CONTROL seed set: plain keyword search ranking per task (LLM-free, blind to gold)",
            "query_rule": QUERY_RULE_ID, "query_tokens": QUERY_TOKENS, "top_n": TOP_N, "fusion": f"RRF k={RRF_K}",
            "sources": list(sources), "date_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "git_head": _git("rev-parse", "HEAD"), "git_dirty_in_bench_dir": bool(status),
            "http_stats": dict(ls.HTTP_STATS), "wall_s": round(time.time() - t0, 1), "n_tasks": len(per_task),
            "cache_dir": str(cache_dir),
        },
        "tasks": per_task,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return doc


# ---------------------------------------------------------------------------------------------- scoring step

def _canon(c: dict[str, Any]) -> dict[str, str]:
    import eval_submission as ev  # noqa: PLC0415
    return ev.canonicalize_paper({k: c.get(k) for k in ("title", "arxiv_id", "doi", "openalex_id")})


def recall_at_k(gt: Sequence[dict[str, str]], cands: Sequence[dict[str, str]], k: int) -> float:
    """Distinct gold papers matched by the top-k candidates (1-to-1 greedy, like score_task) / n gold."""
    import eval_submission as ev  # noqa: PLC0415
    if not gt:
        return 0.0
    used: set[int] = set()
    for cand in cands[:k]:
        for gi, g in enumerate(gt):
            if gi not in used and ev.papers_match(g, cand):
                used.add(gi)
                break
    return len(used) / len(gt)


def first_hit_rank(gt: Sequence[dict[str, str]], cands: Sequence[dict[str, str]]) -> int | None:
    import eval_submission as ev  # noqa: PLC0415
    for i, cand in enumerate(cands, start=1):
        if any(ev.papers_match(g, cand) for g in gt):
            return i
    return None


def score_ranking(task: dict[str, Any], ranked: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Score one task's ranking against gold. Reads gold (task answer/arxiv_id/doi): scoring step only."""
    import eval_submission as ev  # noqa: PLC0415
    is_none, gt = ev.extract_gt_papers(task)
    cands = [_canon(c) for c in ranked]
    ttype = str(task.get("type") or "deep").lower()
    row: dict[str, Any] = {"task_id": task["task_id"], "type": ttype, "category": task.get("category"),
                           "is_none": is_none, "n_gold": len(gt), "n_ranked": len(ranked)}
    if is_none:
        # Plain search never abstains: submitting its top-1 on an unanswerable task is a miss by definition.
        sub = ev.score_task(task, {"papers": list(ranked[:1])})
        row.update({"recall": None, "first_hit_rank": None, "rr": None, "hit@1": None, "hit@10": None,
                    "official_k": 1, "official": sub["task_score"]})
        return row
    for k in KS:
        row[f"recall@{k}"] = round(recall_at_k(gt, cands, k), 6)
    fr = first_hit_rank(gt, cands)
    row["first_hit_rank"] = fr
    row["rr"] = round(1.0 / fr, 6) if fr else 0.0
    if ttype == "deep":
        row["hit@1"] = 1.0 if fr == 1 else 0.0
        row["hit@10"] = 1.0 if fr is not None and fr <= 10 else 0.0
        k_sub = 1
    else:
        k_sub = len(gt)
    sub = ev.score_task(task, {"papers": list(ranked[:k_sub])})
    row["official_k"] = k_sub
    row["official"] = sub["task_score"]  # Deep: Acc@1; Wide: IoU of top-k, k = number of gold papers
    return row


def _mean(xs: Sequence[float]) -> float | None:
    return round(sum(xs) / len(xs), 4) if xs else None


def aggregate(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for split in ("deep", "wide", "all"):
        rs = [r for r in rows if split == "all" or r["type"] == split]
        pos = [r for r in rs if not r["is_none"]]
        a: dict[str, Any] = {"n_tasks": len(rs), "n_positive": len(pos), "n_none": len(rs) - len(pos)}
        for k in KS:
            a[f"recall@{k}"] = _mean([r[f"recall@{k}"] for r in pos])
        hits = [r["first_hit_rank"] for r in pos if r["first_hit_rank"]]
        a["tasks_with_any_gold_in_100"] = len(hits)
        a["median_first_hit_rank"] = sorted(hits)[len(hits) // 2] if hits else None
        a["mean_first_hit_rank_over_hits"] = _mean(hits)
        a["mrr"] = _mean([r["rr"] for r in pos])
        if split == "deep":
            a["hit@1"] = _mean([r["hit@1"] for r in pos])
            a["hit@10"] = _mean([r["hit@10"] for r in pos])
            a["official_acc1_all_tasks"] = _mean([r["official"] for r in rs])
            a["official_acc1_positive_only"] = _mean([r["official"] for r in pos])
        elif split == "wide":
            a["official_iou_at_k"] = _mean([r["official"] for r in rs])
        out[split] = a
    return out


def run_score(tasks_path: Path, seeds_path: Path, out_path: Path) -> dict[str, Any]:
    sys.path.insert(0, str(ROOT))
    seeds = json.loads(seeds_path.read_text(encoding="utf-8"))
    rows = []
    for line in tasks_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        task = json.loads(line)
        s = seeds["tasks"].get(task["task_id"])
        if s is None:
            continue
        rows.append(score_ranking(task, s["ranked"]))
    doc = {"meta": {"arm": "CONTROL (Stage 1, plain keyword search ranking)", "seeds_meta": seeds["meta"],
                    "scored_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    "git_head": _git("rev-parse", "HEAD")},
           "aggregate": aggregate(rows), "per_task": rows}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return doc


def _fmt(v: Any, nd: int = 3) -> str:
    return "-" if v is None else (f"{v:.{nd}f}" if isinstance(v, float) else str(v))


def render_markdown(doc: dict[str, Any]) -> str:
    agg = doc["aggregate"]
    L = ["| split | tasks | R@10 | R@25 | R@50 | R@100 | MRR | any-gold@100 |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for sp in ("deep", "wide", "all"):
        a = agg[sp]
        L.append(f"| {sp} | {a['n_positive']}+{a['n_none']} none | {_fmt(a['recall@10'])} | {_fmt(a['recall@25'])} | "
                 f"{_fmt(a['recall@50'])} | {_fmt(a['recall@100'])} | {_fmt(a['mrr'])} | "
                 f"{a['tasks_with_any_gold_in_100']}/{a['n_positive']} |")
    d, w = agg["deep"], agg["wide"]
    L += ["", "| official metric if top-k submitted | value |", "| --- | --- |",
          f"| Deep Acc@1 (all 20, none tasks count 0) | {_fmt(d['official_acc1_all_tasks'])} |",
          f"| Deep Acc@1 (18 answerable only) | {_fmt(d['official_acc1_positive_only'])} |",
          f"| Deep hit@1 / hit@10 (answerable) | {_fmt(d['hit@1'])} / {_fmt(d['hit@10'])} |",
          f"| Wide IoU of top-k, k = gold count | {_fmt(w['official_iou_at_k'])} |", "",
          "| task | type | gold | R@10 | R@25 | R@50 | R@100 | 1st hit | official |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in doc["per_task"]:
        if r["is_none"]:
            L.append(f"| {r['task_id']} | {r['type']} | none | - | - | - | - | - | {_fmt(r['official'])} |")
        else:
            L.append(f"| {r['task_id']} | {r['type']} | {r['n_gold']} | {_fmt(r['recall@10'])} | {_fmt(r['recall@25'])} | "
                     f"{_fmt(r['recall@50'])} | {_fmt(r['recall@100'])} | {_fmt(r['first_hit_rank'])} | {_fmt(r['official'])} |")
    return "\n".join(L) + "\n"


def compare_seeds(a_path: Path, b_path: Path) -> dict[str, Any]:
    a = json.loads(a_path.read_text(encoding="utf-8"))["tasks"]
    b = json.loads(b_path.read_text(encoding="utf-8"))["tasks"]
    ident = lambda r: [(c["arxiv_id"], c["doi"], c["openalex_id"], c["title"]) for c in r]  # noqa: E731
    diffs = [t for t in sorted(set(a) | set(b)) if t not in a or t not in b or a[t]["query"] != b[t]["query"]
             or ident(a[t]["ranked"]) != ident(b[t]["ranked"])]
    return {"tasks_compared": len(set(a) & set(b)), "tasks_differing": diffs, "identical": not diffs}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("seeds")
    p.add_argument("--tasks", type=Path, default=DEFAULT_TASKS)
    p.add_argument("--out", type=Path, default=DEFAULT_SEEDS)
    p.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--sources", default="openalex", help="comma list of openalex,arxiv (default openalex)")
    p = sub.add_parser("score")
    p.add_argument("--tasks", type=Path, default=DEFAULT_TASKS)
    p.add_argument("--seeds", type=Path, default=DEFAULT_SEEDS)
    p.add_argument("--out", type=Path, default=DEFAULT_RESULT)
    p = sub.add_parser("compare")
    p.add_argument("a", type=Path)
    p.add_argument("b", type=Path)
    p = sub.add_parser("query")
    p.add_argument("text")
    args = ap.parse_args()
    if args.cmd == "seeds":
        d = run_seeds(args.tasks, args.out, args.cache_dir, args.limit, tuple(args.sources.split(",")))
        print(json.dumps(d["meta"], indent=1))
    elif args.cmd == "score":
        d = run_score(args.tasks, args.seeds, args.out)
        md = render_markdown(d)
        args.out.with_suffix(".md").write_text(md, encoding="utf-8")
        print(md)
    elif args.cmd == "compare":
        r = compare_seeds(args.a, args.b)
        print(json.dumps(r, indent=1))
        return 0 if r["identical"] else 1
    else:
        print(build_query(args.text))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
