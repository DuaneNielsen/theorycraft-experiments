#!/usr/bin/env python3
"""Trivial always-unknown stub implementing the smt-uflra CLI contract (baseline 0% check)."""

import sys

def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] != "-":
        with open(sys.argv[1], "r", encoding="utf-8") as fh:
            text = fh.read()
    else:
        text = sys.stdin.read()

    for line in text.splitlines():
        s = line.strip()
        if s == "(exit)":
            break
        if s == "(check-sat)":
            print("unknown")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
