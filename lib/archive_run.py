#!/usr/bin/env python3
"""Archive a scored run's local evidence directory to archive HDD storage.

Usage:
  archive_run.py <benchmark-id> <run-id> <local-dir> [--archive-root DIR] [--copy]
  archive_run.py <run-id> <local-dir> [--benchmark-id ID] [--archive-root DIR] [--copy]

Moves (or copies with --copy) a scored run's evidence directory from fast local
scratch (devhost or ledger-host) to:
  /data/archive/research-evidence/<benchmark-id>/<run-id>/

Prints the final archived path on stdout. With --record, also PATCHes the path
onto the run in the Theorycraft ledger (field: evidence_path; URL from
--ledger-url, else $EMCP_LEDGER_URL, else http://127.0.0.1:4190; fail-open).
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

DEFAULT_ARCHIVE_ROOT = Path(
    os.environ.get("RESEARCH_EVIDENCE_ROOT", "/data/archive/research-evidence")
)


def _safe_segment(value: str, label: str) -> str:
    cleaned = value.strip()
    if not cleaned or cleaned in (".", "..") or "/" in cleaned or "\\" in cleaned:
        raise ValueError(f"Invalid {label}: {value!r}")
    return cleaned


def archive_run(
    run_id: str,
    local_dir: str | Path,
    benchmark_id: str | None = None,
    archive_root: str | Path = DEFAULT_ARCHIVE_ROOT,
    copy_only: bool = False,
) -> Path:
    """Move (or copy) local_dir into <archive_root>/<benchmark_id>/<run_id>/."""
    src = Path(local_dir).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"Local evidence path does not exist: {src}")

    safe_run = _safe_segment(run_id, "run_id")
    safe_bm = _safe_segment(benchmark_id or "unclassified", "benchmark_id")
    root = Path(archive_root).expanduser()
    dest = root / safe_bm / safe_run

    if dest.exists():
        raise FileExistsError(f"Archive destination already exists: {dest}")

    dest.parent.mkdir(parents=True, exist_ok=True)

    if copy_only:
        if src.is_dir():
            shutil.copytree(src, dest)
        else:
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / src.name)
    else:
        if src.is_dir():
            shutil.move(str(src), str(dest))
        else:
            dest.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest / src.name))

    return dest


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Move a scored run's local evidence directory to "
            "/data/archive/research-evidence/<benchmark-id>/<run-id>/."
        )
    )
    parser.add_argument(
        "positional",
        nargs="+",
        help="Either <benchmark-id> <run-id> <local-dir> OR <run-id> <local-dir>.",
    )
    parser.add_argument(
        "--benchmark-id",
        dest="benchmark_id",
        default=None,
        help="Benchmark ID (when using 2-arg form <run-id> <local-dir>).",
    )
    parser.add_argument(
        "--archive-root",
        default=str(DEFAULT_ARCHIVE_ROOT),
        help=f"Archive root directory (default: {DEFAULT_ARCHIVE_ROOT}).",
    )
    parser.add_argument(
        "--copy",
        action="store_true",
        help="Copy instead of moving (leaves local-dir intact).",
    )
    parser.add_argument(
        "--record",
        action="store_true",
        help="After archiving, record the path on the run in the Theorycraft ledger (evidence_path).",
    )
    parser.add_argument(
        "--ledger-url",
        default=None,
        help="Ledger base URL for --record (default: $EMCP_LEDGER_URL or http://127.0.0.1:4190).",
    )
    args = parser.parse_args(argv)
    if len(args.positional) == 3:
        if args.benchmark_id is not None:
            parser.error("Specify benchmark-id either positionally (3 args) or via --benchmark-id (2 args), not both.")
        args.benchmark_id, args.run_id, args.local_dir = args.positional
    elif len(args.positional) == 2:
        args.run_id, args.local_dir = args.positional
    else:
        parser.error("Expected 2 args (<run-id> <local-dir>) or 3 args (<benchmark-id> <run-id> <local-dir>).")
    return args


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    dest = archive_run(
        run_id=args.run_id,
        local_dir=args.local_dir,
        benchmark_id=args.benchmark_id,
        archive_root=args.archive_root,
        copy_only=args.copy,
    )
    print(str(dest))
    if args.record:
        from emcp_ledger_client import LedgerClient

        res = LedgerClient(args.ledger_url, fail_open=True).set_evidence_path(args.run_id, str(dest))
        if res is None:
            print(f"warning: could not record evidence_path for {args.run_id} in the ledger", file=sys.stderr)
        elif isinstance(res, dict) and res.get("ok") is False:
            # framework-v2 ledger: a refusal is HTTP 200 {ok:false, code, reason}; never report it as recorded
            print(f"error: ledger refused evidence_path for {args.run_id}: {res.get('code')}: {res.get('reason')}", file=sys.stderr)
            return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
