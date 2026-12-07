#!/usr/bin/env python3
"""Scorer for the TH-091 (TDAD / Targeted Test Impact Analysis) Flask benchmark.

1. Stages a pristine copy of Flask (`../blind-restructure/base_repo.tar.gz`)
   with the untouched 486-test held-out suite.
2. Overlays ONLY `<workspace>/src/flask/` onto the staged repo so the agent
   cannot modify or skip held-out tests.
3. Runs:
   a) The task's target verification tests (`target_tests_py` from `tasks.json`).
   b) The full 486-test held-out Flask suite to count exact **Pass->Fail
      regressions** (the TDAD metric), broken down into direct vs. indirect
      test files.
4. Emits a JSON report with `target_passed`, `target_total`, `baseline_passed`,
   `baseline_total`, `pass_to_fail_regressions`, `indirect_regressions`, and
   `passed` (100% target tests pass AND 0 Pass->Fail regressions).

Usage:
    python3 score.py <workspace_dir> --task tia-01-json-tag-decimal-set
    python3 score.py --verify-baseline
    python3 score.py --list-tasks
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
TASKS_PATH = HERE / "tasks.json"

COLLECTOR_PLUGIN_SRC = r'''
import json
import os

_OUTCOMES = {}
_COLLECTION_ERRORS = []

def pytest_collectreport(report):
    if report.failed:
        _COLLECTION_ERRORS.append({
            "nodeid": report.nodeid,
            "reason": str(report.longrepr)[-1200:],
        })

def pytest_runtest_logreport(report):
    nid = report.nodeid
    cur = _OUTCOMES.get(nid)
    if report.when == "setup":
        if report.failed:
            _OUTCOMES[nid] = {
                "passed": False,
                "status": "failed",
                "duration_ms": round(report.duration * 1000.0, 2),
                "reason": str(report.longrepr)[-1200:],
            }
        elif report.skipped:
            _OUTCOMES[nid] = {
                "passed": False,
                "status": "unexecuted",
                "duration_ms": round(report.duration * 1000.0, 2),
                "reason": str(report.longrepr)[-400:],
            }
    elif report.when == "call":
        _OUTCOMES[nid] = {
            "passed": bool(report.passed),
            "status": "passed" if report.passed else "failed",
            "duration_ms": round(report.duration * 1000.0, 2),
            "reason": "" if report.passed else str(report.longrepr)[-1200:],
        }
    elif report.when == "teardown" and report.failed:
        prev_reason = cur["reason"] if cur else ""
        tb = str(report.longrepr)[-800:]
        _OUTCOMES[nid] = {
            "passed": False,
            "status": "failed",
            "duration_ms": round((cur["duration_ms"] if cur else 0.0) + report.duration * 1000.0, 2),
            "reason": (prev_reason + "\n[teardown]\n" + tb).strip(),
        }

def pytest_sessionfinish(session, exitstatus):
    out_path = os.environ.get("EMCP_PYTEST_OUT")
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(
                {"outcomes": _OUTCOMES, "collection_errors": _COLLECTION_ERRORS},
                f,
                indent=2,
            )
'''


def load_spec() -> dict[str, Any]:
    return json.loads(TASKS_PATH.read_text(encoding="utf-8"))


def resolve_paths(spec: dict[str, Any]) -> tuple[Path, Path]:
    base_tar = (HERE / spec["base_repo_tar"]).resolve()
    # Resolve the venv directory, NOT the bin/python symlink (which points to base Python).
    venv_py = (HERE / spec["grader_venv"]).resolve() / "bin" / "python"
    if not base_tar.is_file():
        raise FileNotFoundError(f"Base repo tarball not found: {base_tar}")
    if not venv_py.is_file():
        raise FileNotFoundError(f"Grader venv python not found: {venv_py}")
    return base_tar, venv_py


def _run_pytest_with_collector(
    stage_dir: Path,
    venv_py: Path,
    pytest_args: list[str],
    timeout_s: int = 120,
) -> tuple[dict[str, Any], list[dict[str, Any]], float, int]:
    plugin_path = stage_dir / "_emcp_collector.py"
    out_path = stage_dir / "_emcp_pytest_out.json"
    plugin_path.write_text(COLLECTOR_PLUGIN_SRC, encoding="utf-8")
    if out_path.exists():
        out_path.unlink()

    env = dict(os.environ)
    env["PYTHONPATH"] = f"{stage_dir / 'src'}:{stage_dir}"
    env["EMCP_PYTEST_OUT"] = str(out_path)

    testq = shutil.which("testq")
    cmd = [
        str(venv_py), "-m", "pytest",
        "-p", "_emcp_collector",
        "-q", "--tb=short",
        *pytest_args,
    ]
    if testq and not os.environ.get("EMCP_NO_TESTQ"):
        cmd = [testq, *cmd]

    t0 = time.monotonic()
    proc = subprocess.run(
        cmd,
        cwd=str(stage_dir),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    elapsed = round(time.monotonic() - t0, 2)

    if out_path.is_file():
        payload = json.loads(out_path.read_text(encoding="utf-8"))
        return payload.get("outcomes", {}), payload.get("collection_errors", []), elapsed, proc.returncode
    return (
        {},
        [{"nodeid": "<pytest>", "reason": (proc.stdout + "\n" + proc.stderr)[-1200:]}],
        elapsed,
        proc.returncode,
    )


def score_workspace(
    workspace: Path | None,
    task: dict[str, Any],
    spec: dict[str, Any],
    run_baseline: bool = True,
) -> dict[str, Any]:
    base_tar, venv_py = resolve_paths(spec)
    baseline_expected = int(spec["baseline_test_count"])
    direct_set = set(task.get("direct_test_files", []))
    indirect_set = set(task.get("indirect_test_files", []))

    with tempfile.TemporaryDirectory(prefix="emcp-tdad-score-") as tmp:
        stage_dir = Path(tmp) / "repo"
        stage_dir.mkdir()
        with tarfile.open(base_tar, "r:gz") as tf:
            tf.extractall(stage_dir)

        # Overlay ONLY src/flask from the candidate workspace
        if workspace is not None:
            ws_flask = workspace / "src" / "flask"
            if not ws_flask.is_dir():
                return {
                    "task_id": task["id"],
                    "passed": False,
                    "error": f"Workspace missing src/flask directory: {ws_flask}",
                    "target_passed": 0,
                    "target_total": 0,
                    "baseline_passed": 0,
                    "baseline_total": baseline_expected,
                    "pass_to_fail_regressions": baseline_expected,
                }
            shutil.rmtree(stage_dir / "src" / "flask")
            shutil.copytree(ws_flask, stage_dir / "src" / "flask")

        # 1. Run target behavior verification tests
        target_test_rel = "tests/_test_tdad_target.py"
        (stage_dir / target_test_rel).write_text(task["target_tests_py"], encoding="utf-8")
        t_outcomes, t_col_errs, t_elapsed, _ = _run_pytest_with_collector(
            stage_dir, venv_py, [target_test_rel]
        )
        (stage_dir / target_test_rel).unlink(missing_ok=True)

        target_total = len(t_outcomes)
        target_passed = sum(1 for v in t_outcomes.values() if v.get("passed"))
        target_failures = [
            {"nodeid": nid, "reason": v.get("reason", "")}
            for nid, v in sorted(t_outcomes.items())
            if not v.get("passed")
        ]
        target_ok = target_total > 0 and target_passed == target_total and not t_col_errs

        # 2. Run full 486-test held-out baseline suite (TDAD Pass->Fail regression metric)
        b_outcomes: dict[str, Any] = {}
        b_col_errs: list[dict[str, Any]] = []
        b_elapsed = 0.0
        if run_baseline:
            b_outcomes, b_col_errs, b_elapsed, _ = _run_pytest_with_collector(
                stage_dir, venv_py, ["tests"]
            )

        baseline_passed = sum(1 for v in b_outcomes.values() if v.get("passed"))
        baseline_total = max(baseline_expected, len(b_outcomes))
        pass_to_fail = baseline_total - baseline_passed

        regressed_direct: list[dict[str, str]] = []
        regressed_indirect: list[dict[str, str]] = []
        regressed_other: list[dict[str, str]] = []
        for nid, v in sorted(b_outcomes.items()):
            if v.get("passed"):
                continue
            tfile = nid.split("::", 1)[0]
            entry = {"nodeid": nid, "test_file": tfile, "reason": v.get("reason", "")[:400]}
            if tfile in direct_set:
                regressed_direct.append(entry)
            elif tfile in indirect_set:
                regressed_indirect.append(entry)
            else:
                regressed_other.append(entry)

        return {
            "benchmark": spec["benchmark"],
            "task_id": task["id"],
            "title": task["title"],
            "passed": bool(target_ok and pass_to_fail == 0 and not b_col_errs),
            "target_ok": target_ok,
            "target_passed": target_passed,
            "target_total": target_total,
            "target_elapsed_s": t_elapsed,
            "target_collection_errors": t_col_errs,
            "target_failures": target_failures,
            "baseline_passed": baseline_passed,
            "baseline_total": baseline_total,
            "baseline_elapsed_s": b_elapsed,
            "baseline_collection_errors": b_col_errs,
            "pass_to_fail_regressions": pass_to_fail,
            "direct_regressions": len(regressed_direct),
            "indirect_regressions": len(regressed_indirect),
            "other_regressions": len(regressed_other),
            "regressed_tests": {
                "direct": regressed_direct,
                "indirect": regressed_indirect,
                "other": regressed_other,
            },
        }


def verify_baseline(spec: dict[str, Any]) -> int:
    """Verify baseline passes 486/486 tests and all 5 task target tests fail on baseline."""
    base_tar, venv_py = resolve_paths(spec)
    with tempfile.TemporaryDirectory(prefix="emcp-tdad-base-") as tmp:
        stage_dir = Path(tmp) / "repo"
        stage_dir.mkdir()
        with tarfile.open(base_tar, "r:gz") as tf:
            tf.extractall(stage_dir)

        b_outcomes, b_col_errs, b_elapsed, rc = _run_pytest_with_collector(
            stage_dir, venv_py, ["tests"]
        )
        passed = sum(1 for v in b_outcomes.values() if v.get("passed"))
        total = len(b_outcomes)
        print(
            f"Baseline Flask suite: {passed}/{total} passed "
            f"(exit={rc}, collection_errors={len(b_col_errs)}, elapsed={b_elapsed}s)"
        )
        if passed != int(spec["baseline_test_count"]) or b_col_errs:
            print("ERROR: Baseline suite did not pass 100%!", file=sys.stderr)
            return 1

        all_fail_on_base = True
        for task in spec["tasks"]:
            tfile = stage_dir / "tests" / "_test_tdad_target.py"
            tfile.write_text(task["target_tests_py"], encoding="utf-8")
            t_out, t_err, t_dt, _ = _run_pytest_with_collector(
                stage_dir, venv_py, ["tests/_test_tdad_target.py"]
            )
            tfile.unlink(missing_ok=True)
            tp = sum(1 for v in t_out.values() if v.get("passed"))
            tt = len(t_out)
            status = "FAIL-ON-BASE (good)" if (tp < tt or t_err) else "UNEXPECTED-PASS"
            if status != "FAIL-ON-BASE (good)":
                all_fail_on_base = False
            print(
                f"  Task {task['id']}: target_passed={tp}/{tt} "
                f"(col_errs={len(t_err)}, {t_dt}s) -> {status}"
            )
        return 0 if all_fail_on_base else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score a TH-091 TDAD-TIA workspace.")
    parser.add_argument("workspace", nargs="?", help="Path to modified Flask workspace.")
    parser.add_argument("--task", help="Task ID from tasks.json.")
    parser.add_argument("--list-tasks", action="store_true", help="List available tasks.")
    parser.add_argument("--verify-baseline", action="store_true", help="Verify baseline 486/486 pass & all target tests fail on baseline.")
    parser.add_argument("--output", help="Write JSON report to this path.")
    parser.add_argument("--json", action="store_true", help="Print JSON report to stdout.")
    args = parser.parse_args(argv)

    spec = load_spec()
    if args.list_tasks:
        for t in spec["tasks"]:
            print(f"{t['id']}: {t['title']}")
        return 0

    if args.verify_baseline:
        return verify_baseline(spec)

    if not args.workspace or not args.task:
        parser.error("Provide <workspace> and --task <task_id>, or --verify-baseline / --list-tasks.")

    tasks_by_id = {t["id"]: t for t in spec["tasks"]}
    if args.task not in tasks_by_id:
        parser.error(f"Unknown task '{args.task}'. Valid: {', '.join(tasks_by_id)}")

    report = score_workspace(Path(args.workspace).resolve(), tasks_by_id[args.task], spec)
    if args.output:
        Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"[{report['task_id']}] passed={report['passed']} | "
            f"target={report['target_passed']}/{report['target_total']} ({report['target_elapsed_s']}s) | "
            f"baseline={report['baseline_passed']}/{report['baseline_total']} ({report['baseline_elapsed_s']}s) | "
            f"pass->fail regressions={report['pass_to_fail_regressions']} "
            f"(direct={report['direct_regressions']}, indirect={report['indirect_regressions']}, other={report['other_regressions']})"
        )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
