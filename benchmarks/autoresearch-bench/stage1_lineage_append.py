#!/usr/bin/env python3
"""Stage 1 TH-113, variant "append": keep Sonnet's answer, add only NEW lineage candidates.

Deep: the original answer unchanged; only if Sonnet answered none AND the mechanism has candidates, its top-1.
Wide: original answer + top-m new candidates (not already in the answer), m = 5 and 10.
Rescue metric: gold papers in the expanded list's top 25/50/100 NEW candidates that Sonnet's answer lacked.
Reuses stage1_lineage.py (same tree, same ranking, same HTTP cache). Run: .venv/bin/python stage1_lineage_append.py
"""
from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path

B = Path(__file__).resolve().parent
sys.path.insert(0, str(B))
import stage1_lineage as base  # noqa: E402  (sets LIT_SEARCH_CACHE before lit_search is imported)

ev = base.ev
mechbench = base.mechbench
MS = (5, 10)
RESCUE_N = (25, 50, 100)


def new_candidates(rows: list[dict], papers: list[dict]) -> list[dict]:
    orig = [ev.canonicalize_paper(p) for p in papers]
    out = []
    for r in rows:
        c = mechbench._canon(r)
        if any(ev.papers_match(o, c) for o in orig):
            continue
        out.append(r)
    return out


def main() -> int:
    t0 = time.time()
    pre = dict(base.api.HTTP_STATS)
    tasks_pub = base.public_tasks()
    gold_tasks = ev.load_jsonl_or_json(B / "tasks.jsonl")
    seeds = json.load(open(B / "data" / "sonnet_control_seeds.json"))
    control = json.load(open(B / "results" / "stage1_sonnet_seed_control.json"))
    cache: dict = {}
    subs = {m: {} for m in MS}
    newc: dict[tuple[str, str], list[dict]] = {}
    for run in seeds["meta"]["runs"]:
        by = {s["task_id"]: s for s in seeds["submissions"] if s["seed_run"] == run}
        for m in MS:
            subs[m][run] = []
        for t in tasks_pub:
            orig = by.get(t["task_id"]) or {"state": "none", "papers": []}
            papers = list(orig.get("papers") or [])
            if orig.get("state") == "none" or not papers:
                for m in MS:
                    subs[m][run].append({"task_id": t["task_id"], "state": orig.get("state") or "none", "papers": []})
                continue
            rows, _ = base.lineage_rank(t["question"], papers, cache)
            nc = new_candidates(rows, papers)
            newc[(run, t["task_id"])] = nc
            for m in MS:
                if t["type"] == "deep":
                    added = []
                else:
                    added = [base.row_to_paper(r) for r in nc[:m]]
                subs[m][run].append({"task_id": t["task_id"], "state": "found", "papers": papers + added})
            print(run, t["task_id"], len(nc), file=sys.stderr, flush=True)

    # rescue: gold papers in the top-N new candidates (gold used only here)
    rescue: dict[str, dict] = {}
    for run in seeds["meta"]["runs"]:
        by = {s["task_id"]: s for s in seeds["submissions"] if s["seed_run"] == run}
        agg = {sp: {f"top{n}": {"gold_rescued": 0, "tasks_with_rescue": 0, "tasks": 0} for n in RESCUE_N}
               for sp in ("deep", "wide")}
        for t in gold_tasks:
            is_none, gt = ev.extract_gt_papers(t)
            if is_none or not gt:
                continue
            papers = list((by.get(t["task_id"]) or {}).get("papers") or [])
            orig_c = [ev.canonicalize_paper(p) for p in papers]
            missing = [g for g in gt if not any(ev.papers_match(g, o) for o in orig_c)]
            nc = [mechbench._canon(r) for r in newc.get((run, t["task_id"]), [])]
            for n in RESCUE_N:
                hit = sum(1 for g in missing if any(ev.papers_match(g, c) for c in nc[:n]))
                a = agg[t["type"]][f"top{n}"]
                a["tasks"] += 1
                a["gold_rescued"] += hit
                a["tasks_with_rescue"] += 1 if hit else 0
        for sp in agg.values():
            for a in sp.values():
                a["share_tasks_with_rescue"] = round(a["tasks_with_rescue"] / a["tasks"], 4) if a["tasks"] else None
        rescue[run] = agg

    variants = {}
    rng = random.Random(base.SEED_RNG)
    for m in MS:
        per_run = {}
        diffs = {"all": {}, "deep": {}, "wide": {}}
        rows_out = []
        for run, sl in subs[m].items():
            rep = ev.evaluate_submissions(gold_tasks, sl, verify_online=False)
            per_run[run] = {"metrics": rep["metrics"], "outcomes": rep["outcomes"]}
            c_by = {o["item_id"]: o for o in control[run]["outcomes"]}
            for o in rep["outcomes"]:
                d = o["numeric_value"] - c_by[o["item_id"]]["numeric_value"]
                diffs["all"].setdefault(o["item_id"], []).append(d)
                diffs[o["split"]].setdefault(o["item_id"], []).append(d)
                rows_out.append({"seed_run": run, "task_id": o["item_id"], "split": o["split"],
                                 "control": c_by[o["item_id"]]["numeric_value"], "append": o["numeric_value"], "diff": round(d, 6)})
        boot = {k: base.bootstrap(v, rng) for k, v in diffs.items()}
        for b in boot.values():
            b["verdict"] = base.verdict(b["ci90"])
        variants[f"append_m{m}"] = {"m": m, "paired_bootstrap_ci90": boot, "per_run": per_run, "per_task": rows_out}
    calls = {k: base.api.HTTP_STATS[k] - pre.get(k, 0) for k in base.api.HTTP_STATS}
    replace = json.load(open(B / "results" / "stage1_lineage.json"))["paired_bootstrap_ci90"]
    res = {"arm": base.ARM, "theory": "TH-113", "model_label": "stage1-sonnet-seeds-v1",
           "rule": "Deep: Sonnet's answer unchanged (none stays none: no seeds, no tree); Wide: answer + top-m NEW candidates",
           "replace_variant_ci90": replace, "variants": variants, "rescue": rescue,
           "control": {r: control[r]["metrics"] for r in control}, "api_calls": calls, "wall_s": round(time.time() - t0, 1)}
    (B / "results" / "stage1_lineage_append.json").write_text(json.dumps(res, indent=1))
    (B / "results" / "stage1_lineage_append.md").write_text(render_md(res))
    print(json.dumps({"variants": {k: v["paired_bootstrap_ci90"] for k, v in variants.items()}, "rescue": rescue}, indent=1))
    return 0


def render_md(r: dict) -> str:
    L = ["# Stage 1: TH-113 lineage, variant append (keep Sonnet's answer, add new candidates)", "",
         f"Model label `{r['model_label']}`. Rule: {r['rule']}.", "",
         "## Paired difference vs CONTROL (same seed_run), both variants", "",
         "| variant | split | mean diff | CI90 | verdict |", "|---|---|---|---|---|"]
    for sp, b in r["replace_variant_ci90"].items():
        L.append(f"| replace | {sp} | {b['mean']:+.4f} | [{b['ci90'][0]:+.4f}, {b['ci90'][1]:+.4f}] | {b['verdict']} |")
    for name, v in r["variants"].items():
        for sp, b in v["paired_bootstrap_ci90"].items():
            L.append(f"| {name} | {sp} | {b['mean']:+.4f} | [{b['ci90'][0]:+.4f}, {b['ci90'][1]:+.4f}] | {b['verdict']} |")
    L += ["", "## Composite per seed_run", "", "| seed_run | CONTROL | append m=5 | append m=10 |", "|---|---|---|---|"]
    for run in r["control"]:
        L.append(f"| {run} | {r['control'][run]['composite_score']:.4f} | "
                 f"{r['variants']['append_m5']['per_run'][run]['metrics']['composite_score']:.4f} | "
                 f"{r['variants']['append_m10']['per_run'][run]['metrics']['composite_score']:.4f} |")
    L += ["", "## Rescue: gold papers Sonnet's answer lacked, found in the top-N NEW candidates", "",
          "| seed_run | split | top-N | gold rescued | tasks with rescue | share | tasks |", "|---|---|---|---|---|---|---|"]
    for run, sp in r["rescue"].items():
        for split, d in sp.items():
            for k, a in d.items():
                L.append(f"| {run} | {split} | {k[3:]} | {a['gold_rescued']} | {a['tasks_with_rescue']} | {a['share_tasks_with_rescue']} | {a['tasks']} |")
    L += ["", f"OpenAlex calls {r['api_calls']['openalex_calls']} (cache hits {r['api_calls']['cache_hits']}), wall {r['wall_s']} s.", ""]
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())
