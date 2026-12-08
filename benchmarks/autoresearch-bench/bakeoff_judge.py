"""Bake-off judge slot (Q4-T20-BAKEOFF-JUDGE): score every Deep judge-set chunk 0-10 with the unchanged PaperQA2 RCS prompt.

Each judge sees the identical prompt per chunk (paperqa's summary_prompt, citation as fulltext_rag builds it). Score
parsing is paperqa.utils.extract_score; out-of-range scores are clamped to 0-10 and counted; unparseable replies score 0
and are counted as parse failures. Paper score = max chunk score. Gold ids (labels.json) are read only by score().

  python bakeoff_judge.py run --cand qwen35-9b          # local llama-server on :8095 (started by the caller)
  python bakeoff_judge.py run --cand haiku --limit 5    # smoke
  python bakeoff_judge.py report                        # results/bakeoff_judge.{json,md}
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Sequence

HERE = Path(__file__).resolve().parent
DATA = HERE / "data" / "bakeoff"
RES = HERE / "results"
RAW = RES / "bakeoff_judge_raw"
SEED = 20261207
N_BOOT = 10000
BASELINE = "qwen35-9b"
SPEND_CAP_USD = 6.0
SUMMARY_LENGTH = "about 100 words"
LLAMA_URL = "http://127.0.0.1:8095/v1/chat/completions"

CANDS: dict[str, dict[str, Any]] = {
    "qwen35-9b": {"label": "Qwen3.5-9B Q4_K_XL (current)", "kind": "llama", "paid": False,
                  "gguf": "models--unsloth--qwen3.5-9b-gguf", "file": "Qwen3.5-9B-UD-Q4_K_XL.gguf"},
    "qwen38-27b": {"label": "Qwen3.8-27B UD-Q4_K_M", "kind": "llama", "paid": False,
                   "gguf": "models--unsloth--Qwen3.8-27B-GGUF", "file": "Qwen3.8-27B-UD-Q4_K_M.gguf"},
    "gemma4-26b": {"label": "Gemma 4 26B-A4B UD-Q4_K_M", "kind": "llama", "paid": False,
                   "gguf": "models--unsloth--gemma-4-26B-A4B-it-GGUF", "file": "gemma-4-26B-A4B-it-UD-Q4_K_M.gguf"},
    "haiku": {"label": "Claude Haiku 5.5 (claude -p)", "kind": "claude", "paid": True, "model": "claude-haiku-5-5"},
    "luna": {"label": "GPT-6-Luna (codex exec)", "kind": "codex", "paid": True, "model": "gpt-6-luna"},
}
NOT_RUN = {
    "luna": "GPT-6-Luna (newest codex accepts: gpt-6-luna; telemetry [otel] enabled, collector listening on 127.0.0.1:14320): the "
            "one-call smoke failed with 'You have hit your usage limit ... try again at Dec 30th, 2026'. No Luna call was scored; "
            "paid spend 0 for Luna. Luna stays out of this bake-off.",
}
PICK_TOLERANCE = 0.02
# codex exec reports tokens, not dollars. Assumed list prices (USD per 1M tokens), used only for the spend stop and the
# $ column; the real invoice is not visible here. Deliberately on the high side.
LUNA_USD_PER_M = {"input": 2.5, "cached": 0.25, "output": 15.0}


# --- prompt and parsing ------------------------------------------------------------------------------
def build_prompt(chunk_name: str, arxiv_id: str, text: str, question: str) -> str:
    from paperqa.prompts import summary_prompt
    citation = f"{chunk_name}: arXiv:{arxiv_id}"
    return summary_prompt.format(citation=citation, text=text, question=question, summary_length=SUMMARY_LENGTH)


def parse_score(reply: str) -> tuple[int | None, bool]:
    """(score clamped to 0-10 or None on parse failure, was_clamped) using PaperQA2's own extract_score."""
    from paperqa.utils import extract_score
    try:
        raw = int(extract_score(reply or ""))
    except (ValueError, TypeError):
        return None, False
    if raw < 0:
        return 0, True
    if raw > 10:
        return 10, True
    return raw, False


def chunk_items(data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for tid, t in data["tasks"].items():
        for p in t["papers"]:
            for c in p["chunks"]:
                out.append({"key": f"{tid}|{p['cid']}|{c['rank']}", "task": tid, "cid": p["cid"], "question": t["question"],
                            "arxiv_id": p.get("arxiv_id") or "", "chunk": c["chunk"], "text": c["text"]})
    return out


# --- spend stop --------------------------------------------------------------------------------------
class Spend:
    """Thread-safe paid-spend ledger. allow() is checked before every paid call: measured + in-flight estimates + this call's
    estimate must stay under the cap."""

    def __init__(self, cap: float = SPEND_CAP_USD, prior: float = 0.0):
        self.cap, self.measured, self.inflight, self.lock = cap, prior, 0.0, threading.Lock()

    def reserve(self, est: float) -> bool:
        with self.lock:
            if self.measured + self.inflight + est > self.cap:
                return False
            self.inflight += est
            return True

    def settle(self, est: float, actual: float) -> None:
        with self.lock:
            self.inflight -= est
            self.measured += actual


# --- backends ----------------------------------------------------------------------------------------
def call_llama(prompt: str, timeout: float = 600) -> dict[str, Any]:
    body = {"messages": [{"role": "user", "content": prompt}], "temperature": 0.0, "max_tokens": 700,
            "chat_template_kwargs": {"enable_thinking": False}}
    req = urllib.request.Request(LLAMA_URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        j = json.load(r)
    m = j["choices"][0]["message"]
    return {"reply": m.get("content") or "", "reasoning": bool(m.get("reasoning_content")), "cost": 0.0,
            "tokens": j.get("usage", {})}


def _agent_env(arm: str) -> dict[str, str]:
    sys.path.insert(0, str(HERE.parent.parent / "lib"))
    import agent_cli
    return agent_cli.agent_env(tags={"bench": "bakeoff", "arm": arm})


def call_claude(prompt: str, model: str, env: dict[str, str], cwd: str, timeout: float = 300) -> dict[str, Any]:
    cmd = ["claude", "-p", "--model", model, "--output-format", "json", "--tools", "", "--strict-mcp-config",
           "--setting-sources", "project", "--disable-slash-commands", "--no-session-persistence"]
    p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, env=env, cwd=cwd, timeout=timeout)
    j = json.loads(p.stdout)
    if isinstance(j, list):  # this claude version emits the stream as one JSON array; the result event is last
        j = next(e for e in reversed(j) if isinstance(e, dict) and e.get("type") == "result")
    return {"reply": j.get("result") or "", "cost": float(j.get("total_cost_usd") or 0.0), "tokens": j.get("usage", {}),
            "is_error": bool(j.get("is_error"))}


def call_codex(prompt: str, model: str, cwd: str, effort: str, timeout: float = 300) -> dict[str, Any]:
    cmd = ["codex", "exec", "-m", model, "-c", f'model_reasoning_effort="{effort}"', "--json", "--ephemeral",
           "--skip-git-repo-check", "-s", "read-only", "-C", cwd, "-"]
    p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout)
    reply, usage = "", {}
    for line in p.stdout.splitlines():
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        it = ev.get("item") or {}
        if ev.get("type") == "item.completed" and it.get("type") == "agent_message":
            reply = it.get("text") or reply
        if ev.get("type") == "turn.completed":
            usage = ev.get("usage") or usage
    return {"reply": reply, "tokens": usage, "cost": codex_cost(usage)}


def codex_cost(u: dict[str, Any]) -> float:
    inp, cached, out = int(u.get("input_tokens") or 0), int(u.get("cached_input_tokens") or 0), int(u.get("output_tokens") or 0)
    r = LUNA_USD_PER_M
    return ((inp - cached) * r["input"] + cached * r["cached"] + out * r["output"]) / 1e6


# --- run ---------------------------------------------------------------------------------------------
def load_done(path: Path) -> dict[str, dict[str, Any]]:
    done: dict[str, dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                done[r["key"]] = r
    return done


def run(cand: str, limit: int | None, par: int, est: float, effort: str) -> dict[str, Any]:
    spec = CANDS[cand]
    data = json.load(open(DATA / "judge_chunks.json"))
    items = chunk_items(data)
    if limit:
        items = items[:: max(1, len(items) // limit)][:limit]
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / f"{cand}{'.smoke' if limit else ''}.jsonl"
    done = load_done(path)
    todo = [i for i in items if i["key"] not in done]
    prior = sum(r.get("cost", 0.0) for f in RAW.glob("*.jsonl") if CANDS.get(f.name.split(".")[0], {}).get("paid") for r in load_done(f).values())
    spend = Spend(prior=prior)
    cwd = tempfile.mkdtemp(prefix="bakeoff-judge-")
    env = _agent_env("haiku") if spec["kind"] == "claude" else None
    wlock, stopped = threading.Lock(), threading.Event()

    def one(it: dict[str, Any]) -> None:
        if stopped.is_set():
            return
        prompt = build_prompt(it["chunk"], it["arxiv_id"], it["text"], it["question"])
        if spec["paid"] and not spend.reserve(est):
            stopped.set()
            return
        t0 = time.time()
        try:
            if spec["kind"] == "llama":
                out = call_llama(prompt)
            elif spec["kind"] == "claude":
                out = call_claude(prompt, spec["model"], env, cwd)
            else:
                out = call_codex(prompt, spec["model"], cwd, effort)
            err = None
        except Exception as exc:  # a failed call is a parse failure, counted
            out, err = {"reply": "", "cost": 0.0, "tokens": {}}, repr(exc)[:200]
        if spec["paid"]:
            spend.settle(est, out["cost"])
        score, clamped = parse_score(out["reply"])
        rec = {"key": it["key"], "score": score, "clamped": clamped, "wall_s": round(time.time() - t0, 3), "cost": out["cost"],
               "tokens": out["tokens"], "error": err, "reply_tail": out["reply"][-160:], "reasoning": out.get("reasoning", False)}
        with wlock, open(path, "a") as fh:
            fh.write(json.dumps(rec) + "\n")

    t0 = time.time()
    with cf.ThreadPoolExecutor(par) as ex:
        list(ex.map(one, todo))
    wall = time.time() - t0
    meta_path = RAW / f"{cand}{'.smoke' if limit else ''}.meta.json"
    meta = json.load(open(meta_path)) if meta_path.exists() else {"wall_s": 0.0}
    meta.update({"wall_s": meta["wall_s"] + wall, "parallel": par, "spend_stopped": stopped.is_set(), "effort": effort if spec["kind"] == "codex" else None})
    json.dump(meta, open(meta_path, "w"))
    return {"cand": cand, "launched": len(todo), "total_done": len(load_done(path)), "wall_s": round(wall, 1),
            "spend_measured": round(spend.measured, 4), "stopped": stopped.is_set()}


# --- scoring (the only reader of gold) ---------------------------------------------------------------
def auroc(gold: float, negs: Sequence[float]) -> float:
    """Gold vs distractors; ties count half."""
    return sum(1.0 if gold > n else 0.5 if gold == n else 0.0 for n in negs) / len(negs)


def first_credit(gold: float, negs: Sequence[float]) -> float:
    """1 when gold is strictly highest; a k-way tie for top shares credit 1/k (random tiebreak expectation)."""
    if any(n > gold for n in negs):
        return 0.0
    return 1.0 / (1 + sum(n == gold for n in negs))


def bootstrap_ci(values: Sequence[float], other: Sequence[float] | None = None, n: int = N_BOOT, seed: int = SEED,
                 level: float = 0.90) -> tuple[float, float, float]:
    import numpy as np
    v = np.asarray(values, dtype=float)
    if other is not None:
        v = v - np.asarray(other, dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(v), size=(n, len(v)))
    means = v[idx].mean(axis=1)
    a = (1 - level) / 2
    return float(v.mean()), float(np.quantile(means, a)), float(np.quantile(means, 1 - a))


def paper_scores(recs: dict[str, dict[str, Any]]) -> dict[tuple[str, str], int]:
    """Paper score = max chunk score; unparsed chunks count 0."""
    out: dict[tuple[str, str], int] = {}
    for k, r in recs.items():
        tid, cid, _ = k.split("|")
        out[(tid, cid)] = max(out.get((tid, cid), 0), r["score"] or 0)
    return out


def score_cand(recs: dict[str, dict[str, Any]], labels: dict[str, Any], wall_s: float) -> dict[str, Any]:
    ps = paper_scores(recs)
    tasks, au, fr = [], [], []
    for tid, t in labels["tasks"].items():
        js = t.get("judge_set")
        if not js or (tid, js["gold_cid"]) not in ps:
            continue
        g = ps[(tid, js["gold_cid"])]
        negs = [ps[(tid, n["cid"])] for n in js["negatives"] if (tid, n["cid"]) in ps]
        tasks.append(tid)
        au.append(auroc(g, negs))
        fr.append(first_credit(g, negs))
    scores = [r["score"] for r in recs.values()]
    n = len(recs)
    ok = [s for s in scores if s is not None]
    return {"n_calls": n, "tasks": tasks, "auroc_by_task": au, "first_by_task": fr,
            "auroc": bootstrap_ci(au), "gold_first": bootstrap_ci(fr),
            "share_not_0_or_1": sum(1 for s in ok if s >= 2) / n if n else 0.0,
            "parse_failures": sum(1 for s in scores if s is None), "clamped": sum(1 for r in recs.values() if r["clamped"]),
            "wall_per_100": wall_s / n * 100 if n else 0.0, "usd_per_100": sum(r["cost"] for r in recs.values()) / n * 100 if n else 0.0,
            "usd_total": sum(r["cost"] for r in recs.values())}


def report() -> dict[str, Any]:
    labels = json.load(open(DATA / "labels.json"))
    out: dict[str, Any] = {"benchmark_id": "autoresearch-bench-s42", "seed": SEED, "n_boot": N_BOOT, "ci_level": 0.90,
                           "luna_price_assumption_usd_per_m": LUNA_USD_PER_M, "candidates": {}}
    base = None
    for cand in CANDS:
        p = RAW / f"{cand}.jsonl"
        if not p.exists():
            continue
        meta = json.load(open(RAW / f"{cand}.meta.json"))
        s = score_cand(load_done(p), labels, meta["wall_s"])
        s["label"], s["parallel"], s["effort"] = CANDS[cand]["label"], meta.get("parallel"), meta.get("effort")
        s["spend_stopped"] = meta.get("spend_stopped", False)
        out["candidates"][cand] = s
        if cand == BASELINE:
            base = s
    if base:
        for cand, s in out["candidates"].items():
            if cand != BASELINE and s["tasks"] == base["tasks"]:
                s["auroc_diff_vs_base"] = bootstrap_ci(s["auroc_by_task"], base["auroc_by_task"])
    if out["candidates"]:
        out["pick"], out["pick_contenders"] = pick(out["candidates"])
    (RES / "bakeoff_judge.json").write_text(json.dumps(out, indent=1))
    (RES / "bakeoff_judge.md").write_text(render_md(out))
    return out


def pick(cands: dict[str, Any]) -> tuple[str, list[str]]:
    """Pre-registered rule: best mean AUROC; any candidate within PICK_TOLERANCE of it is a contender, and the cheapest
    (USD per 100 calls) then fastest (wall per 100) contender wins, so a local model within 0.02 beats Haiku."""
    best = max(s["auroc"][0] for s in cands.values())
    within = [c for c, s in cands.items() if best - s["auroc"][0] <= PICK_TOLERANCE + 1e-12]
    within.sort(key=lambda c: (round(cands[c]["usd_per_100"], 6), cands[c]["wall_per_100"]))
    return within[0], within


def _f(t: Sequence[float]) -> str:
    return f"{t[0]:.3f} [{t[1]:.3f}, {t[2]:.3f}]"


def render_md(out: dict[str, Any]) -> str:
    L = ["# Bake-off: judge slot (Q4-T20-BAKEOFF-JUDGE)", "",
         "Every Deep judge-set chunk (18 tasks x 5 papers x top-10 chunks) scored 0-10 with the unchanged PaperQA2 RCS prompt "
         "(`paperqa.prompts.summary_prompt`, score by `paperqa.utils.extract_score`). Paper score = max chunk score. Scores are "
         f"clamped to 0-10 (clamps counted); an unparseable or failed call scores 0 and is counted as a parse failure. Bootstrap over "
         f"tasks, {out['n_boot']} resamples, seed {out['seed']}, CI90. Gold read only by the scorer. Not recorded in Theorycraft.", "",
         "- AUROC: gold paper vs its 4 hard negatives per task (ties half), mean over tasks.",
         "- Gold first: gold strictly top; a k-way top tie shares 1/k.",
         "- Wall is per 100 calls at the listed parallelism (the local candidates are GPU-shared, so wall is indicative).",
         f"- Luna USD is an estimate: codex reports tokens, not dollars; assumed list prices {out['luna_price_assumption_usd_per_m']} USD per 1M tokens. Haiku USD is measured (claude total_cost_usd).", "",
         "| candidate | AUROC | gold first | not 0/1 | parse fail | clamped | wall/100 | USD/100 |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for c, s in out["candidates"].items():
        L.append(f"| {s['label']} | {_f(s['auroc'])} | {_f(s['gold_first'])} | {s['share_not_0_or_1']:.1%} | {s['parse_failures']} / {s['n_calls']} | "
                 f"{s['clamped']} | {s['wall_per_100']:.0f} s (x{s['parallel']}) | {s['usd_per_100']:.2f} |")
    L += ["", "Paired AUROC difference vs Qwen3.5-9B (CI excluding 0 is marked **real**):", "", "| candidate | diff AUROC |", "| --- | --- |"]
    for c, s in out["candidates"].items():
        d = s.get("auroc_diff_vs_base")
        if d:
            L.append(f"| {s['label']} | {d[0]:+.3f} [{d[1]:+.3f}, {d[2]:+.3f}]{' **real**' if d[1] > 0 or d[2] < 0 else ''} |")
    if out.get("pick"):
        L += ["", f"## Pick (pre-registered: best AUROC; within {PICK_TOLERANCE} of best, take the cheaper then faster)", "",
              f"**{out['candidates'][out['pick']]['label']}**; contenders within {PICK_TOLERANCE} of the best AUROC: "
              + ", ".join(out["candidates"][c]["label"] for c in out["pick_contenders"]) + "."]
    L += ["", "## Not run", ""] + [f"- {NOT_RUN[c]}" for c in CANDS if c not in out["candidates"]]
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--cand", required=True, choices=list(CANDS))
    r.add_argument("--limit", type=int)
    r.add_argument("--par", type=int, default=4)
    r.add_argument("--est", type=float, default=0.01, help="per-call USD estimate for the spend stop")
    r.add_argument("--effort", default="low", help="codex reasoning effort")
    sub.add_parser("report")
    a = ap.parse_args()
    print(json.dumps(run(a.cand, a.limit, a.par, a.est, a.effort) if a.cmd == "run" else {k: v for k, v in report().items() if k != "candidates"}))


if __name__ == "__main__":
    main()
