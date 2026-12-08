#!/usr/bin/env python3
"""Tool-call accounting over a headless session's stream-json transcript (agent_stream.jsonl).

The Stage 2 v1 tool-use count was an undercount: it counted Bash calls that mention lit_search.py, but the agent
chains several calls in one Bash command (`python3 lit_search.py get-work A; python3 lit_search.py citations B | head`,
`cd ws && python3 lit_search.py ...`, `for q in ...; do python3 lit_search.py ... done`). `lit_search_subcommands`
counts every `lit_search.py <subcommand>` occurrence inside a command, however it is chained.
A `for` loop's body is one textual occurrence (how often it runs is not knowable from the command).
"""
from __future__ import annotations

import json
import re
from typing import Any

# `lit_search.py <subcommand>`: also ./lit_search.py, a quoted path, python or python3.
SUBCMD_RE = re.compile(r"""lit_search\.py["']?\s+([a-z][a-z0-9]*(?:-[a-z0-9]+)*)""")
SENTINEL_RE = re.compile(r"MECHANISM_OUTPUT ([0-9a-f]{8})\b")
ERROR_RE = re.compile(r'"error":\s*"([A-Za-z_]+)"')
# Claude Code's two phrasings: run_in_background, and the default-timeout auto-move.
BACKGROUND_RE = re.compile(r"Command running in background with ID|was moved to the background")


def lit_search_subcommands(command: str) -> list[str]:
    """Every lit_search subcommand named in a shell command, in order (chained, piped, looped or plain)."""
    return SUBCMD_RE.findall(command or "")


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(b.get("text") or "") for b in content if isinstance(b, dict))
    return ""


def parse_stream(text: str) -> dict[str, Any]:
    """{"calls": [...], "results": [result events]}. A call is one tool_use paired with its tool_result:
    {id, name, command, subcommands, run_in_background, backgrounded, is_error, result_text}."""
    calls: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    results: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "result":
            results.append(ev)
        msg = ev.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                cmd = str(inp.get("command") or "") if b.get("name") == "Bash" else ""
                calls[b["id"]] = {"id": b["id"], "name": b.get("name"), "command": cmd,
                                  "subcommands": lit_search_subcommands(cmd),
                                  "run_in_background": bool(inp.get("run_in_background")),
                                  "backgrounded": False, "is_error": False, "result_text": None}
                order.append(b["id"])
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                c = calls[b["tool_use_id"]]
                c["result_text"] = _result_text(b.get("content"))
                c["is_error"] = bool(b.get("is_error"))
    out = [calls[i] for i in order]
    for c in out:
        c["backgrounded"] = c["run_in_background"] or bool(BACKGROUND_RE.search(c["result_text"] or ""))
    return {"calls": out, "results": results}


def summarize(parsed: dict[str, Any]) -> dict[str, Any]:
    """Counts a session record carries: Bash calls, lit_search Bash calls, lit_search subcommand counts."""
    bash = [c for c in parsed["calls"] if c["name"] == "Bash"]
    ls_calls = [c for c in bash if c["subcommands"]]
    per_sub: dict[str, int] = {}
    for c in ls_calls:
        for s in c["subcommands"]:
            per_sub[s] = per_sub.get(s, 0) + 1
    return {"bash_calls": len(bash), "lit_search_bash_calls": len(ls_calls),
            "lit_search_calls": sum(per_sub.values()), "lit_search_by_subcommand": per_sub}
