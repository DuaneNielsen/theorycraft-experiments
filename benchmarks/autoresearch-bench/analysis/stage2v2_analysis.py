"""Reproduce the report's tables from the frozen T24 run, gates, and read-only evidence.

Run from any directory with python3 analysis/stage2v2_analysis.py [ARCHIVE_ROOT].
Prints aggregate diagnostics only. No files are written to session workspaces.
"""
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import random
import re
from statistics import mean
import sys

BENCH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BENCH))
from eval_submission import load_jsonl_or_json, normalize_arxiv_id, score_task
from stage2_tools_report import boot, verdict
from stage2v2_gates import analyse_session
from stream_calls import parse_stream

RESULTS = BENCH / "results"
ARMS = ("SONNET", "SONNET+TH-112", "SONNET+TH-114", "SONNET+TH-115")
ARCHIVE = Path("/data/archive/research-evidence/autoresearch-bench-s42")
SEED = 20261207


def read(path):
    return json.loads(path.read_text())


def paired(scores, arm, task_ids):
    rows = {}
    for split in ("all", "deep", "wide"):
        ids = sorted(t for t in task_ids if split == "all" or f"-{split}-" in t)
        treatment = [mean(scores[arm, t]) for t in ids]
        control = [mean(scores["SONNET", t]) for t in ids]
        diffs = [a - b for a, b in zip(treatment, control)]
        delta, low, high = boot(diffs, random.Random(SEED))
        practical = "INCONCLUSIVE"
        if low > 0 and delta >= 0.05:
            practical = "ACCEPT"
        elif high < 0.05:
            practical = "REJECT"
        rows[split] = dict(score=mean(treatment), control=mean(control), delta=delta,
                           ci=[low, high], sign=verdict(low, high),
                           practical=practical if split == "all" else None)
    return rows


def audit_traces(folder, session, task, gold_cids):
    """Count evidenced failure modes per call, then union them at the session level."""
    trace_counts = Counter()
    traces = [read(p) for p in (folder / ".mechanism").glob("*.json")]
    gold = set(task["arxiv_id"])
    for tr in traces:
        r = tr["result"]
        counts = r["counts"]
        trace_counts["traces"] += 1
        trace_counts["luna"] += Decimal(str(r["cost_usd"]))
        trace_counts["time_cut_papers"] += counts.get("papers_time_limited", 0) + counts.get("sim_unscored_time", 0)
        trace_counts["failed_luna_calls"] += r["llm"]["failed"]
        miss = False
        if tr["cmd"] == "cocite-ppr":
            top = {row["openalex_id"] for row in r["ranked"]}
            miss = bool((set(r["ranked_ids"]) - top) & gold_cids)
        elif tr["cmd"] == "rerank":
            pooled = {normalize_arxiv_id(row["arxiv_id"]) for row in r["ranked"]}
            miss = any(g in pooled and g not in r["display"] for g in gold)
        elif tr["cmd"] == "fulltext-rag":
            rows = r["ranked"]
            trace_counts["unjudged_papers"] += sum(row["status"] == "not_judged" for row in rows)
            trace_counts["gold_requested"] += sum(row["paper"] in gold for row in rows)
            trace_counts["gold_time_limit"] += sum(row["paper"] in gold and row.get("time_limited", False) for row in rows)
        trace_counts["pool_miss_calls"] += int(miss)

    if traces:
        calls = parse_stream((folder / "agent_stream.jsonl").read_text())["calls"]
        texts = [call["result_text"] or "" for call in calls]
        tool = session["mechanism"]["mechanism"]
        # A direct mechanism pipeline whose consumer raised a JSON decoder error lost that call's output.
        trace_counts["pipe_parse_errors"] = sum(
            call["is_error"] and re.search(r"lit_search\.py " + re.escape(tool) + r"\s+--", call["command"])
            is not None and "json.decoder.JSONDecodeError" in (call["result_text"] or "")
            for call in calls
        )
        for text in texts:
            # Count the actual status line, independently of the paper status stored in the trace.
            for paper in re.findall(r"(?m)^\s*\d+\. ([\w./-]+): no supporting excerpt in the part read", text):
                trace_counts["visible_no_support"] += 1
                trace_counts["gold_visible_no_support"] += normalize_arxiv_id(paper) in gold
        trace_counts["short_anchor_calls"] = sum(tr["cmd"] == "cocite-ppr" and tr["result"]["counts"]["anchors"] < 3
                                                 for tr in traces)
        trace_counts["over_limit_calls"] = sum("fulltext-rag runs at most 3 times per task" in txt for txt in texts)
    trace_counts["tool_failure"] = int(any(trace_counts[k] for k in
        ("pool_miss_calls", "unjudged_papers", "time_cut_papers", "failed_luna_calls")))
    mech = session["mechanism"]
    trace_counts["agent_failure"] = int(bool(mech and (not mech["structural_ok"] or trace_counts["short_anchor_calls"]
                                                       or trace_counts["over_limit_calls"] or trace_counts["pipe_parse_errors"])))
    return trace_counts


def analyze(archive):
    run = read(RESULTS / "th11x_stage2v2_run.json")
    gates = read(RESULTS / "stage2v2_gates_full.json")
    tasks = {r["task_id"]: r for r in load_jsonl_or_json(BENCH / "tasks.jsonl")}
    subset = read(BENCH / "data/th117_subset.json")["task_ids"]
    gold_labels = read(BENCH / "data/bakeoff/labels.json")["tasks"]
    sessions = {(s["arm"], s["task_id"], s["sample"]): s for s in run["sessions"]}
    assert len(sessions) == len(run["sessions"]) == 240 and not run["skipped"] and not run["spend_stop"]
    assert len(subset) == len(set(subset)) == 20
    scores = {}
    summary = {}
    for arm in ARMS:
        gate_sessions = {(s["task_id"], s["sample"]): s for s in gates["arms"][arm]["sessions"]}
        counts = Counter()
        deep = {}
        recalls = []
        cost_by_task = {}
        for t in subset:
            task = tasks[t]
            scores[arm, t] = []
            task_cost = Decimal(0)
            for sample in (1, 2, 3):
                key = f"{arm}-s{sample}"
                s = sessions[arm, t, sample]
                g = gate_sessions[t, sample]
                rid = run["ledger"][key]["ledger_run_id"]
                folder = archive / rid / t
                assert analyse_session(folder, tasks) == g
                assert g["no_submit"] == s["timed_out"] and not s["leaks"] and not s["outage"]
                res = score_task(task, s["submission"])
                score = res["task_score"]
                assert score == run["scores"][key]["per_task_score"][t]
                if s["timed_out"]:
                    assert score == 0 and s["error"] == "timeout_after_1200s"
                scores[arm, t].append(score)
                counts["passed"] += res["passed"]
                counts["none"] += task["type"] == "deep" and s["submission"]["state"] == "none"
                if task["type"] == "wide":
                    recalls.append(res["recall"])
                counts["wall"] += Decimal(str(s["wall_s"]))
                luna = Decimal(str(s["mechanism_cost_usd"]))
                total = Decimal(str(s["cost_usd"]))
                counts["claude"] += total - luna
                counts["runner_luna"] += luna
                counts["with_submit"] += s["scored_submission"]
                for dest, source in (("mech_calls", "mech_called"), ("search_calls", "lit_search_calls"),
                                     ("backgrounded", "backgrounded"), ("api_errors", "errors_total")):
                    counts[dest] += g[source]
                seen = g["gold_in_tool_output"] if g["mechanism"] else g["gold_in_search_output"]
                sub, missed = g["gold_submitted"], g["gold_seen_not_submitted"]
                for name, n in (("seen", seen), ("submitted", sub), ("omitted", missed), ("selected", seen - missed),
                                ("opportunities", g["gold_total"])):
                    counts[name + "_ids"] += n
                    counts[name + "_sessions"] += n > 0
                if s["mechanism"]:
                    assert s["mechanism"]["used"] and g["tool_output_delivered"]
                    counts["executed"] += 1
                    counts["structural_ok"] += s["mechanism"]["structural_ok"]
                audit = audit_traces(folder, s, task, set(gold_labels[t]["gold_cids"]))
                audit["agent_failure"] = int(bool(audit["agent_failure"] or missed))
                task_cost += total - luna + audit["luna"]
                counts.update(audit)
                for k in ("pool_miss_calls", "unjudged_papers", "short_anchor_calls", "over_limit_calls",
                          "gold_visible_no_support", "failed_luna_calls", "pipe_parse_errors"):
                    counts[k + "_sessions"] += bool(audit[k])
            cost_by_task[t] = task_cost
            if task["type"] == "deep":
                deep[t] = int(sum(scores[arm, t]))
        total = counts["claude"] + counts["luna"]
        counts["total"] = total
        counts["per_task_3_samples"] = total / 20
        counts["per_session"] = total / 60
        counts["per_solved"] = total / counts["passed"]
        counts["wall_per_session"] = counts["wall"] / 60
        summary[arm] = dict(counts=dict(counts), deep_solved=deep, wide_recall=mean(recalls),
                            cost_by_task=cost_by_task)
    for arm in ARMS[1:]:
        summary[arm]["paired"] = paired(scores, arm, subset)
    return summary


if __name__ == "__main__":
    print(json.dumps(analyze(Path(sys.argv[1]) if len(sys.argv) > 1 else ARCHIVE), indent=2, default=str))
