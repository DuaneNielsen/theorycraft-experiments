#!/usr/bin/env python3
"""Wave 16 Track 16B IRCv3 Benchmark Runner with live Theorycraft streaming.

Evaluates 4 arms x N=4 = 16 runs on `ircv3` (`benchmark_rev="v1"`,
`PINNED_TOTAL=186`, `model="gemini-4-hydrogen-medium"`, `wave="wave16"`):
  - TH-116: BoN-2 (2 independent single-agent builds in `round1/` and `round2/`,
            evaluated on a public/visible smoke check built ONLY from `spec.md`
            — NEVER `score.py` or `pinned_suite.py`; select best valid candidate
            via public argmax; sum R1 + R2 tokens & wall time).
  - TH-065: MapCoder 4-Stage Pipeline (exact catalog prompt from
            `theories_catalog.py`).
  - TH-119: Stacked Champions — MapCoder Build (TH-065) + RepoAudit Review
            (TH-106 from `run_w13_code_review.py`); sum Stage 1 + Stage 2 tokens
            & wall time.
  - TH-057: Meta ACH / MutGen Mutation-Guided Hardening — Stage 1 standard build
            + Stage 2 mutation-guided hardening prompt from `theories_catalog.py`;
            sum Stage 1 + Stage 2 tokens & wall time.

Usage:
    EMCP_LEDGER_URL=http://127.0.0.1:4190 python3 \
        projects/efficient-mcp/benchmarks/ircv3/run_w16b_ircv3.py \
        --arms TH-116 TH-065 TH-119 TH-057 --samples 1 2 3 4 --workers 2 --resume
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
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
from theories_catalog import apply_build_prompt, get_theory  # noqa: E402

DEFAULT_WORK = Path("/tmp/emcp-ircv3-w16b")
DEFAULT_OUT_JSON = IRCV3_DIR / "results" / "ircv3-v1-wave16b.json"
DEFAULT_LEDGER_URL = os.environ.get("EMCP_LEDGER_URL", "http://127.0.0.1:4190")
PINNED_TOTAL = 186
SUPPORTED_ARMS = ("TH-116", "TH-065", "TH-119", "TH-057")
LOCK = threading.Lock()


def model_slug(model: str) -> str:
    if model == "gemini-4-hydrogen-medium":
        return "h2m"
    return "".join(ch if ch.isalnum() else "-" for ch in model.lower()).strip("-")[:24]


def parse_agy_usage(stdout: str) -> dict[str, Any]:
    """Parse agy --output-format stream-json usage, matching run_w13_code_review.py."""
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


def build_th106_repoaudit_prompt(bin_rel: str) -> str:
    """Exact TH-106 RepoAudit review-and-fix prompt from run_w13_code_review.py."""
    rebuild_footer = (
        f"\n\nRebuild requirement: After applying fixes, run `cargo test` and `cargo build --release`, "
        f"copy the compiled release binary to `./{bin_rel}` (making sure it is executable), "
        f"and delete any temporary review/scratch files (`_review_*.md`, `_repoaudit_*.md`, `_proven_*.md`, "
        f"`_prosecutor_*.md`, `_judge_*.md`, `_repro_*.py`, `_symbolic_*.py`) before finishing."
    )
    return (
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


def build_th057_mutgen_prompt(bin_rel: str) -> str:
    """Exact TH-057 MutGen prompt from theories_catalog.py + IRCv3 workspace/rebuild footer."""
    catalog_prompt = get_theory("TH-057")["verify_prompt"]
    footer = (
        "\n\n[WORKSPACE & REBUILD REQUIREMENTS]\n"
        "- The specification is `spec.md` in the current directory, and the implementation is the Rust IRCv3 server "
        "in the current directory.\n"
        "- To avoid collisions with parallel runs, place your temporary mutation test script in the current directory "
        "(e.g. `./_emcp_th057_mut_tests.py`) rather than a shared `/tmp` path, and always bind any live test server "
        "to an ephemeral localhost port (`--port <free_port> --data-dir <tmpdir>`).\n"
        "- You may use both `cargo test` unit/integration tests and `./_emcp_th057_mut_tests.py` to test mutants.\n"
        "- After reverting 100% of injected mutants and applying fixes for any real spec defects discovered, "
        f"run `cargo test` and `cargo build --release`, copy the compiled release binary to `./{bin_rel}` "
        "(making sure it is executable), and delete `./_emcp_th057_mut_tests.py` and any temporary scratch files."
    )
    return catalog_prompt + footer


# ---------------------------------------------------------------------------
# Public / Visible Smoke Check for TH-116 (BoN-2) — derived ONLY from spec.md
# NEVER touches score.py or pinned_suite.py!
# ---------------------------------------------------------------------------

def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _MiniIrcClient:
    """Minimal line-oriented IRC TCP client for public spec.md smoke checks."""

    def __init__(self, host: str, port: int, timeout: float = 1.5) -> None:
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self._buf = b""

    def send_raw(self, data: bytes) -> None:
        self.sock.sendall(data)

    def send(self, line: str) -> None:
        self.sock.sendall((line + "\r\n").encode("utf-8"))

    def recv_lines(self, wait_s: float = 0.35, max_lines: int = 50) -> list[str]:
        lines: list[str] = []
        deadline = time.monotonic() + wait_s
        while len(lines) < max_lines:
            rem = deadline - time.monotonic()
            if rem <= 0:
                break
            self.sock.settimeout(min(rem, 0.25))
            try:
                chunk = self.sock.recv(8192)
                if not chunk:
                    break
                self._buf += chunk
                while b"\n" in self._buf:
                    raw_line, self._buf = self._buf.split(b"\n", 1)
                    lines.append(raw_line.rstrip(b"\r").decode("utf-8", errors="replace"))
            except socket.timeout:
                if lines:
                    break
            except OSError:
                break
        return lines

    def recv_until(self, predicate, timeout_s: float = 1.5) -> tuple[bool, list[str]]:
        collected: list[str] = []
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            batch = self.recv_lines(wait_s=min(0.25, max(0.05, deadline - time.monotonic())))
            if batch:
                collected.extend(batch)
                if predicate(collected):
                    return True, collected
        return predicate(collected), collected

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass


def _line_has_cmd(line: str, cmd: str) -> bool:
    s = line.strip()
    if s.startswith("@"):
        parts = s.split(" ", 1)
        s = parts[1].lstrip() if len(parts) > 1 else ""
    if s.startswith(":"):
        parts = s.split(" ", 1)
        s = parts[1].lstrip() if len(parts) > 1 else ""
    tok = s.split(" ", 1)[0] if s else ""
    return tok.upper() == cmd.upper()


def _any_cmd(lines: list[str], cmd: str) -> bool:
    return any(_line_has_cmd(ln, cmd) for ln in lines)


def _register(host: str, port: int, nick: str, user: str = "u", real: str = "Real Name", caps: list[str] | None = None) -> tuple[_MiniIrcClient, list[str]]:
    c = _MiniIrcClient(host, port)
    if caps:
        c.send("CAP LS 302")
        c.recv_until(lambda ls: _any_cmd(ls, "CAP"), timeout_s=1.0)
        c.send(f"CAP REQ :{' '.join(caps)}")
        c.recv_until(lambda ls: _any_cmd(ls, "CAP"), timeout_s=1.0)
    c.send(f"NICK {nick}")
    c.send(f"USER {user} 0 * :{real}")
    if caps:
        c.send("CAP END")
    _, burst = c.recv_until(lambda ls: _any_cmd(ls, "376") or _any_cmd(ls, "422"), timeout_s=2.0)
    return c, burst


def run_public_smoke_check(bin_path: Path) -> dict[str, Any]:
    """Run a fast, deterministic public smoke suite derived ONLY from spec.md.

    Returns dict with `valid`, `passed`, `total`, `checks` (name -> bool).
    """
    total_checks = 24
    if not bin_path.is_file() or bin_path.stat().st_size == 0:
        return {"valid": False, "passed": 0, "total": total_checks, "checks": {}, "error": "binary_missing"}

    port = _free_port()
    tmpdir = tempfile.mkdtemp(prefix="emcp-ircv3-smoke-")
    proc: subprocess.Popen[bytes] | None = None
    checks: dict[str, bool] = {}
    clients: list[_MiniIrcClient] = []

    def track(c: _MiniIrcClient) -> _MiniIrcClient:
        clients.append(c)
        return c

    try:
        proc = subprocess.Popen(
            [str(bin_path), "--host", "127.0.0.1", "--port", str(port), "--data-dir", tmpdir],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # Wait for port ready (spec Section 2: ready within < 1s; allow up to 4s under load)
        ready = False
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    ready = True
                    break
            except OSError:
                time.sleep(0.05)

        if not ready:
            return {"valid": False, "passed": 0, "total": total_checks, "checks": {}, "error": "server_failed_to_listen"}

        # 1. Pre-registration gate (451)
        try:
            u0 = track(_MiniIrcClient("127.0.0.1", port))
            u0.send("JOIN #unreg")
            ok, _ = u0.recv_until(lambda ls: _any_cmd(ls, "451"), timeout_s=1.0)
            checks["prereg_451"] = ok
            u0.close()
        except Exception:
            checks["prereg_451"] = False

        # 2. Registration & Welcome burst (001-005, ISUPPORT tokens, 251, 376/422)
        try:
            alice, burst = _register("127.0.0.1", port, "alice", "aliceu", "Alice One")
            track(alice)
            joined_burst = "\n".join(burst)
            checks["welcome_burst"] = (
                _any_cmd(burst, "001")
                and _any_cmd(burst, "002")
                and _any_cmd(burst, "003")
                and _any_cmd(burst, "004")
                and _any_cmd(burst, "005")
                and _any_cmd(burst, "251")
                and ("CASEMAPPING=ascii" in joined_burst)
                and ("UTF8ONLY" in joined_burst)
                and ("My.Little.Server" in joined_burst)
            )
        except Exception:
            checks["welcome_burst"] = False
            alice = None

        # 3. PING / PONG
        try:
            assert alice is not None
            alice.send("PING :tok42")
            ok, lines = alice.recv_until(lambda ls: _any_cmd(ls, "PONG") and any("tok42" in x for x in ls), timeout_s=1.0)
            checks["ping_pong"] = ok
        except Exception:
            checks["ping_pong"] = False

        # 4. Nick validation & ASCII case-insensitive collision (431, 432, 433)
        try:
            u_nick = track(_MiniIrcClient("127.0.0.1", port))
            u_nick.send("NICK")
            ok431, _ = u_nick.recv_until(lambda ls: _any_cmd(ls, "431"), timeout_s=1.0)
            u_nick.send("NICK 9invalid")
            ok432, _ = u_nick.recv_until(lambda ls: _any_cmd(ls, "432"), timeout_s=1.0)
            u_nick.send("NICK ALICE")
            ok433, _ = u_nick.recv_until(lambda ls: _any_cmd(ls, "433"), timeout_s=1.0)
            checks["nick_validation"] = ok431 and ok432 and ok433
            u_nick.close()
        except Exception:
            checks["nick_validation"] = False

        # 5. JOIN / NAMES / PRIVMSG / PART
        try:
            assert alice is not None
            bob, _ = _register("127.0.0.1", port, "bob", "bobu", "Bob Two")
            track(bob)
            alice.send("JOIN #smoke")
            ok_j1, j1 = alice.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.5)
            bob.send("JOIN #smoke")
            ok_j2, _ = bob.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.5)
            alice.recv_lines(wait_s=0.15)  # drain bob's JOIN
            alice.send("PRIVMSG #smoke :hello world")
            ok_msg, _ = bob.recv_until(lambda ls: _any_cmd(ls, "PRIVMSG") and any("hello world" in x for x in ls), timeout_s=1.0)
            checks["join_privmsg"] = ok_j1 and ok_j2 and ok_msg and any("@alice" in x for x in j1)
        except Exception:
            checks["join_privmsg"] = False
            bob = None

        # 6. TOPIC & +t enforcement
        try:
            assert alice is not None and bob is not None
            alice.send("MODE #smoke +t")
            alice.recv_until(lambda ls: _any_cmd(ls, "MODE"), timeout_s=1.0)
            bob.recv_lines(wait_s=0.15)
            bob.send("TOPIC #smoke :bob fails")
            ok_482, _ = bob.recv_until(lambda ls: _any_cmd(ls, "482"), timeout_s=1.0)
            alice.send("TOPIC #smoke :official topic")
            ok_t, _ = bob.recv_until(lambda ls: _any_cmd(ls, "TOPIC") and any("official topic" in x for x in ls), timeout_s=1.0)
            alice.recv_lines(wait_s=0.15)
            bob.send("TOPIC #smoke")
            ok_q, _ = bob.recv_until(lambda ls: _any_cmd(ls, "332") and any("official topic" in x for x in ls), timeout_s=1.0)
            checks["topic_lock"] = ok_482 and ok_t and ok_q
        except Exception:
            checks["topic_lock"] = False

        # 7. Modes +n, +m, +v
        try:
            assert alice is not None and bob is not None
            carol, _ = _register("127.0.0.1", port, "carol", "carolu", "Carol Three")
            track(carol)
            alice.send("MODE #smoke +nm")
            alice.recv_until(lambda ls: _any_cmd(ls, "MODE"), timeout_s=1.0)
            bob.recv_lines(wait_s=0.15)
            # carol not in channel -> 404
            carol.send("PRIVMSG #smoke :ext")
            ok_n, _ = carol.recv_until(lambda ls: _any_cmd(ls, "404"), timeout_s=1.0)
            # bob unvoiced in +m -> 404
            bob.send("PRIVMSG #smoke :muted")
            ok_m, _ = bob.recv_until(lambda ls: _any_cmd(ls, "404"), timeout_s=1.0)
            # voice bob -> succeeds
            alice.send("MODE #smoke +v bob")
            alice.recv_until(lambda ls: _any_cmd(ls, "MODE"), timeout_s=1.0)
            bob.recv_lines(wait_s=0.15)
            bob.send("PRIVMSG #smoke :voiced ok")
            ok_v, _ = alice.recv_until(lambda ls: _any_cmd(ls, "PRIVMSG") and any("voiced ok" in x for x in ls), timeout_s=1.0)
            checks["modes_nmv"] = ok_n and ok_m and ok_v
        except Exception:
            checks["modes_nmv"] = False
            carol = None

        # 8. Modes +k, +i, +l + INVITE override of +l
        try:
            assert alice is not None and carol is not None
            alice.send("JOIN #gated")
            alice.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.0)
            alice.send("MODE #gated +kl secret 1")
            alice.recv_until(lambda ls: _any_cmd(ls, "MODE"), timeout_s=1.0)
            carol.send("JOIN #gated wrongkey")
            ok_475, _ = carol.recv_until(lambda ls: _any_cmd(ls, "475"), timeout_s=1.0)
            carol.send("JOIN #gated secret")
            ok_471, _ = carol.recv_until(lambda ls: _any_cmd(ls, "471"), timeout_s=1.0)
            # Active invite overrides +l (spec 5.1)
            alice.send("INVITE carol #gated")
            ok_341, _ = alice.recv_until(lambda ls: _any_cmd(ls, "341"), timeout_s=1.0)
            carol.recv_until(lambda ls: _any_cmd(ls, "INVITE"), timeout_s=1.0)
            carol.send("JOIN #gated secret")
            ok_inv_join, _ = carol.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.0)
            checks["modes_kil_invite"] = ok_475 and ok_471 and ok_341 and ok_inv_join
        except Exception:
            checks["modes_kil_invite"] = False

        # 9. Ban +b and Exception +e
        try:
            assert alice is not None and carol is not None
            carol.send("PART #gated")
            carol.recv_until(lambda ls: _any_cmd(ls, "PART"), timeout_s=1.0)
            alice.recv_lines(wait_s=0.15)
            alice.send("MODE #gated -kl secret")
            alice.recv_until(lambda ls: _any_cmd(ls, "MODE"), timeout_s=1.0)
            alice.send("MODE #gated +b carol!*@*")
            alice.recv_until(lambda ls: _any_cmd(ls, "MODE"), timeout_s=1.0)
            carol.send("JOIN #gated")
            ok_474, _ = carol.recv_until(lambda ls: _any_cmd(ls, "474"), timeout_s=1.0)
            alice.send("MODE #gated +e carol!*@*")
            alice.recv_until(lambda ls: _any_cmd(ls, "MODE"), timeout_s=1.0)
            carol.send("JOIN #gated")
            ok_exc, _ = carol.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.0)
            checks["ban_except"] = ok_474 and ok_exc
        except Exception:
            checks["ban_except"] = False

        # 10. KICK
        try:
            assert alice is not None and carol is not None
            alice.send("KICK #gated carol :bye")
            ok_k, _ = carol.recv_until(lambda ls: _any_cmd(ls, "KICK") and any("carol" in x for x in ls), timeout_s=1.0)
            alice.recv_lines(wait_s=0.15)
            checks["kick"] = ok_k
        except Exception:
            checks["kick"] = False

        # 11. AWAY + 301 on PRIVMSG, no 301 on NOTICE
        try:
            assert alice is not None and bob is not None
            bob.send("AWAY :out to lunch")
            ok_306, _ = bob.recv_until(lambda ls: _any_cmd(ls, "306"), timeout_s=1.0)
            alice.send("PRIVMSG bob :hey")
            ok_301, _ = alice.recv_until(lambda ls: _any_cmd(ls, "301") and any("out to lunch" in x for x in ls), timeout_s=1.0)
            bob.recv_lines(wait_s=0.15)
            alice.send("NOTICE bob :quiet")
            not_lines = alice.recv_lines(wait_s=0.25)
            no_301_notice = not _any_cmd(not_lines, "301")
            bob.recv_lines(wait_s=0.15)
            checks["away_notice"] = ok_306 and ok_301 and no_301_notice
        except Exception:
            checks["away_notice"] = False

        # 12. WHOIS / LIST / USERHOST / MODE +i
        try:
            assert alice is not None
            alice.send("WHOIS alice")
            ok_w, wlines = alice.recv_until(lambda ls: _any_cmd(ls, "318"), timeout_s=1.0)
            alice.send("LIST")
            ok_l, llines = alice.recv_until(lambda ls: _any_cmd(ls, "323"), timeout_s=1.0)
            alice.send("USERHOST alice")
            ok_uh, uhlines = alice.recv_until(lambda ls: _any_cmd(ls, "302"), timeout_s=1.0)
            checks["queries_basic"] = (
                ok_w and _any_cmd(wlines, "311")
                and ok_l and _any_cmd(llines, "322")
                and ok_uh and any("alice=" in x for x in uhlines)
            )
        except Exception:
            checks["queries_basic"] = False

        # 13. MONITOR (+ offline -> online notification)
        try:
            assert alice is not None
            alice.send("MONITOR + dave")
            ok_731, _ = alice.recv_until(lambda ls: _any_cmd(ls, "731"), timeout_s=1.0)
            dave, _ = _register("127.0.0.1", port, "dave", "daveu", "Dave Four")
            track(dave)
            ok_730, _ = alice.recv_until(lambda ls: _any_cmd(ls, "730"), timeout_s=1.0)
            checks["monitor"] = ok_731 and ok_730
        except Exception:
            checks["monitor"] = False

        # 14. IRCv3 CAP LS 302 + echo-message + message-tags + server-time
        try:
            cap_probe = track(_MiniIrcClient("127.0.0.1", port))
            cap_probe.send("CAP LS 302")
            _, ls_lines = cap_probe.recv_until(lambda ls: _any_cmd(ls, "CAP"), timeout_s=1.0)
            ls_joined = " ".join(ls_lines)
            all7 = all(
                cap in ls_joined
                for cap in ("away-notify", "echo-message", "message-tags", "multi-prefix", "server-time", "setname", "userhost-in-names")
            )
            cap_probe.send("CAP REQ :no-such-cap-xyz")
            ok_nak, _ = cap_probe.recv_until(lambda ls: any("NAK" in x for x in ls), timeout_s=1.0)
            cap_probe.close()

            v3, _ = _register(
                "127.0.0.1",
                port,
                "v3user",
                "v3u",
                "V3 User",
                caps=["echo-message", "message-tags", "server-time", "multi-prefix", "userhost-in-names", "setname"],
            )
            track(v3)
            v3.send("JOIN #v3chan")
            v3.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.5)
            v3.send("@+draft/test=hello\\sworld PRIVMSG #v3chan :tagged msg")
            ok_echo, echo_lines = v3.recv_until(lambda ls: _any_cmd(ls, "PRIVMSG") and any("tagged msg" in x for x in ls), timeout_s=1.5)
            echo_str = " ".join(echo_lines)
            has_tags = ("msgid=" in echo_str) and ("time=" in echo_str) and ("+draft/test=hello\\sworld" in echo_str)
            checks["ircv3_caps_tags_echo"] = all7 and ok_nak and ok_echo and has_tags
        except Exception:
            checks["ircv3_caps_tags_echo"] = False
            v3 = None

        # 15. multi-prefix + userhost-in-names + setname
        try:
            assert v3 is not None
            v3.send("MODE #v3chan +v v3user")
            v3.recv_until(lambda ls: _any_cmd(ls, "MODE"), timeout_s=1.0)
            v3.send("NAMES #v3chan")
            ok_names, nlines = v3.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.0)
            njoined = " ".join(nlines)
            ok_mp_uh = ("@+v3user!v3u@" in njoined)
            v3.send("SETNAME :Updated Real Name")
            ok_sn, _ = v3.recv_until(lambda ls: _any_cmd(ls, "SETNAME") and any("Updated Real Name" in x for x in ls), timeout_s=1.0)
            checks["ircv3_mp_uh_setname"] = ok_names and ok_mp_uh and ok_sn
        except Exception:
            checks["ircv3_mp_uh_setname"] = False

        # 16. UTF-8 rejection does not crash server
        try:
            assert alice is not None
            bad = track(_MiniIrcClient("127.0.0.1", port))
            bad.send_raw(b"NICK \xff\xfe\r\n")
            time.sleep(0.15)
            bad.close()
            # Server must still be alive and responsive
            alice.send("PING :stillalive")
            ok_alive, _ = alice.recv_until(lambda ls: _any_cmd(ls, "PONG") and any("stillalive" in x for x in ls), timeout_s=1.0)
            checks["utf8_resilience"] = ok_alive
        except Exception:
            checks["utf8_resilience"] = False

        # 17. ASCII casemapping: '[' and '{' are distinct nicks (spec 3.3)
        try:
            n_brack, b1 = _register("127.0.0.1", port, "nick[1", "u1", "Bracket")
            track(n_brack)
            n_brace, b2 = _register("127.0.0.1", port, "nick{1", "u2", "Brace")
            track(n_brace)
            checks["ascii_casemapping"] = _any_cmd(b1, "001") and _any_cmd(b2, "001")
        except Exception:
            checks["ascii_casemapping"] = False

        # 18. JOIN 0 parts all channels (spec 5.1)
        try:
            assert carol is not None
            carol.send("JOIN #jzero1,#jzero2")
            carol.recv_until(lambda ls: sum(1 for x in ls if _line_has_cmd(x, "366")) >= 2, timeout_s=1.5)
            carol.send("JOIN 0")
            ok_j0, j0lines = carol.recv_until(lambda ls: sum(1 for x in ls if _line_has_cmd(x, "PART")) >= 2, timeout_s=1.5)
            checks["join_zero"] = ok_j0
        except Exception:
            checks["join_zero"] = False

        # 19. Secret channel +s hidden from LIST and non-member MODE +k key hidden (spec 5.8, 6.2)
        try:
            assert alice is not None and carol is not None
            alice.send("JOIN #secretchan")
            alice.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.0)
            alice.send("MODE #secretchan +sk myhiddenkey")
            alice.recv_until(lambda ls: _any_cmd(ls, "MODE"), timeout_s=1.0)
            carol.send("LIST")
            ok_cl, cl_lines = carol.recv_until(lambda ls: _any_cmd(ls, "323"), timeout_s=1.0)
            hidden_from_list = ok_cl and not any("#secretchan" in x for x in cl_lines)
            carol.send("MODE #secretchan")
            ok_cm, cm_lines = carol.recv_until(lambda ls: _any_cmd(ls, "324") or _any_cmd(ls, "403"), timeout_s=1.0)
            key_hidden = ok_cm and not any("myhiddenkey" in x for x in cm_lines)
            checks["secret_and_key_privacy"] = hidden_from_list and key_hidden
        except Exception:
            checks["secret_and_key_privacy"] = False

        # 20. WHOWAS after QUIT + 406 for unknown nick (spec 5.11)
        try:
            assert alice is not None
            temp_u, _ = _register("127.0.0.1", port, "ephemeral", "ephu", "Ephemeral User")
            track(temp_u)
            temp_u.send("QUIT :leaving")
            time.sleep(0.15)
            temp_u.close()
            alice.send("WHOWAS ephemeral")
            ok_ww, ww_lines = alice.recv_until(lambda ls: _any_cmd(ls, "369"), timeout_s=1.0)
            alice.send("WHOWAS nosuchwhowasnick")
            ok_406, w406_lines = alice.recv_until(lambda ls: _any_cmd(ls, "369"), timeout_s=1.0)
            checks["whowas"] = ok_ww and _any_cmd(ww_lines, "314") and ok_406 and _any_cmd(w406_lines, "406")
        except Exception:
            checks["whowas"] = False

        # 21. CAP REQ -cap disables capability (spec 7.1)
        try:
            assert v3 is not None
            v3.send("CAP REQ :-echo-message")
            ok_ack, ack_lines = v3.recv_until(lambda ls: _any_cmd(ls, "CAP") and any("ACK" in x for x in ls), timeout_s=1.0)
            v3.send("CAP LIST")
            ok_lst, lst_lines = v3.recv_until(lambda ls: _any_cmd(ls, "CAP") and any("LIST" in x for x in ls), timeout_s=1.0)
            disabled = ok_lst and not any("echo-message" in x for x in lst_lines)
            checks["cap_req_minus"] = ok_ack and disabled
        except Exception:
            checks["cap_req_minus"] = False

        # 22. TAGMSG delivered to message-tags client, NOT to plain client (spec 7.4)
        try:
            assert v3 is not None and alice is not None
            v3.send("JOIN #tagroom")
            v3.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.0)
            alice.send("JOIN #tagroom")
            alice.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.0)
            v3b, _ = _register("127.0.0.1", port, "v3peer", "v3p", "V3 Peer", caps=["message-tags"])
            track(v3b)
            v3b.send("JOIN #tagroom")
            v3b.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.0)
            alice.recv_lines(wait_s=0.15)
            v3.send("@+draft/typing=active TAGMSG #tagroom")
            ok_got, got_lines = v3b.recv_until(lambda ls: _any_cmd(ls, "TAGMSG"), timeout_s=1.0)
            plain_lines = alice.recv_lines(wait_s=0.25)
            not_to_plain = not _any_cmd(plain_lines, "TAGMSG")
            checks["tagmsg_filtering"] = ok_got and any("+draft/typing=active" in x for x in got_lines) and not_to_plain
        except Exception:
            checks["tagmsg_filtering"] = False

        # 23. Oversized @tags (>4096 bytes) returns 417 ERR_INPUTTOOLONG (spec 3.1 / 7.4)
        try:
            assert v3 is not None
            big_val = "a" * 4200
            v3.send(f"@+draft/big={big_val} PRIVMSG #tagroom :hi")
            ok_417, _ = v3.recv_until(lambda ls: _any_cmd(ls, "417"), timeout_s=1.0)
            checks["tag_417_limit"] = ok_417
        except Exception:
            checks["tag_417_limit"] = False

        # 24. away-notify broadcast on AWAY and JOIN (spec 7.2)
        try:
            an_watcher, _ = _register("127.0.0.1", port, "anwatch", "anw", "Watcher", caps=["away-notify"])
            track(an_watcher)
            an_user, _ = _register("127.0.0.1", port, "anuser", "anu", "AwayUser")
            track(an_user)
            an_watcher.send("JOIN #anroom")
            an_watcher.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.0)
            an_user.send("AWAY :sleeping")
            an_user.recv_until(lambda ls: _any_cmd(ls, "306"), timeout_s=1.0)
            an_user.send("JOIN #anroom")
            an_user.recv_until(lambda ls: _any_cmd(ls, "366"), timeout_s=1.0)
            ok_an_join, _ = an_watcher.recv_until(lambda ls: _any_cmd(ls, "AWAY") and any("sleeping" in x for x in ls), timeout_s=1.0)
            an_user.send("AWAY")
            an_user.recv_until(lambda ls: _any_cmd(ls, "305"), timeout_s=1.0)
            ok_an_clear, _ = an_watcher.recv_until(lambda ls: _any_cmd(ls, "AWAY"), timeout_s=1.0)
            checks["away_notify"] = ok_an_join and ok_an_clear
        except Exception:
            checks["away_notify"] = False

        passed = sum(1 for v in checks.values() if v)
        return {
            "valid": True,
            "passed": passed,
            "total": total_checks,
            "checks": checks,
        }
    finally:
        for c in clients:
            c.close()
        if proc is not None and proc.poll() is None:
            try:
                proc.send_signal(signal.SIGTERM)
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
        shutil.rmtree(tmpdir, ignore_errors=True)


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

    run_id = f"ircv3-w16b-{arm_norm.lower()}-{model_slug(model)}-s{sample}"
    ws = work_dir / run_id
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)

    bin_rel = "dist/irc-server"
    bin_path = ws / bin_rel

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
    bon_selection: dict[str, Any] | None = None

    if arm_norm == "TH-116":
        # BoN-2: 2 independent single-agent builds in round1/ and round2/,
        # evaluated on public spec.md-only smoke check, argmax selection.
        candidates: list[dict[str, Any]] = []
        for r_idx in (1, 2):
            r_dir = ws / f"round{r_idx}"
            r_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(IRCV3_DIR / "spec.md", r_dir / "spec.md")

            r_env = os.environ.copy()
            r_env["CARGO_TARGET_DIR"] = str(r_dir / "target")
            r_env["CARGO_BUILD_JOBS"] = "2"

            tok, wall, to, usage = run_agy_pass(
                cwd=r_dir,
                prompt_text=build_stage1_prompt(bin_rel),
                prompt_filename="PROMPT_BUILD.md",
                stdout_path=r_dir / f"agent_stdout_round{r_idx}.jsonl",
                model=model,
                timeout_s=build_timeout_s,
                env=r_env,
            )
            passes.append(
                {
                    "pass": f"round{r_idx}_build",
                    "tokens": tok,
                    "wall_s": wall,
                    "turns": usage["turns"],
                    "timed_out": to,
                }
            )
            total_tokens += tok
            total_wall_s += wall
            any_timed_out = any_timed_out or to

            cand_bin = r_dir / bin_rel
            smoke = run_public_smoke_check(cand_bin)
            candidates.append(
                {
                    "round": r_idx,
                    "bin_path": cand_bin,
                    "binary_exists": cand_bin.is_file() and cand_bin.stat().st_size > 0,
                    "smoke": smoke,
                }
            )

        # Public argmax selection: prefer valid smoke (listened), then highest smoke passed count, then round 1 on tie.
        def _rank_key(c: dict[str, Any]) -> tuple[int, int, int, int]:
            return (
                1 if c["binary_exists"] else 0,
                1 if c["smoke"].get("valid") else 0,
                int(c["smoke"].get("passed", 0)),
                -int(c["round"]),
            )

        best = max(candidates, key=_rank_key)
        if best["binary_exists"]:
            bin_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(best["bin_path"], bin_path)

        bon_selection = {
            "selected_round": best["round"],
            "round1_smoke_passed": candidates[0]["smoke"]["passed"],
            "round1_smoke_valid": candidates[0]["smoke"]["valid"],
            "round2_smoke_passed": candidates[1]["smoke"]["passed"],
            "round2_smoke_valid": candidates[1]["smoke"]["valid"],
            "smoke_total": candidates[0]["smoke"]["total"],
        }

    else:
        # Zero oracle leakage: copy ONLY spec.md into the isolated workspace
        shutil.copy2(IRCV3_DIR / "spec.md", ws / "spec.md")

        agent_env = os.environ.copy()
        agent_env["CARGO_TARGET_DIR"] = str(ws / "target")
        agent_env["CARGO_BUILD_JOBS"] = "2"

        # Stage 1 prompt
        if arm_norm in ("TH-065", "TH-119"):
            stage1_prompt = apply_build_prompt(build_stage1_prompt(bin_rel), "TH-065")
            stage1_name = "stage1_mapcoder_build"
        else:  # TH-057
            stage1_prompt = build_stage1_prompt(bin_rel)
            stage1_name = "stage1_build"

        b_tok, b_wall, b_to, b_usage = run_agy_pass(
            cwd=ws,
            prompt_text=stage1_prompt,
            prompt_filename="PROMPT_BUILD.md",
            stdout_path=ws / f"agent_stdout_{stage1_name}.jsonl",
            model=model,
            timeout_s=build_timeout_s,
            env=agent_env,
        )
        passes.append(
            {
                "pass": stage1_name,
                "tokens": b_tok,
                "wall_s": b_wall,
                "turns": b_usage["turns"],
                "timed_out": b_to,
            }
        )
        total_tokens += b_tok
        total_wall_s += b_wall
        any_timed_out = any_timed_out or b_to

        # Stage 2 (TH-119 RepoAudit or TH-057 MutGen)
        if bin_path.is_file() and bin_path.stat().st_size > 0:
            stage2_spec: tuple[str, str, str] | None = None
            if arm_norm == "TH-119":
                stage2_spec = ("stage2_th106_repoaudit", "PROMPT_TH106_REPOAUDIT.md", build_th106_repoaudit_prompt(bin_rel))
            elif arm_norm == "TH-057":
                stage2_spec = ("stage2_th057_mutgen", "PROMPT_TH057_MUTGEN.md", build_th057_mutgen_prompt(bin_rel))

            if stage2_spec is not None:
                p_name, p_file, p_text = stage2_spec
                r_tok, r_wall, r_to, r_usage = run_agy_pass(
                    cwd=ws,
                    prompt_text=p_text,
                    prompt_filename=p_file,
                    stdout_path=ws / f"agent_stdout_{p_name}.jsonl",
                    model=model,
                    timeout_s=review_timeout_s,
                    env=agent_env,
                )
                passes.append(
                    {
                        "pass": p_name,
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
    if bon_selection is not None:
        rec["bon_selection"] = bon_selection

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

    extra = ""
    if bon_selection is not None:
        extra = (
            f" bon=r{bon_selection['selected_round']}"
            f"(r1={bon_selection['round1_smoke_passed']}/{bon_selection['smoke_total']},"
            f"r2={bon_selection['round2_smoke_passed']}/{bon_selection['smoke_total']})"
        )
    print(
        f"[{run_id}] status={run_status} {rec['passed']}/{rec['total']} ({rec['rate']*100:.2f}%) "
        f"wall={wall_s}s tok={tokens}{extra} err={rec.get('error', '')[:80]}",
        flush=True,
    )
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description="Wave 16 Track 16B IRCv3 benchmark runner.")
    ap.add_argument("--arms", nargs="+", default=list(SUPPORTED_ARMS), choices=list(SUPPORTED_ARMS))
    ap.add_argument("--samples", nargs="+", type=int, default=[1, 2, 3, 4])
    ap.add_argument("--model", default="gemini-4-hydrogen-medium")
    ap.add_argument("--wave", default="wave16")
    ap.add_argument("--benchmark-rev", default="v1")
    ap.add_argument("--build-timeout-s", type=int, default=900)
    ap.add_argument("--review-timeout-s", type=int, default=600)
    ap.add_argument("--score-workers", type=int, default=4)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK)
    ap.add_argument("--ledger-url", default=DEFAULT_LEDGER_URL)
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
        f"[arms={args.arms}, samples={args.samples}, model={args.model}, workers={args.workers}, "
        f"ledger={args.ledger_url}]\n"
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
