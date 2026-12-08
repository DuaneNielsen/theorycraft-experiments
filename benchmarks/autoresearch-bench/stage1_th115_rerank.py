#!/usr/bin/env python3
"""Stage 1 (Q4-M6) TH-115: rerank the candidate pool with the OpenScholar reranker, starting from Sonnet's own answers.

For every (task, seed_run) in data/sonnet_control_seeds.json:
  pool   = QR1 OpenAlex top-100 for the task question (mechbench's plain keyword search, cached)
           + the seed run's own submitted papers (resolved through OpenAlex for their abstracts)
  rank   = cross-encoder rerank of the pool against the public question (mechanisms.rerank)
  submit = FIXED rule: Deep = top-1 (or none if the original answer was none); Wide = top-k, k = len(original answer)
Gold is read only in the scoring step. Needs the benchmark venv and OPENALEX_API_KEY in the environment.

  OPENALEX_API_KEY="$(secret get example.openalex-api-key)" testq .venv/bin/python stage1_th115_rerank.py
"""
from __future__ import annotations

import json
import os
import random
import shutil
import sys
import time
from pathlib import Path
from typing import Any

B = Path(__file__).resolve().parent
sys.path.insert(0, str(B))
CACHE = B / "data" / "mechbench_cache" / "rerank"
if not CACHE.exists():  # warm start: the QR1 searches were already cached by the mechbench seed runs
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(B / "data" / "mechbench_cache_a", CACHE, copy_function=shutil.copy2)
os.environ["LIT_SEARCH_CACHE"] = str(CACHE)

import eval_submission as ev  # noqa: E402
import lit_search as ls  # noqa: E402
import mechbench as mb  # noqa: E402
from mechanisms import rerank as mech  # noqa: E402

ARM = "TH-115"
OWNPOOL = "--ownpool" in sys.argv  # variant: pool = only the seed run's own submitted papers
MODEL_LABEL = "stage1-sonnet-seeds-v1"
SEEDS = B / "data" / "sonnet_control_seeds.json"
CONTROL = B / "results" / "stage1_sonnet_seed_control.json"
SUFFIX = "_ownpool" if OWNPOOL else ""
OUT_JSON = B / "results" / f"stage1_th115_rerank{SUFFIX}.json"
OUT_MD = B / "results" / f"stage1_th115_rerank{SUFFIX}.md"
KS = (10, 25, 50)
POOL_N = 100
BOOT = 10000


def _resolve_seed_paper(p: dict[str, Any]) -> dict[str, Any]:
    """The seed paper as a pool candidate, with its abstract from OpenAlex when it resolves."""
    base = {"title": p.get("title") or "", "arxiv_id": p.get("arxiv_id") or "", "doi": p.get("doi") or "",
            "abstract": "", "openalex_id": ""}
    for ident in (base["arxiv_id"], base["doi"]):
        if not ident:
            continue
        before = ls.HTTP_STATS["openalex_calls"]
        try:
            w = ls.resolve_work(ident)
        except Exception:  # an unreachable id leaves the paper in the pool with its title only
            w = None
        if ls.HTTP_STATS["openalex_calls"] > before:
            time.sleep(0.25)  # <= 5 req/s on the shared key
        if w:
            s = ls._summarize_openalex_work(w)
            for f in ("title", "abstract", "openalex_id"):
                base[f] = s.get(f) or base[f]
            base["arxiv_id"] = base["arxiv_id"] or s.get("arxiv_id") or ""
            base["doi"] = base["doi"] or s.get("doi") or ""
            break
    return base


def _search_pool(question: str) -> list[dict[str, Any]]:
    if OWNPOOL:
        return []
    before = ls.HTTP_STATS["openalex_calls"]
    out = ls.search_openalex(mb.openalex_query(mb.build_query(question)), max_results=POOL_N)
    if ls.HTTP_STATS["openalex_calls"] > before:
        time.sleep(0.25)
    return out


def _paper_row(r: dict[str, Any]) -> dict[str, str]:
    return {"title": r.get("title") or "", "arxiv_id": r.get("arxiv_id") or "", "doi": r.get("doi") or "",
            "openalex_id": r.get("openalex_id") or ""}


def build_submissions(public: list[dict[str, str]], seeds: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Phase 1, blind to gold: one submission + full ranked list per (task, seed_run)."""
    by_task: dict[str, list[dict[str, Any]]] = {}
    for s in seeds["submissions"]:
        by_task.setdefault(s["task_id"], []).append(s)
    subs: list[dict[str, Any]] = []
    pool_sizes: dict[str, int] = {}
    ranked_full: dict[str, list[dict[str, Any]]] = {}
    gpu_s = 0.0
    score_memo: dict[tuple[str, str], float] = {}
    for i, t in enumerate(public, start=1):
        q = t["question"]
        pool = _search_pool(q)
        seed_cands = {s["seed_run"]: [_resolve_seed_paper(p) for p in s["papers"]] for s in by_task.get(t["task_id"], [])}

        def scorer(question: str, docs: list[str]) -> tuple[list[float], float]:
            todo = [d for d in docs if (question, d) not in score_memo]
            if todo:
                sc, secs = mech.score_pairs(question, todo)
                score_memo.update({(question, d): s for d, s in zip(todo, sc)})
                nonlocal_gpu[0] += secs
            return [score_memo[(question, d)] for d in docs], 0.0

        nonlocal_gpu = [0.0]
        for s in by_task.get(t["task_id"], []):
            cands = mech.dedupe(list(seed_cands[s["seed_run"]]) + pool)
            ranked, _ = mech.rerank_candidates(q, cands, scorer=scorer)
            orig = s["papers"]
            k = 1 if t["type"] == "deep" else len(orig)
            if not orig:  # original answer was none: a mechanism may reorder and add, never turn none into an answer
                state, papers = "none", []
            else:
                state, papers = "found", [_paper_row(r) for r in ranked[:k]]
            subs.append({"task_id": t["task_id"], "seed_run": s["seed_run"], "state": state, "papers": papers,
                         "duration_ms": s.get("duration_ms")})
            ranked_full[f"{s['seed_run']}/{t['task_id']}"] = ranked
            pool_sizes[f"{s['seed_run']}/{t['task_id']}"] = len(cands)
        gpu_s += nonlocal_gpu[0]
        print(f"[{i}/{len(public)}] {t['task_id']} pool={len(pool)} gpu_s={gpu_s:.1f} http={ls.HTTP_STATS}", file=sys.stderr, flush=True)
    return subs, {"ranked": ranked_full, "gpu_s": round(gpu_s, 2), "pool_sizes": pool_sizes}


def _boot_ci(diff_by_type: dict[str, list[float]], rng: random.Random, n: int = BOOT) -> dict[str, dict[str, float]]:
    """Paired bootstrap over tasks (stratified Deep/Wide); CI90 for composite, deep, wide mean diffs."""
    deep, wide = diff_by_type["deep"], diff_by_type["wide"]
    res = {"composite": [], "deep": [], "wide": []}
    for _ in range(n):
        d = sum(rng.choice(deep) for _ in deep) / len(deep)
        w = sum(rng.choice(wide) for _ in wide) / len(wide)
        res["deep"].append(d)
        res["wide"].append(w)
        res["composite"].append(0.5 * d + 0.5 * w)
    out = {}
    for k, v in res.items():
        v.sort()
        out[k] = {"lo": round(v[int(0.05 * n)], 4), "hi": round(v[int(0.95 * n) - 1], 4)}
    return out


def verdict(lo: float, hi: float) -> str:
    return "SIGNIFICANT_GAIN" if lo > 0 else "SIGNIFICANT_HARM" if hi < 0 else "NOISE"


def score_and_compare(tasks: list[dict[str, Any]], subs: list[dict[str, Any]], full: dict[str, Any], seeds: dict[str, Any]) -> dict[str, Any]:
    control = json.loads(CONTROL.read_text())
    runs = seeds["meta"]["runs"]
    by_id = {t["task_id"]: t for t in tasks}
    res: dict[str, Any] = {"per_run": {}, "per_task": {}}
    diffs: dict[str, dict[str, list[float]]] = {}  # task -> {"type":..., "d":[per-run diffs]}
    for run in runs:
        rsubs = [s for s in subs if s["seed_run"] == run]
        rep = ev.evaluate_submissions(tasks, rsubs, verify_online=False)
        cm = control[run]["metrics"]
        res["per_run"][run] = {"outcomes": rep["outcomes"], "metrics": rep["metrics"], "control_metrics": cm,
                               "paired_diff": {k: round(rep["metrics"][k] - cm[k], 6)
                                               for k in ("composite_score", "deep_score", "wide_score")}}
        cscore = {o["item_id"]: o["numeric_value"] for o in control[run]["outcomes"]}
        for o in rep["outcomes"]:
            tid = o["item_id"]
            e = res["per_task"].setdefault(tid, {"type": o["split"], "control": [], "th115": [], "diff": []})
            e["control"].append(cscore[tid])
            e["th115"].append(o["numeric_value"])
            e["diff"].append(o["numeric_value"] - cscore[tid])
        # recall@k of the FULL ranked list (gold used only here)
        rec = {k: [] for k in KS}
        for t in tasks:
            is_none, gt = ev.extract_gt_papers(t)
            if is_none or not gt:
                continue
            cands = [mb._canon(c) for c in full["ranked"][f"{run}/{t['task_id']}"]]
            for k in KS:
                rec[k].append(mb.recall_at_k(gt, cands, k))
        res["per_run"][run]["wide_recall_at_k"] = {f"recall@{k}": round(sum(v) / len(v), 4) for k, v in rec.items()}
    rng = random.Random(42)
    dt = {"deep": [], "wide": []}
    for tid, e in res["per_task"].items():
        e["mean_control"] = round(sum(e["control"]) / len(e["control"]), 4)
        e["mean_th115"] = round(sum(e["th115"]) / len(e["th115"]), 4)
        e["mean_diff"] = round(sum(e["diff"]) / len(e["diff"]), 4)
        dt[e["type"]].append(sum(e["diff"]) / len(e["diff"]))
    ci = _boot_ci(dt, rng)
    mean_deep = sum(dt["deep"]) / len(dt["deep"])
    mean_wide = sum(dt["wide"]) / len(dt["wide"])
    res["pooled"] = {"mean_diff": {"composite": round(0.5 * mean_deep + 0.5 * mean_wide, 4),
                                   "deep": round(mean_deep, 4), "wide": round(mean_wide, 4)},
                     "ci90": ci, "bootstrap": {"resamples": BOOT, "seed": 42, "unit": "task (Deep/Wide stratified), diff averaged over the 3 seed_runs"},
                     "verdict": verdict(ci["composite"]["lo"], ci["composite"]["hi"]),
                     "verdict_by_metric": {k: verdict(v["lo"], v["hi"]) for k, v in ci.items()}}
    return res


def write_md(res: dict[str, Any], meta: dict[str, Any]) -> str:
    p = res["pooled"]
    L = ["# Stage 1 TH-115: OpenScholar-reranker rerank vs Sonnet CONTROL" + (" (own-pool variant: pool = only the seed run's papers)" if OWNPOOL else ""), "",
         f"Verdict (composite): **{p['verdict']}**", "",
         "Mechanism: pool = QR1 OpenAlex top-100 + the seed run's own papers; cross-encoder rerank with "
         f"{mech.RERANKER_ID}; Deep = top-1 (none stays none), Wide = top-k with k = len(original answer).", "",
         "## Paired difference vs CONTROL (TH-115 minus CONTROL)", "",
         "| metric | mean diff | CI90 | verdict |", "|---|---|---|---|"]
    for k in ("composite", "deep", "wide"):
        L.append(f"| {k} | {p['mean_diff'][k]:+.4f} | [{p['ci90'][k]['lo']:+.4f}, {p['ci90'][k]['hi']:+.4f}] | {p['verdict_by_metric'][k]} |")
    L += ["", f"Bootstrap: {p['bootstrap']['resamples']} resamples, seed {p['bootstrap']['seed']}, unit = {p['bootstrap']['unit']}.", "",
          "## Per seed_run", "", "| seed_run | composite ctrl | composite th115 | diff | deep diff | wide diff |", "|---|---|---|---|---|---|"]
    for run, r in res["per_run"].items():
        d = r["paired_diff"]
        L.append(f"| {run} | {r['control_metrics']['composite_score']:.4f} | {r['metrics']['composite_score']:.4f} | "
                 f"{d['composite_score']:+.4f} | {d['deep_score']:+.4f} | {d['wide_score']:+.4f} |")
    L += ["", "## Recall@k of the full reranked list (positive tasks, all types)", "",
          "| seed_run | recall@10 | recall@25 | recall@50 |", "|---|---|---|---|"]
    for run, r in res["per_run"].items():
        w = r["wide_recall_at_k"]
        L.append(f"| {run} | {w['recall@10']:.4f} | {w['recall@25']:.4f} | {w['recall@50']:.4f} |")
    L += ["", "## Cost", "", f"- OpenAlex calls: {meta['http_stats']['openalex_calls']} (cache hits {meta['http_stats']['cache_hits']}), arXiv calls: {meta['http_stats']['arxiv_calls']}",
          f"- Reranker GPU seconds: {meta['gpu_s']}; wall time: {meta['wall_s']} s; Claude tokens: 0", "",
          "## Per task (mean over the 3 seed_runs)", "", "| task | type | control | th115 | diff |", "|---|---|---|---|---|"]
    for tid, e in res["per_task"].items():
        L.append(f"| {tid} | {e['type']} | {e['mean_control']:.3f} | {e['mean_th115']:.3f} | {e['mean_diff']:+.3f} |")
    return "\n".join(L) + "\n"


def main() -> int:
    if not os.environ.get("OPENALEX_API_KEY", "").strip():
        raise SystemExit('OPENALEX_API_KEY is not set: export OPENALEX_API_KEY="$(secret get example.openalex-api-key)"')
    t0 = time.time()
    seeds = json.loads(SEEDS.read_text())
    public = mb.load_public_tasks(B / "tasks.jsonl")
    subs, full = build_submissions(public, seeds)  # blind to gold
    tasks = ev.load_jsonl_or_json(B / "tasks.jsonl")  # gold: scoring step only
    res = score_and_compare(tasks, subs, full, seeds)
    meta = {"model_label": MODEL_LABEL, "arm": ARM, "reranker": mech.RERANKER_ID, "http_stats": dict(ls.HTTP_STATS),
            "gpu_s": full["gpu_s"], "wall_s": round(time.time() - t0, 1), "git_head": mb._git("rev-parse", "HEAD"),
            "pool_n": 0 if OWNPOOL else POOL_N, "variant": "ownpool" if OWNPOOL else "qr1+seed",
            "deep_pool_of_1": {r: sum(1 for t in public if t["type"] == "deep" and full["pool_sizes"].get(f"{r}/{t['task_id']}") == 1) for r in seeds["meta"]["runs"]},
            "deep_pool_sizes_by_run": {r: {t["task_id"]: full["pool_sizes"].get(f"{r}/{t['task_id']}") for t in public if t["type"] == "deep"} for r in seeds["meta"]["runs"]}, "rule": "Deep top-1 (none stays none); Wide top-k, k=len(original)"}
    res["meta"] = meta
    res["submissions"] = subs
    OUT_JSON.write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n")
    OUT_MD.write_text(write_md(res, meta))
    print(json.dumps({"pooled": res["pooled"], "meta": meta}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
