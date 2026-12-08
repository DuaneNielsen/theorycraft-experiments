#!/usr/bin/env python3
"""TH-117 lean harness: does model power improve literature discovery?

Arms (same lean harness, same prompt, same 10-task paired subset):
  SONNET     claude-sonnet-5-5, one agent, no subagents
  SONNET-DR  claude-sonnet-5-5 orchestrator with the Agent tool and a fixed deep-research fan-out
  OPUS       claude-opus-5-5, one agent, no subagents
  SONNET+TH-11x  the SONNET arm plus exactly one lit_search mechanism subcommand (snowball, cocite-ppr, lineage,
             fulltext-rag, rerank) and the one-line mechanisms/<m>.PROMPT telling it the tool exists. The
             structural check (did the agent actually run it) is recorded per task.

Lean means: tools Bash,Read,Write only (no WebFetch/WebSearch/Edit/Glob/Grep), trimmed lit_search output
(LIT_SEARCH_LEAN=1), a `lit_search.py submit <ids>` command that writes submission.json, a capped thinking
budget (MAX_THINKING_TOKENS) and Claude Code telemetry via agent_cli.agent_env (tags bench/arm/task).

Usage:
  python3 th117.py --build-subset              # regenerate data/th117_subset.json (rule below)
  python3 th117.py --dry-run [--samples 3]     # session count + token/cost estimate per arm; launches nothing
  python3 th117.py --smoke                     # 1 Deep + 1 Wide task per arm (cost gate), 1 sample
  python3 th117.py --samples 3 --workers 3 --max-usd 25   # the full paired run (needs Duane's approval of the estimate)

Spend stop: a real run needs --max-usd. Before each session starts, measured spend plus the reserved estimate of
every session in flight plus this session's estimate (per-arm smoke measurement, with a safety margin) must stay
within the cap; otherwise the run starts no further session, records the rest as skipped, and exits 4.

Theorycraft: every (arm, sample) group is recorded on autoresearch-bench-s42 through the ledger REST API
(POST /api/v1/runs, outcomes, PATCH complete): arm CONTROL for SONNET, the theory id for a SONNET+TH-11x arm,
TH-118 (deep research) for SONNET-DR, TH-117 (model power) for OPUS; model is the real model id.

Subset rule (fixed before any run; nothing about agent performance enters it). From tasks.jsonl, per
type (deep, wide): drop Deep tasks whose answer is None (abstention is 10% of the slice and would make a
5-task Deep half a coin flip on one task), then per domain pick the task with the smallest
sha256("th117-v1:" + task_id), then keep the SUBSET_PER_TYPE domains whose pick has the smallest
sha256("th117-v1:domain:" + type + ":" + domain). So each half is one task from each of five different
domains; the whole choice is a pure function of tasks.jsonl and the two salts.

Subset v2 (Stage 2 v2, results/stage2v2_prereg.md section 2; `--build-subset` writes it): 10 per type. The v1 picks
of the first 5 ranked domains are kept in order, then the picks of ranked domains 6-8, then the 2 remaining
slots are filled from the other eligible tasks by smallest sha256("th117-v1:fill:" + task_id).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
RESULTS_DB_DIR = ROOT.parents[1] / "lib"
for _p in (ROOT, RESULTS_DB_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from agent_cli import agent_env, openalex_preflight, parse_cli_usage, outage_hits  # noqa: E402
import stream_calls  # noqa: E402
from emcp_ledger_client import LedgerClient, LedgerRefusal  # noqa: E402
from eval_submission import evaluate_submissions, load_jsonl_or_json  # noqa: E402

DEFAULT_TASKS = ROOT / "tasks.jsonl"
SUBSET_PATH = ROOT / "data" / "th117_subset.json"
RESULTS_GLOB_DIR = ROOT / "results"
DEFAULT_OUT = ROOT / "results" / "th117_runs.json"
DEFAULT_WORK = Path("/tmp/emcp-th117")
LIT_SEARCH_PY = ROOT / "lit_search.py"
MECHANISMS_DIR = ROOT / "mechanisms"
MECH_VENV_PYTHON = ROOT / ".venv" / "bin" / "python"
SMOKE_RESULTS = ROOT / "results" / "th117_smoke2.json"          # TH-117 smoke: OPUS, SONNET, SONNET-DR
STAGE2V2_SMOKE = ROOT / "results" / "stage2v2_smoke_run.json"   # Q4-T28 smoke: SONNET + the four tool arms, Luna incl.
# Q4-ASK-WAVE-BUDGET (Duane, 2026-12-08): the Stage 2 v2 wave may spend $90 in total, the $2.71 smoke included. The
# guard starts from the smoke's spend (--prior-usd, default STAGE2V2_SMOKE spent_usd), so --max-usd 90 stops at $90.
WAVE_CAP_USD = 90.0
BENCHMARK_ID = "autoresearch-bench-s42"
LEDGER_WAVE = "th117"
EXIT_SPEND_STOP = 4

SUBSET_SALT = "th117-v1:"
SUBSET_PER_TYPE = 5
SUBSET_V2_PER_TYPE = 10  # Stage 2 v2: 20 tasks, results/stage2v2_prereg.md section 2
SUBSET_V2_DOMAINS = 8   # ranked domains whose pick is taken; the rest of the type's slots are filled (rule 5)
LEAK_MARKERS = ("tasks.jsonl", "eval_submission", "eval_report", "submissions.jsonl")

# --- the lean claude runner ---------------------------------------------------------------------------
LEAN_TOOLS = ("Bash", "Read", "Write")
AGENT_TOOL = "Agent"
THINKING_BUDGET = 4000  # MAX_THINKING_TOKENS for every arm: power comes from the model, not a bigger scratchpad
BASH_TIMEOUT_MS = 600000  # BASH_DEFAULT_TIMEOUT_MS / BASH_MAX_TIMEOUT_MS of every session (10 min per tool call)
DEFAULT_TIMEOUT_S = 1200  # one wall-clock limit for every arm (a heavier arm must not be squeezed by a shorter one)
SESSION_PROMPT = "Read and follow all instructions in PROMPT.md and TASK.json in the current directory."

SONNET_MODEL = "claude-sonnet-5-5"
OPUS_MODEL = "claude-opus-5-5"
FAN_OUT = 4

ARMS: dict[str, dict[str, Any]] = {
    "SONNET": {"model": SONNET_MODEL, "subagents": False, "mechanism": None, "ledger": ("CONTROL", None)},
    "SONNET-DR": {"model": SONNET_MODEL, "subagents": True, "mechanism": None, "ledger": ("TH-118", "TH-118")},
    "OPUS": {"model": OPUS_MODEL, "subagents": False, "mechanism": None, "ledger": ("TH-117", "TH-117")},
}
ALL_ARMS = list(ARMS)  # the TH-117 default set; mechanism arms are opt-in (--arms mech | all | names)

# lean SONNET plus exactly one lit_search mechanism subcommand: arm -> (theory id, subcommand NAME)
MECH_ARM_SPECS: dict[str, tuple[str, str]] = {
    "SONNET+TH-111": ("TH-111", "snowball"),
    "SONNET+TH-112": ("TH-112", "cocite-ppr"),
    "SONNET+TH-113": ("TH-113", "lineage"),
    "SONNET+TH-114": ("TH-114", "fulltext-rag"),
    "SONNET+TH-115": ("TH-115", "rerank"),
}
for _arm, (_theory, _name) in MECH_ARM_SPECS.items():
    ARMS[_arm] = {"model": SONNET_MODEL, "subagents": False, "mechanism": _name, "ledger": (_theory, _theory)}
MECH_ARMS = list(MECH_ARM_SPECS)

DR_ANGLES = (
    "exact constraints: turn each concrete constraint in the question into keyword queries",
    "citation trail: find seed papers, then use citations and related on them",
    "alternate vocabulary: the same idea under synonyms, older or newer terminology, neighbouring subfields",
    "devil's advocate: look for papers that almost match, to find the true match or rule candidates out",
)
DR_BLOCK = (
    "## Deep Research (mandatory fan-out)\n"
    f"You are the orchestrator. Before searching yourself, spawn exactly {FAN_OUT} research subagents with the "
    "Agent tool, all in ONE message so they run in parallel. Give each the full question text, tell it to run "
    "`python3 lit_search.py` in this directory, and give each ONE angle:\n"
    + "".join(f"{i}. {a}\n" for i, a in enumerate(DR_ANGLES, 1))
    + "Each subagent returns at most 8 candidate IDs, one line of evidence per ID, and must NOT run `submit` or "
    "write submission.json. When all have reported, you merge the candidates, check them against every "
    "constraint (`get-work` / `verify-id` where unsure) and run `submit` yourself. "
    "Do not spawn more subagents than that.\n"
)


def build_lean_cmd(arm: str, prompt: str = SESSION_PROMPT) -> list[str]:
    """argv for one lean headless session. Same isolation flags as agent_cli.build_agent_cmd, but the tool
    list is Bash,Read,Write (plus Agent for SONNET-DR only)."""
    spec = ARMS[arm]
    tools = ",".join(LEAN_TOOLS + ((AGENT_TOOL,) if spec["subagents"] else ()))
    return [
        "claude", "-p", prompt,
        "--model", spec["model"],
        "--output-format", "stream-json", "--verbose",
        "--setting-sources", "project", "--strict-mcp-config", "--disable-slash-commands",
        "--no-session-persistence",
        "--tools", tools, "--allowedTools", tools,
    ]


def lean_env(arm: str, task_id: str, sample: int, base: dict[str, str] | None = None) -> dict[str, str]:
    """Agent env: telemetry exported and tagged bench/arm/task (agent_env refuses without telemetry), lean
    lit_search output, and the capped thinking budget."""
    env = agent_env(base, tags={"bench": "th117", "arm": arm, "task": task_id, "sample": str(sample)})
    env["LIT_SEARCH_LEAN"] = "1"
    env["MAX_THINKING_TOKENS"] = str(THINKING_BUDGET)
    # Claude Code moves a Bash command that outlives its default timeout (120 s) to the background, where a
    # slow tool's output is lost to the agent (Q4 stage2 failure analysis, defect 5): never let that happen.
    env["BASH_DEFAULT_TIMEOUT_MS"] = str(BASH_TIMEOUT_MS)
    env["BASH_MAX_TIMEOUT_MS"] = str(BASH_TIMEOUT_MS)
    if ARMS[arm].get("mechanism"):
        mechanism_env(env)
    return env


def _mechanism_module(name: str) -> Any:
    """The mechanisms/<module> for a subcommand NAME (imported lazily: a builder's half-done module must not
    break the non-mechanism arms)."""
    import mechanisms  # noqa: PLC0415

    return mechanisms.get(name)


def mechanism_block(name: str) -> str:
    """The one added prompt block of a mechanism arm: mechanisms/<module>.PROMPT, nothing else."""
    mod = _mechanism_module(name)
    return f"## Mechanism ({mod.THEORY})\n{mod.PROMPT}\n"


def mechanism_ready(name: str) -> tuple[bool, str]:
    """(ready, reason). A mechanism whose run() or structural_check() is still a NotImplementedError stub is
    not ready: its arm is skipped with that reason in --dry-run and refused at launch, never faked."""
    try:
        mod = _mechanism_module(name)
    except Exception as exc:  # import error in a module still being written
        return False, f"mechanism '{name}' does not import: {exc}"
    for fn in ("run", "structural_check"):
        try:
            src = inspect.getsource(getattr(mod, fn))
        except (AttributeError, OSError, TypeError):
            return False, f"mechanism '{name}' has no {fn}()"
        if "raise NotImplementedError" in src:
            return False, f"mechanism '{name}': {fn}() is still a NotImplementedError stub"
    return True, "ready"


def arm_readiness(arms: list[str]) -> dict[str, tuple[bool, str]]:
    out: dict[str, tuple[bool, str]] = {}
    for arm in arms:
        mech = ARMS[arm].get("mechanism")
        out[arm] = mechanism_ready(mech) if mech else (True, "ready")
    return out


def mechanism_env(env: dict[str, str]) -> dict[str, str]:
    """Mechanism venv Python (sentence-transformers, paper-qa) and the local LLM endpoint, unless already set."""
    import mechanisms  # noqa: PLC0415

    if MECH_VENV_PYTHON.exists():
        env.setdefault(mechanisms.MECH_PYTHON_ENV, str(MECH_VENV_PYTHON))
    env.setdefault(mechanisms.LLM_BASE_ENV, mechanisms.llm_base_url())
    env.setdefault("LIT_SEARCH_AGENT_CLI_DIR", str(RESULTS_DB_DIR))  # nested claude -p calls use agent_cli.agent_env
    env.setdefault(mechanisms.MODELS_ENV, mechanisms.models_version())
    return env


def mechanism_cost_usd(ws: Path) -> float:
    """Measured USD of the nested Claude calls the session's mechanism tools made (result.cost_usd of every
    .mechanism/*.json trace). Not in the session's own total_cost_usd, so run_session adds it for the spend stop."""
    total = 0.0
    for rec in _load_traces(ws):
        try:
            total += float((rec.get("result") or {}).get("cost_usd") or 0.0)
        except (TypeError, ValueError):
            continue
    return round(total, 6)


def _load_traces(ws: Path) -> list[dict[str, Any]]:
    from mechanisms import trace as mtrace  # noqa: PLC0415

    return mtrace.load_traces(ws)


def mechanism_fidelity(arm: str, ws: Path) -> dict[str, Any] | None:
    """Structural check of a mechanism arm over this task's .mechanism/ traces: did the agent actually use the
    tool (used) and did it meet the mechanism's rule (structural_ok). None for arms with no mechanism."""
    name = ARMS[arm].get("mechanism")
    if not name:
        return None
    import lit_search as ls_mod  # noqa: PLC0415

    check = ls_mod.check_mechanism(name, ws)
    return {"mechanism": name, "traces": check["traces"], "used": check["traces"] > 0,
            "structural_ok": check["traces"] > 0 and not check["missing"], "structural_missing": check["missing"]}


def build_prompt(arm: str, task: dict[str, Any], timeout_s: int) -> str:
    task_type = task["type"]
    mech = ARMS[arm].get("mechanism")
    if task_type == "deep":
        rules = (
            "- This is a **DEEP** task: at most ONE target paper. Submit one ID, or `submit --none` if you are "
            "convinced after a thorough search that no real paper satisfies every constraint.\n"
        )
    else:
        rules = (
            "- This is a **WIDE** task: several papers satisfy the criteria. Scoring is IoU against the full set, "
            "so aim for high recall AND high precision. Submit every qualifying paper.\n"
        )
    return (
        f"# AutoResearchBench Task `{task['task_id']}` ({task_type.upper()} / {task['category']})\n\n"
        "Read `TASK.json` in the current directory. Do NOT inspect files outside this directory.\n\n"
        f"## Task Rules\n{rules}\n"
        "## Tools\n"
        "Search only through `python3 lit_search.py` (it carries the API credentials, cache and rate pacing):\n"
        "- `search-arxiv \"<query>\"`, `search-openalex \"<query>\" [--from-year Y --to-year Y]`, `get-work <id>`\n"
        "- `citations <id> [--direction forward|backward|both]`, `related <id>`, `author-works \"<name>\"`, "
        "`verify-id <id>`\n"
        "Output is deliberately short (abstracts cut to 300 characters, at most 8 rows). If a call returns "
        "`api_unavailable`, wait briefly and retry; that is not evidence a paper is missing.\n\n"
        + (DR_BLOCK + "\n" if ARMS[arm]["subagents"] else "")
        + (mechanism_block(mech) + "\n" if mech else "")
        + "## Submitting\n"
        "You MUST finish by running `python3 lit_search.py submit <id> [<id> ...]` with arXiv IDs or DOIs "
        "(`submit --none` for a Deep task with no match). A session that ends without running `submit` scores "
        "zero, so never end your final turn without it, even if the search was hard or a tool kept failing: submit "
        "your best candidate that you saw in a tool result (Wide: every candidate you believe qualifies), or "
        "`submit --none` on a Deep task if nothing qualified. It writes submission.json for you; do not write the "
        "file by hand, and never submit an ID you did not see in a tool result. You may run `submit` again to "
        "replace the submission.\n\n"
        f"## Time Limit\nYou have {timeout_s // 60} minutes of wall-clock time; the run is killed at the limit. "
        "Submit a provisional answer as soon as you have a verified candidate.\n"
    )


def setup_workspace(arm: str, task: dict[str, Any], ws: Path, timeout_s: int) -> None:
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    public = {k: task[k] for k in ("task_id", "type", "category", "question")}  # never answer / arxiv_id / is_none
    (ws / "TASK.json").write_text(json.dumps(public, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    shutil.copy2(LIT_SEARCH_PY, ws / "lit_search.py")
    (ws / "PROMPT.md").write_text(build_prompt(arm, task, timeout_s), encoding="utf-8")
    mech = ARMS[arm].get("mechanism")
    if mech:  # only a mechanism arm gets the package, and only its own module plus the shared ones (Q4SR3-03), so
        # lit_search.py there exposes exactly one extra subcommand; .protocol.json also filters load_all to it
        import mechanisms  # noqa: PLC0415

        (ws / "mechanisms").mkdir()
        for stem in (*mechanisms.SHARED_MODULES, mechanisms.module_name_of(mech)):
            shutil.copy2(MECHANISMS_DIR / f"{stem}.py", ws / "mechanisms" / f"{stem}.py")
        (ws / ".protocol.json").write_text(
            json.dumps({"arm": arm, "protocol": "th117", "mechanism": mech}) + "\n", encoding="utf-8")


def launch_preflight(need_usd: float = 0.0, check=openalex_preflight, env: dict[str, str] | None = None) -> str:
    """Refuse to spend on agent sessions unless OpenAlex is keyed and has budget. The first smoke ran with no
    OPENALEX_API_KEY, hit the shared free daily budget (HTTP 429) and measured the outage, not the arm."""
    key = (env if env is not None else os.environ).get("OPENALEX_API_KEY", "").strip()
    if not key:
        raise SystemExit('OPENALEX_API_KEY is not set: export OPENALEX_API_KEY="$(secret get example.openalex-api-key)" '
                         "before launching (an unkeyed run shares the free daily budget and hits LIT_SEARCH_OUTAGE)")
    ok, detail = check(need_usd=need_usd)
    if not ok:
        raise SystemExit(f"OpenAlex preflight failed: {detail}")
    return detail


# --- pre-launch latency check (Q4N2-02) ---------------------------------------------------------------
# Under host load the tool calls slowed 2-4x (canary at fcb82ca: fulltext-rag mean 267 s, max 487 s), so a TH-114
# session making its 3 allowed calls could hit the 1200 s wall limit and measure load, not the tool. Before any session
# starts, each launched tool arm's tool makes one timed probe call on a fixed public question with well-known papers (no
# benchmark gold), and the launch is refused when a probe is slower than its threshold or was cut by its own deadline.
# Thresholds: the probe must finish in half its tool's 240 s whole-call deadline (120 s), except fulltext-rag, whose
# 4-paper probe is ONE round of its 4 parallel judge calls while a 12-paper call is 3 rounds, so 3 x 80 s must fit 240 s.
LATENCY_PROBE_QUESTION = ("Which paper introduced the Transformer, a sequence transduction model for machine translation "
                          "based only on attention mechanisms, without recurrence or convolutions?")
LATENCY_PROBES: dict[str, tuple[list[str], float]] = {
    "fulltext-rag": (["--papers", "1706.03762,1409.0473,1508.04025,1810.04805", "--question-file", "TASK.json"], 80.0),
    "snowball": (["--seeds", "1706.03762,1409.0473"], 120.0),
    "cocite-ppr": (["--anchors", "1706.03762,1409.0473,1508.04025"], 120.0),
    "rerank": (["--candidates-from-log"], 120.0),
}
RERANK_PROBE_SEARCH = ["search-openalex", "attention neural machine translation", "--max", "30"]
EXIT_LATENCY_STOP = 5


def latency_probe(tool: str, work_dir: Path) -> dict[str, Any]:
    """One timed call of tool in a scratch workspace (a public probe question, no benchmark task): wall seconds, exit
    code, Luna cost and how many papers the tool's own deadline left unjudged."""
    argv, _limit = LATENCY_PROBES[tool]
    ws = Path(work_dir) / "_latency_probe" / tool
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    (ws / "TASK.json").write_text(json.dumps({"task_id": "latency-probe", "type": "deep", "category": "",
                                              "question": LATENCY_PROBE_QUESTION}, indent=2) + "\n", encoding="utf-8")
    shutil.copy2(LIT_SEARCH_PY, ws / "lit_search.py")
    shutil.copytree(MECHANISMS_DIR, ws / "mechanisms", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    env = dict(os.environ, Q4_MECH_MODELS="v2", LIT_SEARCH_REEXEC="1")
    env.pop("TESTQ_ACTIVE", None)
    py = str(MECH_VENV_PYTHON if MECH_VENV_PYTHON.exists() else sys.executable)
    if tool == "rerank":  # rerank reads the workspace's logged searches: one search first, not timed
        subprocess.run([py, "lit_search.py", *RERANK_PROBE_SEARCH], cwd=ws, env=env, capture_output=True, text=True,
                       timeout=300)
    t0 = time.time()
    try:
        p = subprocess.run([py, "lit_search.py", tool, *argv], cwd=ws, env=env, capture_output=True, text=True,
                           timeout=BASH_TIMEOUT_MS / 1000)
        rc, tail = p.returncode, (p.stderr or p.stdout)[-300:]
    except subprocess.TimeoutExpired:
        rc, tail = -9, "probe exceeded the Bash timeout"
    wall = round(time.time() - t0, 1)
    traces = sorted((ws / ".mechanism").glob(f"{tool}-*.json"), key=lambda x: x.stat().st_mtime)
    res = (json.loads(traces[-1].read_text(encoding="utf-8")).get("result") or {}) if traces else {}
    c = res.get("counts") or {}
    late = int(c.get("papers_time_limited") or c.get("pool_unscored_time") or c.get("sim_unscored_time") or 0)
    return {"tool": tool, "wall_s": wall, "exit": rc, "cost_usd": float(res.get("cost_usd") or 0.0),
            "time_limited": late, "tail": "" if rc == 0 else tail}


def latency_check(arms: list[str], work_dir: Path, probe=latency_probe, loadavg=os.getloadavg,
                  cpus: int | None = None) -> dict[str, Any]:
    """Probe each launched arm's tool once (the checks above). ok is False when any probe errored, took longer than its
    threshold, or was cut by its own deadline; lines are the report printed at launch (host load first)."""
    l1, l5, l15 = loadavg()
    lines = [f"latency check: host load average {l1:.1f} / {l5:.1f} / {l15:.1f} (1/5/15 min) on {cpus or os.cpu_count()} CPUs"]
    tools = list(dict.fromkeys(ARMS[a]["mechanism"] for a in arms if ARMS.get(a, {}).get("mechanism")))
    ok, cost, probes = True, 0.0, []
    for tool in tools:
        if tool not in LATENCY_PROBES:
            lines.append(f"  {tool}: no latency probe defined (not checked)")
            continue
        limit = LATENCY_PROBES[tool][1]
        r = probe(tool, work_dir)
        probes.append(r)
        cost += float(r.get("cost_usd") or 0.0)
        good = r["exit"] == 0 and r["wall_s"] <= limit and not r.get("time_limited")
        ok = ok and good
        why = ("" if good else " -> TOO SLOW" if r["wall_s"] > limit else
               " -> CUT BY ITS DEADLINE" if r.get("time_limited") else f" -> ERROR exit {r['exit']}: {r.get('tail', '')!r}")
        lines.append(f"  {tool}: probe {r['wall_s']:.1f} s (threshold {limit:g} s), {r.get('time_limited', 0)} not judged for "
                     f"time, {r.get('cost_usd', 0.0):.3f} USD{why}")
    if not tools:
        lines.append("  no tool arm launched (nothing to probe)")
    lines.append("latency check: " + ("PASSED" if ok else "FAILED (refusing to launch; retry when the host is less loaded)"))
    return {"ok": ok, "lines": lines, "cost_usd": round(cost, 6), "probes": probes, "load": [l1, l5, l15]}


# --- the paired subset ------------------------------------------------------------------------------
def _h(s: str) -> str:
    return hashlib.sha256((SUBSET_SALT + s).encode("utf-8")).hexdigest()


def select_subset(tasks: list[dict[str, Any]], per_type: int = SUBSET_PER_TYPE) -> list[str]:
    """Task IDs of the paired subset by the documented rule (module docstring). Deep first, then wide,
    each ordered by domain-hash."""
    chosen: list[str] = []
    for typ in ("deep", "wide"):
        pool = [t for t in tasks if t["type"] == typ and not (typ == "deep" and t.get("is_none"))]
        picks: dict[str, dict[str, Any]] = {}
        for t in pool:
            cur = picks.get(t["category"])
            if cur is None or _h(t["task_id"]) < _h(cur["task_id"]):
                picks[t["category"]] = t
        ranked = sorted(picks, key=lambda dom: _h(f"domain:{typ}:{dom}"))[:per_type]
        chosen.extend(picks[dom]["task_id"] for dom in ranked)
    return chosen


def select_subset_v2(tasks: list[dict[str, Any]], per_type: int = SUBSET_V2_PER_TYPE,
                     domains: int = SUBSET_V2_DOMAINS) -> list[str]:
    """The 20-task Stage 2 v2 subset (results/stage2v2_prereg.md section 2). Per type: the th117-subset-v1 picks of
    the first 5 ranked domains (the original 10, same order), then the picks of ranked domains 6..`domains`, then
    fill the remaining slots from the other eligible tasks by smallest sha256("th117-v1:fill:" + task_id).
    A pure function of tasks and the salts."""
    chosen: list[str] = []
    for typ in ("deep", "wide"):
        pool = [t for t in tasks if t["type"] == typ and not (typ == "deep" and t.get("is_none"))]
        picks: dict[str, dict[str, Any]] = {}
        for t in pool:
            cur = picks.get(t["category"])
            if cur is None or _h(t["task_id"]) < _h(cur["task_id"]):
                picks[t["category"]] = t
        ranked = sorted(picks, key=lambda dom: _h(f"domain:{typ}:{dom}"))[:domains]
        ids = [picks[dom]["task_id"] for dom in ranked]
        rest = sorted((t["task_id"] for t in pool if t["task_id"] not in ids), key=lambda i: _h(f"fill:{i}"))
        chosen.extend((ids + rest)[:per_type])
    return chosen


def subset_record(tasks: list[dict[str, Any]], v2: bool = True) -> dict[str, Any]:
    ids = select_subset_v2(tasks) if v2 else select_subset(tasks)
    by_id = {t["task_id"]: t for t in tasks}
    if v2:
        return {
            "id": "th117-subset-v2",
            "rule": "results/stage2v2_prereg.md section 2: extends th117-subset-v1 per type (non-None Deep, all Wide): "
                    "original 5 domain picks kept, picks of ranked domains 6-8, then 2 fill tasks by "
                    "sha256('th117-v1:fill:' + task_id); chosen before any Stage 2 v2 run",
            "salt": SUBSET_SALT,
            "per_type": SUBSET_V2_PER_TYPE,
            "task_ids": ids,
            "tasks": [{"task_id": i, "type": by_id[i]["type"], "category": by_id[i]["category"]} for i in ids],
        }
    return {
        "id": "th117-subset-v1",
        "rule": "see th117.py module docstring: per type, non-None, one task per domain by sha256 of the task id, "
                "five domains ranked by sha256 of the domain; chosen before any TH-117 run",
        "salt": SUBSET_SALT,
        "per_type": SUBSET_PER_TYPE,
        "task_ids": ids,
        "tasks": [{"task_id": i, "type": by_id[i]["type"], "category": by_id[i]["category"]} for i in ids],
    }


def load_subset(path: Path = SUBSET_PATH) -> list[str]:
    return list(json.loads(path.read_text(encoding="utf-8"))["task_ids"])


def smoke_task_ids(task_ids: list[str], tasks: list[dict[str, Any]]) -> list[str]:
    """The smoke tasks: the first Deep and the first Wide task of the subset (the cost gate runs one of each)."""
    kind = {t["task_id"]: t["type"] for t in tasks}
    out: list[str] = []
    for typ in ("deep", "wide"):
        first = next((i for i in task_ids if kind.get(i) == typ), None)
        if first:
            out.append(first)
    return out


# --- estimate (--dry-run) ---------------------------------------------------------------------------
# Assumptions, not measurements: no lean session has run yet. The smoke run replaces them.
LEAN_FACTOR = 1.0          # lean vs Q4 per-task spend (no discount until measured)
OPUS_PRICE_RATIO = 5.0     # Opus list price vs Sonnet per token (Opus tier is 5x Sonnet: $15/$75 vs $3/$15 per MTok)
SUBAGENT_SHARE = 0.5       # one deep-research subagent costs about this fraction of a whole single-agent session


def prior_per_task_usage(results_dir: Path = RESULTS_GLOB_DIR) -> dict[str, Any]:
    """Mean per-task usage over every prior Q4 autoresearch-bench run that finished (status ok); each run
    covered 40 tasks and only run totals were recorded, so this is total / total_tasks."""
    runs: list[dict[str, Any]] = []
    for p in sorted(results_dir.glob("q4*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        runs.extend(r for r in data if isinstance(r, dict) and r.get("status") == "ok" and r.get("total_tasks"))
    if not runs:
        raise SystemExit(f"no prior Q4 runs with status ok under {results_dir}; cannot estimate")
    tasks = sum(r["total_tasks"] for r in runs)

    def per_task(key: str) -> float:
        return sum(float(r.get(key) or 0) for r in runs) / tasks

    return {"runs": len(runs), "tasks": tasks, "tokens": per_task("tokens"), "cost_usd": per_task("cost_usd"),
            "turns": per_task("num_turns"), "wall_s": per_task("wall_s")}


def arm_multiplier(arm: str, opus_ratio: float = OPUS_PRICE_RATIO, fan_out: int = FAN_OUT,
                   subagent_share: float = SUBAGENT_SHARE) -> dict[str, float]:
    """Cost and token multiplier of an arm over one lean Sonnet session."""
    if arm == "SONNET-DR":
        m = 1.0 + fan_out * subagent_share
        return {"cost": m, "tokens": m, "agents": 1 + fan_out}
    if arm == "OPUS":
        return {"cost": opus_ratio, "tokens": 1.0, "agents": 1}
    return {"cost": 1.0, "tokens": 1.0, "agents": 1}


MECH_COST_FACTOR = 1.5  # assumed: a mechanism arm costs this much more than SONNET per session (unmeasured)
SPEND_SAFETY = 1.25    # the spend stop reserves this multiple of an arm's estimated session cost


def smoke_per_arm(path: Path | None = None) -> dict[str, dict[str, float]]:
    """Measured mean per-session cost and tokens per arm from smoke result files ({} when absent). Default: the Q4-T28
    Stage 2 v2 smoke (SONNET and the tool arms, session cost including the Luna estimate) and, for arms it lacks
    (OPUS, SONNET-DR), the TH-117 smoke. SONNET-DR tokens are a lower bound (see session_usage); its cost is exact."""
    if path is None:
        merged = smoke_per_arm(SMOKE_RESULTS)
        merged.update(smoke_per_arm(STAGE2V2_SMOKE))  # the newer smoke wins for the arms it measured
        return merged
    try:
        sessions = json.loads(path.read_text(encoding="utf-8"))["sessions"]
    except (OSError, ValueError, KeyError):
        return {}
    by: dict[str, list[dict[str, Any]]] = {}
    for s in sessions:
        if s.get("cost_usd"):
            by.setdefault(s["arm"], []).append(s)
    return {a: {"cost_usd": sum(float(s["cost_usd"]) for s in v) / len(v),
                "tokens": sum(float(s.get("tokens") or 0) for s in v) / len(v), "n": len(v)}
            for a, v in by.items()}


def session_cost_estimate(arm: str, usage: dict[str, Any] | None, per_arm: dict[str, dict[str, float]] | None,
                          opus_ratio: float = OPUS_PRICE_RATIO) -> tuple[float, float, str]:
    """(usd, tokens, basis) for one session of an arm: its own smoke measurement; a mechanism arm is the SONNET
    measurement times MECH_COST_FACTOR; otherwise the Q4 prior times the arm multiplier."""
    per_arm = per_arm or {}
    if arm in per_arm:
        return per_arm[arm]["cost_usd"], per_arm[arm]["tokens"], "smoke"
    if ARMS[arm].get("mechanism") and "SONNET" in per_arm:
        return (per_arm["SONNET"]["cost_usd"] * MECH_COST_FACTOR, per_arm["SONNET"]["tokens"] * MECH_COST_FACTOR,
                f"smoke SONNET x{MECH_COST_FACTOR} (assumed)")
    if usage is None:
        raise SystemExit(f"no smoke measurement and no prior usage to estimate arm {arm}")
    mult = arm_multiplier(arm, opus_ratio=opus_ratio)
    return (usage["cost_usd"] * LEAN_FACTOR * mult["cost"], usage["tokens"] * LEAN_FACTOR * mult["tokens"],
            "Q4 prior x multiplier (assumed)")


def estimate(n_tasks: int, samples: int, usage: dict[str, Any] | None, arms: list[str] | None = None,
             opus_ratio: float = OPUS_PRICE_RATIO, per_arm: dict[str, dict[str, float]] | None = None) -> dict[str, Any]:
    rows = []
    for arm in arms or ALL_ARMS:
        mult = arm_multiplier(arm, opus_ratio=opus_ratio)
        sessions = n_tasks * samples
        per_cost, per_tok, basis = session_cost_estimate(arm, usage, per_arm, opus_ratio)
        rows.append({
            "arm": arm, "model": ARMS[arm]["model"], "sessions": sessions, "basis": basis,
            "agents_per_session": mult["agents"], "agent_sessions": int(sessions * mult["agents"]),
            "cost_mult_vs_sonnet": round(per_cost / per_arm["SONNET"]["cost_usd"], 2) if per_arm and "SONNET" in per_arm
            else mult["cost"],
            "est_tokens_per_session": round(per_tok), "est_cost_per_session": round(per_cost, 4),
            "est_tokens": round(per_tok * sessions), "est_cost_usd": round(per_cost * sessions, 2),
        })
    return {"rows": rows, "total_sessions": sum(r["sessions"] for r in rows),
            "total_tokens": sum(r["est_tokens"] for r in rows),
            "total_cost_usd": round(sum(r["est_cost_usd"] for r in rows), 2)}


def render_estimate(n_tasks: int, samples: int, usage: dict[str, Any] | None, est: dict[str, Any],
                    skipped: dict[str, str] | None = None, max_usd: float | None = None) -> str:
    out = [
        f"TH-117 dry run: {n_tasks} paired tasks x {samples} samples x {len(est['rows'])} arms "
        f"= {est['total_sessions']} sessions (nothing launched)",
    ]
    if usage:
        out.append(f"Fallback basis: {usage['runs']} finished Q4 runs ({usage['tasks']} task sessions): mean per "
                   f"task {usage['tokens']:,.0f} tokens, ${usage['cost_usd']:.3f}, {usage['turns']:.1f} turns")
    out += [
        "Per-arm basis: measured per-session cost from the smoke runs (results/stage2v2_smoke_run.json, else "
        f"results/th117_smoke2.json) where an arm was measured; an unmeasured mechanism arm is SONNET x{MECH_COST_FACTOR} "
        "(assumed).",
        "",
        "| Arm | Sessions | Agents/session | Est tokens | Est cost | Cost x Sonnet |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in est["rows"]:
        out.append(f"| {r['arm']} | {r['sessions']} | {r['agents_per_session']} | {r['est_tokens']:,} | "
                   f"${r['est_cost_usd']:,.2f} | {r['cost_mult_vs_sonnet']:.1f}x |")
    out.append(f"| **Total** | {est['total_sessions']} | | {est['total_tokens']:,} | ${est['total_cost_usd']:,.2f} | |")
    out += ["", "Cost basis per arm: " + "; ".join(f"{r['arm']}: {r['basis']}" for r in est["rows"])]
    smoke_cost = sum(r["est_cost_per_session"] for r in est["rows"])
    out.append(f"Smoke gate (1 Deep + 1 Wide task per arm, {2 * len(est['rows'])} sessions): about ${2 * smoke_cost:.2f}.")
    for arm, why in (skipped or {}).items():
        out.append(f"SKIPPED {arm}: {why}")
    if max_usd is not None:
        total = est["total_cost_usd"]
        out.append(f"Spend cap --max-usd ${max_usd:,.2f}: estimate ${total:,.2f} "
                   + ("fits." if total * SPEND_SAFETY <= max_usd else f"does NOT fit with the x{SPEND_SAFETY} reserve; "
                                                                      "the run would stop early."))
    return "\n".join(out)


# --- running -----------------------------------------------------------------------------------------
LOCK = threading.Lock()


def session_usage(stdout: str) -> dict[str, Any]:
    """Usage of one headless session. A deep-research session emits one `result` event per agent (main plus
    each subagent, each carrying that agent's own tokens and turns) while total_cost_usd is the session total, so
    parse_cli_usage (last result only) undercounted SONNET-DR tokens and turns in smoke 1. Tokens and turns are
    summed over the result events; cost is the session total. Still a LOWER BOUND for SONNET-DR: smoke 2 had 4 result
    events for main + 4 subagents and the stream summed to 220k tokens against 793k in ClickHouse
    (claude_code.token.usage, bench=th117). cost_usd matches ClickHouse exactly; for a multi-agent arm take
    tokens from ClickHouse."""
    results = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "result" and isinstance(ev.get("usage"), dict):
            results.append(ev)
    base = parse_cli_usage(stdout)
    if len(results) < 2:
        return base
    in_tok = out_tok = turns = 0
    for ev in results:
        u = ev["usage"]
        in_tok += (int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0)
                   + int(u.get("cache_read_input_tokens") or 0))
        out_tok += int(u.get("output_tokens") or 0)
        turns += int(ev.get("num_turns") or 0)
    cost = max(float(ev.get("total_cost_usd") or 0.0) for ev in results)
    return {"input_tokens": in_tok, "output_tokens": out_tok, "tokens": in_tok + out_tok,
            "cost_usd": round(cost, 6), "num_turns": turns, "result_events": len(results)}


def prior_spend_usd(given: float | None, smoke: bool, path: Path = STAGE2V2_SMOKE) -> float:
    """Spend the guard starts from: --prior-usd when given, 0 for a smoke, else the Q4-T28 smoke's spent_usd (the
    prereg cap includes it; Q4SR3-08). A resume replaces it with the saved spent_usd, which already includes it."""
    if given is not None:
        return float(given)
    if smoke:
        return 0.0
    try:
        return float(json.loads(path.read_text(encoding="utf-8")).get("spent_usd") or 0.0)
    except (OSError, ValueError):
        return 0.0


class SpendGuard:
    """Hard spend stop. reserve() is called before a session starts: measured spend, plus the reserved estimate of
    every session in flight, plus this session's estimate (x SPEND_SAFETY) must stay within max_usd, else it
    refuses and stays tripped (no further session starts). settle() swaps the reservation for the measured cost."""

    def __init__(self, max_usd: float, est_usd: dict[str, float], safety: float = SPEND_SAFETY) -> None:
        self.max_usd = max_usd
        self.est_usd = est_usd
        self.safety = safety
        self.spent = 0.0
        self.prior = 0.0   # part of spent that was spent before this launch (the Q4-T28 smoke), counted against max_usd
        self.inflight: dict[int, float] = {}
        self.tripped: str | None = None
        self._next = 0
        self._lock = threading.Lock()

    def reserve(self, arm: str) -> int | None:
        with self._lock:
            if self.tripped:
                return None
            need = self.est_usd[arm] * self.safety
            projected = self.spent + sum(self.inflight.values()) + need
            if projected > self.max_usd:
                self.tripped = (f"spend stop: measured ${self.spent:.2f} + in flight "
                                f"${sum(self.inflight.values()):.2f} + this {arm} session ${need:.2f} would pass "
                                f"--max-usd ${self.max_usd:.2f}")
                return None
            self._next += 1
            self.inflight[self._next] = need
            return self._next

    def settle(self, token: int, actual_usd: float) -> None:
        with self._lock:
            self.inflight.pop(token, None)
            self.spent += float(actual_usd or 0.0)


def run_session(arm: str, task: dict[str, Any], sample: int, work_dir: Path, timeout_s: int) -> dict[str, Any]:
    ws = work_dir / f"{arm}-s{sample}" / task["task_id"]
    setup_workspace(arm, task, ws, timeout_s)
    env = lean_env(arm, task["task_id"], sample)
    t0 = time.time()
    timed_out = False
    try:
        proc = subprocess.run(build_lean_cmd(arm), cwd=ws, env=env, capture_output=True, text=True,
                              timeout=timeout_s + 30)
        stdout = proc.stdout or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
    wall_s = round(time.time() - t0, 2)
    (ws / "agent_stream.jsonl").write_text(stdout, encoding="utf-8")
    usage = session_usage(stdout)
    mech_cost = mechanism_cost_usd(ws) if ARMS[arm].get("mechanism") else 0.0
    if mech_cost:
        usage = {**usage, "cost_usd": round(float(usage.get("cost_usd") or 0.0) + mech_cost, 6)}
    calls = stream_calls.summarize(stream_calls.parse_stream(stdout))
    sub_path = ws / "submission.json"
    sub: dict[str, Any] | None = None
    error: str | None = None
    if sub_path.exists():
        try:
            sub = json.loads(sub_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            error = f"invalid_submission_json: {exc}"
    else:
        error = f"timeout_after_{timeout_s}s" if timed_out else "missing_submission_json"
    if sub is None:
        sub = {"task_id": task["task_id"], "state": "empty", "papers": [], "error": error}
    return {"arm": arm, "sample": sample, "task_id": task["task_id"], "wall_s": wall_s, "timed_out": timed_out,
            "leaks": sorted(m for m in LEAK_MARKERS if m in stdout), "outage": outage_hits(stdout),
            "error": error, "scored_submission": error is None and not outage_hits(stdout), **usage,
            "mechanism_cost_usd": mech_cost, "calls": calls,
            "mechanism": mechanism_fidelity(arm, ws), "submission": sub}


def score_group(tasks: list[dict[str, Any]], sessions: list[dict[str, Any]]) -> dict[str, Any]:
    report = evaluate_submissions(tasks, [s["submission"] for s in sessions])
    return {"metrics": report["metrics"], "outcomes": report["outcomes"],
            "per_task_score": {str(o["item_id"]): o["numeric_value"] for o in report["outcomes"]}}


def ledger_identity(arm: str) -> tuple[str, str | None]:
    """(Theorycraft arm, theory id): SONNET is CONTROL, a mechanism arm is its theory, SONNET-DR TH-118, OPUS TH-117."""
    return ARMS[arm]["ledger"]


def ledger_wave(smoke: bool, wave: str) -> str:
    """Theorycraft wave for a launch. A smoke run always records under "smoke", so its 1-task groups can never take
    the run IDs (th117-<wave>-<arm>-s<n>-<model>) the real run of the same arms will use."""
    return "smoke" if smoke else wave


def record_group(ledger: LedgerClient, arm: str, sample: int, group: list[dict[str, Any]], outcomes: list[dict[str, Any]],
                 expected: int, wave: str = LEDGER_WAVE, stage: str = "scored") -> dict[str, Any]:
    """Record one (arm, sample) group on Theorycraft (POST /api/v1/runs, outcomes, PATCH complete). Never raises:
    the sessions are already paid for, so a ledger failure is returned in the record, not thrown."""
    model = ARMS[arm]["model"]
    ledger_arm, theory_id = ledger_identity(arm)
    run_id = f"th117-{wave}-{arm.replace('+', '-')}-s{sample}-{model}"
    outage = [s["task_id"] for s in group if s.get("outage")]
    if outage:
        status, reason = "failed", f"api_unavailable on {len(outage)}/{len(group)} tasks: {sorted(outage)[:5]}"
    elif len(group) < expected:
        status, reason = "failed", f"incomplete: {len(group)}/{expected} sessions ran (spend stop)"
    elif not outcomes:
        status, reason = "failed", "no_outcomes_recorded"
    else:
        status, reason = "ok", None
    rec: dict[str, Any] = {"ledger_run_id": run_id, "arm": ledger_arm, "theory_id": theory_id, "model": model,
                           "status": status, "failure_reason": reason, "error": None}
    try:
        ledger.start_run(run_id=run_id, benchmark_id=BENCHMARK_ID, arm=ledger_arm, theory_id=theory_id,
                         model=model, wave=wave, question="Q4", stage=stage)
        if outcomes:
            ledger.append_outcomes(run_id, outcomes)
        ledger.complete_run(run_id, status=status, tokens=sum(int(s.get("tokens") or 0) for s in group),
                            agent_time_s=sum(float(s.get("wall_s") or 0.0) for s in group), failure_reason=reason)
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, LedgerRefusal):
            rec["status"] = "refused"
        rec["error"] = str(exc)
        print(f"WARNING: Theorycraft recording of {run_id} failed: {exc}", file=sys.stderr, flush=True)
    return rec


def guarded_session(guard: SpendGuard | None, arm: str, task: dict[str, Any], sample: int, work_dir: Path,
                    timeout_s: int, session_fn=None) -> dict[str, Any] | None:
    """run_session behind the spend stop: None (nothing started) when the guard refuses."""
    session_fn = session_fn or run_session
    token = guard.reserve(arm) if guard else 0
    if token is None:
        return None
    rec: dict[str, Any] | None = None
    try:
        rec = session_fn(arm, task, sample, work_dir, timeout_s)
        return rec
    finally:
        if guard:
            guard.settle(token, float(rec.get("cost_usd") or 0.0) if rec else 0.0)


def run_all(arms: list[str], task_ids: list[str], samples: list[int], workers: int, work_dir: Path,
            timeout_s: int, out_path: Path, tasks_path: Path = DEFAULT_TASKS, guard: SpendGuard | None = None,
            ledger: LedgerClient | None = None, session_fn=None, wave: str = LEDGER_WAVE,
            prior: list[dict[str, Any]] | None = None, stage: str = "scored") -> list[dict[str, Any]]:
    """Run every (arm, task, sample) job; prior is the sessions an interrupted run of the same launch already
    finished (--resume): they are kept as they are and their jobs are not run again."""
    by_id = {t["task_id"]: t for t in load_jsonl_or_json(tasks_path)}
    tasks = [by_id[i] for i in task_ids]
    sessions: list[dict[str, Any]] = list(prior or [])
    finished = {(r["arm"], r["task_id"], r["sample"]) for r in sessions}
    jobs = [(arm, t, s) for s in samples for t in tasks for arm in arms  # paired: arms interleave per task
            if (arm, t["task_id"], s) not in finished]
    skipped: list[dict[str, Any]] = []

    def dump(extra: dict[str, Any] | None = None) -> None:
        payload = {"sessions": sessions, "skipped": skipped, "spent_usd": round(guard.spent, 6) if guard else None,
                   "prior_usd": round(guard.prior, 6) if guard else None,
                   "spend_stop": guard.tripped if guard else None, **(extra or {})}
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(guarded_session, guard, a, t, s, work_dir, timeout_s, session_fn): (a, t, s)
                for a, t, s in jobs}
        for fut in concurrent.futures.as_completed(futs):
            a, t, s = futs[fut]
            rec = fut.result()
            with LOCK:
                if rec is None:
                    skipped.append({"arm": a, "sample": s, "task_id": t["task_id"], "reason": guard.tripped})
                    dump()
                    print(f"[{a:<9} s{s} {t['task_id']}] SKIPPED: {guard.tripped}", flush=True)
                    continue
                sessions.append(rec)
                dump()
            mech = rec.get("mechanism")
            print(f"[{rec['arm']:<9} s{rec['sample']} {rec['task_id']}] tok={rec['tokens']} "
                  f"cost=${rec['cost_usd']:.2f} turns={rec['num_turns']} wall={rec['wall_s']}s "
                  f"err={rec['error']}" + (f" mech_used={mech['used']} structural_ok={mech['structural_ok']}"
                                           if mech else ""), flush=True)
    scores: dict[str, Any] = {}
    ledger_runs: dict[str, Any] = {}
    for arm in arms:
        for s in samples:
            group = [r for r in sessions if r["arm"] == arm and r["sample"] == s]
            if not group:
                continue
            done = {g["task_id"] for g in group}
            scores[f"{arm}-s{s}"] = score_group([t for t in tasks if t["task_id"] in done], group)
            if ledger is not None:
                ledger_runs[f"{arm}-s{s}"] = record_group(ledger, arm, s, group, scores[f"{arm}-s{s}"]["outcomes"],
                                                          expected=len(tasks), wave=wave, stage=stage)
    dump({"scores": {k: {kk: vv for kk, vv in v.items() if kk != "outcomes"} for k, v in scores.items()},
          "ledger": ledger_runs})
    refusals = [r["error"] for r in ledger_runs.values() if r["status"] == "refused"]
    if refusals:
        raise RuntimeError(f"Sessions saved to {out_path}. Theorycraft refused recording: " + "; ".join(refusals))
    return sessions


def parse_arms(spec: str) -> list[str]:
    spec = {"MECH": ",".join(MECH_ARMS), "ALL": ",".join(ARMS)}.get(spec.strip().upper(), spec)
    arms = [a.strip().upper() for a in spec.split(",") if a.strip()]
    bad = [a for a in arms if a not in ARMS]
    if bad:
        raise SystemExit(f"unknown arm(s) {bad}; valid: {', '.join(ALL_ARMS)}")
    return arms or list(ALL_ARMS)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="TH-117 lean model-power harness")
    ap.add_argument("--build-subset", action="store_true", help="write data/th117_subset.json from the rule")
    ap.add_argument("--dry-run", action="store_true", help="print session count and cost estimate; launch nothing")
    ap.add_argument("--wave", default=LEDGER_WAVE,
                    help="Theorycraft wave; part of every run ID, so a new run of the same arms needs a new wave")
    ap.add_argument("--resume", action="store_true",
                    help="keep the sessions already in --out (an interrupted run of the same launch) and run the rest")
    ap.add_argument("--smoke", action="store_true", help="1 Deep + 1 Wide task per arm, 1 sample (the cost gate)")
    ap.add_argument("--arms", default=",".join(ALL_ARMS),
                    help=f"comma list from {', '.join(ARMS)}; or 'mech' (the five SONNET+TH-11x arms) or 'all'")
    ap.add_argument("--max-usd", type=float, default=None,
                    help="hard spend stop (required to launch): no session starts that would push spend past it")
    ap.add_argument("--prior-usd", type=float, default=None,
                    help="spend already counted against --max-usd before this launch (default: the Q4-T28 smoke's "
                         "spent_usd for a real wave, 0 for --smoke); Q4-ASK-WAVE-BUDGET: --max-usd 90 includes the smoke")
    ap.add_argument("--no-ledger", action="store_true", help="do not record runs on Theorycraft")
    ap.add_argument("--latency-check-only", action="store_true",
                    help="run the pre-launch tool latency check for --arms (Luna spend about 0.5 USD) and exit (5 = failed)")
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_S)
    ap.add_argument("--opus-ratio", type=float, default=OPUS_PRICE_RATIO)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--tasks", type=Path, default=DEFAULT_TASKS)
    ap.add_argument("--subset", type=Path, default=SUBSET_PATH)
    args = ap.parse_args(argv)

    if args.build_subset:
        rec = subset_record(load_jsonl_or_json(args.tasks))
        args.subset.parent.mkdir(parents=True, exist_ok=True)
        args.subset.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {args.subset}: {rec['task_ids']}")
        return 0

    arms = parse_arms(args.arms)
    task_ids = load_subset(args.subset)
    if args.smoke:
        task_ids, samples = smoke_task_ids(task_ids, load_jsonl_or_json(args.tasks)), [1]
    else:
        samples = list(range(1, args.samples + 1))

    ready = arm_readiness(arms)
    skipped = {a: why for a, (ok, why) in ready.items() if not ok}
    live = [a for a in arms if ready[a][0]]
    per_arm = smoke_per_arm()
    try:
        usage = prior_per_task_usage()
    except SystemExit:
        if not per_arm:
            raise
        usage = None

    if args.dry_run:
        if not live:
            print("TH-117 dry run: no runnable arm.\n" + "\n".join(f"SKIPPED {a}: {w}" for a, w in skipped.items()))
            return 0
        est = estimate(len(task_ids), len(samples), usage, live, opus_ratio=args.opus_ratio, per_arm=per_arm)
        print(render_estimate(len(task_ids), len(samples), usage, est, skipped, args.max_usd))
        return 0

    if skipped:
        raise SystemExit("refusing to launch: " + "; ".join(f"{a}: {w}" for a, w in skipped.items()))
    if args.latency_check_only:
        lc = latency_check(arms, args.work_dir)
        print("\n".join(lc["lines"]) + f"\nprobe spend {lc['cost_usd']:.3f} USD", flush=True)
        return 0 if lc["ok"] else EXIT_LATENCY_STOP
    if args.max_usd is None or args.max_usd <= 0:
        raise SystemExit("--max-usd is required for a real run (the hard spend stop); try --dry-run for the estimate")
    est_usd = {a: session_cost_estimate(a, usage, per_arm, args.opus_ratio)[0] for a in arms}
    guard = SpendGuard(args.max_usd, est_usd)
    guard.spent = guard.prior = prior_spend_usd(args.prior_usd, args.smoke)
    if guard.spent:
        print(f"counting ${guard.spent:.2f} already spent (the Q4-T28 smoke) against --max-usd ${args.max_usd:.2f}", flush=True)
    prior = None
    if args.resume and args.out.exists():
        saved = json.loads(args.out.read_text(encoding="utf-8"))
        prior = [r for r in saved.get("sessions", []) if r["arm"] in arms]
        guard.spent = float(saved.get("spent_usd") or 0.0)
        guard.prior = float(saved.get("prior_usd") or 0.0)
        print(f"resume: keeping {len(prior)} finished sessions, ${guard.spent:.2f} already spent", flush=True)
    print(f"OpenAlex preflight: {launch_preflight()}", flush=True)
    lc = latency_check(arms, args.work_dir)  # Q4N2-02: refuse to launch tool arms on a host too loaded to run them
    print("\n".join(lc["lines"]), flush=True)
    guard.spent += lc["cost_usd"]  # the probes' Luna spend counts against --max-usd
    if not lc["ok"]:
        print(f"probe spend {lc['cost_usd']:.3f} USD; no session launched", flush=True)
        return EXIT_LATENCY_STOP
    ledger = None if args.no_ledger else LedgerClient()
    sessions = run_all(arms, task_ids, samples, args.workers, args.work_dir, args.timeout, args.out, args.tasks,
                       guard=guard, ledger=ledger, wave=ledger_wave(args.smoke, args.wave), prior=prior,
                       stage="smoke" if args.smoke else "scored")
    print(f"measured spend ${guard.spent:.2f} of --max-usd ${args.max_usd:.2f} over {len(sessions)} sessions", flush=True)
    if guard.tripped:
        print(guard.tripped, flush=True)
        return EXIT_SPEND_STOP
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
