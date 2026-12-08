#!/usr/bin/env python3
"""Stage 1 (Q4-M6) TH-113: the lineage mechanism (author / co-author / institution tree) applied to Sonnet 5.5's
own CONTROL answers (data/sonnet_control_seeds.json, control-s2..s4), paired against the same seed_run's original
answer (results/stage1_sonnet_seed_control.json). No Claude session, no paid API: OpenAlex + local nomic embeddings.

Per (task, seed_run): input = the task's public question + that run's submitted papers. The first <=3 papers that
resolve in OpenAlex are the lineage seeds; every other resolvable original paper joins the pool too (the mechanism
may only reorder and add). Fixed rule: Deep = top-1 (or none if the original answer was none); Wide = top-k, k = the
length of the original answer. Gold is read only in the scoring step.

Run with the benchmark venv:  .venv/bin/python stage1_lineage.py
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

B = Path(__file__).resolve().parent
CACHE = B / "data" / "mechbench_cache" / "lineage"
os.environ["LIT_SEARCH_CACHE"] = str(CACHE)  # before lit_search is imported
os.environ.setdefault("HF_HUB_OFFLINE", "1")
sys.path.insert(0, str(B))

import lit_search as api  # noqa: E402
import eval_submission as ev  # noqa: E402
import mechbench  # noqa: E402
from mechanisms import lineage  # noqa: E402

ARM = "th113_genealogy"
OUT = B / "results" / "stage1_lineage"
KS = (10, 25, 50)
BOOT = 10000
SEED_RNG = 20260713


def public_tasks() -> list[dict]:
    """Tasks WITHOUT gold (question only) for the mechanism step."""
    return [{"task_id": t["task_id"], "type": t["type"], "question": t["question"]}
            for t in ev.load_jsonl_or_json(B / "tasks.jsonl")]


def seed_ref(p: dict) -> str | None:
    if p.get("arxiv_id"):
        return p["arxiv_id"]
    if p.get("doi"):
        return p["doi"]
    return None


def resolve_paper(p: dict) -> dict | None:
    """OpenAlex work for an original-answer paper: by arXiv id / DOI, else by exact-ish title search."""
    ref = seed_ref(p)
    if ref:
        w = api.resolve_work(ref)
        if w:
            return w
    title = (p.get("title") or "").strip()
    if title:
        import urllib.parse  # noqa: PLC0415
        url = f"{api.OPENALEX_API}/works?search={urllib.parse.quote(title)}&per-page=3"
        res = lineage._get_json(api, url).get("results") or []
        for w in res:
            if ev.titles_match(title, str(w.get("display_name") or "")):
                return w
    return None


def pseudo_work(i: int, p: dict) -> dict:
    ids = {}
    if p.get("arxiv_id"):
        ids["arxiv"] = f"https://arxiv.org/abs/{p['arxiv_id']}"
    return {"id": f"https://openalex.org/Wunresolved{i}", "display_name": p.get("title") or "", "ids": ids,
            "doi": f"https://doi.org/{p['doi']}" if p.get("doi") else None, "publication_year": None}


def row_to_paper(r: dict) -> dict:
    return {"title": r["title"], "arxiv_id": r["arxiv_id"], "doi": r["doi"], "openalex_id": r["openalex_id"]}


def lineage_rank(question: str, papers: list[dict], cache: dict) -> tuple[list[dict], dict]:
    """Full ranked list for one (question, original papers) input."""
    key = (question, tuple(json.dumps(p, sort_keys=True) for p in papers))
    if key in cache:
        return cache[key]
    resolved: list[tuple[dict, dict | None]] = [(p, resolve_paper(p)) for p in papers]
    seed_ws = [w for _, w in resolved if w][: lineage.MAX_SEEDS]
    seed_ids = [lineage._short(w["id"]) for w in seed_ws]
    if seed_ids:
        tree = lineage.build_tree(api, seed_ids)
    else:
        tree = {"nodes": {}, "counts": {"seeds_resolved": 0, "pool": 0}, "seeds": []}
    for i, (p, w) in enumerate(resolved):
        w = w or pseudo_work(i, p)
        wid = lineage._short(w["id"])
        if wid not in tree["nodes"]:
            tree["nodes"][wid] = {"work": w, "path": "original answer", "depth": 0}
    rows, gpu_s = lineage.rank_tree(api, tree, question, top=None)
    info = {"seeds": seed_ids, "pool": len(tree["nodes"]), "counts": tree["counts"], "gpu_s": gpu_s}
    cache[key] = (rows, info)
    return rows, info


def bootstrap(diffs_by_task: dict[str, list[float]], rng: random.Random) -> dict:
    ids = sorted(diffs_by_task)
    per_task = [sum(diffs_by_task[t]) / len(diffs_by_task[t]) for t in ids]
    n = len(per_task)
    means = sorted(sum(per_task[rng.randrange(n)] for _ in range(n)) / n for _ in range(BOOT))
    return {"n_tasks": n, "mean": round(sum(per_task) / n, 6),
            "ci90": [round(means[int(0.05 * BOOT)], 6), round(means[int(0.95 * BOOT) - 1], 6)]}


def verdict(ci: list[float]) -> str:
    return "SIGNIFICANT_GAIN" if ci[0] > 0 else "SIGNIFICANT_HARM" if ci[1] < 0 else "NOISE"


def main() -> int:
    t0 = time.time()
    pre = dict(api.HTTP_STATS)
    tasks_pub = public_tasks()
    gold_tasks = ev.load_jsonl_or_json(B / "tasks.jsonl")
    seeds = json.load(open(B / "data" / "sonnet_control_seeds.json"))
    control = json.load(open(B / "results" / "stage1_sonnet_seed_control.json"))
    cache: dict = {}
    per_run: dict[str, dict] = {}
    full_rank: dict[tuple[str, str], list[dict]] = {}
    info_log: dict[str, dict] = {}
    for run in seeds["meta"]["runs"]:
        subs = {s["task_id"]: s for s in seeds["submissions"] if s["seed_run"] == run}
        new_subs = []
        for t in tasks_pub:
            orig = subs.get(t["task_id"]) or {"state": "none", "papers": []}
            papers = list(orig.get("papers") or [])
            if orig.get("state") == "none" or not papers:
                new_subs.append({"task_id": t["task_id"], "state": orig.get("state") or "none", "papers": []})
                continue
            rows, info = lineage_rank(t["question"], papers, cache)
            full_rank[(run, t["task_id"])] = rows
            info_log[f"{run}/{t['task_id']}"] = info
            k = 1 if t["type"] == "deep" else len(papers)
            new_subs.append({"task_id": t["task_id"], "state": "found",
                             "papers": [row_to_paper(r) for r in rows[:k]]})
            print(f"{run} {t['task_id']} pool={info['pool']} seeds={len(info['seeds'])}", file=sys.stderr, flush=True)
        rep = ev.evaluate_submissions(gold_tasks, new_subs, verify_online=False)
        per_run[run] = {"outcomes": rep["outcomes"], "metrics": rep["metrics"], "submissions": new_subs}

    # Wide recall@k of the full ranked list (gold used only here)
    recall: dict[str, dict] = {}
    for run in per_run:
        vals = {k: [] for k in KS}
        for t in gold_tasks:
            if t["type"] != "wide":
                continue
            is_none, gt = ev.extract_gt_papers(t)
            rows = full_rank.get((run, t["task_id"]))
            if is_none or not gt or rows is None:
                continue
            cands = [mechbench._canon(r) for r in rows]
            for k in KS:
                vals[k].append(mechbench.recall_at_k(gt, cands, k))
        recall[run] = {f"recall@{k}": round(sum(v) / len(v), 4) if v else None for k, v in vals.items()}

    # Paired comparison vs the same seed_run's original answer
    diffs: dict[str, dict[str, list[float]]] = {"all": {}, "deep": {}, "wide": {}}
    per_task_rows = []
    agg_runs = {}
    for run, r in per_run.items():
        c_by = {o["item_id"]: o for o in control[run]["outcomes"]}
        d_all, d_deep, d_wide = [], [], []
        for o in r["outcomes"]:
            tid, split = o["item_id"], o["split"]
            d = o["numeric_value"] - c_by[tid]["numeric_value"]
            diffs["all"].setdefault(tid, []).append(d)
            diffs[split].setdefault(tid, []).append(d)
            (d_deep if split == "deep" else d_wide).append(d)
            d_all.append(d)
            per_task_rows.append({"seed_run": run, "task_id": tid, "split": split,
                                  "control": c_by[tid]["numeric_value"], "lineage": o["numeric_value"], "diff": round(d, 6)})
        agg_runs[run] = {"mean_diff_all": round(sum(d_all) / len(d_all), 6),
                         "mean_diff_deep": round(sum(d_deep) / len(d_deep), 6),
                         "mean_diff_wide": round(sum(d_wide) / len(d_wide), 6),
                         "control": {k: control[run]["metrics"][k] for k in ("composite_score", "deep_score", "wide_score", "wide_recall")},
                         "lineage": {k: r["metrics"][k] for k in ("composite_score", "deep_score", "wide_score", "wide_recall")}}
    rng = random.Random(SEED_RNG)
    boot = {name: bootstrap(d, rng) for name, d in diffs.items()}
    for b in boot.values():
        b["verdict"] = verdict(b["ci90"])
    calls = {k: api.HTTP_STATS[k] - pre.get(k, 0) for k in api.HTTP_STATS}
    gpu_s = round(sum(i["gpu_s"] for i in info_log.values()), 2)
    result = {"arm": ARM, "theory": "TH-113", "model_label": "stage1-sonnet-seeds-v1", "git": subprocess.run(
                  ["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=B).stdout.strip(),
              "rule": "Deep top-1 (none stays none); Wide top-k, k = length of original answer",
              "per_run": {r: {"metrics": v["metrics"], "outcomes": v["outcomes"]} for r, v in per_run.items()},
              "aggregates": agg_runs, "paired_bootstrap_ci90": boot, "wide_recall_full_ranked_list": recall,
              "api_calls": calls, "gpu_s": gpu_s, "wall_s": round(time.time() - t0, 1), "per_task": per_task_rows,
              "pool_info": info_log}
    OUT.with_suffix(".json").write_text(json.dumps(result, indent=1))
    (B / "results" / "stage1_lineage_submissions.json").write_text(
        json.dumps({r: v["submissions"] for r, v in per_run.items()}, indent=1))
    OUT.with_suffix(".md").write_text(render_md(result))
    print(json.dumps({"paired": boot, "aggregates": agg_runs, "calls": calls, "wall_s": result["wall_s"]}, indent=1))
    return 0


def render_md(r: dict) -> str:
    L = ["# Stage 1: TH-113 lineage (author / co-author / institution tree) on Sonnet CONTROL answers", "",
         f"Seeds: Sonnet 5.5 CONTROL answers control-s2..s4 (model label `{r['model_label']}`). Rule: {r['rule']}.",
         f"Commit: `{r['git']}`. OpenAlex calls: {r['api_calls']['openalex_calls']} (cache hits {r['api_calls']['cache_hits']}), "
         f"GPU {r['gpu_s']} s, wall {r['wall_s']} s. No Claude session.", "",
         "## Paired difference vs the same seed_run's original answer (task score, lineage minus CONTROL)", "",
         "| split | n tasks | mean diff | CI90 | verdict |", "|---|---|---|---|---|"]
    for name, b in r["paired_bootstrap_ci90"].items():
        L.append(f"| {name} | {b['n_tasks']} | {b['mean']:+.4f} | [{b['ci90'][0]:+.4f}, {b['ci90'][1]:+.4f}] | {b['verdict']} |")
    L += ["", "CI90: paired bootstrap over tasks (10000 resamples), the 3 seed_runs pooled per task. "
          "SIGNIFICANT_GAIN only if the lower bound is above 0, SIGNIFICANT_HARM only if the upper bound is below 0.", "",
          "## Per seed_run", "", "| seed_run | CONTROL composite | lineage composite | diff all | diff deep | diff wide |",
          "|---|---|---|---|---|---|"]
    for run, a in r["aggregates"].items():
        L.append(f"| {run} | {a['control']['composite_score']:.4f} | {a['lineage']['composite_score']:.4f} | "
                 f"{a['mean_diff_all']:+.4f} | {a['mean_diff_deep']:+.4f} | {a['mean_diff_wide']:+.4f} |")
    L += ["", "## Wide recall@k of the full ranked list (gold used only in scoring)", "",
          "| seed_run | recall@10 | recall@25 | recall@50 | CONTROL wide recall |", "|---|---|---|---|---|"]
    for run, v in r["wide_recall_full_ranked_list"].items():
        L.append(f"| {run} | {v['recall@10']} | {v['recall@25']} | {v['recall@50']} | {r['aggregates'][run]['control']['wide_recall']} |")
    L += ["", "## Per task", "", "| seed_run | task | split | CONTROL | lineage | diff |", "|---|---|---|---|---|---|"]
    for p in r["per_task"]:
        L.append(f"| {p['seed_run']} | {p['task_id']} | {p['split']} | {p['control']:.3f} | {p['lineage']:.3f} | {p['diff']:+.3f} |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
