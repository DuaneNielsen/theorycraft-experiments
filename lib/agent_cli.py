#!/usr/bin/env python3
"""Shared agent-CLI launch helpers for the Q4 literature-discovery benchmark runners.

Both `frontier-ai-lit-2026/run_bench.py` and `autoresearch-bench/run_bench.py` launch one
headless agent per sandbox. This module builds the command line for the supported runners
(`claude`, `agy`) and parses token usage from the runner's `stream-json` NDJSON output, so
control and every treatment arm are launched identically.

The `claude` runner grants an explicit tool allowlist (no permission bypass) and runs
without user/plugin settings, MCP servers, skills or saved sessions, so a benchmark agent
sees only its sandbox, its prompt and the listed built-in tools.
"""

from __future__ import annotations

import json
import os
from typing import Any

RUNNERS = ("claude", "agy")
DEFAULT_RUNNER = "claude"
DEFAULT_MODEL = "claude-sonnet-5-5"

# Built-in tools the agent under test may use. Subagents, workflows and scheduling tools are
# excluded so every arm is one agent doing its own searching.
CLAUDE_TOOLS = ("Bash", "Read", "Write", "Edit", "Glob", "Grep", "WebSearch", "WebFetch")

AGENT_PROMPT = "Read and follow all instructions in PROMPT.md in the current directory."


def build_agent_cmd(runner: str, model: str, prompt: str, timeout_s: int) -> list[str]:
    """Return the argv for one headless agent run."""
    if runner == "claude":
        tools = ",".join(CLAUDE_TOOLS)
        return [
            "claude",
            "-p",
            prompt,
            "--model",
            model,
            "--output-format",
            "stream-json",
            "--verbose",
            # Isolation: no user/plugin settings, hooks, MCP servers, skills or saved sessions.
            "--setting-sources",
            "project",
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--no-session-persistence",
            # Exactly these tools exist, and they run without a prompt (headless).
            "--tools",
            tools,
            "--allowedTools",
            tools,
        ]
    if runner == "agy":
        return [
            "agy",
            "--model",
            model,
            "--output-format",
            "stream-json",
            "--dangerously-skip-permissions",
            "--disable-slash-commands",
            "--print-timeout",
            f"{timeout_s}s",
            "-p",
            prompt,
        ]
    raise ValueError(f"Unknown runner '{runner}'. Valid runners: {', '.join(RUNNERS)}")


# Transcript markers of an API outage (lit_search.py's api_unavailable, OpenAlex budget refusals).
# A run whose agents hit one measured the API, not the strategy, so it must not be scored.
# The markers appear only in real API refusals: lit_search.py's runtime outage marker, and the
# OpenAlex budget refusal body (raw or JSON-escaped). The prompts and lit_search.py's source
# mention api_unavailable / daily_budget, so those bare words must not count.
OUTAGE_MARKERS = (
    "LIT_SEARCH" + "_OUTAGE",
    '"reason":"daily_budget"',
    '\\"reason\\":\\"daily_budget\\"',
)


def outage_hits(stdout: str) -> list[str]:
    return sorted({m for m in OUTAGE_MARKERS if m in stdout})


# Measured on the keyed q4 smoke runs: 4 agent sessions spent $0.0294 of OpenAlex budget.
OPENALEX_USD_PER_SESSION = 0.008


def openalex_preflight(timeout: float = 20.0, need_usd: float = 0.0) -> tuple[bool, str]:
    """One cheap OpenAlex call (uncached): refuse when the budget is exhausted or below what the run needs."""
    import urllib.error
    import urllib.request

    url = "https://api.openalex.org/works?per-page=1&select=id"
    headers = {"User-Agent": "q4-lit-preflight/1.0"}
    key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
            remaining = resp.headers.get("x-ratelimit-remaining-usd")
            prepaid = resp.headers.get("x-ratelimit-prepaid-remaining-usd")
            detail = (f"key={'yes' if key else 'no'}, remaining_usd={remaining}, prepaid_usd={prepaid}, "
                      f"need_usd~{need_usd:.2f}")
            try:
                if remaining is not None:
                    available = float(remaining) + float(prepaid or 0)
                    if available < need_usd:
                        return False, f"insufficient budget ({detail})"
            except ValueError:
                pass
            return True, f"ok ({detail})"
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        return False, f"HTTP {exc.code} (key={'yes' if key else 'no'}): {body}"
    except Exception as exc:
        return False, f"network: {exc}"


PROTOCOL_MIN_COMPLIANCE = 0.8


def protocol_gate_text(arm: str) -> str:
    """Prompt section for treatment arms: the protocol is checked from lit_search.py's call log."""
    if arm == "control":
        return ""
    return (
        "\n## Protocol Gate (mandatory)\n"
        "This arm tests the protocol above, so it is checked: `lit_search.py` logs every call you make, and the run "
        "only counts if the required steps genuinely ran. Before you finish, run `python3 lit_search.py protocol-check`. "
        "If it reports missing steps, perform them with real `lit_search.py` calls (not scripts that bypass the CLI), "
        "update `submission.json` with what they find, and check again until it reports `\"ok\": true`.\n"
    )


def write_protocol_marker(arm: str, ws) -> None:
    if arm != "control":
        (ws / ".protocol.json").write_text(json.dumps({"arm": arm}) + "\n", encoding="utf-8")


def load_lit_search(path):
    """Import lit_search.py (for check_protocol) from its file path."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("q4_lit_search", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def protocol_summary(arm: str, checks: dict[str, dict]) -> tuple[float, dict[str, list[str]]]:
    """Compliance fraction over topics/tasks and the missing steps of the non-compliant ones."""
    if arm == "control" or not checks:
        return 1.0, {}
    bad = {k: v.get("missing", []) for k, v in checks.items() if not v.get("ok")}
    return round(1.0 - len(bad) / len(checks), 4), bad


# Claude Code telemetry lives in the user settings' env block, which `--setting-sources project`
# skips. Without copying it in, every benchmark session runs invisible to cost tracking.
TELEMETRY_KEYS = ("CLAUDE_CODE_ENABLE_TELEMETRY", "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA")


def telemetry_env(settings_path: str | None = None) -> dict[str, str]:
    """The OTEL_* / telemetry variables from the user's Claude settings env block."""
    if settings_path is None:
        root = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
        settings_path = os.path.join(root, "settings.json")
    try:
        with open(settings_path, encoding="utf-8") as fh:
            env = (json.load(fh) or {}).get("env") or {}
    except (OSError, ValueError):
        return {}
    return {k: str(v) for k, v in env.items() if k.startswith("OTEL_") or k in TELEMETRY_KEYS}


def agent_env(
    base: dict[str, str] | None = None,
    tags: dict[str, str] | None = None,
    settings_path: str | None = None,
    require_telemetry: bool = True,
) -> dict[str, str]:
    """Copy of the environment for a nested agent run, with telemetry exported.

    Refuses (RuntimeError) when no metrics exporter is configured, so no agent session can
    run outside cost tracking. Sessions are tagged workspace.name=emcp-bench plus `tags`.
    """
    env = dict(os.environ if base is None else base)
    for k, v in telemetry_env(settings_path).items():
        env.setdefault(k, v)
    if require_telemetry and not (env.get("CLAUDE_CODE_ENABLE_TELEMETRY") == "1" and env.get("OTEL_METRICS_EXPORTER")):
        raise RuntimeError(
            "refusing to launch an agent without telemetry: CLAUDE_CODE_ENABLE_TELEMETRY=1 and "
            "OTEL_METRICS_EXPORTER are not set (in the environment or ~/.claude/settings.json env)"
        )
    attrs = {"workspace.name": "emcp-bench", "project": "efficient-mcp"}
    attrs.update(tags or {})
    extra = ",".join(f"{k}={str(v).replace(',', '_').replace('=', '_')}" for k, v in attrs.items())
    env["OTEL_RESOURCE_ATTRIBUTES"] = ",".join(x for x in (env.get("OTEL_RESOURCE_ATTRIBUTES", ""), extra) if x)
    return env


def _events(stdout: str):
    for line in stdout.splitlines():
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            ev = json.loads(s)
        except Exception:
            continue
        if isinstance(ev, dict):
            yield ev


def parse_cli_usage(stdout: str) -> dict[str, Any]:
    """Token usage from `claude` or `agy` stream-json output.

    A claude `result` event carries the session's cumulative usage; its input total is
    `input_tokens + cache_creation_input_tokens + cache_read_input_tokens`. Without a
    result event (agy, or a run killed by timeout) the largest per-event usage is used.
    """
    result_ev = None
    in_tok = 0
    out_tok = 0
    for ev in _events(stdout):
        if ev.get("type") == "result" and isinstance(ev.get("usage"), dict):
            result_ev = ev
        candidates = [
            ev.get("usage"),
            (ev.get("result") or {}).get("usage") if isinstance(ev.get("result"), dict) else None,
            (ev.get("message") or {}).get("usage") if isinstance(ev.get("message"), dict) else None,
        ]
        for u in candidates:
            if not isinstance(u, dict):
                continue
            inp = int(u.get("input_tokens") or u.get("prompt_tokens") or 0)
            inp += int(u.get("cache_creation_input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0)
            outp = int(u.get("output_tokens") or u.get("completion_tokens") or 0)
            in_tok = max(in_tok, inp)
            out_tok = max(out_tok, outp)

    cost_usd = 0.0
    num_turns = 0
    if result_ev is not None:
        u = result_ev["usage"]
        in_tok = (
            int(u.get("input_tokens") or 0)
            + int(u.get("cache_creation_input_tokens") or 0)
            + int(u.get("cache_read_input_tokens") or 0)
        )
        out_tok = int(u.get("output_tokens") or 0)
        cost_usd = float(result_ev.get("total_cost_usd") or 0.0)
        num_turns = int(result_ev.get("num_turns") or 0)
    return {
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "tokens": in_tok + out_tok,
        "cost_usd": round(cost_usd, 6),
        "num_turns": num_turns,
    }


def sum_usage(usages: list[dict[str, Any]]) -> dict[str, Any]:
    """Sum per-agent usage records into one run total."""
    tot = {"input_tokens": 0, "output_tokens": 0, "tokens": 0, "cost_usd": 0.0, "num_turns": 0}
    for u in usages:
        for k in tot:
            tot[k] += u.get(k) or 0
    tot["cost_usd"] = round(tot["cost_usd"], 6)
    return tot
