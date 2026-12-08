#!/usr/bin/env python3
"""Q4-T26 tool canary: pre-flight validity check of the four Luna tools before any agent run.

Harness side only. For every non-none Deep task, build a candidate set (the gold paper + 11 distractors) and run each
tool exactly as an agent would (python3 lit_search.py <tool> in a real workspace, same code path, same env), then
measure whether the gold surfaces. Gold is read here, never written to a workspace or shown to a tool as gold.

  python3 tool_canary.py --build-sets            # write data/tool_canary_sets.json (no spend)
  python3 tool_canary.py --run [--tasks a,b] [--max-usd 4] [--workers 2]
  python3 tool_canary.py --report                # results/tool_canary.{json,md} from the saved per-call records

Gates (fixed before results; never tuned on these tasks):
  rerank       gold in the printed output for >= 90% of tasks
  fulltext-rag gold judged in 100% of tasks where its PDF fetched; gold >= best distractor in >= 60% of those tasks,
               where a tie counts only above 0 (a 0-vs-0 tie, or a gold 0 with no scored distractor, is NOT a pass;
               Q4SR3-01). Reported: the share of tasks where the gold got the no_support (partial read) line.
  snowball     (Q4SR3-02, added 2026-12-08 before any run of it) gold scored by the model in >= 90% of the tasks where
               the gold is in the snowball pool; the gold's rank in the FULL pool (scored or not) and pool membership are
               recorded from the trace, not only its rank within the printed 25
  all tools    no call longer than the Bash timeout (600 s)
snowball / cocite-ppr reachability (gold in printed output, rank in the printed list and in the full pool) is reported.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
TASKS = ROOT / "tasks.jsonl"
POOLS = ROOT / "data" / "bakeoff" / "pools.json"
LABELS = ROOT / "data" / "bakeoff" / "labels.json"
SETS = ROOT / "data" / "tool_canary_sets.json"
RECORDS = ROOT / "data" / "tool_canary_calls"
RESULTS = ROOT / "results"
WORK = Path("/tmp/emcp-tool-canary")
VENV_PY = ROOT / ".venv" / "bin" / "python"

SEED = 26
N_DISTRACT = 11
EXTRA_POOL = 100          # rerank pool = the 12 + up to this many other pool papers (agent pools were 94-168)
HARD_TOP = 60             # fill distractors from the 60 pool papers lexically closest to the question
BASH_TIMEOUT_S = 600
SLOW_S = 120
USD_CAP = 4.0
TOOLS = ("rerank", "fulltext-rag", "snowball", "cocite-ppr")
GRAPH_TASKS_N = 6         # snowball / cocite-ppr run on 6 tasks: random.Random(SEED).sample(sorted task ids, 6), fixed before the run
GRAPH_TOOLS = ("snowball", "cocite-ppr")
GATES = {"rerank_gold_shown": 0.90, "fulltext_gold_judged": 1.00, "fulltext_gold_ge_best": 0.60,
         "snowball_gold_scored_in_pool": 0.90}


def gold_ge_best(gold_score: float | None, best_other: float | None) -> bool:
    """Gold scored at least as high as the best wrong paper, where a tie counts only above 0: a 0-vs-0 tie (or a gold
    0 with no scored distractor) is no evidence the tool can tell the gold apart (Q4SR3-01)."""
    if gold_score is None or gold_score <= 0:
        return False
    return best_other is None or gold_score >= best_other


def graph_pool_stats(res: dict[str, Any], gold_ids: list[str]) -> dict[str, Any]:
    """Where the gold sits in a graph tool's FULL pool (trace ranked_ids), scored by the model or not (Q4SR3-02).
    Old traces without ranked_ids give None everywhere (not measured)."""
    ids = res.get("ranked_ids")
    if ids is None:
        return {"gold_in_pool": None, "gold_rank_full": None, "gold_scored": None, "pool_size": None, "pool_unscored": None}
    gset = {g for g in gold_ids if g}
    rank = next((k for k, i in enumerate(ids, 1) if i in gset), None)
    unj = set(res.get("unjudged_ids") or [])
    return {"gold_in_pool": rank is not None, "gold_rank_full": rank,
            "gold_scored": (not bool(gset & unj)) if rank is not None else None,
            "pool_size": len(ids), "pool_unscored": len(unj)}

_WORD = re.compile(r"[a-z0-9][a-z0-9\-]+")


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def overlap(q: str, text: str) -> float:
    qs = set(_WORD.findall(q.lower()))
    return len(qs & set(_WORD.findall((text or "").lower()))) / (len(qs) or 1)


def aid_of(p: dict[str, Any]) -> str:
    m = re.match(r"(\d{4}\.\d{4,5})", str(p.get("arxiv_id") or ""))
    return m.group(1) if m else ""


def fetch_abstracts(ids: list[str]) -> dict[str, str]:
    """arXiv abstracts for ids (harness side; the injected gold rows carry no abstract)."""
    out: dict[str, str] = {}
    for i in range(0, len(ids), 20):
        chunk = ids[i:i + 20]
        url = "http://export.arxiv.org/api/query?max_results=%d&id_list=%s" % (len(chunk), ",".join(chunk))
        for attempt in range(3):
            try:
                body = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "tool-canary/1.0"}),
                                              timeout=60).read().decode("utf-8", "replace")
                break
            except Exception:  # noqa: BLE001
                time.sleep(5 * (attempt + 1))
                body = ""
        for ent in body.split("<entry>")[1:]:
            m = re.search(r"<id>[^<]*?(\d{4}\.\d{4,5})(?:v\d+)?</id>", ent)
            s = re.search(r"<summary>(.*?)</summary>", ent, re.S)
            if m and s:
                out[m.group(1)] = " ".join(s.group(1).split())
        time.sleep(3.2)
    return out


def build_sets() -> dict[str, Any]:
    tasks = [json.loads(l) for l in TASKS.read_text().splitlines() if l.strip()]
    pools = json.loads(POOLS.read_text())["tasks"]
    labels = json.loads(LABELS.read_text())["tasks"]
    deep = [t for t in tasks if t["type"] == "deep" and not t.get("is_none")]
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for t in deep:
        by_cat.setdefault(t["category"], []).append(t)
    out: dict[str, Any] = {}
    need_abs: set[str] = set()
    for t in deep:
        tid, q = t["task_id"], t["question"]
        gold_aid = t["arxiv_id"][0]
        papers = pools[tid]["papers"]
        gold = next(p for p in papers if aid_of(p) == gold_aid)
        rng = random.Random(f"{SEED}:{tid}")
        hard_cids = [n["cid"] for n in (labels[tid].get("judge_set") or {}).get("negatives", [])]
        by_cid = {p["cid"]: p for p in papers}
        chosen: list[dict[str, Any]] = []
        seen = {gold["cid"]}

        def take(p: dict[str, Any]) -> None:
            if p["cid"] not in seen and aid_of(p) and len(chosen) < N_DISTRACT:
                seen.add(p["cid"])
                chosen.append(p)

        for c in hard_cids:                         # 1. the bake-off's hard negatives that have an arXiv id
            if c in by_cid:
                take(by_cid[c])
        cands = [p for p in papers if p["cid"] not in seen and aid_of(p)]
        near = sorted(cands, key=lambda p: (-overlap(q, p["title"] + " " + (p.get("abstract") or "")), p["cid"]))[:HARD_TOP]
        rng.shuffle(near)                           # 2. a seeded sample of the pool papers closest to the question
        for p in near:
            take(p)
        if len(chosen) < N_DISTRACT:                # 3. small pools: arXiv papers of other same-category tasks' pools
            others = [p for o in by_cat[t["category"]] if o["task_id"] != tid for p in pools[o["task_id"]]["papers"]
                      if aid_of(p) and aid_of(p) != gold_aid]
            rng.shuffle(others)
            for p in others:
                take(p)
        if len(chosen) < N_DISTRACT:
            others = [p for o in deep if o["task_id"] != tid for p in pools[o["task_id"]]["papers"]
                      if aid_of(p) and aid_of(p) != gold_aid]
            rng.shuffle(others)
            for p in others:
                take(p)
        cand12 = [gold] + chosen
        rng.shuffle(cand12)
        rest = [p for p in papers if p["cid"] not in seen]
        rng.shuffle(rest)
        pool = cand12 + rest[:EXTRA_POOL]
        rng.shuffle(pool)
        for p in pool:
            if aid_of(p) and not p.get("abstract"):
                need_abs.add(aid_of(p))
        out[tid] = {"question": q, "gold_arxiv": gold_aid, "gold_cid": gold["cid"], "gold_title": gold["title"],
                    "candidates": [{k: p.get(k) for k in ("cid", "title", "abstract", "arxiv_id", "year")} for p in cand12],
                    "pool": [{k: p.get(k) for k in ("cid", "title", "abstract", "arxiv_id", "year")} for p in pool]}
    abstracts = fetch_abstracts(sorted(need_abs))
    for rec in out.values():
        for lst in (rec["candidates"], rec["pool"]):
            for p in lst:
                a = aid_of(p)
                if a and not p.get("abstract") and a in abstracts:
                    p["abstract"] = abstracts[a]
    SETS.write_text(json.dumps({"seed": SEED, "tasks": out}, indent=1, ensure_ascii=False) + "\n")
    return out


# ---------------------------------------------------------------------------------------------- running a tool

def public_env() -> dict[str, str]:
    import os
    env = dict(os.environ)
    if not env.get("OPENALEX_API_KEY"):
        env["OPENALEX_API_KEY"] = subprocess.run(["secret", "get", "example.openalex-api-key"], capture_output=True, text=True).stdout.strip()
    env["LIT_SEARCH_REEXEC"] = "1"      # we already run under the mechanism venv python
    env["Q4_MECH_MODELS"] = "v2"
    env.pop("TESTQ_ACTIVE", None)
    return env


def make_workspace(tid: str, question: str) -> Path:
    ws = WORK / tid
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    (ws / "TASK.json").write_text(json.dumps({"task_id": tid, "type": "deep", "category": "", "question": question}, indent=2) + "\n")
    shutil.copy2(ROOT / "lit_search.py", ws / "lit_search.py")
    shutil.copytree(ROOT / "mechanisms", ws / "mechanisms", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return ws


RERANK_ENTRY = (
    "import json,os,sys\n"
    "sys.path.insert(0,os.getcwd())\n"
    "import mechanisms.rerank as R\n"
    "P=json.load(open(os.environ['CANARY_POOL']))\n"
    "R.candidates_from_log=lambda api,wd:(R.dedupe(P),{'calls_replayed':0,'raw_papers':len(P),'canary_pool':True})\n"
    "import lit_search\n"
    "sys.argv=['lit_search.py','rerank','--candidates-from-log']\n"
    "sys.exit(lit_search.main())\n"
)


def run_call(tool: str, ws: Path, argv: list[str], extra_env: dict[str, str] | None = None) -> dict[str, Any]:
    env = public_env()
    env.update(extra_env or {})
    cmd = [str(VENV_PY), "-c", RERANK_ENTRY] if tool == "rerank" else [str(VENV_PY), "lit_search.py", tool, *argv]
    t0 = time.time()
    timed_out = False
    try:
        p = subprocess.run(cmd, cwd=ws, env=env, capture_output=True, text=True, timeout=BASH_TIMEOUT_S + 60)
        out, err, rc = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired as exc:
        out, err, rc, timed_out = (exc.stdout or b"").decode() if isinstance(exc.stdout, bytes) else (exc.stdout or ""), "timeout", -9, True
    wall = round(time.time() - t0, 1)
    traces = sorted((ws / ".mechanism").glob(f"{tool}-*.json"), key=lambda x: x.stat().st_mtime)
    trace = json.loads(traces[-1].read_text()) if traces else None
    return {"tool": tool, "wall_s": wall, "exit": rc, "timed_out": timed_out, "stdout": out, "stderr_tail": err[-600:],
            "trace": trace}


def in_printed(stdout: str, gold_ids: list[str], gold_title: str) -> bool:
    nt = norm_title(gold_title)
    low = stdout.lower()
    return any(g and g.lower() in low for g in gold_ids) or (len(nt) > 8 and nt in norm_title(stdout))


def printed_rank_rerank(stdout: str, gold_ids: list[str], gold_title: str) -> int | None:
    nt = norm_title(gold_title)
    for line in stdout.splitlines():
        m = re.match(r"\s*(\d+)\. \[", line)
        if m and (any(g and g in line for g in gold_ids) or (nt and nt in norm_title(line))):
            return int(m.group(1))
    return None


def printed_rank_json(trace: dict[str, Any] | None, gold_ids: list[str], gold_title: str) -> int | None:
    nt = norm_title(gold_title)
    for i, r in enumerate(((trace or {}).get("result") or {}).get("ranked") or [], 1):
        if any(g and g in {str(r.get("openalex_id")), str(r.get("arxiv_id"))} for g in gold_ids) or norm_title(str(r.get("title"))) == nt:
            return i
    return None


def rerank_stats(res: dict[str, Any], rec: dict[str, Any]) -> dict[str, Any]:
    """Score spread of one rerank call: the gold's Luna score, how many pool papers scored above 0, the top score."""
    rows = res.get("ranked") or []
    g = next((x for x in rows if x.get("arxiv_id") == rec["gold_arxiv"] or norm_title(x.get("title", "")) == norm_title(rec["gold_title"])), None)
    scores = [float(x["score"]) for x in rows]
    return {"top_tie_fraction": (res.get("counts") or {}).get("top_tie_fraction"), "gold_score": g["score"] if g else None, "n_scored_above_0": sum(1 for s in scores if s > 0),
            "top_score": max(scores) if scores else None, "distinct_scores": len(set(scores))}


def pick_seeds(api: Any, rec: dict[str, Any]) -> dict[str, Any]:
    """2 papers that cite the gold + 1 it cites (OpenAlex), seeded by task; harness side."""
    from mechanisms import cocite_ppr as cp
    work = api.resolve_work(rec["gold_arxiv"])
    if not work:
        return {"seeds": [], "gold_wid": "", "note": "gold not in OpenAlex"}
    gw = cp.wid(work.get("id"))
    rng = random.Random(f"{SEED}:seeds:{gw}")
    citers = [cp.wid(c.get("id")) for c in cp._citers(api, gw, 30) if cp.wid(c.get("id")) != gw]
    refs = [cp.wid(r) for r in (work.get("referenced_works") or [])]
    rng.shuffle(citers)
    rng.shuffle(refs)
    seeds = citers[:2] + refs[:1]
    for extra in refs[1:] + citers[2:]:
        if len(seeds) >= 3:
            break
        if extra not in seeds:
            seeds.append(extra)
    return {"seeds": seeds, "gold_wid": gw, "n_citers_seen": len(citers), "n_refs": len(refs)}


def run_task(tid: str, rec: dict[str, Any], tools: tuple[str, ...]) -> list[dict[str, Any]]:
    import lit_search as api
    ws = make_workspace(tid, rec["question"])
    gold_ids = [rec["gold_arxiv"], rec["gold_cid"]]
    RECORDS.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for tool in tools:
        pth = RECORDS / f"{tid}__{tool}.json"
        if pth.exists():
            results.append(json.loads(pth.read_text()))
            continue
        extra: dict[str, Any] = {}
        env: dict[str, str] = {}
        argv: list[str] = []
        if tool == "rerank":
            pf = ws / ".canary_pool.json"
            pf.write_text(json.dumps(rec["pool"]))
            env["CANARY_POOL"] = str(pf)
        elif tool == "fulltext-rag":
            argv = ["--papers", ",".join(aid_of(p) for p in rec["candidates"]), "--question-file", "TASK.json"]
        else:
            sd = pick_seeds(api, rec)
            extra["seed_info"] = sd
            if len(sd["seeds"]) < (2 if tool == "snowball" else 3):
                r = {"tool": tool, "task_id": tid, "skipped": f"only {len(sd['seeds'])} seeds from OpenAlex", **extra}
                pth.write_text(json.dumps(r, indent=1))
                results.append(r)
                continue
            argv = ["--seeds" if tool == "snowball" else "--anchors", ",".join(sd["seeds"])]
        call = run_call(tool, ws, argv, env)
        stdout, trace = call["stdout"], call["trace"]
        r = {"task_id": tid, "tool": tool, "code_rev": code_rev(), "wall_s": call["wall_s"], "exit": call["exit"], "timed_out": call["timed_out"],
             "over_120s": call["wall_s"] > SLOW_S, "over_bash_timeout": call["wall_s"] > BASH_TIMEOUT_S or call["timed_out"],
             "ok": call["exit"] == 0 and trace is not None, "stderr_tail": call["stderr_tail"],
             "cost_usd": float(((trace or {}).get("result") or {}).get("cost_usd") or 0.0),
             "gold_shown": in_printed(stdout, gold_ids, rec["gold_title"]), "argv": argv, **extra}
        if not r["ok"]:
            r["stdout_head"] = stdout[:600]
        res = (trace or {}).get("result") or {}
        if tool == "rerank":
            r["gold_rank"] = printed_rank_rerank(stdout, gold_ids, rec["gold_title"])
            full = [x["rank"] for x in res.get("ranked", []) if x.get("arxiv_id") == rec["gold_arxiv"] or norm_title(x.get("title", "")) == norm_title(rec["gold_title"])]
            r["gold_rank_full"] = full[0] if full else None
            r["pool_size"] = (res.get("counts") or {}).get("candidates_scored")
            r.update(rerank_stats(res, rec))
        elif tool == "fulltext-rag":
            ranked = res.get("ranked") or []
            counts = res.get("counts") or {}
            g = next((x for x in ranked if x["paper"] == rec["gold_arxiv"]), None)
            dis = [x for x in ranked if x["paper"] != rec["gold_arxiv"]]
            dscores = [x["max_rcs_score"] for x in dis if x.get("max_rcs_score") is not None]
            r.update({"gold_status": g["status"] if g else "missing", "gold_score": g.get("max_rcs_score") if g else None,
                      "gold_chunks_read": g.get("chunks_read") if g else None,
                      "gold_chunks_total": g.get("chunks_total") if g else None,
                      "gold_pdf_fetched": rec["gold_arxiv"] in ((res.get("inputs") or {}).get("arxiv_ids") or [])
                                          and rec["gold_arxiv"] not in (counts.get("failed") or {}),
                      "best_distractor_score": max(dscores) if dscores else None,
                      "gold_rank": g["rank"] if g else None,
                      "statuses": {s: sum(1 for x in ranked if x["status"] == s) for s in ("scored", "no_support", "not_judged")},
                      "papers_time_limited": counts.get("papers_time_limited"),   # Q4N2-02 deadline (None: older trace)
                      "gold_time_limited": bool(g and g.get("time_limited")),
                      "failed": counts.get("failed")})
        else:
            r["gold_rank"] = printed_rank_json(trace, [extra["seed_info"]["gold_wid"], rec["gold_arxiv"]], rec["gold_title"])
            r.update(graph_pool_stats(res, [extra["seed_info"]["gold_wid"]]))  # full pool, not the printed rows
            c = res.get("counts") or {}
            r.update({k: c.get(k) for k in ("top_tie_fraction", "cut_tie", "pool_unscored_time", "sim_unscored_time",
                                            "hop2_expansions", "hop2_frontier_planned")})
            r["note"] = res.get("note")
            if tool == "cocite-ppr":
                r["graph_candidates"] = len(res.get("ranked_ids") or [])
        pth.write_text(json.dumps(r, indent=1, ensure_ascii=False))
        results.append(r)
    return results


# ---------------------------------------------------------------------------------------------- report

def code_rev() -> str:
    """The checkout's HEAD (short sha) the call ran at, for traceability of the records."""
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def pct(xs: list[float], q: float) -> float | None:
    """Nearest-rank percentile q (0-100) of xs."""
    if not xs:
        return None
    s = sorted(xs)
    return s[max(0, min(len(s) - 1, -(-len(s) * q // 100) - 1))]


def evaluate(calls: list[dict[str, Any]], n_tasks: int = 0) -> dict[str, Any]:
    by = {t: [c for c in calls if c["tool"] == t and not c.get("skipped")] for t in TOOLS}
    out: dict[str, Any] = {"gates": {}, "failed_gates": []}
    rr = by["rerank"]
    shown = sum(1 for c in rr if c["ok"] and c["gold_shown"])
    out["gates"]["rerank_gold_shown"] = {"value": shown / len(rr) if rr else 0.0, "n": len(rr), "k": shown, "need": GATES["rerank_gold_shown"]}
    ft = by["fulltext-rag"]
    fetched = [c for c in ft if c["ok"] and c.get("gold_pdf_fetched")]
    judged = [c for c in fetched if c["gold_status"] in ("scored", "no_support")]
    ge = [c for c in fetched if c["gold_status"] in ("scored", "no_support")
          and gold_ge_best(c["gold_score"], c["best_distractor_score"])]
    nosup = [c for c in fetched if c["gold_status"] == "no_support"]
    out["reported"] = {"fulltext_gold_no_support": {"k": len(nosup), "n": len(fetched),
                                                     "value": len(nosup) / len(fetched) if fetched else 0.0,
                                                     "tasks": sorted(c["task_id"] for c in nosup)}}
    out["gates"]["fulltext_gold_judged"] = {"value": len(judged) / len(fetched) if fetched else 0.0, "n": len(fetched), "k": len(judged),
                                           "need": GATES["fulltext_gold_judged"], "calls": len(ft), "pdf_not_fetched": len(ft) - len(fetched)}
    out["gates"]["fulltext_gold_ge_best"] = {"value": len(ge) / len(fetched) if fetched else 0.0, "n": len(fetched), "k": len(ge), "need": GATES["fulltext_gold_ge_best"]}
    sb = [c for c in by["snowball"] if c["ok"] and c.get("gold_in_pool") is not None]
    sb_in = [c for c in sb if c["gold_in_pool"]]
    sb_scored = [c for c in sb_in if c.get("gold_scored")]
    out["gates"]["snowball_gold_scored_in_pool"] = {"value": len(sb_scored) / len(sb_in) if sb_in else 0.0, "n": len(sb_in),
                                                   "k": len(sb_scored), "need": GATES["snowball_gold_scored_in_pool"],
                                                   "measured_calls": len(sb), "calls": len(by["snowball"])}
    out["reported"]["snowball_gold_in_pool"] = {"k": len(sb_in), "n": len(sb)}
    over = [c for c in calls if c.get("over_bash_timeout")]
    out["gates"]["no_call_over_bash_timeout"] = {"value": len(over), "need": 0}
    for k, g in out["gates"].items():
        ok = g["value"] == 0 if k == "no_call_over_bash_timeout" else g["value"] >= g["need"]
        g["passed"] = ok
        if k.startswith("fulltext") and g.get("n", 0) < n_tasks:   # run stopped after the rerank gate failed: not evaluated
            g["passed"], g["incomplete"] = None, f"only {g.get('n', 0)} of {n_tasks} tasks run; not evaluated"
            continue
        if k == "snowball_gold_scored_in_pool" and (not g["calls"] or g["measured_calls"] < g["calls"] or not g["n"]):
            g["passed"], g["incomplete"] = None, (f"{g['measured_calls']} of {g['calls']} snowball calls carry the full pool "
                                                  f"(older traces predate Q4SR3-02); gold in pool in {g['n']}; not evaluated")
            continue
        if not ok:
            out["failed_gates"].append(k)
    out["tool_errors"] = [{"task_id": c["task_id"], "tool": c["tool"], "exit": c["exit"], "stderr": c.get("stderr_tail", "")[-200:]}
                          for c in calls if not c.get("skipped") and not c["ok"]]
    return out


def write_report(sets: dict[str, Any]) -> dict[str, Any]:
    calls = [json.loads(p.read_text()) for p in sorted(RECORDS.glob("*.json"))]
    ev = evaluate(calls, len(sets))
    per_tool: dict[str, Any] = {}
    for t in TOOLS:
        cs = [c for c in calls if c["tool"] == t and not c.get("skipped")]
        walls = sorted(c["wall_s"] for c in cs)
        per_tool[t] = {"calls": len(cs), "skipped": sum(1 for c in calls if c["tool"] == t and c.get("skipped")),
                       "wall_mean_s": round(sum(walls) / len(walls), 1) if walls else None, "wall_max_s": walls[-1] if walls else None,
                       "wall_median_s": pct(walls, 50), "wall_p90_s": pct(walls, 90), "walls_s": walls,
                       "time_limited_papers": sum(int(c.get("papers_time_limited") or c.get("pool_unscored_time") or 0) for c in cs),
                       "code_revs": sorted({str(c.get("code_rev") or "fcb82ca or earlier") for c in cs}),
                       "over_120s": sum(1 for c in cs if c["over_120s"]), "gold_shown": sum(1 for c in cs if c["ok"] and c["gold_shown"]),
                       "cost_usd": round(sum(c["cost_usd"] for c in cs), 4)}
    usd = round(sum(c.get("cost_usd", 0) for c in calls), 4)
    rec = {"task": "Q4-T26-TOOL-CANARY", "tasks": len(sets), "seed": SEED, "luna_usd_est": usd, "gates_passed": not ev["failed_gates"],
           **ev, "per_tool": per_tool, "calls": [{k: v for k, v in c.items() if k not in ("stdout_head",)} for c in calls]}
    RESULTS.joinpath("tool_canary.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
    L = ["# Tool canary (Q4-T26): does each tool show the gold paper when it is there?", "",
         f"Deep non-none tasks: {len(sets)} (all of them). Candidate set per task: gold + {N_DISTRACT} distractors (seed {SEED}); rerank pool = those 12 + "
         f"up to {EXTRA_POOL} more T19 pool papers. Tools run through lit_search.py in a real workspace, v2 (Luna) models. Luna spend (estimate): "
         f"{usd} USD.", "",
         f"## Verdict: gates {'PASSED' if rec['gates_passed'] else 'FAILED: ' + ', '.join(ev['failed_gates'])}", "",
         "| gate | result | need | pass |", "| --- | --- | --- | --- |"]
    for k, g in ev["gates"].items():
        res = f"{g['k']}/{g['n']} = {g['value']:.0%}" if "k" in g else str(g["value"])
        need = f">= {g['need']:.0%}" if "k" in g else "0"
        L.append(f"| {k} | {res} | {need} | {'not evaluated' if g['passed'] is None else ('yes' if g['passed'] else 'NO')} |")
    rp = ev.get("reported", {})
    ns, ip = rp.get("fulltext_gold_no_support", {}), rp.get("snowball_gold_in_pool", {})
    L += ["", "## Reported (no gate)", "",
          f"- fulltext-rag gave the gold the no_support line (no supporting excerpt in the part read) in {ns.get('k', 0)} of "
          f"{ns.get('n', 0)} tasks where its PDF fetched: {', '.join(ns.get('tasks') or []) or 'none'}. Since Q4SR3-01 that line "
          "says how much of the paper was read and that it is not evidence against the paper.",
          f"- snowball: gold in the full pool in {ip.get('k', 0)} of {ip.get('n', 0)} calls whose trace carries the full pool "
          "(ranked_ids; traces before Q4SR3-02 do not, so those calls are not measured)."]
    L += ["", "## Per tool", "", "| tool | calls | gold shown | mean s | median s | p90 s | max s | over 120 s | USD | code |",
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for t, s in per_tool.items():
        L.append(f"| {t} | {s['calls']} | {s['gold_shown']} | {s['wall_mean_s']} | {s['wall_median_s']} | {s['wall_p90_s']} | "
                 f"{s['wall_max_s']} | {s['over_120s']} | {s['cost_usd']} | {', '.join(s['code_revs'])} |")
    ftc = [c for c in calls if c["tool"] == "fulltext-rag" and not c.get("skipped")]
    if ftc:
        L += ["", "## fulltext-rag timing and the deadline (Q4N2-02)", "",
              f"- Call wall times (s), sorted: {', '.join(f'{w:g}' for w in per_tool['fulltext-rag']['walls_s'])}.",
              f"- Papers not judged because of the call's time limit: {per_tool['fulltext-rag']['time_limited_papers']} of "
              f"{sum(sum((c.get('statuses') or {}).values()) for c in ftc)} requested, in "
              f"{sum(1 for c in ftc if c.get('papers_time_limited'))} of {len(ftc)} calls; the gold was time-limited in "
              f"{sum(1 for c in ftc if c.get('gold_time_limited'))} (a tool failure under prereg section 7)."]
    sbc = [c for c in calls if c["tool"] == "snowball" and not c.get("skipped")]
    if sbc:
        L += ["", "## snowball tie order (Q4N2-01)", "", "| task | gold printed | printed rank | full-pool rank | top tie | cut inside a tie | unscored for time |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
        for c in sorted(sbc, key=lambda x: x["task_id"]):
            ct = c.get("cut_tie")
            L.append(f"| {c['task_id']} | {'yes' if c.get('gold_shown') else 'no'} | {c.get('gold_rank')} | {c.get('gold_rank_full')} | "
                     f"{c.get('top_tie_fraction')} | {(str(ct['unprinted']) + ' more at ' + format(ct['score'] + 0.0, 'g')) if ct else 'no'} | "
                     f"{c.get('pool_unscored_time')} |")
    L += ["", "## Per task", "", "| task | rerank rank | rerank gold score | ft status | ft gold / best other | snowball rank | cocite rank |", "| --- | --- | --- | --- | --- | --- | --- |"]
    idx = {(c["task_id"], c["tool"]): c for c in calls}
    full_rows: list[str] = []
    for tid in sets:
        g = lambda t: idx.get((tid, t), {})
        rr, ft, sb, cc = g("rerank"), g("fulltext-rag"), g("snowball"), g("cocite-ppr")
        L.append(f"| {tid} | {rr.get('gold_rank') if rr.get('gold_shown') else 'not shown'} (full {rr.get('gold_rank_full')}) | {rr.get('gold_score')} (of {rr.get('n_scored_above_0')} above 0) | {ft.get('gold_status', '-')} | "
                 f"{ft.get('gold_score')} / {ft.get('best_distractor_score')} | {sb.get('gold_rank') if sb.get('gold_shown') else ('skipped' if sb.get('skipped') else 'not shown')} | "
                 f"{cc.get('gold_rank') if cc.get('gold_shown') else ('skipped' if cc.get('skipped') else 'not shown')} |")
        for t, c in (("snowball", sb), ("cocite-ppr", cc)):
            if c and not c.get("skipped") and c.get("gold_in_pool") is not None:
                full_rows.append(f"| {tid} | {t} | {'yes' if c['gold_in_pool'] else 'no'} | {c.get('gold_rank_full')} | "
                                 f"{c.get('pool_size')} | {c.get('pool_unscored')} | {c.get('gold_scored')} |")
    L += ["", "## Graph tools: the gold in the FULL pool (Q4SR3-02)", ""]
    L += (["| task | tool | gold in pool | full rank | pool | not scored by model | gold scored |", "| --- | --- | --- | --- | --- | --- | --- |"]
          + full_rows) if full_rows else ["- No call carries the full pool yet (all graph-tool records predate Q4SR3-02); re-run snowball / cocite-ppr to measure."]
    rr_calls = [c for c in calls if c["tool"] == "rerank" and c.get("ok")]
    if rr_calls:
        z = sum(1 for c in rr_calls if c.get("gold_score") == 0)
        flat = sum(1 for c in rr_calls if (c.get("n_scored_above_0") or 0) == 0)
        ties = sum(1 for c in rr_calls if (c.get("top_tie_fraction") or 0) > 0.5)
        L += ["", "## Rerank score spread", "",
              f"- Gold scored 0/10 in {z} of {len(rr_calls)} calls; the whole pool scored 0 in {flat}; over half the pool tied at the top score in {ties}."]
    L += ["", "## History: the prompt fix (Q4-T26 follow-up)", "",
          "- First run (old prompt: 'how well it answers or satisfies the question', 10 = clearly the paper): rerank showed the gold in 4/18 tasks "
          "(22%). Luna scored the gold 0 in 17/18 calls and the whole pool 0 in 12; ties kept pool order, so the printed top 40 was chance. "
          "Results kept in results/tool_canary_v1_prompt.{json,md} and data/tool_canary_calls_v1_prompt/.",
          "- Diagnosis (coordinator probe on arb-deep-009, 12 candidates): the old wording made Luna score every candidate 0 because a title and 300 "
          "characters of abstract can never confirm the full-text details a question gives. A likelihood framing ('how LIKELY it is to be the paper "
          "described ... 0 only for an unrelated field') scored the gold 5 (top) and the others 0-4 on the same 12.",
          "- Fix, chosen from that ONE probe and not iterated on the canary tasks: mechanisms/llm.py listwise_prompt uses the likelihood framing for "
          "papers (title + abstract; used by rerank, snowball and cocite-ppr scoring) and a separate wording for full-text excerpts (fulltext-rag); "
          "rerank orders tied scores by word overlap with the question and prints a WARNING when over half the pool ties at the top score.",
          "- This run is the re-run with the fix: rerank and fulltext-rag on all 18 Deep tasks, snowball and cocite-ppr on 6 tasks drawn with "
          "random.Random(26).sample(sorted task ids, 6) before running.",
          "- Q4N2 fix (Q4-SMOKE-REVIEW-REVIEW-N2-FIX-1): snowball orders equal scores by word overlap with the question and notes "
          "tie blocks (Q4N2-01); fulltext-rag, snowball and cocite-ppr run under a 240 s whole-call deadline (Q4N2-02). The fcb82ca "
          "run is kept as results/tool_canary_fix1.{json,md} and data/tool_canary_calls_fix1/. The re-run after the fix repeats "
          "snowball (the same 6 tasks) and fulltext-rag only, with new Luna spend stopped at 2.50 USD; rerank and cocite-ppr rows "
          "are the fcb82ca records (column 'code' in the per-tool table)."]
    if ev["tool_errors"]:
        L += ["", "## Tool errors", ""] + [f"- {e['task_id']} {e['tool']} exit {e['exit']}: {e['stderr']!r}" for e in ev["tool_errors"]]
    L += ["", "Gold is read by this checker only; no workspace or tool saw it as gold (TASK.json is the public question). "
          "A fulltext-rag distractor with no judged score counts as no competitor. Tools on fewer than 18 tasks: snowball and cocite-ppr (6). Seeds for snowball / cocite-ppr: 2 OpenAlex citers of the gold + 1 reference, seeded."]
    RESULTS.joinpath("tool_canary.md").write_text("\n".join(L) + "\n")
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build-sets", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--tasks", default="")
    ap.add_argument("--tools", default=",".join(TOOLS))
    ap.add_argument("--max-usd", type=float, default=USD_CAP)
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args()
    if a.build_sets:
        s = build_sets()
        print(f"wrote {SETS} ({len(s)} tasks)")
    sets = json.loads(SETS.read_text())["tasks"]
    if a.run:
        import concurrent.futures as cf
        ids = [t for t in sets if not a.tasks or t in a.tasks.split(",")]
        graph_ids = set(random.Random(SEED).sample(sorted(sets), GRAPH_TASKS_N))
        tools_all = tuple(a.tools.split(","))

        def spent_all() -> float:
            return sum(json.loads(p.read_text()).get("cost_usd", 0) for p in RECORDS.glob("*.json")) if RECORDS.exists() else 0.0

        base = spent_all()  # records kept from earlier runs do not count against this run's --max-usd

        def spent() -> float:
            return spent_all() - base

        def one(tid: str) -> str:
            if spent() >= a.max_usd:
                return f"{tid}: skipped, spend cap {a.max_usd} reached"
            run_task(tid, sets[tid], tuple(t for t in tools_all if t not in GRAPH_TOOLS or tid in graph_ids))
            return f"{tid}: done (spent {spent():.3f} USD)"

        with cf.ThreadPoolExecutor(a.workers) as ex:
            for line in ex.map(one, ids):
                print(line, flush=True)
    if a.report or a.run:
        rec = write_report(sets)
        print(json.dumps({"gates_passed": rec["gates_passed"], "failed_gates": rec["failed_gates"], "luna_usd_est": rec["luna_usd_est"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
