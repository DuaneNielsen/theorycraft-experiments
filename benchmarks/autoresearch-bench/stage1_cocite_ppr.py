#!/usr/bin/env python3
"""Stage 1 (Q4-M6) for TH-112 (cocite-ppr): what bibliographic coupling + co-citation personalised PageRank adds
to Sonnet 5.5's own CONTROL answers, with no Claude session in the measurement.

For every (task, seed_run) in data/sonnet_control_seeds.json: input = the task's public question + that run's
submitted papers. The first MAX_ANCHORS papers (submission order) are the anchors, the rest enter the pool via
--also-score, so the mechanism may only reorder and add. Output = the mechanism's full ranked list, turned into a
submission by a FIXED rule: Deep = top-1 (or none only if the original answer was none); Wide = top-k with k =
length of the original answer. Papers OpenAlex cannot resolve are appended after the ranked list, never dropped.
Gold is read only in the scoring step. Compared with the same seed_run's original answer
(results/stage1_sonnet_seed_control.json): per-task difference, mean per seed_run, paired bootstrap CI90 over
tasks (stratified by Deep/Wide, the 3 seed_runs pooled per task).

  OPENALEX_API_KEY="$(secret get example.openalex-api-key)" .venv/bin/python stage1_cocite_ppr.py run
  .venv/bin/python stage1_cocite_ppr.py score      # gold is read only here
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Sequence

B = Path(__file__).resolve().parent
DATA = B / "data" / "sonnet_control_seeds.json"
CACHE = B / "data" / "mechbench_cache" / "cocite_ppr"
SUBS_PATH = B / "results" / "stage1_cocite_ppr_submissions.json"
RESULT = B / "results" / "stage1_cocite_ppr.json"
CONTROL = B / "results" / "stage1_sonnet_seed_control.json"
MODEL_LABEL = "stage1-sonnet-seeds-v1"
BOOT_N = 10000
BOOT_SEED = 20261207
KS = (10, 25, 50)
APPEND_MS = (5, 10)
RESCUE_NS = (25, 50, 100)
APPEND_RESULT = B / "results" / "stage1_cocite_ppr_append.json"


# ---------------------------------------------------------------------------------------------- pure rules

def build_submission(original: dict[str, Any], ranked: Sequence[dict[str, Any]], ttype: str) -> dict[str, Any]:
    """The fixed rule. original = the seed_run's submission; ranked = the mechanism's full ranked list
    (papers with title/arxiv_id/doi). Deep: top-1, none only if the original was none. Wide: top-k, k = len(original)."""
    orig = list(original.get("papers") or [])
    if ttype == "deep":
        if not orig or original.get("state") == "none":
            return {"task_id": original["task_id"], "state": "none", "papers": []}
        return {"task_id": original["task_id"], "state": "found", "papers": [dict(ranked[0])] if ranked else orig[:1]}
    k = len(orig)
    papers = [dict(p) for p in ranked[:k]]
    return {"task_id": original["task_id"], "state": "found" if papers else "none", "papers": papers}


def paper_view(row: dict[str, Any]) -> dict[str, str]:
    return {"title": str(row.get("title") or ""), "arxiv_id": str(row.get("arxiv_id") or ""),
            "doi": str(row.get("doi") or ""), "openalex_id": str(row.get("openalex_id") or "")}


def paired_bootstrap(deep_diffs: Sequence[float], wide_diffs: Sequence[float], n: int = BOOT_N,
                     seed: int = BOOT_SEED) -> dict[str, Any]:
    """Per-task diffs (mechanism - control, already pooled over seed_runs) -> mean diff and CI90 for
    deep, wide and composite = (deep + wide) / 2. Tasks are resampled within their type."""
    import numpy as np

    rng = np.random.default_rng(seed)
    d = np.asarray(deep_diffs, dtype=float)
    w = np.asarray(wide_diffs, dtype=float)
    di = rng.integers(0, len(d), size=(n, len(d)))
    wi = rng.integers(0, len(w), size=(n, len(w)))
    bd, bw = d[di].mean(axis=1), w[wi].mean(axis=1)
    out = {}
    for name, obs, boot in (("deep", d.mean(), bd), ("wide", w.mean(), bw),
                            ("composite", (d.mean() + w.mean()) / 2, (bd + bw) / 2)):
        lo, hi = (float(x) for x in np.percentile(boot, [5, 95]))
        out[name] = {"mean_diff": round(float(obs), 6), "ci90": [round(lo, 6), round(hi, 6)], "verdict": verdict(lo, hi)}
    return out


def verdict(lo: float, hi: float) -> str:
    if lo > 0:
        return "SIGNIFICANT_GAIN"
    if hi < 0:
        return "SIGNIFICANT_HARM"
    return "NOISE"


# ---------------------------------------------------------------------------------------------- run step

def resolve_original(ls: Any, ev: Any, mech: Any, paper: dict[str, Any]) -> dict[str, Any] | None:
    """OpenAlex record of one submitted paper: arXiv id, then DOI, then an exact normalized-title match."""
    for ident in (paper.get("arxiv_id"), paper.get("doi")):
        if ident:
            rec = ls.resolve_work(str(ident))
            if rec and mech.wid(rec.get("id")):
                return rec
    title = str(paper.get("title") or "").strip()
    if title:
        nt = ev.normalize_title(title)
        for hit in ls.search_openalex(title, max_results=5):
            if ev.normalize_title(str(hit.get("title") or "")) == nt and hit.get("openalex_id"):
                rec = ls.resolve_work(str(hit["openalex_id"]))
                if rec and mech.wid(rec.get("id")):
                    return rec
    return None


def mb_canon(p: dict[str, Any]) -> dict[str, str]:
    import eval_submission as ev

    return ev.canonicalize_paper({k: p.get(k) for k in ("title", "arxiv_id", "doi", "openalex_id")})


def append_submission(original: dict[str, Any], new: Sequence[dict[str, Any]], ttype: str, m: int) -> dict[str, Any]:
    """The 'append' rule: Sonnet's answer unchanged; Wide also gets the top-m NEW candidates (not already in the
    answer). Deep never changes (a none answer stays none: with no paper there is nothing to anchor on)."""
    orig = [dict(p) for p in (original.get("papers") or [])]
    if ttype == "deep" or original.get("state") == "none":
        return {"task_id": original["task_id"], "state": original.get("state", "found"), "papers": orig}
    return {"task_id": original["task_id"], "state": "found", "papers": orig + [dict(p) for p in new[:m]]}


def run_all(limit: int | None = None) -> dict[str, Any]:
    os.environ["LIT_SEARCH_CACHE"] = str(CACHE)  # must be set before lit_search is imported
    sys.path.insert(0, str(B))
    import eval_submission as ev
    import lit_search as ls
    from mechanisms import cocite_ppr as mech
    from mechanisms import embed  # noqa: F401  (MODEL_ID is recorded in the result)
    from mechbench import load_public_tasks

    if not os.environ.get("OPENALEX_API_KEY", "").strip():
        raise SystemExit("OPENALEX_API_KEY is not set: export OPENALEX_API_KEY=\"$(secret get example.openalex-api-key)\"")
    tasks = {t["task_id"]: t for t in load_public_tasks()}  # id, type, question only: gold is never loaded here
    d = json.loads(DATA.read_text(encoding="utf-8"))
    pairs = d["submissions"][:limit] if limit else d["submissions"]
    t0 = time.time()
    subs: list[dict[str, Any]] = []
    appended: dict[int, list[dict[str, Any]]] = {m: [] for m in APPEND_MS}
    detail: dict[str, Any] = {}
    for i, orig in enumerate(pairs, start=1):
        tid, run = orig["task_id"], orig["seed_run"]
        task = tasks[tid]
        key = f"{tid}|{run}"
        if task["type"] == "deep" and orig.get("state") == "none":
            subs.append({"task_id": tid, "state": "none", "papers": [], "seed_run": run})
            for m in APPEND_MS:
                appended[m].append({"task_id": tid, "state": "none", "papers": [], "seed_run": run})
            detail[key] = {"type": "deep", "skipped": "original answer is none: kept"}
            print(f"[{i}/{len(pairs)}] {key} none-kept", file=sys.stderr)
            continue
        resolved, unresolved = [], []
        for p in orig["papers"]:
            rec = resolve_original(ls, ev, mech, p)
            (resolved if rec else unresolved).append(rec or p)
        anchors, extras = resolved[:mech.MAX_ANCHORS], resolved[mech.MAX_ANCHORS:]
        if not anchors:
            sub = build_submission(orig, [paper_view(p) for p in orig["papers"]], task["type"])
            sub["seed_run"] = run
            subs.append(sub)
            for m in APPEND_MS:
                appended[m].append(dict(append_submission(orig, [], task["type"], m), seed_run=run))
            detail[key] = {"type": task["type"], "fallback": "no anchor resolved: original answer kept",
                           "unresolved": len(unresolved)}
            print(f"[{i}/{len(pairs)}] {key} FALLBACK", file=sys.stderr)
            continue
        out = mech.compute(ls, anchors, extras, task["question"], mech.similarity)
        ranked = [paper_view(r) for r in out["ranked_full"]] + [paper_view(p) for p in unresolved]
        sub = build_submission(orig, ranked, task["type"])
        sub["seed_run"] = run
        subs.append(sub)
        by_w = {r["openalex_id"]: r["rank"] for r in out["ranked_full"]}
        orig_canon = [mb_canon(p) for p in orig["papers"]]
        new = [paper_view(r) for r in out["ranked_full"]
               if not any(ev.papers_match(oc, mb_canon(r)) for oc in orig_canon)]
        for m in APPEND_MS:
            appended[m].append(dict(append_submission(orig, new, task["type"], m), seed_run=run))
        orig_ranks = [by_w.get(mech.wid(rec.get("id"))) for rec in resolved]
        miss = mech.structural_check([{"cmd": mech.NAME, "result": {"counts": out["counts"]}}], B)
        detail[key] = {"type": task["type"], "n_original": len(orig["papers"]), "n_anchors": len(anchors),
                       "n_extras": len(extras), "n_unresolved": len(unresolved), "counts": out["counts"],
                       "gpu_s": out["gpu_s"], "structural_missing": miss, "original_ranks": orig_ranks,
                       "new_top100": new[:100],
                       "ranked_top50": [dict(r, rank=j) for j, r in enumerate(ranked[:50], start=1)],
                       "ranked_total": len(ranked)}
        print(f"[{i}/{len(pairs)}] {key} nodes={out['counts']['graph_nodes']} cocite+={out['counts']['cocitation_nonzero']}"
              f" http={ls.HTTP_STATS}", file=sys.stderr)
    doc = {"meta": {"theory": "TH-112", "mechanism": "cocite-ppr", "model_label": MODEL_LABEL,
                    "seeds": str(DATA.relative_to(B)), "n_pairs": len(pairs), "wall_s": round(time.time() - t0, 1),
                    "http_stats": dict(ls.HTTP_STATS), "api_calls_uncached_openalex": ls.HTTP_STATS["openalex_calls"],
                    "gpu_s": round(sum(v.get("gpu_s", 0.0) for v in detail.values()), 2), "cache_dir": str(CACHE),
                    "params": {"max_anchors": mech.MAX_ANCHORS, "citers_per_anchor": mech.CITERS_PER_ANCHOR,
                               "alpha": mech.ALPHA, "rrf_k": mech.RRF_K, "embedding": embed.MODEL_ID}},
           "submissions": subs,
           "submissions_append": {str(m): appended[m] for m in APPEND_MS}, "detail": detail}
    SUBS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SUBS_PATH.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return doc


# ---------------------------------------------------------------------------------------------- scoring step

def _mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def score_all() -> dict[str, Any]:
    """Gold is read only in this step."""
    sys.path.insert(0, str(B))
    import eval_submission as ev
    import mechbench as mb

    tasks = ev.load_jsonl_or_json(B / "tasks.jsonl")
    ttype = {t["task_id"]: str(t.get("type") or "deep").lower() for t in tasks}
    doc = json.loads(SUBS_PATH.read_text(encoding="utf-8"))
    control = json.loads(CONTROL.read_text(encoding="utf-8"))
    runs = sorted(control)
    res: dict[str, Any] = {}
    for run in runs:
        subs = [s for s in doc["submissions"] if s["seed_run"] == run]
        rep = ev.evaluate_submissions(tasks, subs, verify_online=False)
        res[run] = {"outcomes": rep["outcomes"], "metrics": rep["metrics"]}

    # per-task paired differences
    per_task: dict[str, dict[str, Any]] = {}
    for run in runs:
        base = {o["item_id"]: o["numeric_value"] for o in control[run]["outcomes"]}
        for o in res[run]["outcomes"]:
            row = per_task.setdefault(o["item_id"], {"task_id": o["item_id"], "type": ttype[o["item_id"]],
                                                     "control": {}, "mechanism": {}, "diff": {}})
            row["control"][run] = base[o["item_id"]]
            row["mechanism"][run] = o["numeric_value"]
            row["diff"][run] = round(o["numeric_value"] - base[o["item_id"]], 6)
    for row in per_task.values():
        row["mean_diff"] = round(_mean(list(row["diff"].values())), 6)
    deep = [r["mean_diff"] for r in per_task.values() if r["type"] == "deep"]
    wide = [r["mean_diff"] for r in per_task.values() if r["type"] == "wide"]
    boot = paired_bootstrap(deep, wide)

    per_run = {}
    for run in runs:
        c, m = control[run]["metrics"], res[run]["metrics"]
        per_run[run] = {k: {"control": c[k], "mechanism": m[k], "diff": round(m[k] - c[k], 6)}
                        for k in ("composite_score", "deep_score", "wide_score")}

    # recall@k of the mechanism's full ranked list (gold used only here)
    task_by_id = {t["task_id"]: t for t in tasks}
    rec_rows = []
    for key, det in doc["detail"].items():
        tid, run = key.split("|")
        is_none, gt = ev.extract_gt_papers(task_by_id[tid])
        if is_none:
            continue
        if "ranked_top50" in det:
            cands = [mb._canon(c) for c in det["ranked_top50"]]
        elif "fallback" in det:  # no anchor resolved: the original answer stands
            cands = [mb._canon(c) for c in next(s for s in doc["submissions"] if s["task_id"] == tid and s["seed_run"] == run)["papers"]]
        else:  # Deep none kept: the mechanism returns no list
            cands = []
        rec_rows.append({"task_id": tid, "seed_run": run, "type": ttype[tid],
                         **{f"recall@{k}": mb.recall_at_k(gt, cands, k) for k in KS}})
    recall = {}
    for split in ("deep", "wide", "all"):
        rs = [r for r in rec_rows if split == "all" or r["type"] == split]
        recall[split] = {"n": len(rs), **{f"recall@{k}": round(_mean([r[f"recall@{k}"] for r in rs]), 4) for k in KS}}
    ctrl_recall = {}
    for split in ("deep", "wide", "all"):
        rs = []
        for key, det in doc["detail"].items():
            tid, run = key.split("|")
            o = next(s for s in doc["submissions"] if s["task_id"] == tid and s["seed_run"] == run)
            is_none, gt = ev.extract_gt_papers(task_by_id[tid])
            if is_none or (split != "all" and ttype[tid] != split):
                continue
            orig = next(s for s in json.loads(DATA.read_text(encoding="utf-8"))["submissions"]
                        if s["task_id"] == tid and s["seed_run"] == run)
            cands = [mb._canon(c) for c in orig["papers"]]
            rs.append({f"recall@{k}": mb.recall_at_k(gt, cands, k) for k in KS})
        ctrl_recall[split] = {"n": len(rs), **{f"recall@{k}": round(_mean([r[f"recall@{k}"] for r in rs]), 4) for k in KS}}

    ranks = [r for d in doc["detail"].values() for r in (d.get("original_ranks") or []) if r]
    orig_rank = {"n_original_papers_ranked": len(ranks), "median_rank": sorted(ranks)[len(ranks) // 2] if ranks else None,
                 "share_in_top1": round(sum(1 for r in ranks if r == 1) / len(ranks), 4) if ranks else None,
                 "share_in_top10": round(sum(1 for r in ranks if r <= 10) / len(ranks), 4) if ranks else None,
                 "share_in_top25": round(sum(1 for r in ranks if r <= 25) / len(ranks), 4) if ranks else None}
    deep_ranks = [r for d in doc["detail"].values() if d.get("type") == "deep" for r in (d.get("original_ranks") or []) if r]
    orig_rank["deep_median_rank"] = sorted(deep_ranks)[len(deep_ranks) // 2] if deep_ranks else None
    orig_rank["deep_share_in_top1"] = round(sum(1 for r in deep_ranks if r == 1) / len(deep_ranks), 4) if deep_ranks else None
    meta = doc["meta"]
    structural = [d for d in doc["detail"].values() if "counts" in d]
    result = {"meta": {**meta, "scored_with": "eval_submission.evaluate_submissions", "bootstrap": {"n": BOOT_N, "seed": BOOT_SEED, "ci": 90,
                                                                                                    "unit": "task, stratified deep/wide, 3 seed_runs pooled per task"},
                       "verdict_rule": "SIGNIFICANT_GAIN iff CI90 lower > 0; SIGNIFICANT_HARM iff CI90 upper < 0; else NOISE"},
              "per_seed_run": per_run, "paired": boot,
              "recall_mechanism_ranked_list": recall, "recall_original_answer_as_ranked_list": ctrl_recall,
              "where_the_original_answer_lands_in_the_mechanism_ranking": orig_rank,
              "structural": {"pairs_with_mechanism_run": len(structural),
                             "pairs_passing_structural_check": sum(1 for d in structural if not d["structural_missing"]),
                             "pairs_ppr_converged": sum(1 for d in structural if d["counts"]["ppr_converged"]),
                             "pairs_with_nonzero_cocitation": sum(1 for d in structural if d["counts"]["cocitation_nonzero"] > 0),
                             "pairs_fallback_original": sum(1 for d in doc["detail"].values() if "fallback" in d),
                             "pairs_none_kept": sum(1 for d in doc["detail"].values() if "skipped" in d),
                             "median_graph_nodes": sorted(d["counts"]["graph_nodes"] for d in structural)[len(structural) // 2] if structural else None},
              "per_task": sorted(per_task.values(), key=lambda r: r["task_id"]),
              "outcomes": {run: res[run]["outcomes"] for run in runs}}
    RESULT.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    RESULT.with_suffix(".md").write_text(render_markdown(result), encoding="utf-8")
    return result


def render_markdown(r: dict[str, Any]) -> str:
    m = r["meta"]
    L = ["# Stage 1: TH-112 cocite-ppr on Sonnet CONTROL seeds", "",
         f"Model label {m['model_label']}; {m['n_pairs']} (task, seed_run) pairs; wall {m['wall_s']} s; "
         f"uncached OpenAlex calls {m['api_calls_uncached_openalex']}; cache hits {m['http_stats'].get('cache_hits')}; "
         f"GPU-seconds {m['gpu_s']}.", "",
         "## Paired difference vs CONTROL (pooled seed_runs, bootstrap CI90 over tasks)", "",
         "| metric | mean diff | CI90 | verdict |", "| --- | --- | --- | --- |"]
    for k in ("composite", "deep", "wide"):
        p = r["paired"][k]
        L.append(f"| {k} | {p['mean_diff']:+.4f} | [{p['ci90'][0]:+.4f}, {p['ci90'][1]:+.4f}] | {p['verdict']} |")
    L += ["", "## Per seed_run", "", "| seed_run | metric | control | mechanism | diff |", "| --- | --- | --- | --- | --- |"]
    for run, v in r["per_seed_run"].items():
        for k, x in v.items():
            L.append(f"| {run} | {k} | {x['control']:.4f} | {x['mechanism']:.4f} | {x['diff']:+.4f} |")
    L += ["", "## Recall of the full ranked list (positive tasks, seed_runs pooled)", "",
          "| list | split | n | R@10 | R@25 | R@50 |", "| --- | --- | --- | --- | --- | --- |"]
    for name, key in (("mechanism", "recall_mechanism_ranked_list"), ("original answer", "recall_original_answer_as_ranked_list")):
        for sp, a in r[key].items():
            L.append(f"| {name} | {sp} | {a['n']} | {a['recall@10']:.3f} | {a['recall@25']:.3f} | {a['recall@50']:.3f} |")
    o = r["where_the_original_answer_lands_in_the_mechanism_ranking"]
    L += ["", "## Where the original answer's papers land in the mechanism ranking", "",
          f"{o['n_original_papers_ranked']} resolved original papers: median rank {o['median_rank']}; at rank 1 {o['share_in_top1']}; "
          f"top 10 {o['share_in_top10']}; top 25 {o['share_in_top25']}. Deep only: median rank {o['deep_median_rank']}, at rank 1 {o['deep_share_in_top1']}."]
    s = r["structural"]
    L += ["", "## Mechanism execution", "",
          f"- pairs where the mechanism ran: {s['pairs_with_mechanism_run']}; Deep none answers kept as none: {s['pairs_none_kept']}; "
          f"fallback to the original answer (no anchor resolved): {s['pairs_fallback_original']}",
          f"- PPR converged: {s['pairs_ppr_converged']}; non-zero co-citation: {s['pairs_with_nonzero_cocitation']}; "
          f"passing the agent structural check (>= 3 anchors, >= 200 nodes or whole graph): {s['pairs_passing_structural_check']}; "
          f"median graph nodes: {s['median_graph_nodes']}", "",
          "## Per task (mean over seed_runs)", "", "| task | type | control | mechanism | diff |", "| --- | --- | --- | --- | --- |"]
    for t in r["per_task"]:
        c, mm = _mean(list(t["control"].values())), _mean(list(t["mechanism"].values()))
        L.append(f"| {t['task_id']} | {t['type']} | {c:.3f} | {mm:.3f} | {t['mean_diff']:+.3f} |")
    return "\n".join(L) + "\n"


def _pair_scores(tasks: Sequence[dict[str, Any]], ev: Any, subs_by_run: dict[str, list[dict[str, Any]]],
                 control: dict[str, Any]) -> dict[str, Any]:
    """Evaluate each seed_run's submissions; per-seed_run and per-task differences vs CONTROL; paired bootstrap."""
    ttype = {t["task_id"]: str(t.get("type") or "deep").lower() for t in tasks}
    runs = sorted(control)
    res, per_task = {}, {}
    for run in runs:
        rep = ev.evaluate_submissions(tasks, subs_by_run[run], verify_online=False)
        res[run] = rep
        base = {o["item_id"]: o["numeric_value"] for o in control[run]["outcomes"]}
        for o in rep["outcomes"]:
            row = per_task.setdefault(o["item_id"], {"task_id": o["item_id"], "type": ttype[o["item_id"]],
                                                     "control": {}, "mechanism": {}, "diff": {}})
            row["control"][run], row["mechanism"][run] = base[o["item_id"]], o["numeric_value"]
            row["diff"][run] = round(o["numeric_value"] - base[o["item_id"]], 6)
    for row in per_task.values():
        row["mean_diff"] = round(_mean(list(row["diff"].values())), 6)
    boot = paired_bootstrap([r["mean_diff"] for r in per_task.values() if r["type"] == "deep"],
                            [r["mean_diff"] for r in per_task.values() if r["type"] == "wide"])
    per_run = {run: {k: {"control": control[run]["metrics"][k], "mechanism": res[run]["metrics"][k],
                         "diff": round(res[run]["metrics"][k] - control[run]["metrics"][k], 6)}
                     for k in ("composite_score", "deep_score", "wide_score")} for run in runs}
    return {"paired": boot, "per_seed_run": per_run, "per_task": sorted(per_task.values(), key=lambda r: r["task_id"]),
            "outcomes": {run: res[run]["outcomes"] for run in runs}}


def score_append() -> dict[str, Any]:
    """The 'append' variants plus the rescue metric. Gold is read only in this step."""
    sys.path.insert(0, str(B))
    import eval_submission as ev

    tasks = ev.load_jsonl_or_json(B / "tasks.jsonl")
    ttype = {t["task_id"]: str(t.get("type") or "deep").lower() for t in tasks}
    task_by_id = {t["task_id"]: t for t in tasks}
    doc = json.loads(SUBS_PATH.read_text(encoding="utf-8"))
    control = json.loads(CONTROL.read_text(encoding="utf-8"))
    seeds = json.loads(DATA.read_text(encoding="utf-8"))["submissions"]
    variants = {}
    for m in APPEND_MS:
        subs = doc["submissions_append"][str(m)]
        variants[f"append_m{m}"] = _pair_scores(tasks, ev, {r: [s for s in subs if s["seed_run"] == r] for r in control}, control)

    def matched(gt: Sequence[dict[str, str]], cands: Sequence[dict[str, str]]) -> set[int]:
        used: set[int] = set()
        for c in cands:
            for gi, g in enumerate(gt):
                if gi not in used and ev.papers_match(g, c):
                    used.add(gi)
                    break
        return used

    rescue: dict[str, Any] = {}
    for split in ("deep", "wide"):
        rescue[split] = {}
        for n in RESCUE_NS:
            pairs, rescued_total, with_rescue, missing_total = 0, 0, 0, 0
            for key, det in doc["detail"].items():
                tid, run = key.split("|")
                if ttype[tid] != split:
                    continue
                is_none, gt = ev.extract_gt_papers(task_by_id[tid])
                if is_none:
                    continue
                pairs += 1
                orig = next(s for s in seeds if s["task_id"] == tid and s["seed_run"] == run)
                have = matched(gt, [mb_canon(p) for p in orig["papers"]])
                missing_total += len(gt) - len(have)
                got = matched(gt, [mb_canon(p) for p in (det.get("new_top100") or [])[:n]]) - have
                rescued_total += len(got)
                with_rescue += 1 if got else 0
            rescue[split][f"new_top{n}"] = {
                "pairs_with_gold": pairs, "gold_missing_from_sonnet_answer": missing_total,
                "gold_rescued": rescued_total, "mean_rescued_per_pair": round(rescued_total / pairs, 4) if pairs else None,
                "pairs_with_ge1_rescue": with_rescue, "share_pairs_with_ge1_rescue": round(with_rescue / pairs, 4) if pairs else None,
                "share_of_missing_gold_rescued": round(rescued_total / missing_total, 4) if missing_total else None}
    result = {"meta": {**doc["meta"], "variant": "append", "rule": "Deep: Sonnet's answer unchanged (a none answer stays none: no anchor to run the mechanism on); Wide: answer + top-m NEW candidates",
                       "bootstrap": {"n": BOOT_N, "seed": BOOT_SEED, "ci": 90}},
              "variants": variants, "rescue": rescue}
    APPEND_RESULT.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    APPEND_RESULT.with_suffix(".md").write_text(render_append_markdown(result), encoding="utf-8")
    return result


def render_append_markdown(r: dict[str, Any]) -> str:
    L = ["# Stage 1: TH-112 cocite-ppr, append variant (Sonnet answer kept, new candidates added)", "",
         r["meta"]["rule"], "", "## Paired difference vs CONTROL (bootstrap CI90 over tasks)", "",
         "| variant | metric | mean diff | CI90 | verdict |", "| --- | --- | --- | --- | --- |"]
    for name, v in r["variants"].items():
        for k in ("composite", "deep", "wide"):
            p = v["paired"][k]
            L.append(f"| {name} | {k} | {p['mean_diff']:+.4f} | [{p['ci90'][0]:+.4f}, {p['ci90'][1]:+.4f}] | {p['verdict']} |")
    L += ["", "## Per seed_run", "", "| variant | seed_run | metric | control | mechanism | diff |", "| --- | --- | --- | --- | --- | --- |"]
    for name, v in r["variants"].items():
        for run, x in v["per_seed_run"].items():
            for k, y in x.items():
                L.append(f"| {name} | {run} | {k} | {y['control']:.4f} | {y['mechanism']:.4f} | {y['diff']:+.4f} |")
    L += ["", "## Rescue: gold papers in the first N new candidates that Sonnet's answer lacked (seed_runs pooled)", "",
          "| split | N | pairs | gold missing | rescued | per pair | pairs with >=1 | share |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for sp, d in r["rescue"].items():
        for key, a in d.items():
            L.append(f"| {sp} | {key[7:]} | {a['pairs_with_gold']} | {a['gold_missing_from_sonnet_answer']} | {a['gold_rescued']} | "
                     f"{a['mean_rescued_per_pair']} | {a['pairs_with_ge1_rescue']} | {a['share_pairs_with_ge1_rescue']} |")
    return "\n".join(L) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("run", "score", "score-append"))
    ap.add_argument("--limit", type=int, default=None, help="first N (task, seed_run) pairs only (smoke)")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        d = run_all(a.limit)
        print(json.dumps(d["meta"], indent=1))
    elif a.cmd == "score-append":
        score_append()
        print(APPEND_RESULT.with_suffix(".md").read_text(encoding="utf-8"))
    else:
        r = score_all()
        print(RESULT.with_suffix(".md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
