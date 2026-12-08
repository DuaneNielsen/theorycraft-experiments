#!/usr/bin/env python3
"""Q4-T22-BAKEOFF-RERANK: re-rank the bake-off pools with each candidate reranker; LLM pointwise on the top 30.

  python bakeoff_rerank.py firststage                 first-stage order per task = Nemotron-3.5-Embed-8B cosine (cached embeddings, CPU)
  python bakeoff_rerank.py rerank <key>               one cross-encoder on the GPU over the first-stage top 100 (one model at a time)
  python bakeoff_rerank.py llm <cand> [--par N]       pointwise 0-10 on the top 30 (gemma4 needs llama-server on :8095; haiku is claude -p)
  python bakeoff_rerank.py score                      results/bakeoff_rerank.{json,md}

Run via researchq (GPU stages: researchq --gpu). Gold (labels.json / tasks.jsonl) is read only by the score stage.
Documents are "title\n\nabstract" (title alone without an abstract) for the new rerankers; OpenScholar keeps its own
"title. abstract" (mechanisms/rerank.py doc_text) and 512-token limit so it is the current reranker exactly as shipped.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import gc
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Sequence

import bakeoff_embed as be

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "bakeoff"
RC = DATA / "rerank_cache"
RESULTS = ROOT / "results"
SEED, N_BOOT = be.SEED, be.N_BOOT
FIRST_KEY = "nemotron-8b"
TOP_K, LLM_K = 100, 30
SPEND_CAP_USD = 3.0  # hard stop for this task (the shared $6 stop is the outer bound; slot A spent well under $1)
BASELINE = "openscholar"
INSTRUCT = "Retrieve text relevant to the user's query."
YN_SYSTEM = ('Judge whether the Document meets the requirements based on the Query and the Instruct provided. '
             'Note that the answer can only be "yes" or "no".')

RERANKERS: dict[str, dict[str, Any]] = {
    "openscholar": {"label": "OpenScholar reranker (current)", "hf": "OpenSciLM/OpenScholar_Reranker", "need_mib": 3000},
    "qwen3-rerank-4b": {"label": "Qwen3-Reranker-4B", "hf": "Qwen/Qwen3-Reranker-4B", "need_mib": 11000},
    "nemotron-rerank-8b": {"label": "Nemotron-3.5-Rerank-8B", "hf": "nvidia/Nemotron-3.5-Rerank-8B-BF16", "need_mib": 19000},
    "core-8b": {"label": "Alibaba core-reranker-8b", "hf": "Alibaba-NLP/core-reranker-8b", "need_mib": 19000},
}
LLMS: dict[str, dict[str, Any]] = {
    "gemma4": {"label": "Gemma 4 26B-A4B pointwise", "kind": "llama", "paid": False},
    "haiku": {"label": "Claude Haiku 5.5 pointwise", "kind": "claude", "paid": True, "model": "claude-haiku-5-5"},
}
NOT_RUN = {"luna": "GPT-6-Luna: codex usage limit until Dec 30 2026 (slot A smoke failed the same way); no call made, paid spend 0."}


# --- pure helpers --------------------------------------------------------------------------------
def pools() -> dict[str, Any]:
    return json.loads((DATA / "pools.json").read_text())["tasks"]


def first_stage_scores(m: Any) -> list[float]:
    """cosine of each doc row (1:) against the query row (0) of a cached [q; docs] matrix."""
    import numpy as np
    m = np.asarray(m, dtype=np.float32)
    return (m[1:] @ m[0]).tolist()


def compose_order(first: Sequence[int], scored_idx: Sequence[int], scores: Sequence[float]) -> list[int]:
    """Full best-first order: the scored papers sorted by score desc (ties keep their first-stage order), then every
    unscored paper in first-stage order. scored_idx are pool indices (a subset of first), scores aligned with them."""
    pos = {i: r for r, i in enumerate(first)}
    head = sorted(range(len(scored_idx)), key=lambda j: (-scores[j], pos[scored_idx[j]]))
    seen = {scored_idx[j] for j in head}
    return [scored_idx[j] for j in head] + [i for i in first if i not in seen]


def recall_at(order: Sequence[int], gold: set[int], k: int) -> float:
    return len(set(order[:k]) & gold) / len(gold)


def pick(cands: dict[str, dict[str, Any]], tol: float = 0.02) -> tuple[str, list[str]]:
    """Fixed here before any result was read: figure of merit = mean of Deep MRR and Wide nDCG@50. Best wins; any
    candidate within tol of the best is a contender and the cheaper (USD per task) then faster (s per task) contender wins."""
    fom = {k: (c["deep"]["mrr"]["mean"] + c["wide"]["ndcg@50"]["mean"]) / 2 for k, c in cands.items()}
    best = max(fom.values())
    within = sorted((k for k in cands if best - fom[k] <= tol + 1e-12),
                    key=lambda k: (round(cands[k]["usd_per_task"], 6), cands[k]["s_per_task"]))
    return within[0], within


# --- stage: first stage ----------------------------------------------------------------------------
def first_stage() -> None:
    import numpy as np
    RC.mkdir(parents=True, exist_ok=True)
    out = {}
    for tid, p in pools().items():
        m = np.load(be.CACHE / f"{FIRST_KEY}.{tid}.npy").astype(np.float32)
        out[tid] = be.rank_order(first_stage_scores(m))
        assert len(out[tid]) == len(p["papers"])
    (RC / "firststage.json").write_text(json.dumps({"model": FIRST_KEY, "order": out}))
    print(f"first stage: {len(out)} tasks")


def load_first() -> dict[str, list[int]]:
    return json.loads((RC / "firststage.json").read_text())["order"]


# --- stage: GPU cross-encoder rerank -----------------------------------------------------------------
def make_scorer(key: str):
    import torch
    hf = RERANKERS[key]["hf"]
    if key == "openscholar":
        from mechanisms import rerank as R
        R._model()  # load
        return lambda q, ps: R.score_pairs(q, [R.doc_text(p) for p in ps])[0]
    if key in ("qwen3-rerank-4b", "nemotron-rerank-8b"):
        from sentence_transformers import CrossEncoder
        ce = CrossEncoder(hf, device="cuda", max_length=1024, trust_remote_code=(key == "nemotron-rerank-8b"),
                          model_kwargs={"torch_dtype": torch.bfloat16})
        bs = 8 if key == "qwen3-rerank-4b" else 2
        return lambda q, ps: [float(s) for s in ce.predict([(q, be.doc_text(p)) for p in ps], batch_size=bs, show_progress_bar=False)]
    if key == "core-8b":
        from transformers import AutoTokenizer, Qwen3VLForConditionalGeneration
        tok = AutoTokenizer.from_pretrained(hf, padding_side="left")
        model = Qwen3VLForConditionalGeneration.from_pretrained(hf, dtype=torch.bfloat16).to("cuda").eval()
        yes, no = tok.convert_tokens_to_ids("yes"), tok.convert_tokens_to_ids("no")

        def prompt(q: str, p: dict[str, Any]) -> str:
            return (f"<|im_start|>system\n{YN_SYSTEM}<|im_end|>\n<|im_start|>user\n<Instruct>: {INSTRUCT}\n<Query>: {q}\n"
                    f"<Document>: {be.doc_text(p)}<|im_end|>\n<|im_start|>assistant\n")

        def score(q: str, ps: list[dict[str, Any]]) -> list[float]:
            out: list[float] = []
            for i in range(0, len(ps), 4):
                enc = tok([prompt(q, p) for p in ps[i:i + 4]], return_tensors="pt", padding=True, truncation=True, max_length=1536).to("cuda")
                with torch.inference_mode():
                    lg = model(**enc, logits_to_keep=1).logits[:, -1, :].float()
                out += (lg[:, yes] - lg[:, no]).tolist()  # monotone in sigmoid(yes - no), the model-card relevance score
            return out
        return score
    raise KeyError(key)


def rerank_model(key: str, limit: int | None = None) -> None:
    import torch
    spec = RERANKERS[key]
    RC.mkdir(parents=True, exist_ok=True)
    path = RC / f"{key}.json"
    res = json.loads(path.read_text()) if path.exists() else {"tasks": {}}
    first, pl = load_first(), pools()
    todo = [t for t in pl if t not in res["tasks"]][:limit]
    if not todo:
        print(f"{key}: all cached"); return
    free = be.gpu_free_mib()
    print(f"{key}: GPU free {free} MiB before load (need ~{spec['need_mib']})", flush=True)
    if free < spec["need_mib"]:
        sys.exit(f"only {free} MiB free; not loading {key}")
    t0 = time.time()
    scorer = make_scorer(key)
    res["load_s"] = round(time.time() - t0, 1)
    print(f"{key}: loaded in {res['load_s']}s, GPU free {be.gpu_free_mib()} MiB", flush=True)
    for tid in todo:
        idx = first[tid][:TOP_K]
        t1 = time.time()
        scores = scorer(pl[tid]["question"], [pl[tid]["papers"][i] for i in idx])
        res["tasks"][tid] = {"idx": idx, "scores": [float(s) for s in scores], "s": round(time.time() - t1, 2)}
        path.write_text(json.dumps(res))
        print(f"{key} {tid}: {len(idx)} docs in {res['tasks'][tid]['s']}s", flush=True)
        torch.cuda.empty_cache()
    gc.collect()
    torch.cuda.empty_cache()


# --- stage: LLM pointwise ---------------------------------------------------------------------------
def llm_items(first: dict[str, list[int]], pl: dict[str, Any]) -> list[dict[str, Any]]:
    """Primary set: first-stage top 30 (every task). Extra set: OpenScholar's top 30 not already in the primary set
    (only when the openscholar cache exists), queued after the primary set so a spend stop never cuts the headline run."""
    items, seen = [], set()

    def add(tid: str, i: int, prio: int) -> None:
        if (tid, i) not in seen:
            seen.add((tid, i))
            p = pl[tid]["papers"][i]
            items.append({"key": f"{tid}|{i}", "task": tid, "idx": i, "prio": prio, "question": pl[tid]["question"],
                          "arxiv_id": p.get("arxiv_id") or "", "text": be.doc_text(p)})
    for tid in pl:
        for i in first[tid][:LLM_K]:
            add(tid, i, 0)
    osp = RC / "openscholar.json"
    if osp.exists():
        r = json.loads(osp.read_text())["tasks"]
        for tid in pl:
            if tid in r:
                order = compose_order(first[tid], r[tid]["idx"], r[tid]["scores"])
                for i in order[:LLM_K]:
                    add(tid, i, 1)
    return sorted(items, key=lambda x: x["prio"])


def llm_run(cand: str, par: int, limit: int | None, est: float) -> dict[str, Any]:
    import bakeoff_judge as bj
    spec = LLMS[cand]
    first, pl = load_first(), pools()
    items = llm_items(first, pl)
    if limit:
        items = items[:: max(1, len(items) // limit)][:limit]
    path = RC / f"llm.{cand}{'.smoke' if limit else ''}.jsonl"
    done = bj.load_done(path)
    todo = [i for i in items if i["key"] not in done]
    spend = bj.Spend(cap=SPEND_CAP_USD, prior=0.0)
    cwd = tempfile.mkdtemp(prefix="bakeoff-rerank-")
    env = bj._agent_env("rerank-haiku") if spec["kind"] == "claude" else None
    wlock, stopped = threading.Lock(), threading.Event()

    def one(it: dict[str, Any]) -> None:
        if stopped.is_set():
            return
        prompt = bj.build_prompt("abstract", it["arxiv_id"], it["text"], it["question"])
        if spec["paid"] and not spend.reserve(est):
            stopped.set(); return
        t0 = time.time()
        try:
            out = bj.call_llama(prompt) if spec["kind"] == "llama" else bj.call_claude(prompt, spec["model"], env, cwd)
            err = None
        except Exception as exc:
            out, err = {"reply": "", "cost": 0.0, "tokens": {}}, repr(exc)[:200]
        if spec["paid"]:
            spend.settle(est, out["cost"])
        score, clamped = bj.parse_score(out["reply"])
        rec = {"key": it["key"], "score": score, "clamped": clamped, "wall_s": round(time.time() - t0, 3), "cost": out["cost"],
               "tokens": out["tokens"], "error": err, "reply_tail": out["reply"][-120:]}
        with wlock, open(path, "a") as fh:
            fh.write(json.dumps(rec) + "\n")

    t0 = time.time()
    RC.mkdir(parents=True, exist_ok=True)
    with cf.ThreadPoolExecutor(par) as ex:
        list(ex.map(one, todo))
    meta_path = RC / f"llm.{cand}{'.smoke' if limit else ''}.meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {"wall_s": 0.0}
    meta.update({"wall_s": meta["wall_s"] + time.time() - t0, "parallel": par, "spend_stopped": stopped.is_set() or meta.get("spend_stopped", False)})
    meta_path.write_text(json.dumps(meta))
    return {"cand": cand, "launched": len(todo), "done": len(bj.load_done(path)), "of": len(items),
            "spend_measured": round(spend.measured, 4), "stopped": stopped.is_set()}


# --- stage: score (the only reader of gold) -----------------------------------------------------------
def build_orders(first: dict[str, list[int]]) -> dict[str, dict[str, Any]]:
    """candidate key -> {label, orders{tid: full order}, s{tid}, usd{tid}, load_s}. Missing caches are skipped."""
    import bakeoff_judge as bj
    out: dict[str, dict[str, Any]] = {"first": {"label": "First stage: Nemotron-3.5-Embed-8B (no rerank)", "orders": dict(first),
                                                   "s": {}, "usd": {}, "load_s": None}}
    for key, spec in RERANKERS.items():
        p = RC / f"{key}.json"
        if p.exists():
            r = json.loads(p.read_text())
            out[key] = {"label": spec["label"], "orders": {t: compose_order(first[t], v["idx"], v["scores"]) for t, v in r["tasks"].items()},
                        "s": {t: v["s"] for t, v in r["tasks"].items()}, "usd": {}, "load_s": r.get("load_s")}
    for cand, spec in LLMS.items():
        p = RC / f"llm.{cand}.jsonl"
        if not p.exists():
            continue
        meta = json.loads((RC / f"llm.{cand}.meta.json").read_text())
        recs = bj.load_done(p)
        sc = {tuple(k.split("|")): (r["score"] or 0) for k, r in recs.items()}  # (tid, idx) -> score
        for variant, base_key in (("", "first"), ("_osr", BASELINE)):
            if base_key not in out:
                continue
            orders, s, usd, complete = {}, {}, {}, True
            for tid, base in out[base_key]["orders"].items():
                top = base[:LLM_K]
                if not all((tid, str(i)) in sc for i in top):
                    complete = False
                    continue
                orders[tid] = compose_order(base, top, [sc[(tid, str(i))] for i in top])
                mine = [r for k, r in recs.items() if k.startswith(tid + "|") and int(k.split("|")[1]) in set(top)]
                s[tid] = sum(r["wall_s"] for r in mine) / meta["parallel"]
                usd[tid] = sum(r["cost"] for r in mine)
            if orders:
                nm = "top 30 of first stage" if not variant else "top 30 of OpenScholar rerank"
                out[cand + variant] = {"label": f"{spec['label']} ({nm})", "orders": orders, "s": s, "usd": usd, "load_s": None,
                                       "parallel": meta["parallel"], "complete": complete,
                                       "parse_fail": sum(1 for r in recs.values() if r["score"] is None), "n_calls": len(recs)}
    return out


def score_all() -> dict[str, Any]:
    labels = json.loads((DATA / "labels.json").read_text())["tasks"]
    tasks = {json.loads(l)["task_id"]: json.loads(l) for l in (ROOT / "tasks.jsonl").read_text().splitlines() if l.strip()}
    pl, first = pools(), load_first()
    import eval_submission as ev
    gold: dict[str, set[int]] = {}
    for tid, pool in pl.items():
        if labels[tid]["is_none"]:
            continue
        _, golds = ev.extract_gt_papers(tasks[tid])
        gold[tid] = be.gold_indices(tasks[tid], golds, pool["papers"])
        assert gold[tid] == {i for i, p in enumerate(pool["papers"]) if p["cid"] in set(labels[tid]["gold_cids"])} and gold[tid], tid
    cands = build_orders(first)
    ktasks = {"deep": [t for t in gold if t.startswith("arb-deep")], "wide": [t for t in gold if t.startswith("arb-wide")]}
    res: dict[str, Any] = {"benchmark_id": "autoresearch-bench-s42", "seed": SEED, "n_boot": N_BOOT, "ci_level": 0.90,
                           "top_k": TOP_K, "llm_k": LLM_K, "first_stage": FIRST_KEY, "tasks": ktasks,
                           "excluded_is_none": sorted(t for t, l in labels.items() if l["is_none"]), "candidates": {}, "not_run": NOT_RUN}
    per: dict[str, dict[str, dict[str, float]]] = {}
    for key, c in cands.items():
        per[key] = {}
        for tid, order in c["orders"].items():
            if tid in gold:
                per[key][tid] = (be.deep_metrics if tid.startswith("arb-deep") else be.wide_metrics)(order, gold[tid])
    for key, c in cands.items():
        e: dict[str, Any] = {"label": c["label"], "deep": {}, "wide": {}, "n_tasks": len(per[key])}
        for kind, mets in (("deep", be.DEEP_METRICS), ("wide", be.WIDE_METRICS)):
            tids = [t for t in ktasks[kind] if t in per[key]]
            for m in mets:
                mean, lo, hi = be.bootstrap_ci([per[key][t][m] for t in tids])
                d: dict[str, Any] = {"mean": mean, "ci90": [lo, hi], "n": len(tids)}
                if key != BASELINE and BASELINE in per and all(t in per[BASELINE] for t in tids):
                    dm, dlo, dhi = be.bootstrap_ci([per[key][t][m] for t in tids], [per[BASELINE][t][m] for t in tids])
                    d["diff_vs_openscholar"] = {"mean": dm, "ci90": [dlo, dhi], "real": bool(dlo > 0 or dhi < 0)}
                e[kind][m] = d
        ts = list(c["s"].values())
        e["s_per_task"] = sum(ts) / len(ts) if ts else 0.0
        e["load_s"] = c.get("load_s")
        e["usd_per_task"] = sum(c["usd"].values()) / len(c["usd"]) if c["usd"] else 0.0
        e["usd_total"] = sum(c["usd"].values())
        for k in ("parallel", "complete", "parse_fail", "n_calls"):
            if k in c:
                e[k] = c[k]
        e["fom"] = (e["deep"]["mrr"]["mean"] + e["wide"]["ndcg@50"]["mean"]) / 2 if e["n_tasks"] == len(gold) else None
        e["per_task"] = per[key]
        res["candidates"][key] = e
    res["haiku_paid_usd"] = sum(r["cost"] for r in bj_load("haiku").values())
    ceil: dict[str, Any] = {}
    for k in (30, 100):
        dv = [float(any(i in gold[t] for i in first[t][:k])) for t in ktasks["deep"]]
        wv = [recall_at(first[t], gold[t], k) for t in ktasks["wide"]]
        ceil[f"@{k}"] = {"deep_any_gold": bootstrap(dv), "wide_recall": bootstrap(wv)}
    res["first_stage_ceiling"] = ceil
    cs = {k: v for k, v in res["candidates"].items() if k != "first" and v["n_tasks"] == len(gold)}
    if cs:
        res["pick"], res["pick_contenders"] = pick(cs)
    return res


def bj_load(cand: str) -> dict[str, dict[str, Any]]:
    import bakeoff_judge as bj
    p = RC / f"llm.{cand}.jsonl"
    return bj.load_done(p) if p.exists() else {}


def bootstrap(v: Sequence[float]) -> list[float]:
    m, lo, hi = be.bootstrap_ci(v)
    return [m, lo, hi]


def render_md(res: dict[str, Any]) -> str:
    C = res["candidates"]

    def f(e: dict[str, Any]) -> str:
        return f"{e['mean']:.3f} [{e['ci90'][0]:.3f}, {e['ci90'][1]:.3f}]"

    def d(e: dict[str, Any]) -> str:
        x = e.get("diff_vs_openscholar")
        return "-" if not x else f"{x['mean']:+.3f} [{x['ci90'][0]:+.3f}, {x['ci90'][1]:+.3f}]" + (" **real**" if x["real"] else "")
    L = ["# Bake-off: reranker slot (Q4-T22-BAKEOFF-RERANK)", "",
         f"Each task's first-stage top {res['top_k']} (cosine of Nemotron-3.5-Embed-8B, the slot B winner, cached embeddings) is re-ranked by each "
         "candidate against question vs title+abstract; papers below rank 100 keep first-stage order. LLM pointwise candidates score the "
         f"top {res['llm_k']} 0-10 (the PaperQA2 RCS prompt as slot A, thinking off) and reorder only those; ranks 31+ keep the order they came in with, "
         "and score ties keep that incoming order. Dataset: bakeoff-v1 (Q4-T19). Metrics as slot B. Bootstrap over tasks, "
         f"{res['n_boot']} resamples, seed {res['seed']}, CI90; diffs are paired against the OpenScholar reranker (CI excluding 0 is marked **real**). "
         "Gold read only by the scorer. Not recorded in Theorycraft.", "",
         f"- Deep: {len(res['tasks']['deep'])} tasks ({', '.join(res['excluded_is_none'])} are is_none, excluded). Wide: {len(res['tasks']['wide'])} tasks.", ""]
    ce = res["first_stage_ceiling"]
    L += ["## First-stage ceiling (what a reranker of this pool can reach)", "", "| cutoff | Deep: tasks with gold inside | Wide: recall |", "| --- | --- | --- |"]
    for k in ("@30", "@100"):
        L.append(f"| top {k[1:]} | {ce[k]['deep_any_gold'][0]:.3f} [{ce[k]['deep_any_gold'][1]:.3f}, {ce[k]['deep_any_gold'][2]:.3f}] | "
                 f"{ce[k]['wide_recall'][0]:.3f} [{ce[k]['wide_recall'][1]:.3f}, {ce[k]['wide_recall'][2]:.3f}] |")
    L.append("")
    for kind, mets in (("deep", be.DEEP_METRICS), ("wide", be.WIDE_METRICS)):
        L += [f"## {kind.capitalize()}", "", "| candidate | " + " | ".join(mets) + " |", "| --- |" + " --- |" * len(mets)]
        for k, e in C.items():
            L.append(f"| {e['label']} | " + " | ".join(f(e[kind][m]) for m in mets) + " |")
        L += ["", f"Paired difference vs OpenScholar reranker ({kind}):", "", "| candidate | " + " | ".join(mets) + " |", "| --- |" + " --- |" * len(mets)]
        for k, e in C.items():
            if k != BASELINE:
                L.append(f"| {e['label']} | " + " | ".join(d(e[kind][m]) for m in mets) + " |")
        L.append("")
    L += ["## Wall and cost", "", "| candidate | load s | s/task | USD/task | USD total |", "| --- | --- | --- | --- | --- |"]
    for k, e in C.items():
        L.append(f"| {e['label']} | {e['load_s'] if e['load_s'] is not None else '-'} | {e['s_per_task']:.1f} | {e['usd_per_task']:.4f} | {e['usd_total']:.3f} |")
    L += ["", f"Paid total for this task: Haiku USD {res.get('haiku_paid_usd', 0.0):.3f} for {len(bj_load('haiku'))} calls (hard stop {SPEND_CAP_USD:.0f}; slot A spent separately, well inside the shared 6 USD stop). "
          "The two Haiku rows share calls where the two top-30 sets overlap, so their USD totals do not add up to this figure. Gemma and the cross-encoders cost nothing.", "",
          "s/task is scoring the task's top-100 pool (cross-encoders; the first stage is free here, its embedding time is in the slot B report) or, for LLM rows, the "
          "sum of call walls divided by the parallelism. GPU is shared with another tenant, so wall is indicative.", ""]
    L += ["## Figure of merit (mean of Deep MRR and Wide nDCG@50)", "", "| candidate | merit |", "| --- | --- |"]
    L += [f"| {e['label']} | {e['fom']:.3f} |" for e in C.values() if e.get("fom") is not None]
    L.append("")
    if res.get("pick"):
        L += ["## Pick", "", "Rule fixed before results were read: figure of merit = mean of Deep MRR and Wide nDCG@50; best wins, anything within 0.02 is a contender, "
              "and the cheaper (USD/task) then faster (s/task) contender wins. Only candidates that cover every gold task are eligible.", "",
              f"**{C[res['pick']]['label']}**; contenders: " + ", ".join(C[c]["label"] for c in res["pick_contenders"]) + "."]
    first = C.get("first", {}).get("fom")
    if first is not None:
        better = [e["label"] for k, e in C.items() if k != "first" and e.get("fom") is not None and e["fom"] > first]
        L += ["", "Against the no-rerank first stage (merit %.3f): %s" % (first, ("only " + ", ".join(better) + " score a higher merit.") if better else
              "no candidate scores a higher merit, so none of these rerankers improves on the Nemotron-3.5-Embed-8B order on this dataset. The pick is the best of the rerank-stage candidates only.")]
    L += ["", "## Not run", ""] + [f"- {v}" for v in res["not_run"].values()]
    L += ["", "## Scoring notes", "",
          "- OpenScholar: sentence-transformers CrossEncoder, fp16, 512 tokens, 'title. abstract' (mechanisms/rerank.py as shipped).",
          "- Qwen3-Reranker-4B: sentence-transformers CrossEncoder with the model's own chat template and yes/no LogitScore, default instruction, bf16, 1024 tokens.",
          "- Nemotron-3.5-Rerank-8B: sentence-transformers CrossEncoder (transformers 5.x shadow install on PYTHONPATH outside the repo), bf16, 1024 tokens.",
          "- core-reranker-8b: its card documents only the embedding sibling, so scoring follows its parent Qwen3-VL-Reranker: yes/no logit difference at the last token "
          "of the Qwen3-Reranker system/Instruct/Query/Document template, instruction 'Retrieve text relevant to the user's query.', text only, bf16, 1536 tokens. No think block is appended.",
          "- Gemma 4 26B-A4B UD-Q4_K_M via llama-server (llama.cpp 5c28615b), --cache-ram 0, thinking off per request."]
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("firststage")
    r = sub.add_parser("rerank")
    r.add_argument("model", choices=list(RERANKERS))
    r.add_argument("--limit", type=int)
    l = sub.add_parser("llm")
    l.add_argument("cand", choices=list(LLMS))
    l.add_argument("--par", type=int, default=4)
    l.add_argument("--limit", type=int)
    l.add_argument("--est", type=float, default=0.005)
    sub.add_parser("score")
    a = ap.parse_args()
    if a.cmd == "firststage":
        first_stage()
    elif a.cmd == "rerank":
        rerank_model(a.model, a.limit)
    elif a.cmd == "llm":
        print(json.dumps(llm_run(a.cand, a.par, a.limit, a.est)))
    else:
        res = score_all()
        RESULTS.mkdir(exist_ok=True)
        (RESULTS / "bakeoff_rerank.json").write_text(json.dumps(res, indent=1) + "\n")
        (RESULTS / "bakeoff_rerank.md").write_text(render_md(res))
        print(render_md(res))


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    main()
