#!/usr/bin/env python3
"""Prometheus PromQL + TSDB Compliance Benchmark Scoring Runner.

Runs the official CNCF `prometheus/compliance` (`promql`) suite against either a
candidate Rust `promql-server` binary (`--bin <path>`) or the official pinned
Prometheus Oracle binary (`--oracle`).

Uses a thin Go test binary (`bin/promql-compliance.test`, built from `harness/`)
that drives `prometheus/compliance/promql.RunTests` with fast in-process scrape
replay (`15ms` interval, 70-min synthetic dataset) and compares all classic
PromQL queries against the reference Prometheus instance.

Usage:
    python3 score.py --bin /path/to/promql-server --json-out out.json --md-out out.md
    python3 score.py --oracle --json-out results/oracle-prometheus.json --md-out results/oracle-prometheus.md
"""
from __future__ import annotations

import argparse
import datetime
import io
import json
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path
from typing import Any

PROMQL_DIR = Path(__file__).resolve().parent
HARNESS_DIR = PROMQL_DIR / "harness"
DEFAULT_HARNESS_BIN = PROMQL_DIR / "bin" / "promql-compliance.test"
DEFAULT_ORACLE_BIN = PROMQL_DIR / "oracle-bin" / "prometheus"

PINNED_COMPLIANCE_REPO = "github.com/prometheus/compliance"
PINNED_COMPLIANCE_COMMIT = "6ae8d35df52ce697425370259f2dedc7e6b27828"
PINNED_PROMETHEUS_VERSION = "3.13.5"
PINNED_TOTAL = 739

CATEGORY_ORDER = (
    "Scalar Literals",
    "Vector Selectors & Staleness",
    "@ Modifier",
    "Aggregation Operators",
    "Binary & Unary Operators",
    "Over-Time Aggregations",
    "Rate, Counter & Linear Functions",
    "Histograms",
    "Math & Clamp Functions",
    "Label & Date/Time Functions",
    "Subqueries",
    "Other",
)


def classify_query(query: str) -> str:
    """Classify a PromQL query into a human-readable category for reporting."""
    q = query.strip()
    # @ modifier queries (instant/range selectors or subqueries with @ start()/@ end()/@ <ts>)
    if " @ " in q:
        return "@ Modifier"
    # Subqueries have [<range>:<step>]
    if re.search(r"\[[^\]]+:[^\]]*\]", q):
        return "Subqueries"
    # Histograms
    if "histogram_quantile(" in q or "histogram_" in q:
        return "Histograms"
    # Scalar literals
    if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|0[xX][0-9a-fA-F]+|[+-]?Inf|NaN", q):
        return "Scalar Literals"
    # Over-time aggregations
    if re.search(r"\b(?:sum|avg|min|max|count|stddev|stdvar|quantile|absent|last|present)_over_time\s*\(", q):
        return "Over-Time Aggregations"
    # Rate / counter / linear / smoothing range functions
    if re.search(
        r"\b(?:rate|irate|increase|delta|idelta|changes|resets|deriv|predict_linear|double_exponential_smoothing)\s*\(",
        q,
    ):
        return "Rate, Counter & Linear Functions"
    # Math, trig & clamp functions
    if re.search(
        r"\b(?:abs|ceil|floor|exp|sqrt|ln|log2|log10|round|clamp|clamp_min|clamp_max|sgn|deg|rad|pi|sin|cos|tan|asin|acos|atan|sinh|cosh|tanh|asinh|acosh|atanh)\s*\(",
        q,
    ):
        return "Math & Clamp Functions"
    # Label, sort, date, time, vector, scalar, absent functions (except binops involving time())
    if re.search(
        r"^(?:label_replace|label_join|sort|sort_desc|sort_by_label|sort_by_label_desc|timestamp|day_of_month|day_of_week|days_in_month|hour|minute|month|year|vector|scalar|absent)\s*\(",
        q,
    ) or q == "time()":
        return "Label & Date/Time Functions"
    # Binary & unary operators (including binops with time(), atan2, or sum(...) / on(...))
    if (
        re.search(r"\s(?:[+\-*/%^]|==|!=|<=|>=|<|>|and|or|unless|atan2)\s", q)
        or q.startswith("-")
        or " on(" in q
        or " ignoring(" in q
        or " group_left" in q
        or " group_right" in q
        or " bool " in q
    ):
        return "Binary & Unary Operators"
    # Aggregation operators
    if re.match(
        r"^(?:sum|avg|min|max|count|stddev|stdvar|topk|bottomk|quantile|count_values|group)\b",
        q,
    ):
        return "Aggregation Operators"
    # Vector selectors & staleness
    if (
        q.startswith("{")
        or re.match(r"^[a-zA-Z_:][a-zA-Z0-9_:]*(\{.*\})?(\s+offset\s+-?\S+)?$", q)
    ):
        return "Vector Selectors & Staleness"
    return "Other"


def ensure_prometheus_binary(prom_bin: Path) -> Path:
    """Ensure the pinned official Prometheus binary exists, downloading if absent."""
    if prom_bin.is_file() and os.access(prom_bin, os.X_OK):
        return prom_bin

    sys_os = platform.system().lower()
    machine = platform.machine().lower()
    arch_map = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
    arch = arch_map.get(machine, machine)
    ver = PINNED_PROMETHEUS_VERSION
    tar_name = f"prometheus-{ver}.{sys_os}-{arch}"
    url = f"https://github.com/prometheus/prometheus/releases/download/v{ver}/{tar_name}.tar.gz"

    prom_bin.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = prom_bin.with_suffix(".tmp")
    with urllib.request.urlopen(url, timeout=120) as resp:
        data = resp.read()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        member = tf.getmember(f"{tar_name}/prometheus")
        extracted = tf.extractfile(member)
        if extracted is None:
            raise RuntimeError(f"failed to extract prometheus binary from {url}")
        tmp_path.write_bytes(extracted.read())
    tmp_path.chmod(tmp_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    tmp_path.replace(prom_bin)
    return prom_bin


def ensure_harness_binary(harness_bin: Path) -> Path:
    """Ensure the compiled Go compliance harness binary exists and is up to date."""
    source_files = (
        HARNESS_DIR / "compliance_test.go",
        HARNESS_DIR / "extended_queries.yml",
        HARNESS_DIR / "go.mod",
    )
    if harness_bin.is_file() and os.access(harness_bin, os.X_OK):
        bin_mtime = harness_bin.stat().st_mtime
        if all(not src.is_file() or src.stat().st_mtime <= bin_mtime for src in source_files):
            return harness_bin
    harness_bin.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["go", "test", "-c", "-o", str(harness_bin), "."],
        cwd=str(HARNESS_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"failed to compile Go compliance harness (rc={proc.returncode}):\n"
            f"{proc.stdout}\n{proc.stderr}"
        )
    harness_bin.chmod(harness_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return harness_bin


def get_prometheus_version(prom_bin: Path) -> str:
    """Return the first line of `prometheus --version`."""
    try:
        proc = subprocess.run(
            [str(prom_bin), "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=10,
            check=False,
        )
        for line in proc.stdout.splitlines():
            if line.strip():
                return line.strip()
    except Exception:  # noqa: BLE001
        pass
    return f"prometheus {PINNED_PROMETHEUS_VERSION}"


def parse_go_test_verbose(output: str) -> dict[str, Any]:
    """Parse `go test -v` output from TestPromQLCompliance into structured results."""
    descriptions: dict[str, str] = {}
    attr_re = re.compile(r"^=== ATTR\s+(\S+)\s+description\s+(.*)$")
    result_re = re.compile(r"^\s*--- (PASS|FAIL|SKIP):\s+(TestPromQLCompliance/[^/\s]+/(\S+))\s+\(([0-9.]+)s\)\s*$")

    lines = output.splitlines()
    for line in lines:
        m = attr_re.match(line)
        if m:
            descriptions[m.group(1)] = m.group(2)

    cases: list[dict[str, Any]] = []
    setup_errors: list[str] = []
    by_category: dict[str, dict[str, int]] = {
        cat: {"passed": 0, "failed": 0, "skipped": 0, "executed": 0, "total": 0}
        for cat in CATEGORY_ORDER
    }

    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        m = result_re.match(line)
        if not m:
            i += 1
            continue

        raw_status, full_name, sub_name, dur_str = m.group(1), m.group(2), m.group(3), m.group(4)
        status = {"PASS": "passed", "FAIL": "failed", "SKIP": "skipped"}[raw_status]
        duration_s = float(dur_str)

        # Collect indented detail lines immediately following this subtest result line.
        lead_spaces = len(line) - len(line.lstrip(" "))
        detail_lines: list[str] = []
        j = i + 1
        while j < n:
            nxt = lines[j]
            if not nxt.strip():
                detail_lines.append("")
                j += 1
                continue
            nxt_spaces = len(nxt) - len(nxt.lstrip(" "))
            if nxt_spaces > lead_spaces and not nxt.lstrip().startswith("--- "):
                detail_lines.append(nxt.strip())
                j += 1
            else:
                break
        i = j

        message = "\n".join(detail_lines).strip()

        if sub_name == "_setup":
            if status != "passed":
                setup_errors.append(message or f"_setup {status}")
            continue

        query = descriptions.get(full_name, sub_name.replace("_", " "))
        category = classify_query(query)
        bucket = by_category[category]
        bucket["total"] += 1
        if status == "passed":
            bucket["passed"] += 1
            bucket["executed"] += 1
        elif status == "failed":
            bucket["failed"] += 1
            bucket["executed"] += 1
        elif status == "skipped":
            bucket["skipped"] += 1

        entry: dict[str, Any] = {
            "query": query,
            "test_name": full_name,
            "category": category,
            "status": status,
            "duration_s": round(duration_s, 4),
        }
        if message:
            entry["message"] = message[:1500]
        cases.append(entry)

    # Drop unused categories
    by_category = {k: v for k, v in by_category.items() if v["total"] > 0}

    total = len(cases)
    passed = sum(1 for c in cases if c["status"] == "passed")
    failed = sum(1 for c in cases if c["status"] == "failed")
    skipped = sum(1 for c in cases if c["status"] == "skipped")
    executed = passed + failed
    pass_rate = round((passed / PINNED_TOTAL) * 100.0, 2) if PINNED_TOTAL > 0 else 0.0

    return {
        "pinned_total": PINNED_TOTAL,
        "total": total,
        "executed": executed,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "pass_rate_pct": pass_rate,
        "by_category": by_category,
        "setup_errors": setup_errors,
        "failures": [c for c in cases if c["status"] == "failed"],
        "cases": cases,
    }


def render_markdown(report: dict[str, Any]) -> str:
    """Render a GFM Markdown summary report from a scoring result dict."""
    summary = report.get("summary") or {}
    pinned_total = summary.get("pinned_total", PINNED_TOTAL)
    passed = summary.get("passed", 0)
    executed = summary.get("executed", 0)
    failed = summary.get("failed", 0)
    skipped = summary.get("skipped", 0)
    pass_rate = summary.get("pass_rate_pct", 0.0)
    harness_errors = report.get("harness_errors", [])

    lines = [
        "# Prometheus PromQL + TSDB Compliance Report",
        "",
        f"- **Target:** `{report['target']}`",
        f"- **Mode:** `{'oracle' if report['oracle'] else 'candidate'}`",
        f"- **Reference Prometheus:** `{report['reference_prometheus_version']}`",
        f"- **Compliance Suite:** `{report['compliance_repo']}` (`{report['compliance_commit'][:12]}`, classic PromQL)",
        f"- **Timestamp (UTC):** `{report['timestamp_utc']}`",
        f"- **Duration:** `{report['duration_s']}s`",
        f"- **Score:** **{passed}/{pinned_total}** passed ({pass_rate:.2f}%), {failed} failed, {skipped} skipped (executed={executed})",
        f"- **Harness Errors:** `{len(harness_errors)}`",
        "",
        "## Category Breakdown",
        "",
        "| Category | Passed | Failed | Skipped | Executed | Pass Rate |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    by_cat = summary.get("by_category") or {}
    for cat, stats in by_cat.items():
        cat_exec = stats.get("executed", 0)
        cat_pass = stats.get("passed", 0)
        cat_rate = f"{(cat_pass / cat_exec) * 100.0:.1f}%" if cat_exec > 0 else "n/a"
        lines.append(
            f"| {cat} | {cat_pass} | {stats.get('failed', 0)} | {stats.get('skipped', 0)} "
            f"| {cat_exec} | {cat_rate} |"
        )

    if harness_errors:
        lines.extend(["", "## Harness Errors", ""])
        for err in harness_errors:
            lines.append(f"- {err}")

    failures = summary.get("failures") or []
    if failures:
        lines.extend(["", "## Failed Queries", ""])
        for fail in failures[:50]:
            msg = (fail.get("message") or "").splitlines()[0] if fail.get("message") else ""
            lines.append(f"- **[{fail['category']}]** `{fail['query']}`: {msg}")

    lines.append("")
    return "\n".join(lines)


def _terminate_process_group(proc: subprocess.Popen[bytes]) -> None:
    """Cleanly terminate a subprocess and its entire process group."""
    if proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except ProcessLookupError:
        return
    except Exception:  # noqa: BLE001
        proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except ProcessLookupError:
            return
        except Exception:  # noqa: BLE001
            proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def run_score(
    *,
    binary: Path | None,
    oracle: bool,
    prometheus_bin: Path = DEFAULT_ORACLE_BIN,
    harness_bin: Path = DEFAULT_HARNESS_BIN,
    scrape_interval_ms: int = 15,
    suite_timeout_s: float = 120.0,
) -> dict[str, Any]:
    """Execute the PromQL compliance harness and return a structured report."""
    if not oracle:
        if binary is None:
            raise ValueError("must pass either --bin <path> or --oracle")
        if not binary.is_file():
            raise FileNotFoundError(f"Candidate binary not found: {binary}")

    started = time.monotonic()
    ts_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
    harness_errors: list[str] = []

    prom_bin = ensure_prometheus_binary(prometheus_bin)
    prom_version = get_prometheus_version(prom_bin)
    h_bin = ensure_harness_binary(harness_bin)

    cmd = [
        str(h_bin),
        "-test.v",
        "-test.run",
        "^TestPromQLCompliance$",
        "-prometheus-bin",
        str(prom_bin),
        "-scrape-interval-ms",
        str(scrape_interval_ms),
    ]
    if oracle:
        cmd.append("-oracle")
    else:
        assert binary is not None
        cmd.extend(["-bin", str(binary)])

    rc: int | None = None
    stdout_text = ""
    stderr_text = ""
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        stdout_b, stderr_b = proc.communicate(timeout=suite_timeout_s)
        rc = proc.returncode
        stdout_text = (stdout_b or b"").decode("utf-8", errors="replace")
        stderr_text = (stderr_b or b"").decode("utf-8", errors="replace")
    except subprocess.TimeoutExpired as exc:
        harness_errors.append(f"compliance harness timed out after {suite_timeout_s}s")
        _terminate_process_group(proc)
        try:
            rem_out, rem_err = proc.communicate(timeout=5)
        except Exception:  # noqa: BLE001
            rem_out, rem_err = b"", b""
        raw_out = (exc.stdout or b"") + (rem_out or b"")
        raw_err = (exc.stderr or b"") + (rem_err or b"")
        stdout_text = raw_out.decode("utf-8", errors="replace")
        stderr_text = raw_err.decode("utf-8", errors="replace")
    finally:
        _terminate_process_group(proc)

    summary = parse_go_test_verbose(stdout_text)
    for setup_err in summary.get("setup_errors") or []:
        harness_errors.append(f"setup failed: {setup_err}")

    if summary["total"] == 0:
        harness_errors.append(f"harness produced 0 test cases (rc={rc})")
    elif summary["total"] != PINNED_TOTAL:
        harness_errors.append(
            f"harness produced {summary['total']} test cases, expected PINNED_TOTAL={PINNED_TOTAL} (rc={rc})"
        )

    # Check if reference API failed inside any test (comparer.go returns error, logged as "comparison failed:")
    for fail in summary.get("failures") or []:
        if "comparison failed:" in (fail.get("message") or ""):
            harness_errors.append(f"reference comparison error on `{fail['query']}`: {fail['message'][:300]}")

    duration_s = round(time.monotonic() - started, 2)
    return {
        "benchmark": "prometheus-promql-tsdb",
        "compliance_repo": PINNED_COMPLIANCE_REPO,
        "compliance_commit": PINNED_COMPLIANCE_COMMIT,
        "reference_prometheus_version": prom_version,
        "timestamp_utc": ts_utc,
        "oracle": oracle,
        "target": str(prom_bin) if oracle else str(binary),
        "harness_bin": str(h_bin),
        "scrape_interval_ms": scrape_interval_ms,
        "duration_s": duration_s,
        "harness_returncode": rc,
        "harness_errors": harness_errors,
        "summary": summary,
        "harness_stderr_tail": stderr_text[-2000:],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the official CNCF PromQL compliance suite against a binary or Prometheus Oracle."
    )
    parser.add_argument("--bin", dest="binary", default=None, help="Path to candidate promql-server binary")
    parser.add_argument("--oracle", action="store_true", help="Run against the official pinned Prometheus Oracle binary")
    parser.add_argument("--json-out", default=None, help="Path to write structured JSON report")
    parser.add_argument("--md-out", default=None, help="Path to write Markdown summary report")
    parser.add_argument(
        "--prometheus-bin",
        default=str(DEFAULT_ORACLE_BIN),
        help=f"Path to official Prometheus reference/oracle binary (default: {DEFAULT_ORACLE_BIN})",
    )
    parser.add_argument(
        "--harness-bin",
        default=str(DEFAULT_HARNESS_BIN),
        help=f"Path to compiled Go harness binary (default: {DEFAULT_HARNESS_BIN})",
    )
    parser.add_argument("--scrape-interval-ms", type=int, default=15, help="Scrape interval in ms for fast replay")
    parser.add_argument("--timeout", type=float, default=120.0, help="Timeout in seconds for compliance suite")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any compliance test fails")
    args = parser.parse_args(argv)

    if not args.oracle and not args.binary:
        parser.error("must specify either --bin <path> or --oracle")

    report = run_score(
        binary=Path(args.binary).resolve() if args.binary else None,
        oracle=args.oracle,
        prometheus_bin=Path(args.prometheus_bin).resolve(),
        harness_bin=Path(args.harness_bin).resolve(),
        scrape_interval_ms=args.scrape_interval_ms,
        suite_timeout_s=args.timeout,
    )

    if args.json_out:
        out_p = Path(args.json_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    md = render_markdown(report)
    if args.md_out:
        md_p = Path(args.md_out)
        md_p.parent.mkdir(parents=True, exist_ok=True)
        md_p.write_text(md, encoding="utf-8")

    s = report["summary"]
    print(
        f"PromQL Compliance ({'oracle' if args.oracle else 'candidate'}): "
        f"{s['passed']}/{s['pinned_total']} passed ({s['pass_rate_pct']:.2f}%), "
        f"{s['failed']} failed, {s['skipped']} skipped, "
        f"{len(report['harness_errors'])} harness_errors in {report['duration_s']}s"
    )
    if report["harness_errors"]:
        for err in report["harness_errors"]:
            print(f"HARNESS ERROR: {err}", file=sys.stderr)
        return 2
    if args.strict and (s["failed"] > 0 or s["executed"] == 0):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
