#!/usr/bin/env python3
"""Black-box scorer for BITEMP-POLICY benchmark."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from oracle import BitempEngine, validate_explain_proof  # noqa: E402


def _strict_json_eq(a: Any, b: Any) -> bool:
    return json.dumps(a, sort_keys=True, separators=(",", ":")) == json.dumps(
        b, sort_keys=True, separators=(",", ":")
    )


def _cmd_for_bin(bin_path: Path) -> list[str]:
    if bin_path.suffix == ".py":
        return [sys.executable, "-S", str(bin_path)]
    return [str(bin_path)]


def _run_case(case: dict[str, Any], cmd: list[str], timeout: float) -> dict[str, Any]:
    cid = case["id"]
    tier = case["tier"]
    commands = case["commands"]
    expected = case["expected"]

    lines_in = [
        c if isinstance(c, str) else json.dumps(c, separators=(",", ":"))
        for c in commands
    ]
    payload = "\n".join(lines_in) + "\n"

    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            input=payload,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {
            "id": cid,
            "tier": tier,
            "passed": False,
            "elapsed_ms": round((time.monotonic() - t0) * 1000, 2),
            "reason": f"timeout after {timeout:.2f}s",
        }
    except OSError as exc:
        return {
            "id": cid,
            "tier": tier,
            "passed": False,
            "elapsed_ms": round((time.monotonic() - t0) * 1000, 2),
            "reason": f"exec error: {exc}",
        }

    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
    if proc.returncode != 0:
        stderr_snip = (proc.stderr or "").strip()[:200]
        return {
            "id": cid,
            "tier": tier,
            "passed": False,
            "elapsed_ms": elapsed_ms,
            "reason": f"non-zero exit code {proc.returncode}: {stderr_snip}",
        }

    raw_lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if len(raw_lines) != len(expected):
        return {
            "id": cid,
            "tier": tier,
            "passed": False,
            "elapsed_ms": elapsed_ms,
            "reason": f"response line count mismatch: got {len(raw_lines)}, expected {len(expected)}",
        }

    has_explain = any(
        isinstance(c, dict) and c.get("op") == "EXPLAIN" for c in commands
    )
    engine: BitempEngine | None = BitempEngine() if has_explain else None

    for idx, (raw, req, exp) in enumerate(zip(raw_lines, commands, expected)):
        try:
            actual = json.loads(raw)
        except json.JSONDecodeError as exc:
            return {
                "id": cid,
                "tier": tier,
                "passed": False,
                "elapsed_ms": elapsed_ms,
                "reason": f"cmd[{idx}] invalid JSON output: {exc}",
            }

        if engine is not None:
            if isinstance(req, dict) and req.get("op") != "EXPLAIN":
                engine.handle(req)

        if exp.get("ok") is False:
            if not isinstance(actual, dict) or actual.get("ok") is not False:
                return {
                    "id": cid,
                    "tier": tier,
                    "passed": False,
                    "elapsed_ms": elapsed_ms,
                    "reason": f"cmd[{idx}] expected error {exp.get('error')!r}, got {actual!r}",
                }
            if actual.get("error") != exp.get("error"):
                return {
                    "id": cid,
                    "tier": tier,
                    "passed": False,
                    "elapsed_ms": elapsed_ms,
                    "reason": f"cmd[{idx}] error code mismatch: got {actual.get('error')!r}, expected {exp.get('error')!r}",
                }
        elif isinstance(req, dict) and req.get("op") == "EXPLAIN":
            assert engine is not None
            ok, msg = validate_explain_proof(engine, req, actual)
            if not ok:
                return {
                    "id": cid,
                    "tier": tier,
                    "passed": False,
                    "elapsed_ms": elapsed_ms,
                    "reason": f"cmd[{idx}] EXPLAIN proof invalid: {msg}",
                }
        else:
            if not _strict_json_eq(actual, exp):
                return {
                    "id": cid,
                    "tier": tier,
                    "passed": False,
                    "elapsed_ms": elapsed_ms,
                    "reason": f"cmd[{idx}] mismatch: got {actual!r}, expected {exp!r}",
                }

    return {
        "id": cid,
        "tier": tier,
        "passed": True,
        "elapsed_ms": elapsed_ms,
        "reason": "",
    }


def _render_md(report: dict[str, Any]) -> str:
    lines = [
        "# BITEMP-POLICY Score Report",
        "",
        f"- **Binary:** `{report['bin']}`",
        f"- **Score:** **{report['passed']}/{report['total']} ({report['pct']:.1f}%)**",
        f"- **Runtime:** `{report['runtime_s']:.2f}s`",
        "",
        "| Tier | Passed | Total | Pass Rate |",
        "| --- | ---: | ---: | ---: |",
    ]
    for tier, st in report["tiers"].items():
        pct = (100.0 * st["passed"] / st["total"]) if st["total"] else 0.0
        lines.append(f"| {tier} | {st['passed']} | {st['total']} | {pct:.1f}% |")

    failures = [r for r in report["results"] if not r["passed"]]
    if failures:
        lines.extend(["", "## Sample Failures (up to 20)", ""])
        lines.append("| Case | Tier | Reason |")
        lines.append("| --- | --- | --- |")
        for f in failures[:20]:
            reason = f["reason"].replace("|", "\\|").replace("\n", " ")[:180]
            lines.append(f"| {f['id']} | {f['tier']} | `{reason}` |")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Score a BITEMP-POLICY candidate binary.")
    ap.add_argument("--bin", required=True, help="Path to candidate executable or oracle.py")
    ap.add_argument("--suite", default=str(HERE / "suite.json"), help="Path to suite.json")
    ap.add_argument("--json-out", default=None, help="Optional path to write JSON report")
    ap.add_argument("--md-out", default=None, help="Optional path to write Markdown report")
    ap.add_argument("--timeout", type=float, default=5.0, help="Per-test timeout in seconds")
    ap.add_argument(
        "--workers",
        type=int,
        default=min(12, os.cpu_count() or 4),
        help="Parallel worker threads",
    )
    args = ap.parse_args()

    bin_path = Path(args.bin)
    if not bin_path.exists():
        print(f"ERROR: binary not found: {bin_path}", file=sys.stderr)
        return 2

    suite_data = json.loads(Path(args.suite).read_text())
    cases = suite_data["cases"]
    cmd = _cmd_for_bin(bin_path)

    t0 = time.monotonic()
    results: list[dict[str, Any]] = [None] * len(cases)  # type: ignore[list-item]
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {
            pool.submit(_run_case, case, cmd, args.timeout): idx
            for idx, case in enumerate(cases)
        }
        for fut in concurrent.futures.as_completed(futs):
            idx = futs[fut]
            results[idx] = fut.result()
    runtime_s = time.monotonic() - t0

    tiers_order = ["T1", "T2", "T3", "T4", "T5", "T6"]
    tiers: dict[str, dict[str, int]] = {t: {"passed": 0, "total": 0} for t in tiers_order}
    for r in results:
        t = r["tier"]
        tiers.setdefault(t, {"passed": 0, "total": 0})
        tiers[t]["total"] += 1
        if r["passed"]:
            tiers[t]["passed"] += 1

    passed = sum(1 for r in results if r["passed"])
    total = len(results)
    pct = (100.0 * passed / total) if total else 0.0

    report = {
        "benchmark": "bitemp-policy",
        "bin": str(bin_path),
        "passed": passed,
        "total": total,
        "pct": round(pct, 2),
        "runtime_s": round(runtime_s, 3),
        "tiers": tiers,
        "results": results,
    }

    if args.json_out:
        out_p = Path(args.json_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2) + "\n")

    if args.md_out:
        md_p = Path(args.md_out)
        md_p.parent.mkdir(parents=True, exist_ok=True)
        md_p.write_text(_render_md(report))

    tier_str = ",".join(f"{t}:{st['passed']}/{st['total']}" for t, st in tiers.items() if st["total"] > 0)
    print(f"BITEMP_SCORE passed={passed}/{total} ({pct:.1f}%) runtime={runtime_s:.2f}s tiers={tier_str}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
