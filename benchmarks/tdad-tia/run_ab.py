#!/usr/bin/env python3
"""EMCP-TH-091-RUN: Controlled 3-arm TDAD / Test Impact Analysis A/B on Flask (5 tasks x 3 arms = 15 runs)."""
from __future__ import annotations

import concurrent.futures
import json
import shutil
import subprocess
import tarfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE_TAR = ROOT.parent / "blind-restructure" / "base_repo.tar.gz"
VENV_PY = ROOT.parent / "blind-restructure" / ".grader_venv" / "bin" / "python"
TASKS = json.loads((ROOT / "tasks.json").read_text(encoding="utf-8"))["tasks"]
WORK = Path("/tmp/emcp-tdad-work")
RESULTS_PATH = ROOT / "ab_results.json"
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


def build_prompt(task: dict, arm: str, ws: Path) -> str:
    base = (
        f"You are implementing a multi-file enhancement in this Flask repository.\n\n"
        f"Task: {task['id']} — {task['title']}\n\n"
        f"{task['prompt']}\n\n"
        f"Environment:\n"
        f"- Python/pytest venv is `{VENV_PY}` (run targeted tests with `{VENV_PY} -m pytest <test_file>`).\n"
        f"- Modify only `src/flask/...` files (do not alter existing test assertions in `tests/`).\n"
    )
    if arm == "control":
        return base + "- Implement the requested changes cleanly and verify your work before finishing.\n"
    if arm == "tdd_prompt":
        return (
            base
            + "\n[PROCEDURAL TDD WORKFLOW]\n"
            + "Follow strict Test-Driven Development: write new failing unit tests first for every requirement, "
            + "then implement the minimal production code to make them pass, then refactor while keeping your tests green.\n"
        )
    # arm == "th091_tia"
    shutil.copy2(ROOT / "tia_map.py", ws / "tia_map.py")
    return (
        base
        + "\n[TH-091 TARGETED TEST IMPACT ANALYSIS (TDAD)]\n"
        + "A static AST code-to-test impact mapper `tia_map.py` is installed in the repo root.\n"
        + "After implementing your changes, you MUST:\n"
        + "1. Run `python3 tia_map.py . <changed_file1> [<changed_file2> ...]` to get the exact ranked list of "
        + "direct and indirect test files impacted by your edits.\n"
        + "2. Run `{VENV_PY} -m pytest` on the top impacted test files reported by `tia_map.py`.\n"
        + "3. Fix every regression surfaced by those impacted tests before finishing.\n"
    ).replace("{VENV_PY}", str(VENV_PY))


def run_one(task: dict, arm: str) -> dict:
    run_id = f"tdad-{arm}-{task['id']}"
    ws = WORK / run_id
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    with tarfile.open(BASE_TAR, "r:gz") as tf:
        tf.extractall(ws)
    # Handle nested dir if tarball has single top-level dir
    entries = list(ws.iterdir())
    repo_dir = entries[0] if len(entries) == 1 and entries[0].is_dir() and (entries[0] / "src").exists() else ws
    prompt = build_prompt(task, arm, repo_dir)
    (repo_dir / "PROMPT.md").write_text(prompt, encoding="utf-8")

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
        p = subprocess.run(cmd, cwd=repo_dir, capture_output=True, text=True, timeout=390)
        out = p.stdout
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ""
    wall_s = round(time.time() - t0, 1)
    tok = parse_agy_usage(out)

    # Score with score.py
    sr = subprocess.run(
        ["python3", str(ROOT / "score.py"), str(repo_dir), "--task", task["id"], "--json"],
        capture_output=True, text=True, timeout=120,
    )
    score_data: dict = {"passed": False, "regressions": -1, "err": (sr.stderr or sr.stdout)[-120:]}
    if sr.returncode == 0 or sr.stdout.strip():
        try:
            score_data = json.loads(sr.stdout.strip())
        except Exception:
            pass
    rec = {"run_id": run_id, "arm": arm, "task_id": task["id"], "wall_s": wall_s, "tokens": tok, **score_data}
    save_res(rec)
    print(
        f"[{run_id}] passed={rec.get('passed')} target={rec.get('target_passed')}/{rec.get('target_total')} "
        f"base={rec.get('baseline_passed')}/486 reg={rec.get('pass_to_fail_regressions', rec.get('regressions'))} "
        f"wall={wall_s}s tok={tok}",
        flush=True,
    )
    return rec


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    jobs = [(t, arm) for arm in ["control", "th091_tia", "tdd_prompt"] for t in TASKS]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        list(ex.map(lambda j: run_one(j[0], j[1]), jobs))
    print("=== TH-091 TDAD A/B DONE ===", flush=True)


if __name__ == "__main__":
    main()
