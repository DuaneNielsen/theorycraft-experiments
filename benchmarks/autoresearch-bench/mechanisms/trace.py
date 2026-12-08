"""Per-call mechanism trace (.mechanism/<cmd>-<n>.json) and the stdout sentinel.

A mechanism call writes one trace file holding its inputs, parameters, intermediate counts and ranked
output, and prints `MECHANISM_OUTPUT <sha8>` as the first and last line of its stdout. sha8 is the
first 8 hex digits of the SHA-256 of the canonical JSON of the result, so the runner can check that
this exact output reached the agent (appears in a tool_result of agent_stream.jsonl) rather than
being discarded.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

TRACE_DIR = ".mechanism"
SENTINEL = "MECHANISM_OUTPUT"
SENTINEL_RE = re.compile(SENTINEL + r" ([0-9a-f]{8})\b")


def result_sha8(result: Any) -> str:
    blob = json.dumps(result, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:8]


def sentinel_line(sha8: str) -> str:
    return f"{SENTINEL} {sha8}"


def write_trace(cmd: str, record: dict[str, Any], workdir: Path | str = ".") -> tuple[Path, str]:
    """Write record (must hold "result") to the next free .mechanism/<cmd>-<n>.json; return (path, sha8)."""
    d = Path(workdir) / TRACE_DIR
    d.mkdir(parents=True, exist_ok=True)
    sha8 = result_sha8(record.get("result"))
    n = 1 + sum(1 for _ in d.glob(f"{cmd}-*.json"))
    while True:
        path = d / f"{cmd}-{n}.json"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            n += 1
            continue
        body = {"cmd": cmd, "n": n, "ts": time.time(), **record, "sha8": sha8}
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(body, fh, indent=1, ensure_ascii=False, default=str)
            fh.write("\n")
        return path, sha8


def load_traces(workdir: Path | str = ".", cmd: str | None = None) -> list[dict[str, Any]]:
    """Every readable trace in workdir/.mechanism (only cmd's when given), ordered by cmd then n."""
    d = Path(workdir) / TRACE_DIR
    out: list[dict[str, Any]] = []
    for p in d.glob(f"{cmd}-*.json" if cmd else "*.json"):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict):
            rec["_path"] = str(p)
            out.append(rec)
    out.sort(key=lambda r: (str(r.get("cmd")), int(r.get("n") or 0)))
    return out


def render_output(cmd: str, sha8: str, trace_path: Path, result: dict[str, Any]) -> str:
    """The text a mechanism call prints: sentinel, the ranked output (or display text), sentinel."""
    if isinstance(result.get("display"), str):
        body = result["display"].rstrip("\n")
    else:
        head = {"mechanism": cmd, "trace": str(trace_path)}
        if isinstance(result.get("note"), str):  # pool / scored / shown counts the agent must see (Q4SR3-02)
            head["note"] = result["note"]
        body = json.dumps({**head, "ranked": result.get("ranked", [])}, indent=1, ensure_ascii=False, default=str)
    line = sentinel_line(sha8)
    return f"{line}\n{body}\n{line}"
