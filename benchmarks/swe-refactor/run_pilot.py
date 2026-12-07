#!/usr/bin/env python3
"""EMCP-SR-PILOT: N=3 Hydrogen pilot on 5 compound SWE-Refactor Java tasks (15 runs)."""
from __future__ import annotations

import concurrent.futures
import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

BASE = Path("/tmp/emcp-swe-refactor")
HARNESS = BASE / "harness"
MANIFEST = json.loads((HARNESS / "manifest.json").read_text(encoding="utf-8"))
TASKS = MANIFEST["tasks"]
REPOS_DIR = Path(MANIFEST["source"]["repos_dir"])
WORK = BASE / "pilot_work"
RESULTS_PATH = BASE / "pilot_results.json"
MODEL = "gemini-4-hydrogen-medium"
LOCK = threading.Lock()
RESULTS: list[dict] = []


def save_res(r: dict) -> None:
    with LOCK:
        RESULTS.append(r)
        RESULTS_PATH.write_text(json.dumps(RESULTS, indent=2), encoding="utf-8")


def parse_agy_usage(stdout: str) -> int:
    in_tok = out_tok = 0
    for line in stdout.splitlines():
        if not line.strip().startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        u = ev.get("usage") or (ev.get("result") or {}).get("usage") if isinstance(ev, dict) else None
        if isinstance(u, dict):
            in_tok = max(in_tok, int(u.get("input_tokens", 0) or u.get("prompt_tokens", 0) or 0))
            out_tok = max(out_tok, int(u.get("output_tokens", 0) or u.get("completion_tokens", 0) or 0))
    return in_tok + out_tok


def run_one(task: dict, sample: int) -> dict:
    tid = task["id"]
    proj = task["project"]
    run_id = f"sr-{tid}-s{sample}"
    ws = WORK / run_id
    if ws.exists():
        shutil.rmtree(ws)
    repo_src = REPOS_DIR / proj
    subprocess.run(["git", "clone", "--shared", str(repo_src), str(ws)], check=True, capture_output=True)
    subprocess.run(["git", "checkout", "--force", task["base_commit"]], cwd=ws, check=True, capture_output=True)

    prompt = (
        f"You are performing a compound Java refactoring task in `{proj}`.\n\n"
        f"{task['prompt']}\n\n"
        f"Verification:\n"
        f"- You can compile and run targeted tests with: `mvn test -Dtest={task['maven_test_pattern']} -DfailIfNoTests=false -Dcheckstyle.skip=true -Dspotbugs.skip=true -Dpmd.skip=true -Drat.skip=true`\n"
        f"- Modify ONLY files under `src/main/` (do NOT edit `src/test/` or `pom.xml`).\n"
    )
    (ws / "PROMPT.md").write_text(prompt, encoding="utf-8")
    t0 = time.time()
    cmd = [
        "agy", "--model", MODEL,
        "--output-format", "stream-json",
        "--dangerously-skip-permissions",
        "--disable-slash-commands",
        "--print-timeout", "360s",
        "-p", "Read and follow all instructions in PROMPT.md in the current directory.",
    ]
    try:
        p = subprocess.run(cmd, cwd=ws, capture_output=True, text=True, timeout=390)
        out = p.stdout
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ""
    wall_s = round(time.time() - t0, 1)
    tok = parse_agy_usage(out)

    rep_path = ws / "score_report.json"
    sr = subprocess.run(
        ["python3", str(HARNESS / "score.py"), "--task", tid, "--workspace", str(ws), "--out", str(rep_path)],
        capture_output=True, text=True, timeout=180,
    )
    if rep_path.is_file():
        sd = json.loads(rep_path.read_text(encoding="utf-8"))
    else:
        sd = {"passed": False, "behavioral_preserved": False, "refactoring_verified": False, "error": (sr.stderr or sr.stdout)[-160:]}

    rm_obj = sd.get("refactoring_miner")
    rec = {
        "run_id": run_id,
        "task_id": tid,
        "project": proj,
        "sample": sample,
        "wall_s": wall_s,
        "tokens": tok,
        "passed": bool(sd.get("passed", sd.get("task_passed", False))),
        "behavioral_preserved": bool(sd.get("behavioral_preserved", False)),
        "refactoring_verified": bool(sd.get("refactoring_verified", False)),
        "junit_summary": sd.get("junit", {}),
        "rm_matched": rm_obj.get("matched_refactorings", []) if isinstance(rm_obj, dict) else [],
        "error": sd.get("error", ""),
    }
    save_res(rec)
    print(
        f"[{run_id}] passed={rec['passed']} beh={rec['behavioral_preserved']} rm={rec['refactoring_verified']} "
        f"wall={wall_s}s tok={tok} err={str(rec['error'])[:50]}",
        flush=True,
    )
    return rec


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    jobs = [(t, s) for s in [1, 2, 3] for t in TASKS]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        list(ex.map(lambda j: run_one(j[0], j[1]), jobs))
    print("=== SWE-REFACTOR PILOT DONE ===", flush=True)


if __name__ == "__main__":
    main()
