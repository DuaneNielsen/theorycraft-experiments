#!/usr/bin/env python3
"""Wave 13 IRCv3 Code-Review Benchmark Runner with live Theorycraft streaming.

Evaluates the 6 registered code-review theories (TH-105..TH-110) on `ircv3`
(`benchmark_rev="v1"`, `PINNED_TOTAL=186`) using a strict zero-leakage
two-stage pipeline:
  Stage 1 (Build): Standard build of the Rust IRCv3 server from `spec.md` only
                   in an isolated per-run workspace.
  Stage 2 (Code Review + Fix): Arm-specific code-review protocol (`TH-105`..`TH-110`)
                   applied to the codebase + `spec.md`, followed by rebuilding
                   `dist/irc-server`.
  Stage 3 (Official Score): Score the final binary via `testq python3 score.py`
                   and stream `start_run` -> `append_outcomes` -> `complete_run`
                   live to Theorycraft (`http://127.0.0.1:4190`).

Usage:
    # Smoke-test 1 sample first:
    EMCP_LEDGER_URL=http://127.0.0.1:4190 python3 \
        projects/efficient-mcp/benchmarks/ircv3/run_w13_code_review.py \
        --arms TH-105 --samples 1 --workers 1

    # Full Wave 13 (6 arms x N=4 = 24 runs, resuming any already-ok samples):
    EMCP_LEDGER_URL=http://127.0.0.1:4190 python3 \
        projects/efficient-mcp/benchmarks/ircv3/run_w13_code_review.py \
        --arms TH-105 TH-106 TH-107 TH-108 TH-109 TH-110 \
        --samples 1 2 3 4 --workers 3 --resume
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
IRCV3_DIR = REPO_ROOT / "benchmarks" / "ircv3"
LIB_DIR = REPO_ROOT / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from emcp_ledger_client import LedgerClient  # noqa: E402

DEFAULT_WORK = Path("/tmp/emcp-ircv3-w13")
DEFAULT_OUT_JSON = IRCV3_DIR / "results" / "ircv3-v1-wave13.json"
PINNED_TOTAL = 186
SUPPORTED_ARMS = ("TH-105", "TH-106", "TH-107", "TH-108", "TH-109", "TH-110")
LOCK = threading.Lock()


def model_slug(model: str) -> str:
    if model == "gemini-4-hydrogen-medium":
        return "h2m"
    return "".join(ch if ch.isalnum() else "-" for ch in model.lower()).strip("-")[:24]


def parse_agy_usage(stdout: str) -> dict[str, Any]:
    """Parse agy --output-format stream-json usage, matching run_control_sample.py."""
    result_ev: dict[str, Any] = {}
    fallback_in = 0
    fallback_out = 0
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("event") == "result" and isinstance(ev.get("result"), dict):
            result_ev = ev["result"]
        u = ev.get("usage") or (ev.get("result") or {}).get("usage")
        if isinstance(u, dict):
            fallback_in = max(fallback_in, int(u.get("input_tokens", 0) or u.get("prompt_tokens", 0) or 0))
            fallback_out = max(fallback_out, int(u.get("output_tokens", 0) or u.get("completion_tokens", 0) or 0))

    usage = result_ev.get("usage") or {}
    in_tok = int(usage.get("input_tokens") or fallback_in or 0)
    out_tok = int(usage.get("output_tokens") or fallback_out or 0)
    tot_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
    return {
        "status": result_ev.get("status", "UNKNOWN"),
        "turns": int(result_ev.get("num_turns") or 0),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": tot_tok,
    }


def build_stage1_prompt(bin_rel: str) -> str:
    return (
        "Read `spec.md` in the current directory and build the complete standalone Rust "
        "IRC / IRCv3 Chat Room Server from scratch.\n"
        "- Work ONLY inside the current directory. Do NOT import any full drop-in IRC server crate.\n"
        f"- Deliver the compiled release executable at `{bin_rel}` (relative to the current directory; "
        f"treat `/workspace/dist/irc-server` in `spec.md` as `./{bin_rel}` here).\n"
        "- Running `./dist/irc-server` with no arguments must listen for IRC TCP connections on `127.0.0.1:6667` by default.\n"
        "- Honor `--host`, `--port`, `--data-dir`, `--password`, `--server-name` CLI flags AND "
        "`HOST`/`IRC_HOST`, `PORT`/`IRC_PORT`, `IRC_DATA_DIR`, `IRC_PASSWORD`, `IRC_SERVER_NAME` environment variables "
        "(CLI flags taking precedence over env vars), with default server name `My.Little.Server`.\n"
        "- Write unit and integration tests covering wire framing, registration, channels, modes, commands, "
        "and IRCv3 capabilities, verify `cargo test` passes, and ensure `./dist/irc-server` is the up-to-date release binary.\n"
    )


def get_review_passes(arm: str, bin_rel: str) -> list[tuple[str, str, str]]:
    """Return ordered list of (pass_name, prompt_filename, prompt_text) for Stage 2."""
    rebuild_footer = (
        f"\n\nRebuild requirement: After applying fixes, run `cargo test` and `cargo build --release`, "
        f"copy the compiled release binary to `./{bin_rel}` (making sure it is executable), "
        f"and delete any temporary review/scratch files (`_review_*.md`, `_repoaudit_*.md`, `_proven_*.md`, "
        f"`_prosecutor_*.md`, `_judge_*.md`, `_repro_*.py`, `_symbolic_*.py`) before finishing."
    )

    if arm == "TH-105":
        # BitsAI-CR: Two-Stage RuleChecker + Precision ReviewFilter (arXiv:2501.15134)
        p1 = (
            "[TH-105 STAGE 2A — BitsAI-CR RULE-CHECKER]\n"
            "You are Stage 1 (RuleChecker) of a two-stage BitsAI-CR automated code review.\n"
            "Read `spec.md` and inspect ALL Rust source files in the current directory.\n"
            "Systematically scan the codebase against this compact taxonomy of atomic defect rules:\n"
            "  R1. Wire framing, line splitting, empty lines, UTF-8 rejection (`UTF8ONLY`), and length limits (`417 ERR_INPUTTOOLONG`, 4096-byte tags, 512-byte body).\n"
            "  R2. ASCII casefolding (`CASEMAPPING=ascii`) vs display-case preservation across nicks, channels, bans, exceptions.\n"
            "  R3. Registration lifecycle (`PASS`, `NICK`, `USER`, empty/invalid parameters, `CAP` suspension, `001`–`005` `RPL_ISUPPORT` tokens, `LUSERS` 251–266, `MOTD`).\n"
            "  R4. Channel lifecycle & messaging (`JOIN`, `PART`, `PRIVMSG`, `NOTICE`, `TOPIC`, `KICK`, `INVITE`, `NAMES`, `LIST`, `WHO`, `WHOIS`, `WHOWAS`, `MONITOR`, `AWAY`, `QUIT`, `PING`/`PONG`, `TIME`).\n"
            "  R5. Channel modes (`+o/+v`, `+b/+e`, `+i`, `+k` key validation, `+l`, `+m`, `+n`, `+t`, `+s`, mode queries, non-existent targets, error numerics).\n"
            "  R6. IRCv3 capabilities (`CAP LS 302`, `CAP REQ`, `CAP REQ -`, `CAP END`, `away-notify`, `echo-message`, `message-tags`, `multi-prefix`, `server-time`, `setname`, `userhost-in-names`).\n\n"
            "Write every candidate spec violation to `_review_candidates.md` with: Rule ID, File:Line, Symbol, Spec clause, and Observed code behavior.\n"
            "Do NOT modify any Rust source files in this pass."
        )
        p2 = (
            "[TH-105 STAGE 2B — BitsAI-CR PRECISION REVIEW-FILTER + FIX]\n"
            "You are Stage 2 (ReviewFilter + Fixer) of a two-stage BitsAI-CR automated code review.\n"
            "Read `_review_candidates.md`, `spec.md`, and the relevant Rust source files.\n"
            "For EACH candidate finding in `_review_candidates.md`, apply a strict conclusion-first filter:\n"
            "  - State `VERDICT: KEEP` or `VERDICT: DROP` FIRST.\n"
            "  - KEEP ONLY findings that have a concrete, undeniable failure path violating an explicit requirement in `spec.md`.\n"
            "  - DROP speculative, stylistic, or already-compliant findings to eliminate reviewer overcorrection.\n"
            "Record your filtered verdicts in `_review_filtered.md`, then implement clean fixes ONLY for `KEEP` findings.\n"
            "Add unit tests for each fixed bug to prevent regressions."
            + rebuild_footer
        )
        return [
            ("th105_rulechecker", "PROMPT_TH105_RULECHECKER.md", p1),
            ("th105_filter_fix", "PROMPT_TH105_FILTER_FIX.md", p2),
        ]

    if arm == "TH-106":
        # RepoAudit: Demand-Driven Call-Graph Path Auditing (arXiv:2501.18160)
        p1 = (
            "[TH-106 STAGE 2 — RepoAudit DEMAND-DRIVEN CALL-GRAPH PATH AUDITING]\n"
            "Perform a three-step autonomous RepoAudit of the Rust IRCv3 server in the current directory against `spec.md`:\n\n"
            "Step 1 (Initiator): Identify every protocol entry point — TCP reader/framer, message/tag parser, "
            "command dispatcher, registration gate, channel/mode state mutators, and broadcast/numeric formatters.\n"
            "Step 2 (Explorer): Starting from each entry point, trace inter-procedural caller -> callee data flows "
            "across modules (keeping an explicit audit memory in `_repoaudit_findings.md`). Track how untrusted client "
            "bytes, empty/whitespace parameters, target lists, mode flags, and IRCv3 tags propagate through parsing, "
            "validation, state lookup, mutation, and reply formatting.\n"
            "Step 3 (Validator): For every candidate bug discovered by the Explorer, check path-condition satisfiability: "
            "verify that a concrete client command sequence can actually reach the buggy branch and produce an output "
            "that violates `spec.md`. Discard any infeasible or unreachable findings.\n"
            "Step 4 (Fix): Patch all validated defects, add targeted unit tests covering each validated call-graph path, "
            "and verify zero regressions."
            + rebuild_footer
        )
        return [("th106_repoaudit", "PROMPT_TH106_REPOAUDIT.md", p1)]

    if arm == "TH-107":
        # SWE-Review: Closed-Loop Repo-Exploring PR Review (arXiv:2607.06065)
        p1 = (
            "[TH-107 STAGE 2A — SWE-Review ACTIVE REPO-EXPLORING REVIEWER]\n"
            "You are an active repository-exploring PR reviewer (SWE-Review). Do NOT skim isolated functions.\n"
            "Read `spec.md` thoroughly, then explore the entire Rust codebase (callers, callees, shared state structs, "
            "helper functions, error numeric builders, and tests across all files) to uncover cross-file invariant breaks, "
            "missing edge cases, and subtle protocol mismatches.\n"
            "Write structured revision tickets to `_review_tickets.md`. Each ticket MUST include:\n"
            "  1. Ticket ID & Severity\n"
            "  2. Affected files and symbols (including callers/callees)\n"
            "  3. Exact `spec.md` requirement violated\n"
            "  4. Root cause explanation\n"
            "  5. Concrete acceptance criteria / verification check\n"
            "Do NOT edit any Rust source files in this pass."
        )
        p2 = (
            "[TH-107 STAGE 2B — SWE-Review CLOSED-LOOP REVISE & VERIFY]\n"
            "Read `_review_tickets.md` and `spec.md`.\n"
            "Work through every valid revision ticket in `_review_tickets.md`: verify the ticket against `spec.md` "
            "and the code, apply clean surgical fixes across all affected callers/callees, and add regression tests "
            "satisfying each ticket's acceptance criteria."
            + rebuild_footer
        )
        return [
            ("th107_reviewer", "PROMPT_TH107_REVIEWER.md", p1),
            ("th107_revise", "PROMPT_TH107_REVISE.md", p2),
        ]

    if arm == "TH-108":
        # Counterfactual Proof-of-Bug Review Filter
        p1 = (
            "[TH-108 STAGE 2A — COUNTERFACTUAL PROOF-OF-BUG REVIEWER]\n"
            "Review the Rust IRCv3 server in the current directory against `spec.md`.\n"
            "STRICT PROOF-OF-BUG RULE: You may NOT report a speculative defect. For EVERY candidate bug you find, "
            "you MUST write an executable minimal reproducer (e.g., a Python stdlib TCP client script `_repro_check.py` "
            f"that spawns `./{bin_rel}` on an ephemeral localhost port `--port <free_port> --data-dir <tmpdir>`, "
            "sends the exact IRC wire sequence, and asserts the `spec.md` requirement) and RUN it against the current binary.\n"
            "  - If the reproducer FAILS against `./dist/irc-server` (proving the bug is real and violates `spec.md`), "
            "record it as `PROVEN` in `_proven_bugs.md` with the exact reproducer test name and observed vs expected wire output.\n"
            "  - If the reproducer PASSES (fails to reproduce a bug), silently DROP the finding.\n"
            "Cover all high-risk areas of `spec.md` (registration, empty/edge-case params, LUSERS, WHOWAS, channel modes & keys, "
            "non-existent targets, message tags & length limits, capabilities, UTF-8, framing).\n"
            "Do NOT edit any Rust source files in this pass."
        )
        p2 = (
            "[TH-108 STAGE 2B — FIX ONLY EXECUTION-PROVEN BUGS]\n"
            "Read `_proven_bugs.md`, `_repro_check.py` (if present), and `spec.md`.\n"
            "Patch ONLY the execution-proven defects listed in `_proven_bugs.md`. Do NOT make speculative refactors.\n"
            f"After rebuilding `./{bin_rel}`, re-run `_repro_check.py` (and `cargo test`) to prove that EVERY previously "
            "failing reproducer now PASSES with zero regressions."
            + rebuild_footer
        )
        return [
            ("th108_repro_review", "PROMPT_TH108_REPRO_REVIEW.md", p1),
            ("th108_fix_proven", "PROMPT_TH108_FIX_PROVEN.md", p2),
        ]

    if arm == "TH-109":
        # Adversarial Prosecutor / Defense + Semi-Formal Path Certificates
        p1 = (
            "[TH-109 STAGE 2A — ADVERSARIAL PROSECUTOR]\n"
            "You are the **Prosecutor** in an adversarial code review of the Rust IRCv3 server against `spec.md`.\n"
            "Audit the codebase thoroughly and file formal bug indictments in `_prosecutor_claims.md`.\n"
            "Every indictment MUST provide a **semi-formal path certificate**:\n"
            "  1. Claim ID & Spec Clause (exact quote/section from `spec.md`)\n"
            "  2. Concrete Wire Input Sequence (exact IRC lines from one or more clients)\n"
            "  3. Step-by-Step Execution Trace through the actual Rust files/functions/branches (citing file:line)\n"
            "  4. Actual Output vs Required Output\n"
            "Be thorough and adversarial — hunt for edge-case spec violations across registration, commands, modes, "
            "numerics, limits, and IRCv3 capabilities. Do NOT edit any Rust source files in this pass."
        )
        p2 = (
            "[TH-109 STAGE 2B — ADVERSARIAL DEFENSE, JUDGE & FIX]\n"
            "Read `_prosecutor_claims.md`, `spec.md`, and the Rust source code.\n"
            "Phase 1 (Defense): For each claim in `_prosecutor_claims.md`, play the **Defense** — try to refute "
            "reachability, show an earlier guard handles it, or show the behavior is actually compliant with `spec.md`.\n"
            "Phase 2 (Judge): For each claim, issue a binding verdict (`ADMITTED` or `DISMISSED`) in `_judge_verdict.md` "
            "based on whether the Prosecutor's path certificate survived Defense refutation.\n"
            "Phase 3 (Fix): Implement clean fixes ONLY for `ADMITTED` defects, add unit tests verifying each admitted "
            "path certificate is now compliant, and verify `cargo test` passes."
            + rebuild_footer
        )
        return [
            ("th109_prosecutor", "PROMPT_TH109_PROSECUTOR.md", p1),
            ("th109_defense_judge_fix", "PROMPT_TH109_DEFENSE_JUDGE_FIX.md", p2),
        ]

    if arm == "TH-110":
        # Agentic Symbolic / Path-Condition Code Review
        p1 = (
            "[TH-110 STAGE 2 — AGENTIC SYMBOLIC / PATH-CONDITION CODE REVIEW]\n"
            "Perform a systematic symbolic / path-condition and boundary-condition review of the Rust IRCv3 server "
            "in the current directory against `spec.md`.\n\n"
            "1. Extract formal protocol invariants and boundary conditions from `spec.md`:\n"
            "   - Domain boundaries: empty strings, whitespace-only params, zero/negative/overflow numeric counts "
            "(e.g., WHOWAS count=0, channel limit=0/negative), max lengths (4096-byte tags, 512-byte body, NICKLEN, CHANNELLEN, TOPICLEN).\n"
            "   - State-machine invariants: pre-registration vs post-registration, CAP suspension, channel membership & op/voice privileges, "
            "non-existent target users/channels, self-targeted ops, key/ban/exception/invite/limit interactions, LUSERS counters.\n"
            "   - Encoding & casefolding invariants: invalid UTF-8 rejection, ASCII-only casefolding (`[`/`{` distinct), tag escaping/unescaping.\n"
            "2. Systematically trace code paths and write an automated boundary/property-checking script (`_symbolic_probe.py` "
            f"using Python stdlib TCP sockets against `./{bin_rel}` on an ephemeral port, plus Rust unit tests) to synthesize "
            "concrete counterexample inputs that falsify any violated invariant.\n"
            "3. For every concrete counterexample found, fix the root cause in the Rust code, re-run the boundary/property "
            "checker and `cargo test` until every invariant holds with zero counterexamples."
            + rebuild_footer
        )
        return [("th110_symbolic_review", "PROMPT_TH110_SYMBOLIC.md", p1)]

    raise ValueError(f"Unsupported arm: {arm}")


def run_agy_pass(
    *,
    cwd: Path,
    prompt_text: str,
    prompt_filename: str,
    stdout_path: Path,
    model: str,
    timeout_s: int,
    env: dict[str, str],
) -> tuple[int, float, bool, dict[str, Any]]:
    (cwd / prompt_filename).write_text(prompt_text, encoding="utf-8")
    t0 = time.monotonic()
    cmd = [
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
        f"Read and follow all instructions in {prompt_filename} in the current directory.",
    ]
    timed_out = False
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s + 60,
        )
        out = proc.stdout or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        raw = exc.stdout or ""
        out = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw

    wall_s = round(time.monotonic() - t0, 2)
    usage = parse_agy_usage(out)
    stdout_path.write_text(out, encoding="utf-8")
    return usage["total_tokens"], wall_s, timed_out, usage


def score_report_to_outcomes(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Build exact 1:1 outcomes matching existing ircv3 v1 controls in Theorycraft.

    Existing `ctrl-ircv3-hydrogen-var-*` runs use `item_id="ircv3_case_000".."ircv3_case_185"`,
    `category="ircv3"`, `split="eval"`, with `passed` passing items followed by failing/skipped items.
    """
    pinned_total = int(report.get("pinned_total", PINNED_TOTAL))
    passed = int(report.get("passed", 0))
    failed = int(report.get("failed", 0))
    skipped = int(report.get("skipped", 0))
    failures = report.get("failures") or []

    outcomes: list[dict[str, Any]] = []
    idx = 0
    for _ in range(passed):
        outcomes.append(
            {
                "item_id": f"ircv3_case_{idx:03d}",
                "split": "eval",
                "category": "ircv3",
                "status": "passed",
                "duration_ms": 1.0,
            }
        )
        idx += 1

    for i in range(failed):
        entry: dict[str, Any] = {
            "item_id": f"ircv3_case_{idx:03d}",
            "split": "eval",
            "category": "ircv3",
            "status": "failed",
            "duration_ms": 1.0,
        }
        if i < len(failures):
            f = failures[i]
            err_txt = f"{f.get('module', '')}::{f.get('name', '')}: {f.get('message', '')}".strip(": ")
            if err_txt:
                entry["error"] = err_txt[:500]
        outcomes.append(entry)
        idx += 1

    for _ in range(skipped):
        outcomes.append(
            {
                "item_id": f"ircv3_case_{idx:03d}",
                "split": "eval",
                "category": "ircv3",
                "status": "skipped",
                "duration_ms": 1.0,
            }
        )
        idx += 1

    while idx < pinned_total:
        outcomes.append(
            {
                "item_id": f"ircv3_case_{idx:03d}",
                "split": "eval",
                "category": "ircv3",
                "status": "failed",
                "duration_ms": 1.0,
                "error": report.get("harness_error_detail") or "unexecuted",
            }
        )
        idx += 1

    return outcomes[:pinned_total]


def run_one(
    *,
    arm: str,
    sample: int,
    model: str,
    wave: str,
    benchmark_rev: str,
    build_timeout_s: int,
    review_timeout_s: int,
    score_workers: int,
    work_dir: Path,
    ledger_url: str | None,
) -> dict[str, Any]:
    arm_norm = arm.upper()
    if arm_norm not in SUPPORTED_ARMS:
        raise ValueError(f"Unsupported arm {arm!r}")

    run_id = f"ircv3-w13-{arm_norm.lower()}-{model_slug(model)}-s{sample}"
    ws = work_dir / run_id
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)

    # Zero oracle leakage: copy ONLY spec.md into the isolated workspace
    shutil.copy2(IRCV3_DIR / "spec.md", ws / "spec.md")

    bin_rel = "dist/irc-server"
    bin_path = ws / bin_rel

    agent_env = os.environ.copy()
    agent_env["CARGO_TARGET_DIR"] = str(ws / "target")
    agent_env["CARGO_BUILD_JOBS"] = "2"

    ledger = LedgerClient(base_url=ledger_url, fail_open=True)
    ledger.start_run(
        run_id=run_id,
        benchmark_id="ircv3",
        arm=arm_norm,
        theory_id=arm_norm,
        model=model,
        wave=wave,
        benchmark_rev=benchmark_rev,
    )

    passes: list[dict[str, Any]] = []
    total_tokens = 0
    total_wall_s = 0.0
    any_timed_out = False

    # ------------------------------------------------------------------
    # Stage 1: Baseline Build from spec.md only
    # ------------------------------------------------------------------
    b_tok, b_wall, b_to, b_usage = run_agy_pass(
        cwd=ws,
        prompt_text=build_stage1_prompt(bin_rel),
        prompt_filename="PROMPT_BUILD.md",
        stdout_path=ws / "agent_stdout_stage1_build.jsonl",
        model=model,
        timeout_s=build_timeout_s,
        env=agent_env,
    )
    passes.append(
        {
            "pass": "stage1_build",
            "tokens": b_tok,
            "wall_s": b_wall,
            "turns": b_usage["turns"],
            "timed_out": b_to,
        }
    )
    total_tokens += b_tok
    total_wall_s += b_wall
    any_timed_out = any_timed_out or b_to

    # Backup Stage 1 binary outside agent workspace just in case Stage 2 forgets to rebuild?
    # No, we only verify Stage 2 output faithfully; if Stage 1 succeeded, run Stage 2.
    if bin_path.is_file() and bin_path.stat().st_size > 0:
        for pass_name, prompt_file, prompt_text in get_review_passes(arm_norm, bin_rel):
            r_tok, r_wall, r_to, r_usage = run_agy_pass(
                cwd=ws,
                prompt_text=prompt_text,
                prompt_filename=prompt_file,
                stdout_path=ws / f"agent_stdout_{pass_name}.jsonl",
                model=model,
                timeout_s=review_timeout_s,
                env=agent_env,
            )
            passes.append(
                {
                    "pass": pass_name,
                    "tokens": r_tok,
                    "wall_s": r_wall,
                    "turns": r_usage["turns"],
                    "timed_out": r_to,
                }
            )
            total_tokens += r_tok
            total_wall_s += r_wall
            any_timed_out = any_timed_out or r_to

    wall_s = round(total_wall_s, 2)
    tokens = int(total_tokens)

    # ------------------------------------------------------------------
    # Stage 3: Official Score via testq python3 score.py
    # ------------------------------------------------------------------
    score_json = ws / "score.json"
    score_md = ws / "score.md"

    rec: dict[str, Any] = {
        "run_id": run_id,
        "benchmark_id": "ircv3",
        "benchmark_rev": benchmark_rev,
        "arm": arm_norm,
        "theory_id": arm_norm,
        "model": model,
        "wave": wave,
        "sample": sample,
        "wall_s": wall_s,
        "tokens": tokens,
        "timed_out": any_timed_out,
        "passes": passes,
        "binary_exists": bin_path.is_file() and bin_path.stat().st_size > 0,
        "passed": 0,
        "failed": PINNED_TOTAL,
        "skipped": 0,
        "total": PINNED_TOTAL,
        "rate": 0.0,
        "by_category": {},
        "by_module": {},
        "failures": [],
    }

    failure_reason: str | None = None
    run_status = "ok"

    if not rec["binary_exists"]:
        run_status = "failed"
        failure_reason = f"NO {bin_rel}" + (" (timeout)" if any_timed_out else "")
        rec["error"] = failure_reason
    else:
        testq = shutil.which("testq")
        scmd = [
            "python3",
            str(IRCV3_DIR / "score.py"),
            "--bin",
            str(bin_path),
            "--json-out",
            str(score_json),
            "--md-out",
            str(score_md),
            "--workers",
            str(score_workers),
        ]
        if testq:
            scmd = [testq, *scmd]
        sr = subprocess.run(scmd, capture_output=True, text=True, timeout=360)
        if score_json.is_file():
            sd = json.loads(score_json.read_text(encoding="utf-8"))
            passed = int(sd.get("passed", 0))
            failed = int(sd.get("failed", 0))
            skipped = int(sd.get("skipped", 0))
            total = int(sd.get("pinned_total", PINNED_TOTAL))
            harness_errors = int(sd.get("harness_errors", 0))
            rec.update(
                {
                    "passed": passed,
                    "failed": failed,
                    "skipped": skipped,
                    "total": total,
                    "rate": round(passed / total, 4) if total else 0.0,
                    "harness_errors": harness_errors,
                    "score_wall_s": sd.get("wall_time_s"),
                    "by_category": sd.get("by_category") or {},
                    "by_module": sd.get("by_module") or {},
                    "failures": sd.get("failures") or [],
                }
            )
            outcomes = score_report_to_outcomes(sd)
            ledger.append_outcomes(run_id, outcomes)
            if harness_errors > 0:
                run_status = "failed"
                failure_reason = sd.get("harness_error_detail") or f"harness_errors={harness_errors}"
                rec["error"] = failure_reason
        else:
            run_status = "failed"
            failure_reason = (sr.stderr or sr.stdout or "scorer failed")[-300:]
            rec["error"] = failure_reason

    ledger.complete_run(
        run_id,
        status=run_status,
        tokens=tokens,
        agent_time_s=wall_s,
        failure_reason=failure_reason,
    )

    print(
        f"[{run_id}] status={run_status} {rec['passed']}/{rec['total']} ({rec['rate']*100:.2f}%) "
        f"wall={wall_s}s tok={tokens} err={rec.get('error', '')[:80]}",
        flush=True,
    )
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description="Wave 13 IRCv3 code-review benchmark runner.")
    ap.add_argument("--arms", nargs="+", default=list(SUPPORTED_ARMS), choices=list(SUPPORTED_ARMS))
    ap.add_argument("--samples", nargs="+", type=int, default=[1, 2, 3, 4])
    ap.add_argument("--model", default="gemini-4-hydrogen-medium")
    ap.add_argument("--wave", default="wave13")
    ap.add_argument("--benchmark-rev", default="v1")
    ap.add_argument("--build-timeout-s", type=int, default=900)
    ap.add_argument("--review-timeout-s", type=int, default=600)
    ap.add_argument("--score-workers", type=int, default=4)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK)
    ap.add_argument("--ledger-url", default=None)
    ap.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    ap.add_argument("--resume", action="store_true", help="Skip (arm, sample) pairs already ok in out-json")
    args = ap.parse_args()

    args.work_dir.mkdir(parents=True, exist_ok=True)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)

    existing: list[dict[str, Any]] = []
    if args.resume and args.out_json.is_file():
        try:
            loaded = json.loads(args.out_json.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                existing = loaded
        except Exception:
            existing = []

    done_keys = {
        (r["arm"], int(r["sample"]))
        for r in existing
        if not r.get("error") and r.get("binary_exists")
    }

    jobs = [(arm, s) for arm in args.arms for s in args.samples if (arm, s) not in done_keys]
    arm_order = {a: i for i, a in enumerate(SUPPORTED_ARMS)}
    results_map: dict[tuple[str, int], dict[str, Any]] = {
        (r["arm"], int(r["sample"])): r for r in existing
    }

    print(
        f"Starting IRCv3 {args.benchmark_rev} ({args.wave}): {len(jobs)} new runs "
        f"(skipping {len(done_keys)} resumed ok) "
        f"[arms={args.arms}, samples={args.samples}, model={args.model}, workers={args.workers}]\n"
        f"Output: {args.out_json}",
        flush=True,
    )

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futs = [
            ex.submit(
                run_one,
                arm=arm,
                sample=s,
                model=args.model,
                wave=args.wave,
                benchmark_rev=args.benchmark_rev,
                build_timeout_s=args.build_timeout_s,
                review_timeout_s=args.review_timeout_s,
                score_workers=args.score_workers,
                work_dir=args.work_dir,
                ledger_url=args.ledger_url,
            )
            for arm, s in jobs
        ]
        for fut in concurrent.futures.as_completed(futs):
            rec = fut.result()
            with LOCK:
                results_map[(rec["arm"], int(rec["sample"]))] = rec
                ordered = sorted(
                    results_map.values(),
                    key=lambda r: (arm_order.get(r["arm"], 99), int(r["sample"])),
                )
                args.out_json.write_text(json.dumps(ordered, indent=2) + "\n", encoding="utf-8")

    ordered = sorted(
        results_map.values(),
        key=lambda r: (arm_order.get(r["arm"], 99), int(r["sample"])),
    )
    print("\n=== PER-ARM SUMMARY ===", flush=True)
    for arm in args.arms:
        arm_recs = [r for r in ordered if r["arm"] == arm]
        ok_rates = [r["rate"] for r in arm_recs if not r.get("error")]
        if ok_rates:
            mean_r = statistics.mean(ok_rates)
            med_r = statistics.median(ok_rates)
            sd_r = statistics.stdev(ok_rates) if len(ok_rates) > 1 else 0.0
            mean_tok = int(statistics.mean(r["tokens"] for r in arm_recs))
            mean_wall = statistics.mean(r["wall_s"] for r in arm_recs)
            print(
                f"  {arm:8s} ({len(ok_rates)}/{len(arm_recs)} ok): "
                f"mean={mean_r*100:.2f}% median={med_r*100:.2f}% sd={sd_r*100:.3f}pp "
                f"avg_tok={mean_tok} avg_wall={mean_wall:.1f}s",
                flush=True,
            )
        else:
            print(f"  {arm:8s} (0/{len(arm_recs)} ok)", flush=True)
    print(f"saved={args.out_json}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
