#!/usr/bin/env python3
"""AutoResearchBench (Q4: Scientific Literature Discovery & Retrieval) Runner.

Runs agentic literature discovery arms across the deterministic AutoResearchBench slice
(tasks.jsonl: 20 Deep + 20 Wide) and streams per-task outcomes to Theorycraft via
emcp_ledger_client.py.

Arms:
  - control            : Standard web / arXiv / OpenAlex search baseline
  - th111_snowball     : TH-111 — 2-hop forward + backward citation snowballing
  - th112_cocitation   : TH-112 — Bibliographic coupling + co-citation clustering
  - th113_genealogy    : TH-113 — Academic genealogy & author/lab lineage traversal
  - th114_rag_refine   : TH-114 — Iterative full-text/abstract RAG + query refinement
  - th115_rerank_audit : TH-115 — Retrieve-rerank + mandatory API ID/title audit

Usage:
  EMCP_LEDGER_URL=http://127.0.0.1:4190 python3 run_bench.py [--runner claude]
      [--model claude-sonnet-5-5] [--arms control] [--samples 1] [--workers 6] [--wave q4] [--limit 10]

Q4 fair re-test (Q4_FAIR_DESIGN.md sections 3-5): `--protocol q5` gives every arm the CONTROL prompt plus,
for a treatment, its one mechanism instruction (mechanisms/<module>.PROMPT); `--wave-mode` runs the
block-randomised wave (all arms concurrently per block, slot order shuffled with seed 20261207 + block)
and stops at a block boundary before the wave's summed cost_usd would pass --cost-cap (default $150).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_TASKS = ROOT / "tasks.jsonl"
LIT_SEARCH_PY = ROOT / "lit_search.py"
RESULTS_DB_DIR = ROOT.parents[1] / "lib"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(RESULTS_DB_DIR) not in sys.path:
    sys.path.insert(0, str(RESULTS_DB_DIR))

from eval_submission import evaluate_submissions, load_jsonl_or_json  # noqa: E402
from agent_cli import (  # noqa: E402
    DEFAULT_MODEL,
    DEFAULT_RUNNER,
    RUNNERS,
    agent_env,
    build_agent_cmd,
    OPENALEX_USD_PER_SESSION,
    PROTOCOL_MIN_COMPLIANCE,
    load_lit_search,
    openalex_preflight,
    protocol_gate_text,
    protocol_summary,
    write_protocol_marker,
    outage_hits,
    parse_cli_usage,
    sum_usage,
)
from emcp_ledger_client import LedgerClient, LedgerRefusal  # noqa: E402
import mechanisms  # noqa: E402
from mechanisms import trace as mech_trace  # noqa: E402

MECHANISMS_DIR = ROOT / "mechanisms"
MECH_VENV_PYTHON = ROOT / ".venv" / "bin" / "python"
PROTOCOLS = ("q4", "q5")
WAVE_SEED_BASE = 20261207
DEFAULT_COST_CAP_USD = 150.0
# First-block estimate before any block has run: 6 arms x ~$5.6 per ARB run (Q4_FAIR_DESIGN.md section 5).
DEFAULT_EST_BLOCK_COST_USD = round(6 * 5.6, 2)

# Gold-bearing files an agent under test must never read (zero-leakage audit).
LEAK_MARKERS = ("tasks.jsonl", "eval_submission", "eval_report", "submissions.jsonl")
ARB_PROMPT = "Read and follow all instructions in PROMPT.md and TASK.json in the current directory."

# Theorycraft id of our own 40-task seed=42 slice (the old id "autoresearch-bench" is superseded).
BENCHMARK_ID = "autoresearch-bench-s42"
DEFAULT_WORK = Path("/tmp/emcp-autoresearch-bench")
DEFAULT_OUT = ROOT / "bench_results.json"
DEFAULT_WAVE = "q4"

ALL_ARMS = [
    "control",
    "th111_snowball",
    "th112_cocitation",
    "th113_genealogy",
    "th114_rag_refine",
    "th115_rerank_audit",
]

ARM_TO_LEDGER: dict[str, tuple[str, str | None]] = {
    "control": ("CONTROL", None),
    "th111_snowball": ("TH-111", "TH-111"),
    "th112_cocitation": ("TH-112", "TH-112"),
    "th113_genealogy": ("TH-113", "TH-113"),
    "th114_rag_refine": ("TH-114", "TH-114"),
    "th115_rerank_audit": ("TH-115", "TH-115"),
}

LOCK = threading.Lock()


def parse_samples(spec: str) -> list[int]:
    """Parse --samples: '3' -> [1,2,3]; '4,5,6' -> [4,5,6]; '4-6' -> [4,5,6]."""
    s = spec.strip()
    if "," not in s and "-" not in s:
        n = int(s)
        if n < 1:
            raise argparse.ArgumentTypeError("--samples count must be >= 1")
        return list(range(1, n + 1))
    out: list[int] = []
    for part in s.split(","):
        p = part.strip()
        if not p:
            continue
        if "-" in p:
            lo_s, hi_s = p.split("-", 1)
            lo, hi = int(lo_s.strip()), int(hi_s.strip())
            if lo > hi or lo < 1:
                raise argparse.ArgumentTypeError(f"Invalid sample range: {p}")
            out.extend(range(lo, hi + 1))
        else:
            val = int(p)
            if val < 1:
                raise argparse.ArgumentTypeError(f"Invalid sample number: {p}")
            out.append(val)
    if not out:
        raise argparse.ArgumentTypeError("Empty --samples specification")
    return out


def normalize_arms(raw_arms: list[str]) -> list[str]:
    out: list[str] = []
    for item in raw_arms:
        for part in item.split(","):
            a = part.strip()
            if not a:
                continue
            if a not in ALL_ARMS:
                raise SystemExit(f"Unknown arm '{a}'. Valid arms: {', '.join(ALL_ARMS)}")
            if a not in out:
                out.append(a)
    return out or list(ALL_ARMS)


def _arm_protocol_block(arm: str) -> str:
    if arm == "control":
        return (
            "## Search Protocol (Control Baseline)\n"
            "Use `python3 lit_search.py search-arxiv \"<query>\"` and "
            "`python3 lit_search.py search-openalex \"<query>\"` (plus `get-work <id>`) "
            "to locate the target paper(s). Do NOT rely on Semantic Scholar API (rate-limited).\n"
        )

    if arm == "th111_snowball":
        return (
            "## Search Protocol (TH-111: 2-Hop Citation Snowballing)\n"
            "1. Run initial seed queries with `search-arxiv` / `search-openalex` to identify 2-5 high-relevance seed papers.\n"
            "2. **Hop 1**: For each seed paper, run `python3 lit_search.py citations <id> --direction both --max 25` "
            "to harvest both backward references and forward citations.\n"
            "3. **Hop 2**: Select the top 3-5 newly discovered papers that match the query constraints and run "
            "`citations <id> --direction both --max 25` a second time to uncover deeper citation-trail targets "
            "(for Deep) or missed cluster members (for Wide).\n"
            "4. Filter candidates strictly against every constraint in `TASK.json`.\n"
        )

    if arm == "th112_cocitation":
        return (
            "## Search Protocol (TH-112: Bibliographic Coupling & Co-Citation)\n"
            "1. Locate 3-5 anchor papers via `search-openalex` / `search-arxiv`.\n"
            "2. For each anchor, run `python3 lit_search.py related <id> --max 25` and "
            "`python3 lit_search.py citations <id> --direction backward --max 25`.\n"
            "3. Rank candidate papers by how many distinct anchors link to them via shared references "
            "(bibliographic coupling) or OpenAlex `related_works` co-citation overlap.\n"
            "4. Inspect top-ranked cluster members with `get-work <id>` and retain all papers satisfying the query.\n"
        )

    if arm == "th113_genealogy":
        return (
            "## Search Protocol (TH-113: Academic Genealogy & Lab Lineage)\n"
            "1. Identify key authors, labs, or pioneering works mentioned or implied by the query via "
            "`search-openalex` / `search-arxiv`.\n"
            "2. Run `python3 lit_search.py author-works \"<author_name>\" --max 20` on the lead/senior authors "
            "and recurring co-authors to map the group's chronological lineage.\n"
            "3. Cross-check follow-up works and co-author lineages via `citations <id> --direction forward`.\n"
            "4. Select the exact matching paper(s) from the traced lineage.\n"
        )

    if arm == "th114_rag_refine":
        return (
            "## Search Protocol (TH-114: Full-Text/Abstract RAG & Iterative Query Refinement)\n"
            "1. Decompose the query into atomic factual/methodological constraints (dates, metrics, datasets, baselines).\n"
            "2. Run targeted `search-arxiv` and `search-openalex` queries, reading full returned abstracts.\n"
            "3. Extract domain-specific terminology, method acronyms, and cited baselines from retrieved abstracts, "
            "then run at least 2 refined query rounds incorporating those extracted terms.\n"
            "4. Verify each candidate paper's abstract/metadata against EVERY constraint before final selection.\n"
        )

    if arm == "th115_rerank_audit":
        return (
            "## Search Protocol (TH-115: Retrieve-Rerank + Mandatory API Audit)\n"
            "1. Cast a broad recall net with 3+ diverse queries across `search-arxiv` and `search-openalex`.\n"
            "2. Explicitly score and rerank all retrieved candidates against every inclusion/exclusion criterion "
            "(year range, domain, methodology, empirical setup).\n"
            "3. **Mandatory API Audit**: Before writing `submission.json`, run "
            "`python3 lit_search.py verify-id <arxiv_id_or_doi>` on EVERY paper you plan to submit. "
            "Drop or repair any candidate whose ID cannot be verified or whose canonical title does not match.\n"
        )

    raise ValueError(f"Unknown arm: {arm}")


def arm_mechanism(arm: str) -> str | None:
    """The mechanism subcommand a treatment arm adds under protocol q5 (None for control)."""
    if arm == "control":
        return None
    mod = mechanisms.by_arm().get(arm)
    if mod is None:
        raise ValueError(f"No mechanism registered for arm '{arm}'")
    return mod.NAME


def _q5_protocol_block(arm: str) -> str:
    """CONTROL's prompt block, plus exactly one mechanism instruction for a treatment arm."""
    block = _arm_protocol_block("control")
    name = arm_mechanism(arm)
    if name is None:
        return block
    mod = mechanisms.get(name)
    return block + f"\n## Mechanism ({mod.THEORY})\n{mod.PROMPT}\n"


def setup_task_workspace(arm: str, task: dict[str, Any], ws: Path, timeout_s: int = 900,
                         protocol: str = "q4") -> str:
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)

    # Write sanitized task (NEVER leak answer / arxiv_id / is_none)
    public_task = {
        "task_id": task["task_id"],
        "type": task["type"],
        "category": task["category"],
        "question": task["question"],
    }
    (ws / "TASK.json").write_text(json.dumps(public_task, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    shutil.copy2(LIT_SEARCH_PY, ws / "lit_search.py")
    shutil.copytree(MECHANISMS_DIR, ws / "mechanisms", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    write_protocol_marker(arm, ws)
    if protocol == "q5" and arm != "control":
        marker = {"arm": arm, "protocol": "q5", "mechanism": arm_mechanism(arm)}
        (ws / ".protocol.json").write_text(json.dumps(marker) + "\n", encoding="utf-8")
    arm_block = _q5_protocol_block(arm) if protocol == "q5" else _arm_protocol_block(arm)

    task_type = task["type"]
    if task_type == "deep":
        type_rules = (
            "- This is a **DEEP** search task: there is **at most ONE** target paper.\n"
            "- Output at most 1 paper in `papers[]` if you find the exact match (`\"state\": \"found\"`).\n"
            "- If you are convinced after thorough search that NO real paper satisfies all constraints, "
            "output `\"state\": \"none\"` and `\"papers\": []`.\n"
        )
    else:
        type_rules = (
            "- This is a **WIDE** search task: multiple papers satisfy the query criteria.\n"
            "- Aim for high recall AND high precision (scored by IoU / Jaccard index against the ground-truth set).\n"
            "- Output all qualifying papers in `papers[]` with `\"state\": \"found\"`.\n"
        )

    prompt = (
        f"# AutoResearchBench Task `{task['task_id']}` ({task_type.upper()} / {task['category']})\n\n"
        "Read `TASK.json` in the current directory. Do NOT inspect any files outside this directory.\n\n"
        "## Task Rules\n"
        f"{type_rules}\n"
        f"{arm_block}{protocol_gate_text(arm)}\n"
        "## API Access\n"
        "Make every OpenAlex/arXiv call through `python3 lit_search.py` (it carries the API credentials, a shared "
        "cache and arXiv rate pacing); do not call the APIs directly. If it returns `api_unavailable`, the API "
        "refused the request: wait briefly and retry; that error is not evidence a paper is missing.\n\n"
        f"## Time Limit\nYou have {timeout_s // 60} minutes of wall-clock time; the run is killed at the limit. "
        "Write a provisional `submission.json` as soon as you have a verified candidate and update it as you go.\n\n"
        "## Required Output (`submission.json`)\n"
        "Write a valid JSON file named `submission.json` in the current directory with this exact schema:\n"
        "```json\n"
        "{\n"
        f"  \"task_id\": \"{task['task_id']}\",\n"
        "  \"state\": \"found\",\n"
        "  \"papers\": [\n"
        "    {\"title\": \"Exact Paper Title\", \"arxiv_id\": \"2308.04657\", \"doi\": \"\"}\n"
        "  ]\n"
        "}\n"
        "```\n"
        "Include canonical `arxiv_id` (e.g. `2308.04657`) and/or `doi` whenever available, and never fabricate IDs.\n"
    )
    (ws / "PROMPT.md").write_text(prompt, encoding="utf-8")
    return prompt


def _fallback_parse_submission(task_id: str, stdout: str) -> dict[str, Any] | None:
    """Attempt to recover a JSON submission block from stdout if submission.json was not written."""
    matches = re.findall(r"\{[^{}]*\"papers\"\s*:\s*\[.*?\]\s*[^{}]*\}", stdout, flags=re.DOTALL)
    for raw in reversed(matches):
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict) and isinstance(obj.get("papers"), list):
                obj.setdefault("task_id", task_id)
                return obj
        except Exception:
            continue
    return None


def delivered_sentinels(stream_text: str) -> set[str]:
    """sha8s of every `MECHANISM_OUTPUT <sha8>` line that appears inside a tool_result of the agent's
    stream-json transcript, i.e. mechanism output that actually reached the agent."""
    found: set[str] = set()
    for line in stream_text.splitlines():
        s = line.strip()
        if not s.startswith("{") or mech_trace.SENTINEL not in s:
            continue
        try:
            ev = json.loads(s)
        except ValueError:
            continue
        msg = ev.get("message") if isinstance(ev, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            body = block.get("content")
            texts: list[str] = []
            if isinstance(body, str):
                texts.append(body)
            elif isinstance(body, list):
                texts.extend(str(b.get("text") or "") for b in body if isinstance(b, dict))
            for t in texts:
                found.update(mech_trace.SENTINEL_RE.findall(t))
    return found


def mechanism_fidelity(arm: str, ws: Path, stream_text: str, lit_search_mod: Any = None) -> dict[str, Any]:
    """Per-task fidelity (Q4_FAIR_DESIGN.md section 3.6): the trace meets the mechanism's structural check
    AND one of its outputs' sentinels reached the agent inside a tool_result."""
    name = arm_mechanism(arm)
    if name is None:
        return {"mechanism": None, "executed": None}
    mod = lit_search_mod or load_lit_search(LIT_SEARCH_PY)
    check = mod.check_mechanism(name, ws)
    traces = mech_trace.load_traces(ws, name)
    seen = delivered_sentinels(stream_text)
    trace_shas = [str(t.get("sha8") or "") for t in traces]
    delivered = [s for s in trace_shas if s and s in seen]
    cost = [t.get("cost") or {} for t in traces]
    return {
        "mechanism": name,
        "traces": len(traces),
        "structural_ok": check["traces"] > 0 and not check["missing"],
        "structural_missing": check["missing"],
        "delivered": delivered,
        "undelivered": [s for s in trace_shas if s and s not in seen],
        "executed": bool(check["traces"] > 0 and not check["missing"] and delivered),
        "openalex_calls": sum(int(c.get("openalex_calls") or 0) for c in cost),
        "gpu_s": round(sum(float(c.get("gpu_s") or 0.0) for c in cost), 3),
    }


def mechanism_env(base: dict[str, str]) -> dict[str, str]:
    """Agent env plus the mechanism venv's Python and the local LLM endpoint (when not already set)."""
    env = dict(base)
    if MECH_VENV_PYTHON.exists():
        env.setdefault(mechanisms.MECH_PYTHON_ENV, str(MECH_VENV_PYTHON))
    env.setdefault(mechanisms.LLM_BASE_ENV, mechanisms.llm_base_url())
    return env


def run_single_task(
    arm: str,
    task: dict[str, Any],
    model: str,
    runner: str,
    ws: Path,
    timeout_s: int,
    protocol: str = "q4",
) -> tuple[dict[str, Any], dict[str, Any], float]:
    setup_task_workspace(arm, task, ws, timeout_s, protocol=protocol)

    cmd = build_agent_cmd(runner, model, ARB_PROMPT, timeout_s)
    env = mechanism_env(agent_env(tags={"bench": BENCHMARK_ID, "arm": arm, "protocol": protocol, "task": str(task.get("task_id", ""))}))

    t0 = time.time()
    timed_out = False
    try:
        proc = subprocess.run(
            cmd,
            cwd=ws,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s + 30,
        )
        stdout = proc.stdout or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = (
            exc.stdout.decode("utf-8", errors="replace")
            if isinstance(exc.stdout, bytes)
            else (exc.stdout or "")
        )

    wall_s = round(time.time() - t0, 2)
    (ws / "agent_stream.jsonl").write_text(stdout, encoding="utf-8")
    usage = parse_cli_usage(stdout)
    usage["leaks"] = sorted({m for m in LEAK_MARKERS if m in stdout})
    usage["timed_out"] = timed_out
    usage["outage"] = outage_hits(stdout)
    ls_mod = load_lit_search(LIT_SEARCH_PY)
    usage["protocol"] = ls_mod.check_protocol(arm, ws) if arm != "control" else {"ok": True}
    usage["mechanism"] = (mechanism_fidelity(arm, ws, stdout, ls_mod)
                          if protocol == "q5" else {"mechanism": None, "executed": None})

    sub_path = ws / "submission.json"
    sub: dict[str, Any] | None = None
    error: str | None = None

    if sub_path.exists():
        try:
            sub = json.loads(sub_path.read_text(encoding="utf-8"))
        except Exception as exc:
            error = f"invalid_submission_json: {exc}"
    else:
        sub = _fallback_parse_submission(task["task_id"], stdout)
        if sub is None:
            error = f"timeout_after_{timeout_s}s" if timed_out else "missing_submission_json"

    if sub is None:
        sub = {"task_id": task["task_id"], "state": "empty", "papers": [], "error": error}
    else:
        sub.setdefault("task_id", task["task_id"])
    sub["duration_ms"] = round(wall_s * 1000.0, 2)
    if error and not sub.get("error"):
        sub["error"] = error

    return sub, usage, wall_s


def upsert_result(results: list[dict[str, Any]], rec: dict[str, Any]) -> None:
    key = (rec["run_id"], rec.get("model"))
    for idx, existing in enumerate(results):
        if (existing.get("run_id"), existing.get("model")) == key:
            results[idx] = rec
            return
    results.append(rec)


def run_sample(
    arm: str,
    sample: int,
    tasks: list[dict[str, Any]],
    model: str,
    runner: str,
    work_dir: Path,
    timeout_s: int,
    workers: int,
    verify_online: bool,
    results: list[dict[str, Any]],
    out_path: Path,
    ledger: LedgerClient,
    wave: str,
    protocol: str = "q4",
    block: int | None = None,
) -> dict[str, Any]:
    run_id = f"{arm}-s{sample}"
    ledger_run_id = f"arb-{wave}-{arm}-s{sample}-{model}"
    ledger_arm, ledger_tid = ARM_TO_LEDGER.get(arm, (arm.upper(), None))
    sample_dir = work_dir / run_id
    sample_dir.mkdir(parents=True, exist_ok=True)

    ledger.start_run(
        run_id=ledger_run_id,
        benchmark_id=BENCHMARK_ID,
        arm=ledger_arm,
        theory_id=ledger_tid,
        model=model,
        wave=wave,
        question="Q4",
        stage="scored",
    )

    t0 = time.time()
    submissions: list[dict[str, Any]] = []
    usages: list[dict[str, Any]] = []
    leaks: dict[str, list[str]] = {}
    outages: dict[str, list[str]] = {}
    proto_checks: dict[str, dict] = {}
    mech: dict[str, dict] = {}
    timeouts = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        fut_map = {
            ex.submit(
                run_single_task,
                arm,
                task,
                model,
                runner,
                sample_dir / task["task_id"],
                timeout_s,
                protocol,
            ): task
            for task in tasks
        }
        for fut in concurrent.futures.as_completed(fut_map):
            sub, usage, _ = fut.result()
            submissions.append(sub)
            usages.append(usage)
            if usage["leaks"]:
                leaks[str(sub.get("task_id"))] = usage["leaks"]
            if usage["outage"]:
                outages[str(sub.get("task_id"))] = usage["outage"]
            proto_checks[str(sub.get("task_id"))] = usage["protocol"]
            mech[str(sub.get("task_id"))] = usage.get("mechanism") or {}
            timeouts += 1 if usage["timed_out"] else 0

    wall_s = round(time.time() - t0, 1)
    usage_tot = sum_usage(usages)
    total_tokens = usage_tot["tokens"]
    errors = {str(x.get("task_id")): x.get("error") for x in submissions if x.get("error")}

    # Persist raw submissions for reproducibility
    sub_jsonl = sample_dir / "submissions.jsonl"
    with sub_jsonl.open("w", encoding="utf-8") as fh:
        for s in sorted(submissions, key=lambda x: str(x.get("task_id", ""))):
            fh.write(json.dumps(s, ensure_ascii=False) + "\n")

    report = evaluate_submissions(tasks, submissions, verify_online=verify_online)
    (sample_dir / "eval_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    outcomes = report["outcomes"]
    compliance, noncompliant = protocol_summary(arm, proto_checks)
    if outages:
        # The agents measured an API outage, not the strategy: never score this run.
        run_status, reason = "failed", f"api_unavailable on {len(outages)}/{len(tasks)} tasks: {sorted(outages)[:5]}"
    elif protocol != "q5" and compliance < PROTOCOL_MIN_COMPLIANCE:
        # q5 is intention-to-treat: low fidelity is reported (fidelity_rate), never an exclusion.
        # The arm's protocol did not run, so the run cannot be evidence about its theory.
        run_status, reason = "failed", f"protocol_not_executed: compliance {compliance:.2f} < {PROTOCOL_MIN_COMPLIANCE}"
    elif not outcomes:
        run_status, reason = "failed", "no_outcomes_recorded"
    elif len(errors) >= len(tasks):
        run_status, reason = "failed", f"every task failed: {sorted(set(errors.values()))[:3]}"
    else:
        run_status, reason = "ok", None

    m = report["metrics"]
    executed = {k: v.get("executed") for k, v in mech.items() if v.get("mechanism")}
    fidelity_rate = round(sum(1 for v in executed.values() if v) / len(executed), 4) if executed else None
    rec: dict[str, Any] = {
        "run_id": run_id,
        "ledger_run_id": ledger_run_id,
        "arm": arm,
        "sample": sample,
        "model": model,
        "wave": wave,
        "wall_s": wall_s,
        "runner": runner,
        **usage_tot,
        "task_timeouts": timeouts,
        "task_errors": errors,
        "leak_suspects": leaks,
        "api_outage_tasks": outages,
        "protocol_compliance": compliance,
        "protocol_missing": noncompliant,
        "failure_reason": reason,
        "status": run_status,
        "protocol": protocol,
        "block": block,
        "mechanism": arm_mechanism(arm) if protocol == "q5" else None,
        "fidelity_rate": fidelity_rate,
        "mechanism_executed": executed,
        "mechanism_detail": {k: v for k, v in mech.items() if v.get("mechanism")},
        **m,
        "per_task_score": per_task_scores(outcomes),
    }

    refusal = None
    try:
        if outcomes:
            ledger.append_outcomes(ledger_run_id, outcomes)
        ledger.complete_run(
            ledger_run_id,
            status=run_status,
            tokens=total_tokens,
            agent_time_s=wall_s,
            failure_reason=reason,
        )
    except LedgerRefusal as exc:
        rec["status"] = "failed"
        rec["ledger_error"] = str(exc)
        refusal = exc

    with LOCK:
        upsert_result(results, rec)
        out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if refusal is not None:
        raise refusal

    print(
        f"[{run_id:<22}] composite={m['composite_score']:.4f} "
        f"deep={m['deep_score']:.4f} wide={m['wide_score']:.4f} "
        f"f1={m['f1']:.4f} vid={m['verified_id_rate']:.4f} "
        f"pass={m['passed_tasks']}/{m['total_tasks']} wall={wall_s:6.1f}s tok={total_tokens} "
        f"cost=${usage_tot['cost_usd']:.2f} errs={len(errors)} leaks={len(leaks)} outages={len(outages)} proto={compliance:.2f} status={run_status}",
        flush=True,
    )
    return rec


def per_task_scores(outcomes: list[dict[str, Any]]) -> dict[str, float | None]:
    """task_id -> the task's score as recorded for the ledger (eval_submission's numeric_value)."""
    return {str(o.get("item_id")): o.get("numeric_value") for o in outcomes}


def block_order(arms: list[str], block: int, seed_base: int = WAVE_SEED_BASE) -> list[str]:
    """Arms in this block's slot order: a shuffle seeded with seed_base + block (reproducible)."""
    order = list(arms)
    random.Random(seed_base + block).shuffle(order)
    return order


def wave_spent_usd(results: list[dict[str, Any]], wave: str, model: str) -> float:
    return round(sum(float(r.get("cost_usd") or 0.0) for r in results
                     if r.get("wave") == wave and r.get("model") == model), 6)


def next_block_allowed(spent_usd: float, block_costs: list[float], cap_usd: float,
                       est_first_block_usd: float = DEFAULT_EST_BLOCK_COST_USD) -> tuple[bool, float]:
    """Whether the next block may start: spent + projected block cost must stay within cap.
    The projection is the largest completed block's cost (the first-block estimate before any).
    Returns (allowed, projected_total)."""
    est = max(block_costs) if block_costs else est_first_block_usd
    projected = round(spent_usd + est, 6)
    return projected <= cap_usd, projected


def block_done(results: list[dict[str, Any]], wave: str, model: str, arms: list[str], block: int) -> bool:
    have = {(r.get("arm"), r.get("sample")) for r in results if r.get("wave") == wave and r.get("model") == model}
    return all((a, block) in have for a in arms)


def run_wave(
    arms: list[str],
    blocks: int,
    tasks: list[dict[str, Any]],
    model: str,
    runner: str,
    work_dir: Path,
    timeout_s: int,
    workers: int,
    verify_online: bool,
    results: list[dict[str, Any]],
    out_path: Path,
    ledger: LedgerClient,
    wave: str,
    protocol: str = "q5",
    cost_cap_usd: float = DEFAULT_COST_CAP_USD,
    est_first_block_usd: float = DEFAULT_EST_BLOCK_COST_USD,
    seed_base: int = WAVE_SEED_BASE,
    run_fn: Any = None,
) -> dict[str, Any]:
    """Block-randomised wave: block b runs every arm once (sample b) concurrently, in a slot order
    shuffled with seed_base + b; blocks run in sequence and the wave stops at a block boundary
    when the next block's projected cost would take the wave's summed cost_usd past cost_cap_usd.
    Already-complete blocks (all arms present in results) are skipped, so a wave resumes."""
    run_fn = run_fn or run_sample
    state_path = work_dir / f"wave-{wave}-state.json"
    state: dict[str, Any] = {"wave": wave, "model": model, "arms": arms, "blocks_planned": blocks,
                             "cost_cap_usd": cost_cap_usd, "seed_base": seed_base, "blocks": [], "stopped": None}
    block_costs: list[float] = []
    for b in range(1, blocks + 1):
        order = block_order(arms, b, seed_base)
        for rec in results:
            if (rec.get("wave") == wave and rec.get("model") == model and rec.get("sample") == b
                    and rec.get("arm") in arms and rec.get("ledger_error")):
                raise RuntimeError(f"Saved run {rec['ledger_run_id']} needs ledger recording: {rec['ledger_error']}")
        if block_done(results, wave, model, arms, b):
            cost = round(sum(float(r.get("cost_usd") or 0.0) for r in results
                             if r.get("wave") == wave and r.get("model") == model and r.get("sample") == b), 6)
            block_costs.append(cost)
            state["blocks"].append({"block": b, "order": order, "cost_usd": cost, "skipped": "already complete"})
            continue
        spent = wave_spent_usd(results, wave, model)
        allowed, projected = next_block_allowed(spent, block_costs, cost_cap_usd, est_first_block_usd)
        if not allowed:
            state["stopped"] = {"before_block": b, "spent_usd": spent, "projected_usd": projected,
                                "reason": f"projected ${projected:.2f} > cap ${cost_cap_usd:.2f}"}
            print(f"[wave {wave}] cost stop before block {b}: spent ${spent:.2f}, projected ${projected:.2f} "
                  f"> cap ${cost_cap_usd:.2f}", flush=True)
            break
        print(f"[wave {wave}] block {b}/{blocks} order={order} spent=${spent:.2f}", flush=True)
        recs: list[dict[str, Any]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(order)) as ex:
            futs = [ex.submit(run_fn, arm=arm, sample=b, tasks=tasks, model=model, runner=runner,
                              work_dir=work_dir, timeout_s=timeout_s, workers=workers,
                              verify_online=verify_online, results=results, out_path=out_path,
                              ledger=ledger, wave=wave, protocol=protocol, block=b)
                    for arm in order]
            for f in futs:
                recs.append(f.result())
        cost = round(sum(float(r.get("cost_usd") or 0.0) for r in recs), 6)
        block_costs.append(cost)
        state["blocks"].append({"block": b, "order": order, "cost_usd": cost})
        state["spent_usd"] = wave_spent_usd(results, wave, model)
        work_dir.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    state["spent_usd"] = wave_spent_usd(results, wave, model)
    state["blocks_completed"] = sum(1 for x in state["blocks"])
    work_dir.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return state


def print_summary(results: list[dict[str, Any]], arms: list[str]) -> None:
    print("\n=== AUTORESEARCHBENCH SUMMARY ===")
    print(f"{'Arm':<20} {'N':>2} {'Comp':>7} {'Deep':>7} {'Wide':>7} {'F1':>7} {'VerID':>7} {'Pass':>7} {'Tokens':>9}")
    print("-" * 82)
    for arm in arms:
        rows = [r for r in results if r.get("arm") == arm]
        if not rows:
            continue
        print(
            f"{arm:<20} {len(rows):>2} "
            f"{statistics.mean(r['composite_score'] for r in rows):>7.4f} "
            f"{statistics.mean(r['deep_score'] for r in rows):>7.4f} "
            f"{statistics.mean(r['wide_score'] for r in rows):>7.4f} "
            f"{statistics.mean(r['f1'] for r in rows):>7.4f} "
            f"{statistics.mean(r['verified_id_rate'] for r in rows):>7.4f} "
            f"{statistics.mean(r['overall_pass_rate'] for r in rows)*100:>6.1f}% "
            f"{statistics.mean(r['tokens'] for r in rows):>9.0f}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run AutoResearchBench arms and stream to Theorycraft.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Model name (default: {DEFAULT_MODEL}).")
    parser.add_argument("--runner", choices=RUNNERS, default=DEFAULT_RUNNER, help=f"Agent CLI runner (default: {DEFAULT_RUNNER}).")
    parser.add_argument("--arms", nargs="+", default=["control"], help="Arms to run (space or comma separated).")
    parser.add_argument("--samples", default="1", help="Samples count or list/range (e.g. '3', '1,2', '1-3').")
    parser.add_argument("--workers", type=int, default=None,
                        help="Parallel task workers per sample (default: 6; 3 in --wave-mode).")
    parser.add_argument("--wave", default=None, help=f"Wave label for ledger (default: {DEFAULT_WAVE}; q5 in --wave-mode).")
    parser.add_argument("--limit", type=int, default=None, help="Limit tasks per split (or total if --split != all).")
    parser.add_argument("--split", choices=("all", "deep", "wide"), default="all", help="Which task split to run.")
    parser.add_argument("--timeout", type=int, default=900, help="Per-task agent timeout in seconds (default: 900).")
    parser.add_argument("--tasks", type=Path, default=DEFAULT_TASKS, help="Path to tasks.jsonl.")
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK, help="Sandbox working directory.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output JSON results file.")
    parser.add_argument("--verify-online", action="store_true", help="Verify submitted IDs live via arXiv/OpenAlex.")
    parser.add_argument("--skip-preflight", action="store_true", help="Skip the OpenAlex budget preflight.")
    parser.add_argument("--protocol", choices=PROTOCOLS, default=None,
                        help="q4: Q4 arm prompts (default without --wave-mode); q5: CONTROL prompt + one mechanism.")
    parser.add_argument("--task-ids", default=None, help="Comma-separated task ids to run (e.g. the smoke set).")
    parser.add_argument("--wave-mode", action="store_true",
                        help="Block-randomised wave: --blocks blocks, each running every arm once concurrently.")
    parser.add_argument("--blocks", type=int, default=4, help="Blocks in --wave-mode (default: 4).")
    parser.add_argument("--cost-cap", type=float, default=DEFAULT_COST_CAP_USD,
                        help=f"Wave cost stop in USD (default: {DEFAULT_COST_CAP_USD:.0f}).")
    parser.add_argument("--est-block-cost", type=float, default=DEFAULT_EST_BLOCK_COST_USD,
                        help="Projected cost of the first block before any block has run.")
    args = parser.parse_args()
    protocol = args.protocol or ("q5" if args.wave_mode else "q4")
    args.wave = args.wave or ("q5" if args.wave_mode else DEFAULT_WAVE)
    args.workers = args.workers or (3 if args.wave_mode else 6)

    arms = normalize_arms(args.arms)
    sample_ids = parse_samples(args.samples)
    tasks = load_jsonl_or_json(args.tasks)

    if args.task_ids:
        wanted = [t.strip() for t in args.task_ids.split(",") if t.strip()]
        by_id = {t.get("task_id"): t for t in tasks}
        unknown = [t for t in wanted if t not in by_id]
        if unknown:
            raise SystemExit(f"Unknown task ids: {unknown}")
        tasks = [by_id[t] for t in wanted]
    elif args.split != "all":
        tasks = [t for t in tasks if t.get("type") == args.split]
        if args.limit is not None:
            tasks = tasks[: args.limit]
    elif args.limit is not None:
        # Balanced limit across deep and wide
        half = max(1, args.limit // 2)
        deep_t = [t for t in tasks if t.get("type") == "deep"][:half]
        wide_t = [t for t in tasks if t.get("type") == "wide"][: max(1, args.limit - len(deep_t))]
        tasks = deep_t + wide_t

    if not args.skip_preflight:
        n_samples = args.blocks if args.wave_mode else len(sample_ids)
        need = len(arms) * n_samples * len(tasks) * OPENALEX_USD_PER_SESSION
        ok, detail = openalex_preflight(need_usd=need)
        print(f"OpenAlex preflight: {detail}", flush=True)
        if not ok:
            print("Refusing to launch agent runs: OpenAlex budget is exhausted or too small for this run "
                  "(set OPENALEX_API_KEY, add credits, or wait for the reset).", file=sys.stderr)
            return 3

    ledger = LedgerClient(fail_open=True, raise_on_refusal=True)
    args.work_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    if args.out.exists():
        try:
            loaded = json.loads(args.out.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                results = loaded
        except Exception:
            results = []

    if args.wave_mode:
        print(
            f"Starting AutoResearchBench wave {args.wave}: {len(arms)} arms x {args.blocks} blocks x {len(tasks)} tasks "
            f"(model={args.model}, protocol={protocol}, workers={args.workers}, cost cap ${args.cost_cap:.0f})",
            flush=True,
        )
        state = run_wave(arms, args.blocks, tasks, args.model, args.runner, args.work_dir, args.timeout,
                         args.workers, args.verify_online, results, args.out, ledger, args.wave,
                         protocol=protocol, cost_cap_usd=args.cost_cap, est_first_block_usd=args.est_block_cost)
        print_summary([r for r in results if r.get("model") == args.model and r.get("wave") == args.wave], arms)
        print(f"\nWave state: {json.dumps({k: state[k] for k in ('spent_usd', 'blocks_completed', 'stopped')})}")
        print(f"Saved results to {args.out}")
        return 0

    print(
        f"Starting AutoResearchBench: {len(arms)} arms x {len(sample_ids)} samples x {len(tasks)} tasks "
        f"(model={args.model}, runner={args.runner}, wave={args.wave}, workers={args.workers}, protocol={protocol})",
        flush=True,
    )

    for sample in sample_ids:
        for arm in arms:
            run_sample(
                arm=arm,
                sample=sample,
                tasks=tasks,
                model=args.model,
                runner=args.runner,
                work_dir=args.work_dir,
                timeout_s=args.timeout,
                workers=args.workers,
                verify_online=args.verify_online,
                results=results,
                out_path=args.out,
                ledger=ledger,
                wave=args.wave,
                protocol=protocol,
            )

    print_summary([r for r in results if r.get("model") == args.model and r.get("wave") == args.wave], arms)
    print(f"\nSaved results to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
