#!/usr/bin/env python3
"""Q4-T21-BAKEOFF-EMBED: rank each bake-off task pool by cosine(question, title+abstract) with each candidate embedder.

  python bakeoff_embed.py embed <model-key>   embed one model's pools (one model on the GPU), cache to data/bakeoff/emb_cache/
  python bakeoff_embed.py score               score every cached model -> results/bakeoff_embed.{json,md}

Gold (labels.json / tasks.jsonl) is read only by the scorer; the embed stage reads pools.json (gold-free) only.
Documents are "title\n\nabstract" (title alone when there is no abstract), identical for every model; each model gets
its documented query / document prompt (sentence-transformers config prompts, or the nomic model card prefixes).
"""
from __future__ import annotations

import argparse
import gc
import json
import math
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "bakeoff"
CACHE = DATA / "emb_cache"
RESULTS = ROOT / "results"
SEED = 20261207
N_BOOT = 10000
INSTRUCT = "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"

# key -> (hf id, query prompt, document prompt, ST trust_remote_code). Prompts from each model's own
# config_sentence_transformers.json (Qwen3, Diver, Nemotron) or its model card (nomic: search_query / search_document).
MODELS: dict[str, dict[str, Any]] = {
    "nomic": {"hf": "nomic-ai/nomic-embed-text-v1.5", "query": "search_query: ", "doc": "search_document: ", "trust": True},
    "qwen3-8b": {"hf": "Qwen/Qwen3-Embedding-8B", "query": INSTRUCT, "doc": "", "trust": False},
    "nemotron-8b": {"hf": "nvidia/Nemotron-3.5-Embed-8B-BF16", "query": "query: ", "doc": "passage: ", "trust": False},
    "diver-4b": {"hf": "AQ-MedAI/Diver-Retriever-4B-1020", "query": INSTRUCT, "doc": "", "trust": False},
}
DEEP_METRICS = ("mrr", "recall@1", "recall@10")
WIDE_METRICS = ("recall@10", "recall@50", "ndcg@50")


def doc_text(p: dict[str, Any]) -> str:
    t, a = (p.get("title") or "").strip(), (p.get("abstract") or "").strip()
    return f"{t}\n\n{a}" if a else t


# --- pure metrics ---------------------------------------------------------------------------------
def rank_order(scores: Sequence[float]) -> list[int]:
    """Indices best-first; ties keep pool order."""
    return sorted(range(len(scores)), key=lambda i: (-scores[i], i))


def ranks_of(order: Sequence[int], gold_idx: set[int]) -> list[int]:
    """1-based ranks of the gold papers."""
    return sorted(r + 1 for r, i in enumerate(order) if i in gold_idx)


def deep_metrics(order: Sequence[int], gold_idx: set[int]) -> dict[str, float]:
    best = ranks_of(order, gold_idx)[0]
    return {"mrr": 1.0 / best, "recall@1": float(best <= 1), "recall@10": float(best <= 10)}


def wide_metrics(order: Sequence[int], gold_idx: set[int]) -> dict[str, float]:
    rs = ranks_of(order, gold_idx)
    n = len(rs)
    dcg = sum(1.0 / math.log2(r + 1) for r in rs if r <= 50)
    idcg = sum(1.0 / math.log2(i + 2) for i in range(min(n, 50)))
    return {"recall@10": sum(r <= 10 for r in rs) / n, "recall@50": sum(r <= 50 for r in rs) / n,
            "ndcg@50": dcg / idcg}


def bootstrap_ci(values: Sequence[float], other: Sequence[float] | None = None, n: int = N_BOOT, seed: int = SEED,
                 level: float = 0.90) -> tuple[float, float, float]:
    """(mean, lo, hi) of the task mean under resampling tasks; with other, the paired difference values - other."""
    import numpy as np
    v = np.asarray(values, dtype=float)
    if other is not None:
        v = v - np.asarray(other, dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(v), size=(n, len(v)))
    means = v[idx].mean(axis=1)
    a = (1 - level) / 2
    return float(v.mean()), float(np.quantile(means, a)), float(np.quantile(means, 1 - a))


# --- embed stage ----------------------------------------------------------------------------------
def gpu_free_mib() -> int:
    r = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"], capture_output=True, text=True)
    return int(r.stdout.strip().splitlines()[0])


def embed_model(key: str, batch: int = 4) -> None:
    import numpy as np
    import torch
    from sentence_transformers import SentenceTransformer

    spec = MODELS[key]
    CACHE.mkdir(parents=True, exist_ok=True)
    meta_path = CACHE / f"{key}.meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {"tasks": {}}
    pools = json.loads((DATA / "pools.json").read_text())["tasks"]
    todo = [t for t in pools if t not in meta["tasks"]]
    if not todo:
        print(f"{key}: all cached"); return
    free = gpu_free_mib()
    print(f"{key}: GPU free {free} MiB before load", flush=True)
    if free < 6000:
        sys.exit(f"only {free} MiB free on the GPU; not loading {key}")
    t0 = time.time()
    model = SentenceTransformer(spec["hf"], device="cuda", trust_remote_code=spec["trust"],
                                model_kwargs={"torch_dtype": torch.bfloat16 if key != "nomic" else torch.float16})
    model.max_seq_length = 1024  # abstracts are clipped to 1200 chars, so nothing truncates
    meta["load_s"] = round(time.time() - t0, 1)
    print(f"{key}: loaded in {meta['load_s']}s, GPU free {gpu_free_mib()} MiB", flush=True)
    for tid in todo:
        task = pools[tid]
        t1 = time.time()
        q = model.encode([task["question"]], prompt=spec["query"], normalize_embeddings=True, convert_to_numpy=True)
        texts = [spec["doc"] + doc_text(p) for p in task["papers"]]
        d = model.encode(texts, batch_size=batch, normalize_embeddings=True, convert_to_numpy=True)
        np.save(CACHE / f"{key}.{tid}.npy", np.concatenate([q, d]).astype(np.float16))
        meta["tasks"][tid] = {"n": len(texts), "s": round(time.time() - t1, 1)}
        meta_path.write_text(json.dumps(meta))
        print(f"{key} {tid}: {len(texts)} docs in {meta['tasks'][tid]['s']}s", flush=True)
        torch.cuda.empty_cache()
    del model
    gc.collect()
    torch.cuda.empty_cache()


# --- score stage ----------------------------------------------------------------------------------
def gold_indices(task: dict[str, Any], golds: list[dict[str, str]], papers: list[dict[str, Any]]) -> set[int]:
    """Pool papers matching a gold by arXiv id OR normalised title (the scorer's papers_match)."""
    import eval_submission as ev
    out = set()
    for i, p in enumerate(papers):
        c = ev.canonicalize_paper({k: p.get(k) for k in ("title", "arxiv_id")})
        if any(ev.papers_match(g, c) for g in golds):
            out.add(i)
    return out


def score_all() -> dict[str, Any]:
    import numpy as np
    import eval_submission as ev
    pools = json.loads((DATA / "pools.json").read_text())["tasks"]
    labels = json.loads((DATA / "labels.json").read_text())["tasks"]
    tasks = {json.loads(l)["task_id"]: json.loads(l) for l in (ROOT / "tasks.jsonl").read_text().splitlines() if l.strip()}
    gold: dict[str, set[int]] = {}
    for tid, pool in pools.items():
        lab = labels[tid]
        if lab["is_none"]:
            continue
        _, golds = ev.extract_gt_papers(tasks[tid])
        gold[tid] = gold_indices(tasks[tid], golds, pool["papers"])
        by_cid = {i for i, p in enumerate(pool["papers"]) if p["cid"] in set(lab["gold_cids"])}
        assert gold[tid] == by_cid and gold[tid], (tid, gold[tid], by_cid)
    keys = [k for k in MODELS if (CACHE / f"{k}.meta.json").exists()]
    per: dict[str, dict[str, dict[str, Any]]] = {}
    for k in keys:
        meta = json.loads((CACHE / f"{k}.meta.json").read_text())
        per[k] = {}
        for tid, pool in pools.items():
            if tid not in gold:
                continue
            m = np.load(CACHE / f"{k}.{tid}.npy").astype(np.float32)
            scores = (m[1:] @ m[0]).tolist()
            order = rank_order(scores)
            fn = deep_metrics if pool["type"] == "deep" else wide_metrics
            per[k][tid] = fn(order, gold[tid])
        per[k]["_wall_s"] = {"load_s": meta.get("load_s"), "embed_s": round(sum(v["s"] for v in meta["tasks"].values()), 1)}
    out: dict[str, Any] = {"benchmark_id": "autoresearch-bench-s42", "seed": SEED, "n_boot": N_BOOT, "ci_level": 0.90,
                           "excluded_is_none": sorted(t for t, l in labels.items() if l["is_none"]),
                           "tasks": {"deep": [t for t in gold if t.startswith("arb-deep")],
                                     "wide": [t for t in gold if t.startswith("arb-wide")]},
                           "gold_in_pool": {t: len(g) for t, g in gold.items()}, "models": {}}
    for k in keys:
        res: dict[str, Any] = {"hf": MODELS[k]["hf"], "query_prompt": MODELS[k]["query"], "doc_prompt": MODELS[k]["doc"],
                               "wall": per[k]["_wall_s"], "deep": {}, "wide": {}}
        for kind, mets in (("deep", DEEP_METRICS), ("wide", WIDE_METRICS)):
            tids = out["tasks"][kind]
            for met in mets:
                v = [per[k][t][met] for t in tids]
                mean, lo, hi = bootstrap_ci(v)
                e = {"mean": mean, "ci90": [lo, hi]}
                if k != "nomic" and "nomic" in keys:
                    d, dlo, dhi = bootstrap_ci(v, [per["nomic"][t][met] for t in tids])
                    e["diff_vs_nomic"] = {"mean": d, "ci90": [dlo, dhi], "real": bool(dlo > 0 or dhi < 0)}
                res[kind][met] = e
        res["per_task"] = {t: per[k][t] for t in per[k] if not t.startswith("_")}
        out["models"][k] = res
    return out


def render_md(out: dict[str, Any]) -> str:
    L = ["# Bake-off: embedder slot (Q4-T21-BAKEOFF-EMBED)", "",
         "Each task pool ranked by cosine(question, title+abstract). Dataset: bakeoff-v1 (Q4-T19). "
         f"Bootstrap over tasks, {out['n_boot']} resamples, seed {out['seed']}, CI90. "
         "Diff columns are paired against nomic (CI excluding 0 is marked **real**). Gold read only by the scorer.", "",
         f"- Deep: {len(out['tasks']['deep'])} tasks; {', '.join(out['excluded_is_none'])} are is_none (no gold), excluded from Deep metrics.",
         f"- Wide: {len(out['tasks']['wide'])} tasks. Gold matched to pool papers by arXiv id or normalised title.",
         "- Papers with no abstract are embedded on title alone, for every model.", ""]
    def cell(e: dict[str, Any]) -> str:
        s = f"{e['mean']:.3f} [{e['ci90'][0]:.3f}, {e['ci90'][1]:.3f}]"
        return s
    def dcell(e: dict[str, Any]) -> str:
        d = e.get("diff_vs_nomic")
        if not d:
            return "-"
        return f"{d['mean']:+.3f} [{d['ci90'][0]:+.3f}, {d['ci90'][1]:+.3f}]" + (" **real**" if d["real"] else "")
    for kind, mets in (("deep", DEEP_METRICS), ("wide", WIDE_METRICS)):
        L += [f"## {kind.capitalize()}", ""]
        L += ["| model | " + " | ".join(mets) + " |", "| --- |" + " --- |" * len(mets)]
        for k, r in out["models"].items():
            L.append(f"| {k} | " + " | ".join(cell(r[kind][m]) for m in mets) + " |")
        L += ["", f"Paired difference vs nomic ({kind}):", "",
              "| model | " + " | ".join(mets) + " |", "| --- |" + " --- |" * len(mets)]
        for k, r in out["models"].items():
            if k != "nomic":
                L.append(f"| {k} | " + " | ".join(dcell(r[kind][m]) for m in mets) + " |")
        L.append("")
    L += ["## Wall time", "", "| model | load s | embed s (40 pools) |", "| --- | --- | --- |"]
    for k, r in out["models"].items():
        L.append(f"| {k} | {r['wall']['load_s']} | {r['wall']['embed_s']} |")
    L += ["", "Wall-time caveats: embed s is the sum of per-pool times across runs. qwen3-8b hit a CUDA OOM at batch 16 beside the "
          "other tenant and was resumed at batch 4 (pools already cached kept); nemotron-8b needs transformers 5.x "
          "(ministral3), run with a shadow install on PYTHONPATH outside the repo. Max sequence length is 1024 tokens "
          "for every model. nomic ran fp16, the others bf16.", "", "## Prompts", ""]
    for k, r in out["models"].items():
        L.append(f"- {k} ({r['hf']}): query `{r['query_prompt']!r}`, document `{r['doc_prompt']!r}`")
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["embed", "score"])
    ap.add_argument("model", nargs="?")
    a = ap.parse_args()
    if a.cmd == "embed":
        embed_model(a.model)
    else:
        sys.path.insert(0, str(ROOT))
        out = score_all()
        RESULTS.mkdir(exist_ok=True)
        (RESULTS / "bakeoff_embed.json").write_text(json.dumps(out, indent=1) + "\n")
        (RESULTS / "bakeoff_embed.md").write_text(render_md(out))
        print(render_md(out))


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    main()
