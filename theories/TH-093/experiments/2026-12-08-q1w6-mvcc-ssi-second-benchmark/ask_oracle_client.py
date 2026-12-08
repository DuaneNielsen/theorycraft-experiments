#!/usr/bin/env python3
"""
Oracle client for the Q1W6 mvcc-ssi arms. Budgeted clarifying questions (default 12) answered by an oracle that
knows the reference engine; this client only knows a unix socket (ASK_ORACLE_SOCKET) and the log path, never the reference.

Usage:
  python3 ask_oracle.py "<your clarifying question>"
  python3 ask_oracle.py --status
  python3 ask_oracle.py --reset
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import socket
import sys
from pathlib import Path

DEFAULT_LOG_FILE = Path(os.environ.get("ASK_ORACLE_LOG", str(Path.cwd() / ".ask_oracle_log.json"))).resolve()
SOCKET_PATH = os.environ.get("ASK_ORACLE_SOCKET", "")
DEFAULT_MAX_QUESTIONS = 12


def load_log(log_path: Path, max_q: int) -> dict:
    if not log_path.exists():
        return {"max_questions": max_q, "questions": []}
    try:
        data = json.loads(log_path.read_text(encoding="utf-8"))
        data.setdefault("max_questions", max_q)
        return data
    except Exception:
        return {"max_questions": max_q, "questions": []}


def ask_server(question: str, backend: str, timeout_s: float = 120.0) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout_s)
        s.connect(SOCKET_PATH)
        s.sendall((json.dumps({"question": question, "backend": backend}) + "\n").encode("utf-8"))
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    return json.loads(buf.decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Clarifying Oracle CLI (MVCC + SSI engine)")
    parser.add_argument("question", nargs="?", default=None)
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--max-questions", type=int, default=DEFAULT_MAX_QUESTIONS)
    parser.add_argument("--log-file", type=Path, default=DEFAULT_LOG_FILE)
    parser.add_argument("--backend", choices=("auto", "agy"), default="auto")
    args = parser.parse_args()

    if args.reset:
        if args.log_file.exists():
            args.log_file.unlink()
        print(f"Oracle log reset. Budget: {args.max_questions}/{args.max_questions} remaining.")
        return 0

    log = load_log(args.log_file, args.max_questions)
    max_q = int(log.get("max_questions", args.max_questions))
    used = len(log.get("questions", []))

    if args.status or not args.question:
        print(f"Questions used: {used}/{max_q} ({max(0, max_q - used)} remaining)")
        for i, q in enumerate(log.get("questions", []), 1):
            print(f"  Q{i}: {q['question']}")
        return 0

    if used >= max_q:
        print(
            f"ERROR: Oracle question budget exhausted ({used}/{max_q}). "
            "Proceed with implementation using the answers already gathered.",
            file=sys.stderr,
        )
        return 2

    question = args.question.strip()
    try:
        reply = ask_server(question, args.backend)
    except Exception as exc:
        print(f"ERROR: oracle unavailable ({exc}).", file=sys.stderr)
        return 1
    if "error" in reply:
        print(f"ERROR: {reply['error']}", file=sys.stderr)
        return 1
    answer, backend_used = reply["answer"], reply.get("backend", "local")

    log["max_questions"] = max_q
    log.setdefault("questions", []).append(
        {"ts": dt.datetime.now(dt.timezone.utc).isoformat(), "question": question, "answer": answer, "backend": backend_used}
    )
    args.log_file.parent.mkdir(parents=True, exist_ok=True)
    args.log_file.write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8")

    remaining = max(0, max_q - len(log["questions"]))
    print(f"[Oracle ({backend_used}) | {remaining}/{max_q} questions remaining]\n{answer}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
