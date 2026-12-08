#!/usr/bin/env python3
"""Stage 1 TH-111, variant "append" (no new API calls: reads the mechanism rows stage1_snowball.py checkpointed).

  Deep: Sonnet's answer unchanged; only if Sonnet answered none AND the mechanism produced candidates, the top-1
        NEW candidate. (A none answer has no papers to seed the snowball, so it normally stays none.)
  Wide: Sonnet's answer + the top-m NEW candidates (hop 1/2 pool papers not already in the answer), m = 5 and 10.
Rescue metric: per (seed_run, task) the gold papers the expanded list holds that Sonnet's answer did not, within the
top 25/50/100 NEW candidates. Gold is read only in score().
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

B = Path(__file__).resolve().parent
sys.path.insert(0, str(B))
import stage1_snowball as s1  # noqa: E402

OUT_JSON = B / "results" / "stage1_snowball_append.json"
OUT_MD = B / "results" / "stage1_snowball_append.md"
MS = (5, 10)
NS = (25, 50, 100)


def new_candidates(revised: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [c for c in revised if c.get("hop") in (1, 2)]


def to_submission_append(sub: dict[str, Any], ttype: str, revised: list[dict[str, Any]], m: int) -> dict[str, Any]:
    new = new_candidates(revised)
    orig = [s1._paper(p) for p in sub.get("papers") or []]
    base = {"task_id": sub["task_id"], "seed_run": sub["seed_run"], "duration_ms": sub.get("duration_ms")}
    if sub.get("state") == "none" or not orig:
        if ttype == "deep" and sub.get("state") == "none" and new:
            return {**base, "state": "found", "papers": [s1._paper(new[0])]}
        return {**base, "state": sub.get("state", "none"), "papers": orig}
    if ttype == "deep":
        return {**base, "state": "found", "papers": orig}
    return {**base, "state": "found", "papers": orig + [s1._paper(c) for c in new[:m]]}


def score() -> dict[str, Any]:
    import eval_submission as ev  # noqa: PLC0415
    from eval_submission import evaluate_submissions, load_jsonl_or_json  # noqa: PLC0415
    import mechbench  # noqa: PLC0415

    tasks = load_jsonl_or_json(B / "tasks.jsonl")
    by_id = {t["task_id"]: t for t in tasks}
    seeds = json.loads(s1.SEEDS_PATH.read_text(encoding="utf-8"))
    control = json.loads(s1.CONTROL_PATH.read_text(encoding="utf-8"))
    rows = json.loads(s1.CHECKPOINT.read_text(encoding="utf-8"))
    variants: dict[str, Any] = {}
    for m in MS:
        runs: dict[str, Any] = {}
        task_rows: dict[str, Any] = {}
        for run in seeds["meta"]["runs"]:
            subs = [s for s in seeds["submissions"] if s["seed_run"] == run]
            new = [to_submission_append(s, by_id[s["task_id"]]["type"], rows[f"{run}|{s['task_id']}"]["revised"], m)
                   for s in subs]
            rep = evaluate_submissions(tasks, new, verify_online=False)
            runs[run] = {"outcomes": rep["outcomes"], "metrics": rep["metrics"],
                         "control_metrics": control[run]["metrics"]}
            ctl = {o["item_id"]: o["numeric_value"] for o in control[run]["outcomes"]}
            for o in rep["outcomes"]:
                r = task_rows.setdefault(o["item_id"], {"type": o["split"], "runs": {}})
                r["runs"][run] = {"control": ctl[o["item_id"]], "treated": o["numeric_value"],
                                  "diff": round(o["numeric_value"] - ctl[o["item_id"]], 6)}
        deep_d, wide_d = {}, {}
        for tid, r in task_rows.items():
            r["mean_control"] = round(s1._mean([v["control"] for v in r["runs"].values()]), 6)
            r["mean_treated"] = round(s1._mean([v["treated"] for v in r["runs"].values()]), 6)
            r["mean_diff"] = round(s1._mean([v["diff"] for v in r["runs"].values()]), 6)
            (deep_d if r["type"] == "deep" else wide_d)[tid] = r["mean_diff"]
        variants[f"append_m{m}"] = {
            "paired": s1.bootstrap(deep_d, wide_d),
            "per_seed_run_diff": {run: {k: round(v["metrics"][k] - v["control_metrics"][k], 6)
                                        for k in ("composite_score", "deep_score", "wide_score")} for run, v in runs.items()},
            "per_task": task_rows, "runs": runs}

    # rescue: gold papers in the top-N NEW candidates that the original answer did not hold
    acc = {t: {N: {"rescued": [], "missed": [], "any": []} for N in NS} for t in ("deep", "wide")}
    for s in seeds["submissions"]:
        t = by_id[s["task_id"]]
        is_none, gt = ev.extract_gt_papers(t)
        if is_none or not gt:
            continue
        orig = [mechbench._canon(p) for p in s.get("papers") or []]
        got = {gi for gi, g in enumerate(gt) if any(ev.papers_match(g, c) for c in orig)}
        missed = [gi for gi in range(len(gt)) if gi not in got]
        new = [mechbench._canon(c) for c in new_candidates(rows[f"{s['seed_run']}|{s['task_id']}"]["revised"])]
        for N in NS:
            hit = {gi for gi in missed if any(ev.papers_match(gt[gi], c) for c in new[:N])}
            a = acc[t["type"]][N]
            a["rescued"].append(len(hit)); a["missed"].append(len(missed)); a["any"].append(1.0 if hit else 0.0)
    rescue = {}
    for typ, per in acc.items():
        rescue[typ] = {}
        for N, a in per.items():
            need = [i for i, m_ in enumerate(a["missed"]) if m_ > 0]
            rescue[typ][str(N)] = {
                "task_runs": len(a["rescued"]), "gold_missed_by_sonnet": sum(a["missed"]),
                "gold_rescued": sum(a["rescued"]),
                "share_task_runs_with_rescue": round(s1._mean(a["any"]), 4),
                "task_runs_where_sonnet_missed_gold": len(need),
                "share_of_those_with_rescue": round(s1._mean([a["any"][i] for i in need]), 4)}
    return {"arm": "TH-111", "mechanism": "snowball", "variant": "append", "benchmark_id": s1.BENCHMARK,
            "model": s1.MODEL, "variants": variants, "rescue_new_candidates": rescue,
            "bootstrap": {"resamples": s1.BOOT, "seed": s1.BOOT_SEED}}


def render_md(doc: dict[str, Any], replace: dict[str, Any]) -> str:
    L = ["# Stage 1: TH-111 snowball, variant append (vs replace)", "",
         "Append keeps Sonnet's answer and only adds new candidates. Paired vs the same seed_run's CONTROL; "
         "CI90 = paired bootstrap over tasks.", "",
         "| variant | metric | mean diff | CI90 | verdict |", "|---|---|---|---|---|"]
    allv = {"replace": replace["paired"]} | {k: v["paired"] for k, v in doc["variants"].items()}
    for name, p in allv.items():
        for m in ("composite", "deep", "wide"):
            L.append(f"| {name} | {m} | {p[m]['mean_paired_diff']:+.4f} | [{p[m]['ci90'][0]:+.4f}, {p[m]['ci90'][1]:+.4f}] | {p[m]['verdict']} |")
    L += ["", "## Rescue: gold papers in the top-N NEW candidates that Sonnet's answer did not hold", "",
          "| split | N | gold missed | gold rescued | task-runs with rescue | of those where Sonnet missed gold |",
          "|---|---|---|---|---|---|"]
    for typ, per in doc["rescue_new_candidates"].items():
        for N, r in per.items():
            L.append(f"| {typ} | {N} | {r['gold_missed_by_sonnet']} | {r['gold_rescued']} | "
                     f"{r['share_task_runs_with_rescue']:.3f} of {r['task_runs']} | {r['share_of_those_with_rescue']:.3f} of {r['task_runs_where_sonnet_missed_gold']} |")
    for name, v in doc["variants"].items():
        L += ["", f"## Per seed_run diff ({name})", "", "| seed_run | composite | deep | wide |", "|---|---|---|---|"]
        for run, d in v["per_seed_run_diff"].items():
            L.append(f"| {run} | {d['composite_score']:+.4f} | {d['deep_score']:+.4f} | {d['wide_score']:+.4f} |")
    L += ["", "## Per task, append m=10 (mean over the 3 seed_runs)", "", "| task | type | control | treated | diff |", "|---|---|---|---|---|"]
    for tid in sorted(doc["variants"]["append_m10"]["per_task"]):
        r = doc["variants"]["append_m10"]["per_task"][tid]
        L.append(f"| {tid} | {r['type']} | {r['mean_control']:.3f} | {r['mean_treated']:.3f} | {r['mean_diff']:+.3f} |")
    return "\n".join(L) + "\n"


def main() -> int:
    doc = score()
    replace = json.loads(s1.OUT_JSON.read_text(encoding="utf-8"))
    OUT_JSON.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    OUT_MD.write_text(render_md(doc, replace), encoding="utf-8")
    print(json.dumps({"append": {k: v["paired"] for k, v in doc["variants"].items()},
                      "rescue": doc["rescue_new_candidates"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
