#!/usr/bin/env python3
"""Stage 1 (Q4-M6) for TH-111 (snowball): start from Sonnet 5.5's own CONTROL answers
(data/sonnet_control_seeds.json), run the snowball mechanism, and measure what it adds on its own. No Claude session.

Input per (seed_run, task): the task's public question + that run's submitted papers. The mechanism may only
reorder and add; it never sees gold. Fixed rule that turns its ranked list into a submission:
  Deep: top-1 of the revised list, or "none" only if the original answer was none.
  Wide: top-k of the revised list, k = the length of the original answer.
Revised list = the original answer's papers (embedded with the same nomic similarity as the pool) merged with
the snowball pool (hop 1 + hop 2 minus the originals), sorted by similarity to the question. Original papers that
OpenAlex cannot resolve are kept on top in their original order. Seeds = the first 5 resolvable original papers
(the CLI takes 2-5; Stage 1 also runs with 1 seed because a Deep answer is a single paper).

Gold (tasks.jsonl answer fields) is read only in score(): the evaluator, recall@k and the paired comparison.

Run (venv python, key never echoed):
  export OPENALEX_API_KEY="$(secret get example.openalex-api-key)"; .venv/bin/python stage1_snowball.py
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path
from typing import Any

B = Path(__file__).resolve().parent
os.environ.setdefault("LIT_SEARCH_CACHE", str(B / "data" / "mechbench_cache" / "snowball"))  # before lit_search import
sys.path.insert(0, str(B))

import lit_search  # noqa: E402
from mechanisms import snowball as mech  # noqa: E402

SEEDS_PATH = B / "data" / "sonnet_control_seeds.json"
CONTROL_PATH = B / "results" / "stage1_sonnet_seed_control.json"
OUT_JSON = B / "results" / "stage1_snowball.json"
OUT_MD = B / "results" / "stage1_snowball.md"
CHECKPOINT = B / "data" / "mechbench_cache" / "snowball_stage1_rows.json"
KS = (10, 25, 50)
BOOT = 10000
BOOT_SEED = 42
MODEL = "stage1-sonnet-seeds-v1"
BENCHMARK = "autoresearch-bench-s42"


def public_tasks() -> dict[str, dict[str, str]]:
    """task_id -> {question, type}: the only task fields the mechanism side may read."""
    out = {}
    for line in (B / "tasks.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            t = json.loads(line)
            out[t["task_id"]] = {"question": t["question"], "type": t["type"]}
    return out


def _key(p: dict[str, Any]) -> str:
    a = str(p.get("arxiv_id") or "").strip().lower()
    if a:
        return "a:" + a
    d = str(p.get("doi") or "").strip().lower()
    return "d:" + d if d else "t:" + mech._norm_title(str(p.get("title") or ""))


def _paper(p: dict[str, Any]) -> dict[str, str]:
    return {"title": str(p.get("title") or ""), "arxiv_id": str(p.get("arxiv_id") or ""),
            "doi": str(p.get("doi") or ""), "openalex_id": str(p.get("openalex_id") or "")}


def robust_embed(question: str, docs: list[str]) -> tuple[list[float], float]:
    """mechanisms.embed.similarity, retried when another tenant has filled the GPU (CUDA out of memory)."""
    import torch  # noqa: PLC0415
    from mechanisms import embed as E  # noqa: PLC0415
    for attempt in range(40):
        try:
            return E.similarity(question, docs, batch_size=16)
        except (RuntimeError, torch.AcceleratorError) as exc:   # CUDA OOM surfaces as either
            if "out of memory" not in str(exc).lower():
                raise
            torch.cuda.empty_cache()
            print(f"  CUDA OOM (attempt {attempt + 1}); waiting 30 s for GPU memory", flush=True)
            time.sleep(30)
    raise RuntimeError("GPU stayed full for 20 minutes")


def revise(sub: dict[str, Any], question: str, client: mech.Client) -> dict[str, Any]:
    """Mechanism side of one (seed_run, task): returns {revised: full ranked list, applied, counts, ...}. No gold."""
    orig = [_paper(p) for p in sub.get("papers") or []]
    base: dict[str, Any] = {"applied": False, "counts": {}, "gpu_s": 0.0}
    if not orig:
        return {**base, "revised": [], "reason": "empty original answer"}
    resolved: list[tuple[dict[str, str], dict[str, Any]]] = []
    unresolved: list[dict[str, str]] = []
    for p in orig:
        w = mech.resolve_seed(client, p)
        if w and mech._wid(w) not in {mech._wid(x[1]) for x in resolved}:
            resolved.append((p, w))
        elif not w:
            unresolved.append(p)
    if not resolved:
        return {**base, "revised": orig, "reason": "no original paper resolves in OpenAlex"}
    seeds = [w for _, w in resolved[:mech.MAX_SEEDS]]
    res = mech.snowball(lit_search, seeds, question, client=client, embed=robust_embed, pinned=[w for _, w in resolved])
    own = [(p, row["score"]) for (p, _), row in zip(resolved, res["pinned_rows"])]
    pool = [{"title": r["title"], "arxiv_id": r["arxiv_id"], "doi": r["doi"], "openalex_id": r["openalex_id"],
             "hop": r["hop"]} | {"_s": r["score"]} for r in res["ranked_full"]]
    cands = [{**p, "hop": 0, "_s": s} for p, s in own] + pool
    cands.sort(key=lambda c: -c["_s"])            # stable: originals first on a tie
    revised: list[dict[str, Any]] = list(unresolved)
    seen = {_key(p) for p in unresolved}
    for c in cands:
        k = _key(c)
        if k not in seen:
            seen.add(k)
            revised.append({kk: vv for kk, vv in c.items() if kk != "_s"} | {"score": c["_s"]})
    return {"applied": True, "revised": revised, "counts": res["counts"], "gpu_s": res["gpu_s"],
            "n_seeds": len(seeds), "n_unresolved": len(unresolved)}


def to_submission(sub: dict[str, Any], ttype: str, revised: list[dict[str, Any]]) -> dict[str, Any]:
    """The FIXED rule: Deep top-1 (none stays none); Wide top-k, k = len(original answer)."""
    n = len(sub.get("papers") or [])
    if sub.get("state") == "none" or n == 0:
        return {"task_id": sub["task_id"], "state": sub.get("state", "none"), "papers": [], "seed_run": sub["seed_run"]}
    k = 1 if ttype == "deep" else n
    papers = [_paper(p) for p in revised[:k]]
    return {"task_id": sub["task_id"], "state": "found", "papers": papers, "seed_run": sub["seed_run"],
            "duration_ms": sub.get("duration_ms")}


def mechanism_stage(limit: int | None) -> dict[str, Any]:
    seeds = json.loads(SEEDS_PATH.read_text(encoding="utf-8"))
    tasks = public_tasks()
    done: dict[str, Any] = {}
    if CHECKPOINT.exists():
        done = json.loads(CHECKPOINT.read_text(encoding="utf-8"))
    client = mech.Client(lit_search)
    subs = seeds["submissions"][:limit] if limit else seeds["submissions"]
    t_start = time.time()
    calls0 = dict(lit_search.HTTP_STATS)
    for i, sub in enumerate(subs, 1):
        key = f"{sub['seed_run']}|{sub['task_id']}"
        if key in done:
            continue
        t0 = time.time()
        before = dict(lit_search.HTTP_STATS)
        out = revise(sub, tasks[sub["task_id"]]["question"], client)
        out["openalex_calls"] = lit_search.HTTP_STATS["openalex_calls"] - before["openalex_calls"]
        out["cache_hits"] = lit_search.HTTP_STATS["cache_hits"] - before["cache_hits"]
        out["wall_s"] = round(time.time() - t0, 2)
        done[key] = out
        CHECKPOINT.parent.mkdir(parents=True, exist_ok=True)
        CHECKPOINT.write_text(json.dumps(done), encoding="utf-8")
        print(f"[{i}/{len(subs)}] {key} applied={out['applied']} calls={out['openalex_calls']} "
              f"wall={out['wall_s']}s", flush=True)
    return {"rows": done, "session_wall_s": round(time.time() - t_start, 1),
            "session_openalex_calls": lit_search.HTTP_STATS["openalex_calls"] - calls0["openalex_calls"]}


# ------------------------------------------------------------------------------------ scoring step (reads gold)

def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def bootstrap(deep: dict[str, float], wide: dict[str, float]) -> dict[str, Any]:
    """Paired bootstrap over tasks. deep/wide: task_id -> per-task paired diff (mean over the 3 seed_runs).
    Resamples tasks within Deep and within Wide; composite = 0.5 deep + 0.5 wide (the benchmark's composite)."""
    rng = random.Random(BOOT_SEED)
    d_ids, w_ids = sorted(deep), sorted(wide)
    ds, ws, cs = [], [], []
    for _ in range(BOOT):
        d = _mean([deep[rng.choice(d_ids)] for _ in d_ids])
        w = _mean([wide[rng.choice(w_ids)] for _ in w_ids])
        ds.append(d), ws.append(w), cs.append(0.5 * d + 0.5 * w)

    def ci(xs: list[float]) -> list[float]:
        s = sorted(xs)
        return [round(s[int(0.05 * len(s))], 6), round(s[int(0.95 * len(s)) - 1], 6)]

    obs_d, obs_w = _mean(list(deep.values())), _mean(list(wide.values()))
    out = {}
    for name, obs, xs in (("composite", 0.5 * obs_d + 0.5 * obs_w, cs), ("deep", obs_d, ds), ("wide", obs_w, ws)):
        lo, hi = ci(xs)
        verdict = "SIGNIFICANT_GAIN" if lo > 0 else "SIGNIFICANT_HARM" if hi < 0 else "NOISE"
        out[name] = {"mean_paired_diff": round(obs, 6), "ci90": [lo, hi], "verdict": verdict}
    return out


def score(mech_out: dict[str, Any]) -> dict[str, Any]:
    import eval_submission as ev  # noqa: PLC0415
    from eval_submission import evaluate_submissions, load_jsonl_or_json  # noqa: PLC0415
    import mechbench  # noqa: PLC0415

    tasks = load_jsonl_or_json(B / "tasks.jsonl")
    by_id = {t["task_id"]: t for t in tasks}
    seeds = json.loads(SEEDS_PATH.read_text(encoding="utf-8"))
    control = json.loads(CONTROL_PATH.read_text(encoding="utf-8"))
    rows = mech_out["rows"]
    runs: dict[str, Any] = {}
    task_rows: dict[str, dict[str, Any]] = {}
    recall_acc = {k: {"treated": [], "control": []} for k in KS}
    for run in seeds["meta"]["runs"]:
        subs = [s for s in seeds["submissions"] if s["seed_run"] == run]
        new = [to_submission(s, by_id[s["task_id"]]["type"], rows[f"{run}|{s['task_id']}"]["revised"]) for s in subs]
        rep = evaluate_submissions(tasks, new, verify_online=False)
        runs[run] = {"outcomes": rep["outcomes"], "metrics": rep["metrics"],
                     "control_metrics": control[run]["metrics"], "submissions": new}
        ctl = {o["item_id"]: o["numeric_value"] for o in control[run]["outcomes"]}
        for o in rep["outcomes"]:
            r = task_rows.setdefault(o["item_id"], {"type": o["split"], "category": o["category"], "runs": {}})
            r["runs"][run] = {"control": ctl[o["item_id"]], "treated": o["numeric_value"],
                              "diff": round(o["numeric_value"] - ctl[o["item_id"]], 6)}
        for s in subs:   # Wide recall@k of the FULL revised list vs the original answer (gold used here only)
            t = by_id[s["task_id"]]
            if t["type"] != "wide":
                continue
            is_none, gt = ev.extract_gt_papers(t)
            if is_none or not gt:
                continue
            revised = [mechbench._canon(c) for c in rows[f"{run}|{s['task_id']}"]["revised"]]
            original = [mechbench._canon(c) for c in s.get("papers") or []]
            for k in KS:
                recall_acc[k]["treated"].append(mechbench.recall_at_k(gt, revised, k))
                recall_acc[k]["control"].append(mechbench.recall_at_k(gt, original, k))
    deep_d, wide_d = {}, {}
    for tid, r in task_rows.items():
        r["mean_control"] = round(_mean([v["control"] for v in r["runs"].values()]), 6)
        r["mean_treated"] = round(_mean([v["treated"] for v in r["runs"].values()]), 6)
        r["mean_diff"] = round(_mean([v["diff"] for v in r["runs"].values()]), 6)
        (deep_d if r["type"] == "deep" else wide_d)[tid] = r["mean_diff"]
    per_run = {run: {m: round(v["metrics"][m] - v["control_metrics"][m], 6)
                     for m in ("composite_score", "deep_score", "wide_score")} for run, v in runs.items()}
    applied = [v for v in rows.values() if v["applied"]]
    return {
        "arm": "TH-111", "mechanism": "snowball", "benchmark_id": BENCHMARK, "model": MODEL,
        "rule": "Deep top-1 (none stays none); Wide top-k, k = len(original answer); revised list = original papers + "
                "snowball pool ranked by nomic similarity to the question",
        "bootstrap": {"resamples": BOOT, "seed": BOOT_SEED, "unit": "task (diff averaged over the 3 seed_runs), "
                      "stratified Deep/Wide, composite = 0.5 deep + 0.5 wide"},
        "paired": bootstrap(deep_d, wide_d),
        "per_seed_run_diff": per_run,
        "wide_recall_at_k": {str(k): {"treated": round(_mean(v["treated"]), 6), "control_original": round(_mean(v["control"]), 6),
                                        "n": len(v["treated"])} for k, v in recall_acc.items()},
        "cost": {"task_runs": len(rows), "mechanism_applied": len(applied),
                 "openalex_calls_total": sum(v["openalex_calls"] for v in rows.values()),
                 "cache_hits_total": sum(v["cache_hits"] for v in rows.values()),
                 "gpu_s_total": round(sum(v["gpu_s"] for v in rows.values()), 1),
                 "wall_s_total": round(sum(v["wall_s"] for v in rows.values()), 1),
                 "claude_tokens": 0},
        "per_task": task_rows,
        "runs": {r: {"outcomes": v["outcomes"], "metrics": v["metrics"], "control_metrics": v["control_metrics"]}
                 for r, v in runs.items()},
        "mechanism_rows": {k: {kk: vv for kk, vv in v.items() if kk != "revised"} for k, v in rows.items()},
    }


def render_md(doc: dict[str, Any]) -> str:
    p, c = doc["paired"], doc["cost"]
    L = ["# Stage 1: TH-111 snowball on Sonnet CONTROL answers", "",
         f"Model label `{doc['model']}`, benchmark `{doc['benchmark_id']}`. Rule: {doc['rule']}.", "",
         "## Paired difference vs CONTROL (same seed_run's original answer)", "",
         "| metric | mean diff | CI90 | verdict |", "|---|---|---|---|"]
    for m in ("composite", "deep", "wide"):
        L.append(f"| {m} | {p[m]['mean_paired_diff']:+.4f} | [{p[m]['ci90'][0]:+.4f}, {p[m]['ci90'][1]:+.4f}] | {p[m]['verdict']} |")
    L += ["", f"Bootstrap: {doc['bootstrap']['resamples']} resamples, seed {doc['bootstrap']['seed']}, unit = {doc['bootstrap']['unit']}.", "",
          "## Per seed_run", "", "| seed_run | composite | deep | wide | CONTROL composite | treated composite |", "|---|---|---|---|---|---|"]
    for run, d in doc["per_seed_run_diff"].items():
        m, cm = doc["runs"][run]["metrics"], doc["runs"][run]["control_metrics"]
        L.append(f"| {run} | {d['composite_score']:+.4f} | {d['deep_score']:+.4f} | {d['wide_score']:+.4f} | "
                 f"{cm['composite_score']:.4f} | {m['composite_score']:.4f} |")
    L += ["", "## Wide recall@k of the full ranked list (mean over Wide tasks x seed_runs)", "",
          "| k | treated (revised list) | CONTROL (original answer, top-k) | n |", "|---|---|---|---|"]
    for k, v in doc["wide_recall_at_k"].items():
        L.append(f"| {k} | {v['treated']:.4f} | {v['control_original']:.4f} | {v['n']} |")
    L += ["", "## Cost", "",
          f"- task-runs: {c['task_runs']}; mechanism applied on {c['mechanism_applied']} (the rest had no resolvable original paper or an empty answer)",
          f"- OpenAlex calls: {c['openalex_calls_total']} (cache hits {c['cache_hits_total']})",
          f"- GPU seconds (embedding): {c['gpu_s_total']}; mechanism wall seconds: {c['wall_s_total']}",
          "- Claude tokens: 0 (no Claude session)", "",
          "## Per task (mean over the 3 seed_runs)", "", "| task | type | control | treated | diff |", "|---|---|---|---|---|"]
    for tid in sorted(doc["per_task"]):
        r = doc["per_task"][tid]
        L.append(f"| {tid} | {r['type']} | {r['mean_control']:.3f} | {r['mean_treated']:.3f} | {r['mean_diff']:+.3f} |")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="only the first N submissions (smoke); no scoring")
    ap.add_argument("--no-score", action="store_true")
    args = ap.parse_args()
    out = mechanism_stage(args.limit)
    if args.limit or args.no_score:
        return 0
    doc = score(out)
    doc["cost"]["session_wall_s"] = out["session_wall_s"]
    OUT_JSON.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    OUT_MD.write_text(render_md(doc), encoding="utf-8")
    print(json.dumps({"paired": doc["paired"], "per_seed_run_diff": doc["per_seed_run_diff"],
                      "wide_recall_at_k": doc["wide_recall_at_k"], "cost": doc["cost"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
