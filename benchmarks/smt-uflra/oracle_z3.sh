#!/usr/bin/env bash
# Thin Z3 oracle wrapper implementing the smt-uflra CLI contract (file arg or stdin).
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
Z3="${Z3_BIN:-$DIR/.venv/bin/z3}"
if [[ ! -x "$Z3" ]]; then
  if command -v z3 >/dev/null 2>&1; then
    Z3="$(command -v z3)"
  else
    echo "error: z3 binary not found (install z3-solver into $DIR/.venv)" >&2
    exit 1
  fi
fi

if [[ $# -eq 0 || "${1:-}" == "-" ]]; then
  exec "$Z3" -in -smt2
else
  exec "$Z3" -smt2 "$1"
fi
