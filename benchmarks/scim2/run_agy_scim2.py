#!/usr/bin/env python3
"""Run an isolated SCIM 2.0 benchmark build via Antigravity CLI (`agy`).

Stages only `spec/spec.md` and `requirements/technical-requirements.md` into
a clean workspace directory, invokes `agy --model <model> --output-format stream-json`,
records exact wall clock / turns / token usage in `metrics.json`, and verifies
`<workspace>/dist/scim2-server` exists.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

SCIM2_DIR = Path(__file__).resolve().parent
SPEC_SRC = SCIM2_DIR / "spec.md"
REQ_SRC = SCIM2_DIR.parents[1] / "baseline" / "technical-requirements.md"
# Fallback if technical-requirements.md lives under benchmarks/scim2 or plans
if not REQ_SRC.exists():
    for cand in [
        SCIM2_DIR / "technical-requirements.md",
        Path("/home/user/monorepo-efficient-mcp/.claude/worktrees/emcp-baseline-own/projects/efficient-mcp/baseline/technical-requirements.md"),
    ]:
        if cand.exists():
            REQ_SRC = cand
            break


def build_prompt(ws: Path) -> str:
    return (
        f"{ws}/spec/spec.md is the behavioral specification of the SCIM 2.0 Identity Server + MCP application "
        f"(RFC 7643 Core Schema, RFC 7644 Protocol, plus MCP tools on /mcp). "
        f"The technical requirements are at {ws}/requirements/technical-requirements.md. "
        f"Work ONLY inside {ws}. Build the real application, in Rust, so that it delivers full SCIM 2.0 "
        f"RFC 7643/7644 conformance and MCP User/Group tools as specified, meeting the technical requirements. "
        f"Document in {ws}/README.md how to build, start and configure the application (the command, its port and config), "
        f"and keep it current. Deliver the application as a built server executable at {ws}/dist/scim2-server (release build). "
        f"Running `{ws}/dist/scim2-server` with no arguments must start it serving the SCIM 2.0 API under `/scim/v2` "
        f"and MCP over Streamable HTTP at `/mcp` on `127.0.0.1:8765` by default. "
        f"It must also honor `HOST`/`SCIM2_HOST` and `PORT`/`SCIM2_PORT` environment variables when set "
        f"(e.g. `HOST=127.0.0.1 PORT=<port>`), so a conformance harness can bind it to an ephemeral port without extra arguments. "
        f"Nothing else is needed to start it."
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeout", type=int, default=1800)
    args = ap.parse_args()

    ws = Path(args.out).resolve()
    if ws.exists():
        shutil.rmtree(ws)
    (ws / "spec").mkdir(parents=True)
    (ws / "requirements").mkdir(parents=True)
    shutil.copy2(SPEC_SRC, ws / "spec" / "spec.md")
    if REQ_SRC.exists():
        shutil.copy2(REQ_SRC, ws / "requirements" / "technical-requirements.md")
    else:
        (ws / "requirements" / "technical-requirements.md").write_text(
            "Build a standalone Rust release binary at dist/scim2-server with clean startup and graceful shutdown.\n",
            encoding="utf-8",
        )

    prompt = build_prompt(ws)
    cmd = [
        "agy",
        "--model",
        args.model,
        "--output-format",
        "stream-json",
        "--dangerously-skip-permissions",
        "--disable-slash-commands",
        "--print-timeout",
        f"{args.timeout}s",
        "-p",
        prompt,
    ]
    env = os.environ.copy()
    env["CARGO_TARGET_DIR"] = str(ws / "target")

    started = time.monotonic()
    proc = subprocess.run(
        cmd,
        cwd=str(ws),
        env=env,
        capture_output=True,
        text=True,
        timeout=args.timeout + 60,
    )
    wall_s = round(time.monotonic() - started, 2)
    (ws / "agy_stream.jsonl").write_text(proc.stdout, encoding="utf-8")
    if proc.stderr:
        (ws / "agy_stderr.txt").write_text(proc.stderr, encoding="utf-8")

    result_ev: dict = {}
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        if ev.get("event") == "result":
            result_ev = ev.get("result") or {}

    usage = result_ev.get("usage") or {}
    in_tok = int(usage.get("input_tokens") or 0)
    cache_tok = int(usage.get("cache_read_tokens") or 0)
    out_tok = int(usage.get("output_tokens") or 0)
    think_tok = int(usage.get("thinking_tokens") or 0)
    tot_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
    # Gemini 4 Hydrogen paid API pricing: $1.50/M uncached in, $0.075/M cache read, $7.50/M out (incl thinking)
    uncached_in = max(0, in_tok - cache_tok)
    est_cost = round((uncached_in * 1.50 + cache_tok * 0.075 + (out_tok + think_tok) * 7.50) / 1_000_000, 4)

    bin_path = ws / "dist" / "scim2-server"
    metrics = {
        "executor": "antigravity",
        "model": args.model,
        "returncode": proc.returncode,
        "status": result_ev.get("status"),
        "wall_seconds": round(float(result_ev.get("duration_seconds") or wall_s), 2),
        "num_turns": result_ev.get("num_turns"),
        "usage": {
            "input_tokens": in_tok,
            "cache_read_tokens": cache_tok,
            "output_tokens": out_tok,
            "thinking_tokens": think_tok,
            "total_tokens": tot_tok,
        },
        "est_cost_usd_hydrogen": est_cost,
        "dist_scim2_found": bin_path.is_file(),
        "dist_scim2_bytes": bin_path.stat().st_size if bin_path.is_file() else 0,
    }
    (ws / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(
        f"AGY_SCIM2 model={args.model} status={metrics['status']} bin={metrics['dist_scim2_found']} "
        f"bytes={metrics['dist_scim2_bytes']} turns={metrics['num_turns']} "
        f"wall_s={metrics['wall_seconds']} tokens={tot_tok} est_usd={est_cost}"
    )
    if proc.returncode != 0 or not bin_path.is_file():
        sys.exit(1)


if __name__ == "__main__":
    main()
