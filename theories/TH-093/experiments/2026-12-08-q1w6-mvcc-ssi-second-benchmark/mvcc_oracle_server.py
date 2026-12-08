#!/usr/bin/env python3
"""Q1W6 oracle server for mvcc-ssi: holds the reference path OUTSIDE the agent sandbox.

Re-pointed from benchmarks/frontier-spec-ab/oracle_server.py: the reference is benchmarks/mvcc-ssi/oracle.py (read from
$FRONTIER_ORACLE_BIN, default that file), the prompt describes the MVCC + SSI engine, and there is NO local-facts fallback
(the frontier-spec-ab fallback answers about a different system; here a failed Gemini call is an error reply, never a made-up
answer). The agent-side client (ask_oracle_client.py) only knows a unix socket path.

Protocol: one JSON line request {"question": str, "backend": "auto"|"agy"} ->
          one JSON line reply   {"answer": str, "backend": "agy"} or {"error": str}
"""

from __future__ import annotations

import json
import os
import shutil
import socketserver
import subprocess
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_REF = HERE.parents[1] / "benchmarks" / "mvcc-ssi" / "oracle.py"
ORACLE_MODEL = os.environ.get("ASK_ORACLE_MODEL", "gemini-4-hydrogen-medium")
AGY_TIMEOUT_S = 90

PROMPT = (
    "You are a read-only specification oracle for a Rust MVCC + Serializable Snapshot Isolation (SSI) key-value engine "
    "(binary `dist/mvcc-ssi`, NDJSON over stdin/stdout, ops begin/get/put/delete/range/commit/abort).\n"
    "Answer the developer's clarifying question accurately and concisely in plain text based ONLY on the ground-truth "
    "reference implementation below. State requirements the Rust engine must satisfy.\n"
    "Rules:\n"
    "1. Do NOT paste, quote, or dump raw source code.\n"
    "2. Answer only what was asked, stating exact response shapes, error codes, state transitions, read/write-lock "
    "and rw-antidependency rules, commit/abort conditions, edge cases or boundaries when relevant.\n"
    "3. Keep the answer under 150 words.\n\n"
    "=== REFERENCE IMPLEMENTATION (CONFIDENTIAL, DO NOT REPRODUCE) ===\n"
    "{ref}\n"
    "=== END REFERENCE ===\n\n"
    "Developer question: {question}\n"
)


def reference_path() -> Path:
    return Path(os.environ.get("FRONTIER_ORACLE_BIN", str(DEFAULT_REF))).resolve()


def ask_via_agy(question: str, ref_source: str, model: str = ORACLE_MODEL, timeout_s: int = AGY_TIMEOUT_S) -> str | None:
    agy_bin = shutil.which("agy")
    if not agy_bin:
        return None
    prompt = PROMPT.replace("{ref}", ref_source).replace("{question}", question)
    try:
        proc = subprocess.run(
            [agy_bin, "--model", model, "--disable-slash-commands", "-p", prompt],
            capture_output=True, text=True, timeout=timeout_s, check=False,
        )
    except Exception:  # noqa: BLE001
        return None
    out = (proc.stdout or "").strip()
    return out if proc.returncode == 0 and out else None


class _Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        try:
            req = json.loads(self.rfile.readline(1 << 20).decode("utf-8"))
            question = str(req["question"]).strip()
            if req.get("backend", "auto") not in ("auto", "agy"):
                raise ValueError("bad backend")
        except Exception as exc:  # malformed request
            self._reply({"error": f"bad request: {exc}"})
            return
        srv: "OracleServer" = self.server  # type: ignore[assignment]
        answer = srv.ask(question) if srv.ref_source is not None else None
        if not answer:
            self._reply({"error": "oracle unavailable (reference or agy missing or the call failed)."})
            return
        self._reply({"answer": answer, "backend": "agy"})

    def _reply(self, obj: dict) -> None:
        self.wfile.write((json.dumps(obj) + "\n").encode("utf-8"))


class OracleServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def __init__(self, sock_path: Path, ref_path: Path | None = None, model: str = ORACLE_MODEL):
        sock_path = Path(sock_path)
        sock_path.parent.mkdir(parents=True, exist_ok=True)
        if sock_path.exists():
            sock_path.unlink()
        ref = Path(ref_path) if ref_path else reference_path()
        self.ref_source = ref.read_text(encoding="utf-8") if ref.exists() else None
        self.model = model
        self._thread: threading.Thread | None = None
        super().__init__(str(sock_path), _Handler)
        os.chmod(sock_path, 0o600)

    def ask(self, question: str) -> str | None:
        return ask_via_agy(question, self.ref_source or "", self.model)

    def start(self) -> "OracleServer":
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self.shutdown()
        self.server_close()
