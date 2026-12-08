#!/usr/bin/env python3
"""Stage 2 v2 gate checker (Q4-T28): automated gates over a wave's session dirs.

A session dir holds agent_stream.jsonl (the claude -p stream-json transcript), submission.json, .mechanism/ traces and
.lit_search_log.jsonl, as th117.py writes them under <work-dir>/<arm>-s<sample>/<task_id>/.

Per arm it reports (and gates):
  backgrounded   Bash calls run in the background or auto-moved there at the 120 s default timeout   must be 0
  tool_output    sessions where the tool arm's mechanism output (MECHANISM_OUTPUT sentinel) reached a tool_result
                 (tool arms only)                                                                    must be >= 90%
  not_judged     fulltext-rag papers "not judged" / papers requested (TH-114 arm only), reasons listed  must be <= 25%
  foreign_tool   sessions that called another arm's mechanism subcommand (any arm; the control has none)  must be 0
  api_error      lit_search error JSON ("error": ...) and tracebacks / lit_search subcommand calls     must be <= 5%
  submit         sessions with no `lit_search.py submit` call or no submission.json                    must be 0
  spend          total measured + estimated cost against --max-usd (when given)
Reported without a gate: fulltext-rag no_support papers (partial read, no supporting excerpt) and how often the
gold paper got that line, Bash tool errors, cost per session (measured Claude + estimated Luna), and post hoc
gold-in-tool-output vs gold-submitted. Gold is read from tasks.jsonl by this checker only; no agent sees it.

Usage: python3 stage2v2_gates.py WORK_DIR [--tasks tasks.jsonl] [--max-usd 5] [--md out.md] [--json out.json]
Exit 0 when every applicable gate passes, 1 when any fails.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
for _p in (ROOT, ROOT.parents[1] / "lib"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import stream_calls as sc  # noqa: E402
import th117  # noqa: E402
from eval_submission import load_jsonl_or_json  # noqa: E402

LIMITS = {"backgrounded_max": 0, "tool_output_min_pct": 90.0, "not_judged_max_pct": 25.0,
          "api_error_max_pct": 5.0, "no_submit_max": 0, "foreign_tool_sessions_max": 0}
MECH_NAMES = frozenset(name for _theory, name in th117.MECH_ARM_SPECS.values())
ARM_RE = re.compile(r"(SONNET-DR|OPUS|SONNET[+-]TH-\d+|SONNET)-s(\d+)")
HEADER_RE = re.compile(r"(\d+) papers requested: (\d+) with scored evidence, (\d+) (?:judged with no supporting evidence|"
                       r"with no supporting excerpt in the part read[^,]*), (\d+) NOT judged")
NOT_JUDGED_RE = re.compile(r"^\s*\d+\. \S+: not judged \((.*)\)\s*$", re.M)
ARXIV_RE = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?|([a-z\-]+(?:\.[A-Z]{2})?/\d{7})", re.I)
TRACEBACK = "Traceback (most recent call last)"


def arm_of(session_dir: Path) -> tuple[str, int]:
    """(arm, sample) of a session dir: from .protocol.json, else the <arm>-s<n> dir name (wave-prefixed names ok)."""
    for name in (session_dir.parent.name, session_dir.name):
        m = ARM_RE.search(name)
        if m:
            arm = m.group(1)
            if arm.startswith("SONNET-TH-"):
                arm = "SONNET+" + arm[len("SONNET-"):]
            return arm, int(m.group(2))
    raise ValueError(f"cannot read an arm from {session_dir}")


def discover(work_dir: Path) -> list[Path]:
    return sorted(p.parent for p in work_dir.glob("*/*/agent_stream.jsonl"))


def _norm(i: str) -> str:
    m = ARXIV_RE.search(str(i or ""))
    return (m.group(1) or m.group(2)).lower() if m else str(i or "").strip().lower()


def _ids_in(text: str) -> set[str]:
    return {(m.group(1) or m.group(2)).lower() for m in ARXIV_RE.finditer(text or "")}


def _traces(session_dir: Path) -> list[dict[str, Any]]:
    out = []
    for p in sorted((session_dir / ".mechanism").glob("*.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def analyse_session(session_dir: Path, tasks: dict[str, dict[str, Any]]) -> dict[str, Any]:
    arm, sample = arm_of(session_dir)
    task_id = session_dir.name
    stream = (session_dir / "agent_stream.jsonl").read_text(encoding="utf-8", errors="replace")
    parsed = sc.parse_stream(stream)
    calls = parsed["calls"]
    bash = [c for c in calls if c["name"] == "Bash"]
    ls_bash = [c for c in bash if c["subcommands"]]
    spec = th117.MECH_ARM_SPECS.get(arm)
    mech = spec[1] if spec else None

    # tool output: the mechanism's sentinel reached the agent inside some tool_result
    delivered = any(sc.SENTINEL_RE.search(c["result_text"] or "") for c in calls if c["result_text"]) if mech else None
    mech_called = sum(c["subcommands"].count(mech) for c in ls_bash) if mech else 0
    # one tool per arm (Q4SR3-03): any call of a mechanism subcommand that is not this arm's own, attempted or run
    foreign: dict[str, int] = {}
    for c in ls_bash:
        for s in c["subcommands"]:
            if s in MECH_NAMES and s != mech:
                foreign[s] = foreign.get(s, 0) + 1

    # lit_search errors (per error name) and tracebacks, over lit_search Bash calls
    errors: dict[str, int] = {}
    for c in ls_bash:
        for name in sc.ERROR_RE.findall(c["result_text"] or ""):
            errors[name] = errors.get(name, 0) + 1
        if TRACEBACK in (c["result_text"] or ""):
            errors["traceback"] = errors.get("traceback", 0) + 1
    n_sub = sum(len(c["subcommands"]) for c in ls_bash)

    traces = _traces(session_dir)
    nj = {"requested": 0, "not_judged": 0, "no_support": 0, "gold_no_support": 0, "reasons": {}}
    gold = {_norm(g) for g in (tasks.get(task_id, {}).get("arxiv_id") or [])}
    if mech == "fulltext-rag":
        ranked = [r for t in traces if t.get("cmd") == "fulltext-rag"
                  for r in ((t.get("result") or {}).get("ranked") or [])]
        if ranked:
            nj["requested"] = len(ranked)
            for r in ranked:
                if r.get("status") == "no_support":
                    nj["no_support"] += 1
                    nj["gold_no_support"] += int(_norm(str(r.get("paper") or "")) in gold)
                if r.get("status") == "not_judged":
                    nj["not_judged"] += 1
                    reason = str(r.get("reason") or "?")
                    nj["reasons"][reason] = nj["reasons"].get(reason, 0) + 1
        else:  # no trace: what the agent was shown
            for c in ls_bash:
                if "fulltext-rag" in c["subcommands"]:
                    for h in HEADER_RE.finditer(c["result_text"] or ""):
                        nj["requested"] += int(h.group(1))
                        nj["no_support"] += int(h.group(3))
                        nj["not_judged"] += int(h.group(4))
                    for reason in NOT_JUDGED_RE.findall(c["result_text"] or ""):
                        nj["reasons"][reason] = nj["reasons"].get(reason, 0) + 1

    usage = th117.session_usage(stream)
    est = th117.mechanism_cost_usd(session_dir) if mech else 0.0
    sub_path = session_dir / "submission.json"
    sub: dict[str, Any] | None = None
    if sub_path.exists():
        try:
            sub = json.loads(sub_path.read_text(encoding="utf-8"))
        except ValueError:
            sub = None
    submit_called = any("submit" in c["subcommands"] for c in ls_bash)
    submitted = {_norm(p.get("arxiv_id") or p.get("doi") or "") for p in ((sub or {}).get("papers") or [])}

    any_text = "\n".join(c["result_text"] or "" for c in ls_bash)
    tool_text = "\n".join(c["result_text"] or "" for c in calls
                          if c["result_text"] and sc.SENTINEL_RE.search(c["result_text"]))
    seen_any = gold & _ids_in(any_text)
    seen_tool = gold & _ids_in(tool_text) if mech else set()
    return {
        "arm": arm, "sample": sample, "task_id": task_id, "type": tasks.get(task_id, {}).get("type"),
        "backgrounded": sum(c["backgrounded"] for c in calls),
        "mechanism": mech, "mech_called": mech_called, "tool_output_delivered": delivered,
        "foreign_tool_calls": foreign, "foreign_tool_total": sum(foreign.values()),
        "lit_search_calls": n_sub, "lit_search_errors": errors, "errors_total": sum(errors.values()),
        "bash_errors": sum(c["is_error"] for c in bash),
        "submit_called": submit_called, "submission_exists": sub is not None,
        "no_submit": not (submit_called and sub is not None),
        "not_judged": nj,
        "measured_usd": round(float(usage.get("cost_usd") or 0.0), 4), "estimated_usd": round(est, 4),
        "gold_total": len(gold), "gold_in_search_output": len(seen_any), "gold_in_tool_output": len(seen_tool),
        "gold_submitted": len(gold & submitted),
        "gold_seen_not_submitted": len((seen_tool if mech else seen_any) - submitted),
        "gold_in_output_basis": "tool output" if mech else "any lit_search output",
    }


def _pct(n: float, d: float) -> float | None:
    return round(100.0 * n / d, 1) if d else None


def aggregate(sessions: list[dict[str, Any]], max_usd: float | None = None) -> dict[str, Any]:
    arms: dict[str, dict[str, Any]] = {}
    for s in sorted(sessions, key=lambda r: (r["arm"], r["task_id"], r["sample"])):
        a = arms.setdefault(s["arm"], {"sessions": []})
        a["sessions"].append(s)
    gates: dict[str, dict[str, Any]] = {}

    def gate(name: str, arm: str, ok: bool | None, detail: str) -> None:
        gates.setdefault(name, {"arms": {}})["arms"][arm] = {"pass": ok, "detail": detail}

    for arm, a in arms.items():
        ss = a["sessions"]
        n = len(ss)
        a["n"] = n
        a["backgrounded"] = sum(s["backgrounded"] for s in ss)
        gate("backgrounded", arm, a["backgrounded"] <= LIMITS["backgrounded_max"], f"{a['backgrounded']} backgrounded call(s)")
        tool_arm = ss[0]["mechanism"] is not None
        if tool_arm:
            got = sum(bool(s["tool_output_delivered"]) for s in ss)
            a["tool_output_pct"] = _pct(got, n)
            gate("tool_output", arm, a["tool_output_pct"] >= LIMITS["tool_output_min_pct"], f"{got}/{n} sessions ({a['tool_output_pct']}%)")
        else:
            gate("tool_output", arm, None, "no tool")
        if ss[0]["mechanism"] == "fulltext-rag":
            req = sum(s["not_judged"]["requested"] for s in ss)
            nj = sum(s["not_judged"]["not_judged"] for s in ss)
            reasons: dict[str, int] = {}
            for s in ss:
                for r, k in s["not_judged"]["reasons"].items():
                    reasons[r] = reasons.get(r, 0) + k
            a["not_judged_pct"], a["not_judged_reasons"] = _pct(nj, req), reasons
            gate("fulltext_not_judged", arm, (a["not_judged_pct"] or 0.0) <= LIMITS["not_judged_max_pct"],
                 f"{nj}/{req} papers not judged ({a['not_judged_pct']}%)")
            a["no_support"] = sum(s["not_judged"]["no_support"] for s in ss)
            a["gold_no_support"] = sum(s["not_judged"]["gold_no_support"] for s in ss)
        else:
            gate("fulltext_not_judged", arm, None, "not the fulltext-rag arm")
        bad = [s for s in ss if s["foreign_tool_total"]]
        names_f: dict[str, int] = {}
        for s in bad:
            for k, v in s["foreign_tool_calls"].items():
                names_f[k] = names_f.get(k, 0) + v
        a["foreign_tool_sessions"] = [f"{s['task_id']} s{s['sample']}" for s in bad]
        gate("foreign_tool", arm, len(bad) <= LIMITS["foreign_tool_sessions_max"],
             f"{len(bad)} session(s) called another arm's tool {names_f or ''}".strip())
        calls = sum(s["lit_search_calls"] for s in ss)
        errs = sum(s["errors_total"] for s in ss)
        names: dict[str, int] = {}
        for s in ss:
            for k, v in s["lit_search_errors"].items():
                names[k] = names.get(k, 0) + v
        a["api_error_pct"], a["error_names"] = _pct(min(errs, calls), calls) or 0.0, names
        gate("api_error", arm, a["api_error_pct"] <= LIMITS["api_error_max_pct"], f"{errs} error(s) / {calls} lit_search calls ({a['api_error_pct']}%) {names or ''}".strip())
        a["no_submit"] = [f"{s['task_id']} s{s['sample']}" for s in ss if s["no_submit"]]
        gate("submit", arm, len(a["no_submit"]) <= LIMITS["no_submit_max"], f"{len(a['no_submit'])} session(s) without submit {a['no_submit'] or ''}".strip())
        a["bash_errors"] = sum(s["bash_errors"] for s in ss)
        a["measured_usd"] = round(sum(s["measured_usd"] for s in ss), 4)
        a["estimated_usd"] = round(sum(s["estimated_usd"] for s in ss), 4)
    total = round(sum(a["measured_usd"] + a["estimated_usd"] for a in arms.values()), 4)
    if max_usd is not None:
        gate("spend", "ALL", total <= max_usd, f"${total:.2f} of ${max_usd:.2f}")
    verdict: dict[str, str] = {}
    for name, g in gates.items():
        vals = [v["pass"] for v in g["arms"].values() if v["pass"] is not None]
        verdict[name] = "pass" if all(vals) else "fail"
    return {"arms": arms, "gates": gates, "verdict": verdict, "total_usd": total, "limits": LIMITS,
            "all_passed": all(v == "pass" for v in verdict.values())}


def _mark(v: bool | None) -> str:
    return "n/a" if v is None else ("pass" if v else "FAIL")


def render_md(agg: dict[str, Any], title: str = "Stage 2 v2 gates") -> str:
    out = [f"# {title}", "", f"Overall: **{'ALL GATES PASS' if agg['all_passed'] else 'GATE(S) FAILED'}**. Total measured + estimated "
           f"cost ${agg['total_usd']:.2f}.", "", "## Gates", "", "| gate | limit | verdict |", "| --- | --- | --- |"]
    lim = LIMITS
    limits = {"backgrounded": "0 backgrounded calls", "tool_output": f">= {lim['tool_output_min_pct']:.0f}% of tool-arm sessions",
              "fulltext_not_judged": f"<= {lim['not_judged_max_pct']:.0f}% not judged", "api_error": f"<= {lim['api_error_max_pct']:.0f}% of calls",
              "submit": "0 sessions without submit", "spend": "<= cap",
              "foreign_tool": "0 sessions calling another arm's tool"}
    for name, v in agg["verdict"].items():
        out.append(f"| {name} | {limits.get(name, '')} | **{v.upper()}** |")
    out += ["", "## Per arm", "", "| arm | n | bg | tool out | api/err | no submit | bash err |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for arm, a in agg["arms"].items():
        out.append(f"| {arm} | {a['n']} | {a['backgrounded']} | {a.get('tool_output_pct', 'n/a')} | {a['api_error_pct']}% | "
                   f"{len(a['no_submit'])} | {a['bash_errors']} |")
    out += ["", "Gate detail per arm:", ""]
    for name, g in agg["gates"].items():
        for arm, v in g["arms"].items():
            out.append(f"- {name} / {arm}: {_mark(v['pass'])} ({v['detail']})")
    for arm, a in agg["arms"].items():
        if "not_judged_reasons" in a:
            out += ["", f"fulltext-rag no supporting excerpt in the part read ({arm}): {a.get('no_support', 0)} paper(s), "
                        f"{a.get('gold_no_support', 0)} of them a gold paper (reported, no gate; the line says the read was partial)"]
            out += ["", f"fulltext-rag not judged ({arm}), reasons:"]
            out += [f"- {k}: {v}" for k, v in sorted(a["not_judged_reasons"].items(), key=lambda kv: -kv[1])] or ["- (none)"]
    out += ["", "## Cost per session (USD)", "", "Measured = Claude session total from the stream; estimated = Luna calls the mechanism made "
            "(token-priced estimate, not a bill).", "", "| arm | task | measured | estimated | total |", "| --- | --- | ---: | ---: | ---: |"]
    for arm, a in agg["arms"].items():
        for s in a["sessions"]:
            out.append(f"| {arm} | {s['task_id']} s{s['sample']} | {s['measured_usd']:.3f} | {s['estimated_usd']:.3f} | "
                       f"{s['measured_usd'] + s['estimated_usd']:.3f} |")
    out += ["", "## Gold in output vs gold submitted (post hoc, checker side)", "",
            "Gold ids seen in the output / gold ids total, and submitted / total, per session. Tool arms count the tool's own "
            "output (sentinel results); the SONNET control counts any lit_search output.", "",
            "| arm | task | seen | submitted | seen, not submitted |", "| --- | --- | ---: | ---: | ---: |"]
    for arm, a in agg["arms"].items():
        for s in a["sessions"]:
            seen = s["gold_in_tool_output"] if s["mechanism"] else s["gold_in_search_output"]
            out.append(f"| {arm} | {s['task_id']} s{s['sample']} | {seen}/{s['gold_total']} | {s['gold_submitted']}/{s['gold_total']} | {s['gold_seen_not_submitted']} |")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Stage 2 v2 gate checker")
    ap.add_argument("work_dir", type=Path, help="dir holding <arm>-s<n>/<task_id>/agent_stream.jsonl")
    ap.add_argument("--tasks", type=Path, default=th117.DEFAULT_TASKS)
    ap.add_argument("--max-usd", type=float, default=None)
    ap.add_argument("--md", type=Path)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--title", default="Stage 2 v2 gates")
    args = ap.parse_args(argv)
    tasks = {t["task_id"]: t for t in load_jsonl_or_json(args.tasks)}
    dirs = discover(args.work_dir)
    if not dirs:
        raise SystemExit(f"no sessions under {args.work_dir}")
    agg = aggregate([analyse_session(d, tasks) for d in dirs], args.max_usd)
    md = render_md(agg, args.title)
    print(md)
    if args.md:
        args.md.write_text(md, encoding="utf-8")
    if args.json:
        args.json.write_text(json.dumps(agg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0 if agg["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
