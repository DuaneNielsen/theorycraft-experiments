#!/usr/bin/env python3
"""IRCv3 Chat Room Server conformance scoring runner (ProgVal/irctest).

Usage:
    # Score a SUT binary (through testq):
    testq python3 score.py --bin /path/to/irc-server --json-out out.json --md-out out.md

    # Verify against the Ergo reference oracle (through testq):
    testq python3 score.py --oracle --json-out results/oracle-ergo.json --md-out results/oracle-ergo.md

Spawns an isolated server instance on an ephemeral localhost port + temp data
directory per test via `sut_controller.py`, runs the exact pinned `irctest`
subset in parallel (`pytest -n auto`), parses JUnit XML results, and writes
JSON + GFM Markdown reports using the fixed `PINNED_TOTAL` denominator.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any

BENCH_DIR = Path(__file__).resolve().parent
VENV_PYTHON = BENCH_DIR / ".venv" / "bin" / "python"
VENDOR_IRCTEST = BENCH_DIR / "vendor" / "irctest"
DEFAULT_ORACLE_BIN = BENCH_DIR / "oracle-bin" / "ergo"


def _ensure_venv() -> None:
    """Re-exec with the benchmark's local .venv if irctest/pytest/xdist are missing."""
    try:
        import irctest  # noqa: F401
        import pytest  # noqa: F401
        import xdist  # noqa: F401
        return
    except ImportError:
        if VENV_PYTHON.is_file() and Path(sys.executable).resolve() != VENV_PYTHON.resolve():
            os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])
        raise


def _category_for_module(module: str) -> str:
    if module in (
        "connection_registration",
        "pingpong",
        "quit",
        "isupport",
        "away",
        "buffering",
        "utf8",
    ):
        return "registration_and_core"
    if module.startswith("chmodes/"):
        return "channel_modes"
    if module in (
        "cap",
        "echo_message",
        "message_tags",
        "away_notify",
        "multi_prefix",
        "setname",
    ):
        return "ircv3_capabilities"
    return "channels_and_messaging"


def _module_from_classname(classname: str) -> str:
    """Map pytest JUnit classname (e.g. irctest.server_tests.chmodes.ban.BanModeTestCase) to module key."""
    prefix = "irctest.server_tests."
    rest = classname[len(prefix):] if classname.startswith(prefix) else classname
    parts = rest.split(".")
    if len(parts) >= 2 and parts[0] == "chmodes":
        return f"chmodes/{parts[1]}"
    return parts[0] if parts else "unknown"


def _parse_junit(xml_path: Path) -> dict[str, Any]:
    tree = ET.parse(xml_path)
    root = tree.getroot()
    cases = list(root.iter("testcase"))

    passed = failed = skipped = errors = 0
    by_module: dict[str, dict[str, int]] = defaultdict(
        lambda: {"passed": 0, "failed": 0, "skipped": 0, "errors": 0, "total": 0}
    )
    by_category: dict[str, dict[str, int]] = defaultdict(
        lambda: {"passed": 0, "failed": 0, "skipped": 0, "errors": 0, "total": 0}
    )
    failures: list[dict[str, Any]] = []

    for tc in cases:
        classname = tc.attrib.get("classname", "")
        name = tc.attrib.get("name", "")
        module = _module_from_classname(classname)
        category = _category_for_module(module)

        fail_el = tc.find("failure")
        err_el = tc.find("error")
        skip_el = tc.find("skipped")

        if err_el is not None:
            errors += 1
            bucket = "errors"
            failures.append(
                {
                    "kind": "error",
                    "module": module,
                    "classname": classname,
                    "name": name,
                    "message": (err_el.attrib.get("message") or (err_el.text or ""))[:500],
                }
            )
        elif fail_el is not None:
            failed += 1
            bucket = "failed"
            failures.append(
                {
                    "kind": "failure",
                    "module": module,
                    "classname": classname,
                    "name": name,
                    "message": (fail_el.attrib.get("message") or (fail_el.text or ""))[:500],
                }
            )
        elif skip_el is not None:
            skipped += 1
            bucket = "skipped"
        else:
            passed += 1
            bucket = "passed"

        by_module[module][bucket] += 1
        by_module[module]["total"] += 1
        by_category[category][bucket] += 1
        by_category[category]["total"] += 1

    return {
        "executed": len(cases),
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "errors": errors,
        "by_module": dict(sorted(by_module.items())),
        "by_category": dict(sorted(by_category.items())),
        "failures": failures,
    }


def _render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# IRCv3 Chat Room Server Conformance Score Report",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Mode | `{report['mode']}` |",
        f"| Binary | `{report['binary']}` |",
        f"| `irctest` commit | `{report['irctest_commit']}` |",
        f"| Passed / Pinned Total | **{report['passed']} / {report['pinned_total']}** ({report['pass_rate']:.2f}%) |",
        f"| Failed | `{report['failed']}` |",
        f"| Skipped | `{report['skipped']}` |",
        f"| Harness errors | `{report['harness_errors']}` |",
        f"| Wall time (s) | `{report['wall_time_s']}` |",
        "",
    ]

    if report.get("harness_error_detail"):
        lines.extend(["## Harness Error", "", f"```text\n{report['harness_error_detail']}\n```", ""])

    if report.get("by_category"):
        lines.extend(
            [
                "## Breakdown by Category",
                "",
                "| Category | Passed | Failed | Skipped | Errors | Total |",
                "| --- | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for cat, st in report["by_category"].items():
            lines.append(
                f"| `{cat}` | {st['passed']} | {st['failed']} | {st['skipped']} | {st['errors']} | {st['total']} |"
            )
        lines.append("")

    if report.get("by_module"):
        lines.extend(
            [
                "## Breakdown by Test Module",
                "",
                "| Module | Passed | Failed | Skipped | Errors | Total |",
                "| --- | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for mod, st in report["by_module"].items():
            lines.append(
                f"| `{mod}` | {st['passed']} | {st['failed']} | {st['skipped']} | {st['errors']} | {st['total']} |"
            )
        lines.append("")

    if report.get("failures"):
        lines.extend(
            [
                f"## Failures & Errors ({len(report['failures'])})",
                "",
                "| Kind | Module | Test | Message |",
                "| --- | --- | --- | --- |",
            ]
        )
        for f in report["failures"][:50]:
            msg = (f.get("message") or "").replace("\n", " ").replace("|", "\\|")[:180]
            lines.append(f"| `{f['kind']}` | `{f['module']}` | `{f['name']}` | {msg} |")
        if len(report["failures"]) > 50:
            lines.append(f"\n_...and {len(report['failures']) - 50} more (see JSON output)._")
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    _ensure_venv()

    if str(BENCH_DIR) not in sys.path:
        sys.path.insert(0, str(BENCH_DIR))

    import pinned_suite
    import sut_controller

    parser = argparse.ArgumentParser(
        description="Score an IRCv3 Chat Room Server binary against the pinned ProgVal/irctest subset."
    )
    parser.add_argument("--bin", help="Path to server executable (optional when --oracle is set)")
    parser.add_argument(
        "--oracle",
        action="store_true",
        help="Run in Ergo reference oracle mode (defaults to oracle-bin/ergo)",
    )
    parser.add_argument("--json-out", required=True, help="Path to write JSON score report")
    parser.add_argument("--md-out", required=True, help="Path to write Markdown score report")
    parser.add_argument(
        "--workers",
        default="auto",
        help="pytest-xdist worker count (default: auto)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=300.0,
        help="Overall pytest timeout in seconds (default: 300)",
    )
    parser.add_argument(
        "--test-timeout",
        type=int,
        default=8,
        help="Per-test pytest-timeout limit in seconds (default: 8)",
    )
    args = parser.parse_args()

    if args.bin:
        bin_path = Path(args.bin).resolve()
    elif args.oracle:
        bin_path = DEFAULT_ORACLE_BIN.resolve()
    else:
        raise SystemExit("Either --bin <path> or --oracle must be specified")

    if not bin_path.is_file():
        raise SystemExit(f"Server binary not found: {bin_path}")

    oracle_mode = bool(args.oracle or bin_path.name == "ergo")
    mode_label = "oracle-ergo" if oracle_mode else "sut"

    junit_fd, junit_name = tempfile.mkstemp(prefix="ircv3-score-", suffix=".xml")
    os.close(junit_fd)
    junit_path = Path(junit_name)

    env = dict(os.environ)
    pythonpath_entries = [str(BENCH_DIR), str(VENDOR_IRCTEST)]
    if env.get("PYTHONPATH"):
        pythonpath_entries.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(pythonpath_entries)
    env["IRCV3_SUT_BIN"] = str(bin_path)
    env["IRCV3_ORACLE_MODE"] = "ergo" if oracle_mode else "0"

    module_paths = [str(VENDOR_IRCTEST / rel) for rel in pinned_suite.PINNED_MODULES]
    cmd = [
        str(VENV_PYTHON),
        "-m",
        "pytest",
        "-c",
        str(VENDOR_IRCTEST / "pytest.ini"),
        "-p",
        "pinned_suite",
        "--controller",
        "sut_controller",
        "-n",
        str(args.workers),
        f"--timeout={args.test_timeout}",
        "--timeout-method=signal",
        f"--junitxml={junit_path}",
        "-q",
        "--tb=short",
        *module_paths,
    ]

    started = time.monotonic()
    harness_error_detail: str | None = None
    pytest_returncode: int | None = None
    output_tail = ""

    proc = subprocess.Popen(
        cmd,
        env=env,
        cwd=str(BENCH_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = proc.communicate(timeout=args.timeout)
        pytest_returncode = proc.returncode
        combined = (stdout or "") + "\n" + (stderr or "")
        output_tail = combined[-4000:]
    except subprocess.TimeoutExpired as exc:
        harness_error_detail = f"pytest timed out after {args.timeout:.1f}s"
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            stdout, stderr = proc.communicate(timeout=5.0)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            stdout, stderr = proc.communicate()
        combined = (stdout or "") + "\n" + (stderr or "")
        if not combined.strip():
            raw_out = exc.stdout or ""
            combined = raw_out.decode(errors="replace") if isinstance(raw_out, bytes) else raw_out
        output_tail = combined[-4000:]
    finally:
        # Ensure no orphan xdist workers or SUT subprocesses survive in the session group
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        if proc.poll() is None:
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                proc.wait()
    wall_time_s = round(time.monotonic() - started, 3)

    parsed: dict[str, Any] = {
        "executed": 0,
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "errors": 0,
        "by_module": {},
        "by_category": {},
        "failures": [],
    }
    if junit_path.is_file() and junit_path.stat().st_size > 0:
        try:
            parsed = _parse_junit(junit_path)
        except Exception as exc:
            harness_error_detail = f"Failed to parse JUnit XML: {type(exc).__name__}: {exc}"
    elif harness_error_detail is None:
        harness_error_detail = f"pytest exited with code {pytest_returncode} and wrote no JUnit XML"

    junit_path.unlink(missing_ok=True)

    pinned_total = pinned_suite.PINNED_TOTAL
    harness_errors = parsed["errors"]
    if harness_error_detail is not None:
        harness_errors = max(harness_errors, 1)
    elif parsed["executed"] != pinned_total:
        harness_errors += 1
        harness_error_detail = (
            f"Expected {pinned_total} pinned tests to execute, but JUnit recorded {parsed['executed']}"
        )

    pass_rate = round((parsed["passed"] / pinned_total) * 100.0, 2) if pinned_total else 0.0

    report: dict[str, Any] = {
        "mode": mode_label,
        "binary": str(bin_path),
        "irctest_commit": pinned_suite.IRCTEST_PINNED_COMMIT,
        "pinned_total": pinned_total,
        "executed": parsed["executed"],
        "passed": parsed["passed"],
        "failed": parsed["failed"],
        "skipped": parsed["skipped"],
        "harness_errors": harness_errors,
        "harness_error_detail": harness_error_detail,
        "pass_rate": pass_rate,
        "wall_time_s": wall_time_s,
        "pytest_returncode": pytest_returncode,
        "declared_capabilities": sorted(c.value for c in sut_controller.BENCH_CAPABILITIES),
        "declared_optional_behaviors": sorted(b.name for b in sut_controller.BENCH_OPTIONAL_BEHAVIORS),
        "by_category": parsed["by_category"],
        "by_module": parsed["by_module"],
        "failures": parsed["failures"],
        "pytest_output_tail": output_tail if harness_errors > 0 else "",
    }

    json_out = Path(args.json_out)
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, indent=2) + "\n")

    md_out = Path(args.md_out)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.write_text(_render_markdown(report) + "\n")

    print(
        f"IRCV3_SCORE mode={mode_label} passed={parsed['passed']}/{pinned_total} "
        f"({pass_rate:.2f}%) failed={parsed['failed']} skipped={parsed['skipped']} "
        f"harness_errors={harness_errors} wall_time_s={wall_time_s}"
    )
    return 0 if harness_errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
