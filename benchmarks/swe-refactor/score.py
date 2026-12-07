#!/usr/bin/env python3
"""Scorer for the SWE-Refactor compound multi-file refactoring pilot (5 Java tasks).

For a given task in `manifest.json` and a candidate `--workspace`:
1. Stages a pristine checkout of the task's `base_commit` from `--repos-dir/<project>`
   and overlays ONLY `src/main/` from `<workspace>` so held-out `src/test/` and `pom.xml`
   cannot be modified or weakened.
2. Verifies structural refactoring completion via RefactoringMiner 3.0.10 (`-spr`)
   comparing pristine `base_commit` origin/target files against `<workspace>` origin/target
   files, plus lightweight source-level sanity checks.
3. Compiles and executes the task's JUnit test suite with Maven Surefire, parsing
   individual `<testcase>` outcomes from `target/surefire-reports/TEST-*.xml`.
4. Emits a JSON report compatible with `emcp_outcomes.sqlite` / Jeffreys surprisal scoring:
   - `task_passed` requires BOTH `behavioral_preserved` (compiled, 0 regressions, >= baseline
     passed) AND `refactoring_verified` (RefactoringMiner `-spr` returns `true`).
   - `passed` and `results[*].passed` are gated by `refactoring_verified` so a no-op
     cannot score full credit; `behavioral_passed` always records raw JUnit passes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DEFAULT_MANIFEST = HERE / "manifest.json"
DEFAULT_RM_BIN = os.environ.get(
    "REFACTORING_MINER_BIN",
    "/tmp/emcp-swe-refactor/SWE-Refactor/code/data/tools/RefactoringMiner-3.0.10/bin/RefactoringMiner",
)
DEFAULT_REPOS_DIR = os.environ.get(
    "SWE_REFACTOR_REPOS_DIR",
    "/tmp/emcp-swe-refactor/repos",
)


def load_manifest(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def git_show(repo_dir: Path, rev: str, rel_path: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo_dir), "show", f"{rev}:{rel_path}"],
        text=True,
    )


def run_refactoring_miner(
    rm_bin: Path,
    origin_rel: str,
    target_rel: str,
    origin_before_src: str,
    origin_after_src: str,
    target_before_src: str,
    target_after_src: str,
    refactoring_type: str,
    timeout: int = 120,
) -> dict[str, Any]:
    """Run RefactoringMiner `-spr` on the before/after origin+target Java file pairs."""
    if not rm_bin.is_file():
        return {
            "available": False,
            "verified": False,
            "raw_output": "",
            "error": f"RefactoringMiner binary not found at {rm_bin}",
            "elapsed_ms": 0.0,
        }

    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="emcp-rm-") as td:
        root = Path(td)
        ob = root / origin_rel
        ob.parent.mkdir(parents=True, exist_ok=True)
        ob.write_text(origin_before_src, encoding="utf-8")

        tb = root / target_rel
        tb.parent.mkdir(parents=True, exist_ok=True)
        tb.write_text(target_before_src, encoding="utf-8")

        oa = root / "origin_after.java"
        oa.write_text(origin_after_src, encoding="utf-8")

        ta = root / "target_after.java"
        ta.write_text(target_after_src, encoding="utf-8")

        try:
            proc = subprocess.run(
                [str(rm_bin), "-spr", str(ob), str(oa), str(tb), str(ta), refactoring_type],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return {
                "available": True,
                "verified": False,
                "raw_output": "",
                "error": f"RefactoringMiner timeout after {timeout}s",
                "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            }

    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    last_line = lines[-1] if lines else ""
    words = last_line.split()
    verified = proc.returncode == 0 and bool(words) and words[0].lower() == "true"
    return {
        "available": True,
        "verified": verified,
        "returncode": proc.returncode,
        "raw_output": last_line,
        "stderr": (proc.stderr or "").strip()[-400:],
        "elapsed_ms": elapsed_ms,
    }


def run_structural_sanity_checks(
    task: dict[str, Any],
    origin_before: str,
    origin_after: str,
    target_before: str,
    target_after: str,
) -> dict[str, Any]:
    """Lightweight AST-free structural sanity checks (secondary to RefactoringMiner)."""
    method_name = task["extracted_method_name"]
    decl_re = re.compile(rf"\b{re.escape(method_name)}\s*\(")
    return {
        "origin_modified": origin_before != origin_after,
        "target_modified": target_before != target_after,
        "target_has_extracted_method": bool(decl_re.search(target_after)),
        "origin_calls_extracted_method": bool(decl_re.search(origin_after)),
    }


def parse_surefire_reports(reports_dir: Path) -> list[dict[str, Any]]:
    """Parse Maven Surefire TEST-*.xml files into per-testcase records."""
    cases: list[dict[str, Any]] = []
    if not reports_dir.is_dir():
        return cases

    for xml_path in sorted(reports_dir.glob("TEST-*.xml")):
        try:
            tree = ET.parse(xml_path)
        except ET.ParseError:
            continue
        root = tree.getroot()
        for tc in root.findall("testcase"):
            cls = tc.attrib.get("classname", xml_path.stem)
            name = tc.attrib.get("name", "unknown")
            dur_s = float(tc.attrib.get("time", "0") or 0.0)
            cid = f"{cls}#{name}"

            failure = tc.find("failure")
            error = tc.find("error")
            skipped = tc.find("skipped")

            if failure is not None:
                msg = (failure.attrib.get("message") or "") + "\n" + (failure.text or "")
                cases.append({
                    "id": cid,
                    "status": "failed",
                    "behavioral_passed": False,
                    "duration_ms": round(dur_s * 1000.0, 2),
                    "reason": msg.strip()[-1000:],
                })
            elif error is not None:
                msg = (error.attrib.get("message") or "") + "\n" + (error.text or "")
                cases.append({
                    "id": cid,
                    "status": "error",
                    "behavioral_passed": False,
                    "duration_ms": round(dur_s * 1000.0, 2),
                    "reason": msg.strip()[-1000:],
                })
            elif skipped is not None:
                msg = skipped.attrib.get("message") or (skipped.text or "")
                cases.append({
                    "id": cid,
                    "status": "skipped",
                    "behavioral_passed": False,
                    "duration_ms": round(dur_s * 1000.0, 2),
                    "reason": msg.strip()[-400:],
                })
            else:
                cases.append({
                    "id": cid,
                    "status": "passed",
                    "behavioral_passed": True,
                    "duration_ms": round(dur_s * 1000.0, 2),
                    "reason": "",
                })
    return cases


def score_task(
    task: dict[str, Any],
    workspace: Path,
    repos_dir: Path,
    rm_bin: Path,
    timeout: int = 300,
) -> dict[str, Any]:
    t0 = time.monotonic()
    repo_dir = repos_dir / task["project"]
    if not repo_dir.is_dir():
        raise FileNotFoundError(f"Reference git repo not found: {repo_dir}")

    origin_rel = task["origin_file"]
    target_rel = task["target_file"]
    origin_before = git_show(repo_dir, task["base_commit"], origin_rel)
    target_before = git_show(repo_dir, task["base_commit"], target_rel)

    ws_origin = workspace / origin_rel
    ws_target = workspace / target_rel
    if not ws_origin.is_file() or not ws_target.is_file():
        return {
            "task_id": task["id"],
            "project": task["project"],
            "compiled": False,
            "behavioral_preserved": False,
            "refactoring_verified": False,
            "task_passed": False,
            "passed": 0,
            "behavioral_passed": 0,
            "total": task["baseline_junit"]["passed"],
            "error": f"Missing origin ({ws_origin.is_file()}) or target ({ws_target.is_file()}) file in workspace",
            "elapsed_s": round(time.monotonic() - t0, 2),
            "results": [],
        }

    origin_after = ws_origin.read_text(encoding="utf-8", errors="replace")
    target_after = ws_target.read_text(encoding="utf-8", errors="replace")

    # 1. Structural verification (RefactoringMiner + sanity checks)
    rm_res = run_refactoring_miner(
        rm_bin=rm_bin,
        origin_rel=origin_rel,
        target_rel=target_rel,
        origin_before_src=origin_before,
        origin_after_src=origin_after,
        target_before_src=target_before,
        target_after_src=target_after,
        refactoring_type=task["refactoring_type"],
        timeout=min(timeout, 120),
    )
    sanity = run_structural_sanity_checks(task, origin_before, origin_after, target_before, target_after)
    refactoring_verified = bool(rm_res.get("verified"))

    # 2. Stage pristine base_commit and overlay ONLY src/main from workspace
    compiled = False
    mvn_rc = -1
    mvn_tail = ""
    raw_cases: list[dict[str, Any]] = []
    mvn_elapsed_s = 0.0

    with tempfile.TemporaryDirectory(prefix=f"emcp-sr-{task['id']}-") as td:
        stage_dir = Path(td) / "repo"
        subprocess.run(
            ["git", "clone", "-q", str(repo_dir), str(stage_dir)],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(stage_dir), "checkout", "-q", "--force", task["base_commit"]],
            check=True,
        )

        ws_main = workspace / "src" / "main"
        stage_main = stage_dir / "src" / "main"
        if ws_main.is_dir():
            if stage_main.exists():
                shutil.rmtree(stage_main)
            shutil.copytree(ws_main, stage_main)
        else:
            # Fallback: copy only origin and target files
            (stage_dir / origin_rel).write_text(origin_after, encoding="utf-8")
            (stage_dir / target_rel).write_text(target_after, encoding="utf-8")

        mvn_cmd = [
            "mvn", "-B", "test",
            "-Drat.skip=true",
            "-Dmaven.javadoc.skip=true",
            "-Dcheckstyle.skip=true",
            "-Dspotbugs.skip=true",
            "-Djacoco.skip=true",
            "-Dpmd.skip=true",
            f"-Dtest={task['maven_test_pattern']}",
            "-DfailIfNoTests=true",
        ]
        t_mvn = time.monotonic()
        try:
            proc = subprocess.run(
                mvn_cmd,
                cwd=stage_dir,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            mvn_rc = proc.returncode
            mvn_out = (proc.stdout or "") + "\n" + (proc.stderr or "")
            mvn_tail = mvn_out[-1200:]
        except subprocess.TimeoutExpired:
            mvn_rc = 124
            mvn_tail = f"Maven timed out after {timeout}s"
        mvn_elapsed_s = round(time.monotonic() - t_mvn, 2)

        raw_cases = parse_surefire_reports(stage_dir / "target" / "surefire-reports")
        compiled = bool(raw_cases) or (mvn_rc == 0)

    executed_cases = [c for c in raw_cases if c["status"] != "skipped"]
    j_passed = sum(1 for c in executed_cases if c["status"] == "passed")
    j_failed = sum(1 for c in executed_cases if c["status"] == "failed")
    j_errors = sum(1 for c in executed_cases if c["status"] == "error")
    j_skipped = sum(1 for c in raw_cases if c["status"] == "skipped")
    j_total_all = len(raw_cases)
    j_regressions = j_failed + j_errors

    baseline_passed = int(task["baseline_junit"]["passed"])
    behavioral_preserved = (
        compiled
        and mvn_rc == 0
        and j_regressions == 0
        and j_passed >= baseline_passed
    )
    task_passed = behavioral_preserved and refactoring_verified

    results = [
        {
            "id": c["id"],
            "passed": bool(c["behavioral_passed"] and refactoring_verified),
            "behavioral_passed": bool(c["behavioral_passed"]),
            "status": c["status"],
            "duration_ms": c["duration_ms"],
            "reason": c["reason"],
        }
        for c in executed_cases
    ]
    gated_passed = sum(1 for r in results if r["passed"])
    total_executed = len(results) if results else baseline_passed

    return {
        "task_id": task["id"],
        "swe_refactor_uid": task["swe_refactor_uid"],
        "project": task["project"],
        "refactoring_type": task["refactoring_type"],
        "compiled": compiled,
        "mvn_returncode": mvn_rc,
        "mvn_elapsed_s": mvn_elapsed_s,
        "behavioral_preserved": behavioral_preserved,
        "refactoring_verified": refactoring_verified,
        "task_passed": task_passed,
        "passed": gated_passed,
        "behavioral_passed": j_passed,
        "total": total_executed,
        "junit_summary": {
            "total": j_total_all,
            "executed": len(executed_cases),
            "passed": j_passed,
            "failed": j_failed,
            "errors": j_errors,
            "skipped": j_skipped,
            "regressions": j_regressions,
            "baseline_passed": baseline_passed,
        },
        "rm_check": rm_res,
        "structural_checks": sanity,
        "mvn_tail": "" if mvn_rc == 0 else mvn_tail,
        "elapsed_s": round(time.monotonic() - t0, 2),
        "results": results,
    }


def verify_all(manifest: dict[str, Any], repos_dir: Path, rm_bin: Path, timeout: int) -> int:
    """Smoke-test every task against both BASE (expect no-op fail) and GT (expect full pass)."""
    all_ok = True
    for task in manifest["tasks"]:
        repo_dir = repos_dir / task["project"]
        for mode, rev, expect_pass in [
            ("BASE", task["base_commit"], False),
            ("GT  ", task["ground_truth_commit"], True),
        ]:
            with tempfile.TemporaryDirectory(prefix=f"emcp-verify-{task['id']}-") as td:
                ws = Path(td) / "ws"
                subprocess.run(["git", "clone", "-q", str(repo_dir), str(ws)], check=True)
                subprocess.run(["git", "-C", str(ws), "checkout", "-q", "--force", rev], check=True)
                rep = score_task(task, ws, repos_dir, rm_bin, timeout=timeout)
                ok = (rep["task_passed"] == expect_pass) and rep["behavioral_preserved"]
                if not ok:
                    all_ok = False
                js = rep["junit_summary"]
                print(
                    f"{task['id']:28s} [{mode}] ok={str(ok):5s} "
                    f"task_passed={str(rep['task_passed']):5s} "
                    f"rm={str(rep['refactoring_verified']):5s} "
                    f"beh={str(rep['behavioral_preserved']):5s} "
                    f"junit={js['passed']}/{js['executed']} (reg={js['regressions']}, skip={js['skipped']}) "
                    f"wall={rep['elapsed_s']}s",
                    flush=True,
                )
    return 0 if all_ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Score SWE-Refactor compound pilot tasks")
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--repos-dir", type=Path, default=Path(DEFAULT_REPOS_DIR))
    ap.add_argument("--rm-bin", type=Path, default=Path(DEFAULT_RM_BIN))
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--task", type=str, help="Task ID from manifest.json")
    ap.add_argument("--workspace", type=Path, help="Path to candidate repo workspace")
    ap.add_argument("--out", type=Path, help="Optional JSON output file")
    ap.add_argument("--verify-all", action="store_true", help="Verify BASE and GT for all tasks")
    args = ap.parse_args()

    manifest = load_manifest(args.manifest)

    if args.verify_all:
        return verify_all(manifest, args.repos_dir, args.rm_bin, args.timeout)

    if not args.task or not args.workspace:
        ap.error("--task and --workspace are required unless --verify-all is set")

    tasks_by_id = {t["id"]: t for t in manifest["tasks"]}
    if args.task not in tasks_by_id:
        ap.error(f"Unknown task {args.task!r}. Available: {', '.join(tasks_by_id)}")

    report = score_task(
        task=tasks_by_id[args.task],
        workspace=args.workspace,
        repos_dir=args.repos_dir,
        rm_bin=args.rm_bin,
        timeout=args.timeout,
    )
    payload = json.dumps(report, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    return 0 if report["task_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
