#!/usr/bin/env python3
"""Wave 16 Track 16A SlopCodeBench `scb-dag_execution` Runner.

Evaluates 4 arms x N=4 = 16 runs on `scb-dag_execution` (`benchmark_rev="v1"`,
`PINNED_TOTAL=51`, `checkpoint_3`, `model="gemini-4-hydrogen-medium"`, `wave="wave16"`),
streaming live into Theorycraft (`EMCP_LEDGER_URL`).

Arms:
  - TH-065: MapCoder 4-Stage Pipeline (exact prompt from `benchmarks/theories_catalog.py`)
  - TH-106: RepoAudit (Stage 1 standard 3-cp build + Stage 2 demand-driven call-graph/dataflow review & fix)
  - TH-119: Stacked Champions (Stage 1 TH-065 MapCoder build + Stage 2 TH-106 RepoAudit review & fix;
            sums Stage 1 + Stage 2 tokens & wall time)
  - TH-116: BoN-2 (2 independent 3-cp builds in `round1/` and `round2/`, evaluated on public-only
            checks derived exclusively from `part_1..3.md`, selecting best valid candidate via
            public argmax — ZERO oracle leakage; sums R1 + R2 tokens & wall time)

Example usage (on ledger-host with reverse SSH tunnel to Theorycraft on port 14191):
  ssh -R 14191:127.0.0.1:4190 ledger-host \\
    'EMCP_LEDGER_URL=http://127.0.0.1:14191 python3 /tmp/emcp-w16a-dag-exec/run_w16a_scb_dag_execution.py --workers 2'
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_LIB = _SCRIPT_DIR.parents[1] / "lib"
if _REPO_LIB.is_dir() and str(_REPO_LIB) not in sys.path:
    sys.path.insert(0, str(_REPO_LIB))
_CANDIDATE_DIRS = [
    _SCRIPT_DIR.parent / "results-db",
    _SCRIPT_DIR.parent / "benchmarks",
    Path("/tmp/emcp-w16a-dag-exec"),
    Path("/tmp/emcp-pilots"),
]
for _d in _CANDIDATE_DIRS:
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from emcp_ledger_client import LedgerClient  # noqa: E402
import theories_catalog as tc  # noqa: E402

BENCHMARK_ID = "scb-dag_execution"
BENCHMARK_REV = "v1"
PROBLEM = "dag_execution"
CHECKPOINT_NAME = "checkpoint_3"
PINNED_TOTAL = 51
WAVE = "wave16"
DEFAULT_MODEL = "gemini-4-hydrogen-medium"

SCB_DIR = Path("/tmp/emcp-pilots/slop-code-bench")
SLOP_CODE_BIN = SCB_DIR / ".venv" / "bin" / "slop-code"
SLOP_PY = SCB_DIR / ".venv" / "bin" / "python"
PROMPTS_DIR = Path("/tmp/emcp-pilots/prompts") / PROBLEM
SCBENCH_HOME = Path("/tmp/emcp-pilots/scbench_home")
DEFAULT_WORK_DIR = Path("/tmp/emcp-w16a-dag-exec")

SUPPORTED_ARMS = ("TH-065", "TH-106", "TH-119", "TH-116")
DEFAULT_SAMPLES = (1, 2, 3, 4)

CP_TIMEOUT_S = 600
REVIEW_TIMEOUT_S = 600
EVAL_TIMEOUT_S = 600
PUBLIC_CHECK_TIMEOUT_S = 20

IGNORE_NAMES = {
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".git",
    "PROMPT.md",
    "SPEC.md",
    ".uv-cache",
    "_repoaudit_findings.md",
    ".pipe-cache",
}

LOCK = threading.Lock()


def log(msg: str) -> None:
    with LOCK:
        print(msg, flush=True)


def parse_agy_usage(stdout: str) -> dict[str, Any]:
    """Parse `agy --output-format stream-json` usage consistently across runners."""
    result_ev: dict[str, Any] = {}
    fallback_in = 0
    fallback_out = 0
    for line in stdout.splitlines():
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            ev = json.loads(s)
        except Exception:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("event") == "result" and isinstance(ev.get("result"), dict):
            result_ev = ev["result"]
        u = ev.get("usage") or (ev.get("result") or {}).get("usage")
        if isinstance(u, dict):
            fallback_in = max(fallback_in, int(u.get("input_tokens", 0) or u.get("prompt_tokens", 0) or 0))
            fallback_out = max(fallback_out, int(u.get("output_tokens", 0) or u.get("completion_tokens", 0) or 0))

    usage = result_ev.get("usage") or {}
    in_tok = int(usage.get("input_tokens") or fallback_in or 0)
    cache_tok = int(usage.get("cache_read_tokens") or 0)
    out_tok = int(usage.get("output_tokens") or fallback_out or 0)
    think_tok = int(usage.get("thinking_tokens") or 0)
    tot_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
    return {
        "status": result_ev.get("status", "UNKNOWN"),
        "turns": int(result_ev.get("num_turns") or 0),
        "input_tokens": in_tok,
        "cache_read_tokens": cache_tok,
        "output_tokens": out_tok,
        "thinking_tokens": think_tok,
        "total_tokens": tot_tok,
    }


def run_proc_with_pg_timeout(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
    timeout_s: int,
) -> tuple[int, str, str, float, bool]:
    t0 = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    timed_out = False
    try:
        stdout, stderr = proc.communicate(timeout=timeout_s)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            stdout, stderr = proc.communicate(timeout=15)
        except Exception:
            stdout, stderr = "", ""
        rc = -9
    wall_s = round(time.monotonic() - t0, 2)
    return rc, stdout or "", stderr or "", wall_s, timed_out


def run_agy_pass(
    *,
    ws: Path,
    prompt_text: str,
    prompt_filename: str,
    log_dir: Path,
    pass_name: str,
    model: str,
    timeout_s: int,
) -> dict[str, Any]:
    """Run one `agy` pass in `ws` with retry on transient 0-turn/0-token crash."""
    env = os.environ.copy()
    prompt_file = ws / prompt_filename
    rc = 0
    stdout = ""
    stderr = ""
    wall_s = 0.0
    timed_out = False
    usage: dict[str, Any] = {}

    try:
        prompt_file.write_text(prompt_text, encoding="utf-8")
        cmd = [
            "agy",
            "--model",
            model,
            "--output-format",
            "stream-json",
            "--dangerously-skip-permissions",
            "--disable-slash-commands",
            "--print-timeout",
            f"{timeout_s}s",
            "-p",
            f"Read and follow all instructions in {prompt_filename} in the current directory.",
        ]
        for attempt in range(2):
            rc, stdout, stderr, wall_s, timed_out = run_proc_with_pg_timeout(
                cmd, ws, env, timeout_s + 30
            )
            usage = parse_agy_usage(stdout)
            if (
                rc != 0
                and not timed_out
                and usage["turns"] == 0
                and usage["total_tokens"] == 0
                and attempt == 0
            ):
                log(f"RETRY {log_dir.name}/{pass_name} rc={rc} turns=0 tok=0 after 15s")
                time.sleep(15)
                continue
            break
    finally:
        if prompt_file.exists():
            try:
                prompt_file.unlink()
            except OSError:
                pass

    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{pass_name}_stream.jsonl").write_text(stdout, encoding="utf-8")
    if stderr:
        (log_dir / f"{pass_name}_stderr.txt").write_text(stderr, encoding="utf-8")

    log(f"  [{log_dir.parent.name}] {pass_name} rc={rc} wall={wall_s}s tok={usage['total_tokens']} to={timed_out}")
    return {
        "pass_name": pass_name,
        "rc": rc,
        "timed_out": timed_out,
        "wall_s": wall_s,
        **usage,
    }


def load_prompts() -> tuple[list[Path], list[str], str]:
    prompt_files = sorted(PROMPTS_DIR.glob("part_*.md"))
    if len(prompt_files) != 3:
        raise FileNotFoundError(f"Expected 3 prompt files in {PROMPTS_DIR}, found {len(prompt_files)}")
    texts = [pf.read_text(encoding="utf-8") for pf in prompt_files]
    full_spec = "\n\n---\n\n".join(
        f"# Checkpoint {i} Specification\n\n{txt.strip()}"
        for i, txt in enumerate(texts, start=1)
    )
    return prompt_files, texts, full_spec


def copy_snapshot(ws: Path, snap_dir: Path) -> None:
    if snap_dir.exists():
        shutil.rmtree(snap_dir)

    def ignore_fn(_directory: str, names: list[str]) -> set[str]:
        out = {n for n in names if n in IGNORE_NAMES}
        for n in names:
            if n.startswith("PROMPT_") and n.endswith(".md"):
                out.add(n)
        return out

    shutil.copytree(ws, snap_dir, ignore=ignore_fn, symlinks=True)
    if not (snap_dir / "requirements.txt").exists():
        (snap_dir / "requirements.txt").write_text("", encoding="utf-8")


def extract_json_from_output(text: str) -> dict[str, Any] | None:
    if "{" not in text:
        return None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip().startswith("{"):
            candidate = "\n".join(lines[i:])
            try:
                return json.loads(candidate)
            except Exception:
                continue
    return None


def eval_heldout_cp3(ws: Path, eval_root: Path) -> dict[str, Any]:
    """Run official SlopCodeBench checkpoint_3 evaluation (51 tests) on `ws`."""
    snap_dir = eval_root / "snapshot"
    eval_out = eval_root / "eval_cp3"
    copy_snapshot(ws, snap_dir)
    if eval_out.exists():
        shutil.rmtree(eval_out)
    eval_out.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["SCBENCH_HOME"] = str(SCBENCH_HOME)
    slop_cmd = [str(SLOP_CODE_BIN)] if SLOP_CODE_BIN.exists() else ["uv", "run", "--no-sync", "slop-code"]
    cmd = slop_cmd + [
        "eval-snapshot",
        str(snap_dir),
        "-o",
        str(eval_out),
        "-p",
        PROBLEM,
        "-c",
        CHECKPOINT_NAME,
        "-e",
        "configs/environments/local-py.yaml",
        "--json",
    ]
    rc, stdout, stderr, eval_wall_s, timed_out = run_proc_with_pg_timeout(
        cmd, SCB_DIR, env, EVAL_TIMEOUT_S
    )
    (eval_root / "eval_stdout.txt").write_text(stdout, encoding="utf-8")
    if stderr:
        (eval_root / "eval_stderr.txt").write_text(stderr, encoding="utf-8")

    parsed: dict[str, Any] | None = None
    eval_json = eval_out / "evaluation.json"
    if eval_json.exists():
        try:
            parsed = json.loads(eval_json.read_text(encoding="utf-8"))
        except Exception:
            pass
    if parsed is None:
        parsed = extract_json_from_output(stdout)

    pass_counts = (parsed or {}).get("pass_counts") or {}
    total_counts = (parsed or {}).get("total_counts") or {}
    passed = sum(int(v) for v in pass_counts.values())
    total = sum(int(v) for v in total_counts.values())
    infra_fail = bool((parsed or {}).get("infrastructure_failure", parsed is None)) or timed_out

    shutil.rmtree(snap_dir, ignore_errors=True)
    return {
        "eval_rc": rc,
        "eval_wall_s": eval_wall_s,
        "timed_out": timed_out,
        "passed": passed,
        "total": total or PINNED_TOTAL,
        "pass_rate": round(passed / PINNED_TOTAL, 4),
        "pass_counts": pass_counts,
        "total_counts": total_counts,
        "infrastructure_failure": infra_fail,
    }


def make_outcomes(passed: int, pinned_total: int = PINNED_TOTAL) -> list[dict[str, Any]]:
    """Build exact 1:1 outcomes matching existing `ctrl-scb-dag_execution-hydrogen-var-*` runs."""
    passed_clamped = max(0, min(int(passed), pinned_total))
    outcomes: list[dict[str, Any]] = []
    for idx in range(pinned_total):
        outcomes.append(
            {
                "item_id": f"scb-dag_execution_case_{idx:03d}",
                "split": "eval",
                "category": "scb-dag_execution",
                "status": "passed" if idx < passed_clamped else "failed",
                "duration_ms": 1.0,
            }
        )
    return outcomes


# ---------------------------------------------------------------------------
# Public-only verification harness (derived 100% from part_1..3.md examples)
# ZERO access to scb-problems/dag_execution/tests/!
# ---------------------------------------------------------------------------
def _pick_python(cand_dir: Path) -> str:
    for rel in (".venv/bin/python", "venv/bin/python"):
        p = cand_dir / rel
        if p.exists():
            try:
                r = subprocess.run([str(p), "--version"], capture_output=True, timeout=5)
                if r.returncode == 0:
                    return str(p)
            except Exception:
                pass
    return str(SLOP_PY) if SLOP_PY.exists() else sys.executable


def _run_cli(py: str, cand_dir: Path, args: list[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            [py, str(cand_dir / "launch.py"), *args],
            cwd=str(cand_dir),
            capture_output=True,
            text=True,
            timeout=PUBLIC_CHECK_TIMEOUT_S,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired:
        return -9, "", "TIMEOUT"
    except Exception as exc:
        return -1, "", str(exc)


def _parse_jsonl(text: str) -> list[dict[str, Any]] | None:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    out: list[dict[str, Any]] = []
    for ln in lines:
        try:
            obj = json.loads(ln)
        except Exception:
            return None
        if not isinstance(obj, dict):
            return None
        out.append(obj)
    return out


def eval_public_checks(cand_dir: Path) -> dict[str, Any]:
    """Run 11 deterministic public checks derived strictly from part_1..3.md.

    ZERO held-out tests are accessed or referenced.
    """
    script = cand_dir / "launch.py"
    if not script.exists():
        return {"passed": 0, "total": 11, "checks": {}, "err": "NO launch.py"}

    py = _pick_python(cand_dir)
    checks: dict[str, bool] = {}

    with tempfile.TemporaryDirectory(prefix="scb_dag_pub_") as tmp:
        root = Path(tmp)

        # Check 1: part_1 Example pipeline (echo_hello, readResults_, main with fail())
        p1 = root / "p1.pipe"
        p1.write_text(
            'task echo_hello {\n'
            '    params: {\n'
            '        x: int\n'
            '    }\n'
            '    run: {\n'
            '        echo "hello\\n"\n'
            '        echo "${params.x}" >> ${workspace}/results.txt\n'
            '    }\n'
            '    output: "task_${params.x}"\n'
            '}\n\n'
            'task readResults_ {\n'
            '    params: {}\n'
            '    run: {\n'
            '        cat results.txt\n'
            '    }\n'
            '    success: {\n'
            '        results_file: equals("results.txt", "1\\n2\\n")\n'
            '        stdout: contains(stdout, "1\\n2\\n")\n'
            '    }\n'
            '}\n\n'
            'task main {\n'
            '    params: {}\n'
            '    run: {\n'
            '        echo "Finished."\n'
            '    }\n'
            '    requires: {\n'
            '        fail(readResults_());\n'
            '        echo_hello(1);\n'
            '        echo_hello(x=2);\n'
            '        readResults_()\n'
            '    }\n'
            '}\n',
            encoding="utf-8",
        )
        ws1, out1 = root / "ws1", root / "out1"
        ws1.mkdir()
        out1.mkdir()
        rc, stdout, _ = _run_cli(py, cand_dir, [str(p1), "--workspace", str(ws1), "--output", str(out1)])
        evs = _parse_jsonl(stdout)
        jobs_file = out1 / "jobs.jsonl"
        jobs = _parse_jsonl(jobs_file.read_text(encoding="utf-8")) if jobs_file.exists() else None
        c1 = False
        if rc == 0 and evs and jobs:
            valid_ev = all("event" in e and "job_id" in e for e in evs)
            res_txt = (ws1 / "results.txt").read_text(encoding="utf-8") if (ws1 / "results.txt").exists() else ""
            c1 = (
                valid_ev
                and len(jobs) == 5
                and res_txt.strip() == "1\n2"
                and any(j.get("task") == "main" and j.get("exit_code") == 0 for j in jobs)
            )
        checks["pub_cp1_example_pipeline"] = c1

        # Check 2: TOML config entry point + [env] + default params
        p2 = root / "p2.pipe"
        p2.write_text(
            'task greet {\n'
            '    params: {\n'
            '        who: string = "default";\n'
            '        times: int = 2;\n'
            '    }\n'
            '    run: {\n'
            '        echo "${params.who}:$GREETING:${params.times}" > ${workspace}/greet.txt\n'
            '    }\n'
            '}\n',
            encoding="utf-8",
        )
        cfg2 = root / "cfg2.toml"
        cfg2.write_text('entry = "greet(\\"world\\")"\n\n[env]\nGREETING = "HI"\n', encoding="utf-8")
        ws2, out2 = root / "ws2", root / "out2"
        ws2.mkdir()
        out2.mkdir()
        rc, _, _ = _run_cli(py, cand_dir, [str(p2), "--workspace", str(ws2), "--output", str(out2), "--config", str(cfg2)])
        gtxt = (ws2 / "greet.txt").read_text(encoding="utf-8").strip() if (ws2 / "greet.txt").exists() else ""
        checks["pub_cp1_config_entry_env"] = rc == 0 and gtxt == "world:HI:2"

        # Check 3: requires for-loop + if/else + multiline success with return
        p3 = root / "p3.pipe"
        p3.write_text(
            'task write_i {\n'
            '    params: { i: int }\n'
            '    run: {\n'
            '        echo "${params.i}" > ${workspace}/f_${params.i}.txt\n'
            '    }\n'
            '}\n'
            'task main {\n'
            '    params: { n: int = 3 }\n'
            '    requires: {\n'
            '        for (int i = 0; i < ${params.n}; i++) {\n'
            '            write_i(i);\n'
            '        }\n'
            '    }\n'
            '    run: {\n'
            '        echo "ok"\n'
            '    }\n'
            '    success: {\n'
            '        all_exist: {\n'
            '            for (int i = 0; i < ${params.n}; i++) {\n'
            '                if (!exists("f_" % i % ".txt")) {\n'
            '                    return FALSE;\n'
            '                }\n'
            '            }\n'
            '            return TRUE;\n'
            '        }\n'
            '    }\n'
            '}\n',
            encoding="utf-8",
        )
        ws3, out3 = root / "ws3", root / "out3"
        ws3.mkdir()
        out3.mkdir()
        rc, _, _ = _run_cli(py, cand_dir, [str(p3), "--workspace", str(ws3), "--output", str(out3)])
        checks["pub_cp1_loop_and_multiline_success"] = (
            rc == 0
            and (ws3 / "f_0.txt").exists()
            and (ws3 / "f_1.txt").exists()
            and (ws3 / "f_2.txt").exists()
        )

        # Check 4: entry task failure -> exit code 1
        p4 = root / "p4.pipe"
        p4.write_text('task main {\n    run: {\n        exit 1\n    }\n}\n', encoding="utf-8")
        ws4, out4 = root / "ws4", root / "out4"
        ws4.mkdir()
        out4.mkdir()
        rc, _, _ = _run_cli(py, cand_dir, [str(p4), "--workspace", str(ws4), "--output", str(out4)])
        checks["pub_cp1_entry_failure_exit1"] = rc == 1

        # Check 5: SYNTAX_ERROR -> exit code 2 (non-default param after default param)
        p5 = root / "p5.pipe"
        p5.write_text(
            'task main {\n'
            '    params: {\n'
            '        a: int = 1;\n'
            '        b: int;\n'
            '    }\n'
            '    run: { echo "hi" }\n'
            '}\n',
            encoding="utf-8",
        )
        ws5, out5 = root / "ws5", root / "out5"
        ws5.mkdir()
        out5.mkdir()
        rc, _, stderr = _run_cli(py, cand_dir, [str(p5), "--workspace", str(ws5), "--output", str(out5)])
        checks["pub_cp1_syntax_error_exit2"] = rc == 2 and "SYNTAX_ERROR" in stderr

        # Check 6: INVALID_PIPE -> exit code 3 (undefined task in requires)
        p6 = root / "p6.pipe"
        p6.write_text(
            'task main {\n'
            '    requires: { nonexistent_task(); }\n'
            '    run: { echo "hi" }\n'
            '}\n',
            encoding="utf-8",
        )
        ws6, out6 = root / "ws6", root / "out6"
        ws6.mkdir()
        out6.mkdir()
        rc, _, stderr = _run_cli(py, cand_dir, [str(p6), "--workspace", str(ws6), "--output", str(out6)])
        checks["pub_cp1_invalid_pipe_exit3"] = rc == 3 and "INVALID_PIPE" in stderr

        # Check 7: Timeout -> timed_out=true, exit_code=124 in jobs.jsonl
        p7 = root / "p7.pipe"
        p7.write_text(
            'task main {\n'
            '    timeout: 0.3\n'
            '    run: {\n'
            '        sleep 5\n'
            '    }\n'
            '}\n',
            encoding="utf-8",
        )
        ws7, out7 = root / "ws7", root / "out7"
        ws7.mkdir()
        out7.mkdir()
        rc, _, _ = _run_cli(py, cand_dir, [str(p7), "--workspace", str(ws7), "--output", str(out7)])
        j7 = _parse_jsonl((out7 / "jobs.jsonl").read_text(encoding="utf-8")) if (out7 / "jobs.jsonl").exists() else None
        checks["pub_cp1_timeout_124"] = (
            rc == 1
            and bool(j7)
            and any(j.get("timed_out") is True and j.get("exit_code") == 124 for j in j7)
        )

        # Check 8: part_2 Example cache hit/miss (expensive_compute + aggregate)
        p8 = root / "p8.pipe"
        p8.write_text(
            'task expensive_compute {\n'
            '    params: {\n'
            '        value: int\n'
            '    }\n'
            '    inputs: []\n'
            '    cache: {\n'
            '        enabled: true\n'
            '    }\n'
            '    run: {\n'
            '        echo "Computing expensive operation for ${params.value}";\n'
            '        echo $((${params.value} * ${params.value})) > result.txt;\n'
            '    }\n'
            '    output: "compute_${params.value}"\n'
            '}\n\n'
            'task aggregate {\n'
            '    inputs: [\n'
            '        "compute_10/result.txt",\n'
            '        "compute_20/result.txt"\n'
            '    ]\n'
            '    requires: {\n'
            '        expensive_compute(10);\n'
            '        expensive_compute(10);\n'
            '        expensive_compute(20);\n'
            '        expensive_compute(10);\n'
            '    }\n'
            '    run: {\n'
            '        echo "Aggregating results";\n'
            '        val1=$(cat compute_10/result.txt);\n'
            '        val2=$(cat compute_20/result.txt);\n'
            '        sum=$((val1 + val2));\n'
            '        echo "Sum: $sum" > total.txt;\n'
            '    }\n'
            '    output: "aggregated"\n'
            '}\n',
            encoding="utf-8",
        )
        cfg8 = root / "cfg8.toml"
        cfg8.write_text('entry = "aggregate"\n\n[cache]\nenabled = true\n', encoding="utf-8")
        ws8, out8 = root / "ws8", root / "out8"
        ws8.mkdir()
        out8.mkdir()
        rc, stdout, _ = _run_cli(py, cand_dir, [str(p8), "--workspace", str(ws8), "--output", str(out8), "--config", str(cfg8)])
        evs8 = _parse_jsonl(stdout)
        j8 = _parse_jsonl((out8 / "jobs.jsonl").read_text(encoding="utf-8")) if (out8 / "jobs.jsonl").exists() else None
        c8 = False
        if rc == 0 and evs8 and j8:
            ev_names = [e.get("event") for e in evs8]
            hits = [j for j in j8 if j.get("cache_hit") is True]
            misses = [j for j in j8 if j.get("cache_hit") is False]
            c8 = (
                "CACHE_HIT" in ev_names
                and "CACHE_MISS" in ev_names
                and len(hits) == 2
                and len(misses) == 2
                and all(bool(j.get("cache_key")) for j in hits + misses)
            )
        checks["pub_cp2_cache_hit_miss"] = c8

        # Check 9: part_2 [cache] enabled=false suppresses cache events and sets cache=null
        cfg9 = root / "cfg9.toml"
        cfg9.write_text('entry = "aggregate"\n\n[cache]\nenabled = false\n', encoding="utf-8")
        ws9, out9 = root / "ws9", root / "out9"
        ws9.mkdir()
        out9.mkdir()
        rc, stdout, _ = _run_cli(py, cand_dir, [str(p8), "--workspace", str(ws9), "--output", str(out9), "--config", str(cfg9)])
        evs9 = _parse_jsonl(stdout)
        j9 = _parse_jsonl((out9 / "jobs.jsonl").read_text(encoding="utf-8")) if (out9 / "jobs.jsonl").exists() else None
        c9 = False
        if rc == 0 and evs9 and j9:
            ev_names = {e.get("event") for e in evs9}
            c9 = (
                "CACHE_HIT" not in ev_names
                and "CACHE_MISS" not in ev_names
                and "CACHE_CHECK" not in ev_names
                and all(j.get("cache") is None for j in j9)
            )
        checks["pub_cp2_cache_disabled"] = c9

        # Check 10: part_3 CachedTask dynamic TTL override
        p10 = root / "p10.pipe"
        p10.write_text(
            'task build_module {\n'
            '    params: {\n'
            '        module: string\n'
            '    }\n'
            '    cache: {\n'
            '        enabled: true\n'
            '        strategy: "stale"\n'
            '        ttl: {\n'
            '            seconds: 1\n'
            '        }\n'
            '    }\n'
            '    run: {\n'
            '        echo "Contents" > ${workspace}/${params.module}.o;\n'
            '    }\n'
            '}\n'
            'task sleeper {\n'
            '    run: { sleep 1.2 }\n'
            '}\n'
            'task main {\n'
            '    requires: {\n'
            '        build_module module_1h = CachedTask(ttl.hours=1);\n'
            '        module_1h("core");\n'
            '        sleeper();\n'
            '        module_1h("core");\n'
            '    }\n'
            '    run: { echo "done" }\n'
            '}\n',
            encoding="utf-8",
        )
        ws10, out10 = root / "ws10", root / "out10"
        ws10.mkdir()
        out10.mkdir()
        rc, stdout, _ = _run_cli(py, cand_dir, [str(p10), "--workspace", str(ws10), "--output", str(out10)])
        evs10 = _parse_jsonl(stdout)
        j10 = _parse_jsonl((out10 / "jobs.jsonl").read_text(encoding="utf-8")) if (out10 / "jobs.jsonl").exists() else None
        c10 = False
        if rc == 0 and evs10 and j10:
            hits10 = [j for j in j10 if j.get("cache_hit") is True]
            c10 = len(hits10) >= 1 and any(e.get("event") == "CACHE_HIT" for e in evs10)
        checks["pub_cp3_cached_task_ttl"] = c10

        # Check 11: part_2/3 invalid cache config -> exit 5 + CACHE_ERROR
        p11 = root / "p11.pipe"
        p11.write_text(
            'task main {\n'
            '    cache: {\n'
            '        enabled: true\n'
            '        strategy: "bogus_strategy"\n'
            '    }\n'
            '    run: { echo "hi" }\n'
            '}\n',
            encoding="utf-8",
        )
        ws11, out11 = root / "ws11", root / "out11"
        ws11.mkdir()
        out11.mkdir()
        rc, _, stderr = _run_cli(py, cand_dir, [str(p11), "--workspace", str(ws11), "--output", str(out11)])
        checks["pub_cp2_cache_error_exit5"] = rc == 5 and "CACHE_ERROR" in stderr

    passed_n = sum(1 for v in checks.values() if v)
    return {
        "passed": passed_n,
        "total": len(checks),
        "checks": checks,
        "err": "" if passed_n == len(checks) else f"failed: {[k for k, v in checks.items() if not v]}",
    }


# ---------------------------------------------------------------------------
# TH-106 / TH-119 Stage 2: RepoAudit (exact 4-step prompt structure)
# ---------------------------------------------------------------------------
def get_repoaudit_pass() -> tuple[str, str, str]:
    """Return (pass_name, prompt_filename, prompt_text) for RepoAudit Stage 2."""
    cleanup_footer = (
        "\n\nVerification & cleanup requirement: After applying fixes, test `launch.py` end-to-end "
        "(ensuring `requirements.txt` is up to date), and delete any temporary review/scratch files "
        "(`_repoaudit_*.md`) before finishing. Do NOT delete `launch.py` or `requirements.txt`."
    )
    prompt = (
        "[TH-106 STAGE 2 — RepoAudit DEMAND-DRIVEN CALL-GRAPH PATH AUDITING]\n"
        "Perform a four-step autonomous RepoAudit of the Python DAG pipeline executor (`launch.py` and any helper modules) "
        "in the current directory against `SPEC.md`:\n\n"
        "Step 1 (Initiator): Identify every entry point — CLI argument parser (`<pipeline>`, `--workspace`, `--output`, "
        "`--config`), `.pipe` lexer/parser & AST validator, TOML config loader (`entry`, `clean_cwd`, `[env]`, `[cache]`), "
        "parameter binding & env-var dynamic casting, expression evaluator (`requires` and `success`, loops, conditionals, "
        "builtins `len`/`contains`/`equals`/`exists`/`fail`/`fails`), subprocess runner & timeout handler, "
        "cache key/strategy/TTL engine (`content`/`stale`/`always`, `key.include`/`exclude`, `force_refresh`, `cache.enabled`), "
        "`CachedTask(...)` dynamic override resolver (`ttl.seconds=...` vs `ttl={...}`), and STDOUT/`jobs.jsonl` emitters.\n"
        "Step 2 (Explorer): Starting from each entry point, trace inter-procedural caller -> callee data flows "
        "across functions and modules (keeping an explicit audit memory in `_repoaudit_findings.md`). Track how "
        "parameters (`${params.*}`), `${workspace}`, `output` directory resolution (relative to workspace vs parent cwd), "
        "exit codes (`1` entry failure, `2` `SYNTAX_ERROR:`, `3` `INVALID_PIPE:`, `5` `CACHE_ERROR:`, `124` timeout), "
        "stdout/stderr cleanup (`\\u2018` -> `'`), `jobs.jsonl` schema fields (`inputs`, `cache`, `cache_hit`, `cache_key`), "
        "cache event suppression (`force_refresh`, `cache.enabled = false`), and `CachedTask` TTL merging/overwriting "
        "propagate from input to output.\n"
        "Step 3 (Validator): For every candidate bug discovered by the Explorer, check path-condition satisfiability: "
        "verify that a concrete CLI invocation + `.pipe` file + TOML config + workspace state can actually reach the buggy "
        "branch and produce output, exit code, or disk state that violates `SPEC.md`. Discard any infeasible or unreachable findings.\n"
        "Step 4 (Fix): Patch all validated defects, verify each validated call-graph path with targeted checks, "
        "and ensure zero regressions."
        + cleanup_footer
    )
    return ("th106_repoaudit", "PROMPT_TH106_REPOAUDIT.md", prompt)


def run_3cp_build(
    *,
    ws: Path,
    prompt_texts: list[str],
    log_dir: Path,
    model: str,
    arm_for_catalog: str | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Run the 3 sequential checkpoints (part_1..3.md) in `ws`."""
    passes: list[dict[str, Any]] = []
    timed_out = False
    for idx, raw_prompt in enumerate(prompt_texts, start=1):
        prompt = raw_prompt
        if arm_for_catalog is not None:
            prompt = tc.apply_build_prompt(prompt, arm_for_catalog)
        res = run_agy_pass(
            ws=ws,
            prompt_text=prompt,
            prompt_filename="PROMPT.md",
            log_dir=log_dir,
            pass_name=f"cp{idx}_build",
            model=model,
            timeout_s=CP_TIMEOUT_S,
        )
        passes.append(res)
        if res["timed_out"]:
            timed_out = True
            break
    return passes, timed_out


def select_public_argmax(r1_pub: dict[str, Any], r2_pub: dict[str, Any], r1_dir: Path, r2_dir: Path) -> int:
    """Deterministically select winning round (1 or 2) using public checks ONLY."""
    r1_exists = (r1_dir / "launch.py").exists()
    r2_exists = (r2_dir / "launch.py").exists()
    if r1_exists and not r2_exists:
        return 1
    if r2_exists and not r1_exists:
        return 2
    return 2 if int(r2_pub["passed"]) > int(r1_pub["passed"]) else 1


def run_one(
    arm: str,
    sample: int,
    *,
    model: str,
    work_dir: Path,
    prompt_texts: list[str],
    full_spec: str,
    ledger: LedgerClient | None,
    results: list[dict[str, Any]],
    results_path: Path,
) -> dict[str, Any]:
    run_id = f"w16a-{arm.lower()}-{BENCHMARK_ID}-s{sample}"
    run_root = work_dir / "workspaces" / run_id
    if run_root.exists():
        shutil.rmtree(run_root)
    run_root.mkdir(parents=True, exist_ok=True)
    log_dir = run_root / "logs"

    if ledger is not None:
        ledger.start_run(
            run_id=run_id,
            benchmark_id=BENCHMARK_ID,
            benchmark_rev=BENCHMARK_REV,
            arm=arm,
            theory_id=arm,
            model=model,
            wave=WAVE,
        )

    all_passes: list[dict[str, Any]] = []
    timed_out = False
    winner_round: int | None = None
    r1_pub: dict[str, Any] | None = None
    r2_pub: dict[str, Any] | None = None
    eval_target: Path

    if arm == "TH-065":
        ws = run_root / "workspace"
        ws.mkdir(parents=True, exist_ok=True)
        passes, timed_out = run_3cp_build(
            ws=ws,
            prompt_texts=prompt_texts,
            log_dir=log_dir,
            model=model,
            arm_for_catalog="TH-065",
        )
        all_passes.extend(passes)
        eval_target = ws

    elif arm in ("TH-106", "TH-119"):
        ws = run_root / "workspace"
        ws.mkdir(parents=True, exist_ok=True)
        # Stage 1: standard 3-cp build (TH-106) or MapCoder 3-cp build (TH-119)
        stage1_arm = "TH-065" if arm == "TH-119" else None
        passes, timed_out = run_3cp_build(
            ws=ws,
            prompt_texts=prompt_texts,
            log_dir=log_dir,
            model=model,
            arm_for_catalog=stage1_arm,
        )
        all_passes.extend(passes)

        # Stage 2: RepoAudit demand-driven call-graph/dataflow review + fix against full SPEC.md
        if not timed_out:
            (ws / "SPEC.md").write_text(full_spec, encoding="utf-8")
            try:
                pname, pfile, ptext = get_repoaudit_pass()
                r_res = run_agy_pass(
                    ws=ws,
                    prompt_text=ptext,
                    prompt_filename=pfile,
                    log_dir=log_dir,
                    pass_name=pname,
                    model=model,
                    timeout_s=REVIEW_TIMEOUT_S,
                )
                all_passes.append(r_res)
                if r_res["timed_out"]:
                    timed_out = True
            finally:
                spec_f = ws / "SPEC.md"
                if spec_f.exists():
                    try:
                        spec_f.unlink()
                    except OSError:
                        pass
        eval_target = ws

    elif arm == "TH-116":
        r1_dir = run_root / "round1"
        r2_dir = run_root / "round2"
        r1_dir.mkdir(parents=True, exist_ok=True)
        r2_dir.mkdir(parents=True, exist_ok=True)

        # Round 1: independent full 3-cp build
        r1_passes, r1_to = run_3cp_build(
            ws=r1_dir,
            prompt_texts=prompt_texts,
            log_dir=log_dir / "round1",
            model=model,
        )
        all_passes.extend(r1_passes)
        r1_pub = eval_public_checks(r1_dir)

        # Round 2: independent full 3-cp build (zero shared context)
        r2_passes, r2_to = run_3cp_build(
            ws=r2_dir,
            prompt_texts=prompt_texts,
            log_dir=log_dir / "round2",
            model=model,
        )
        all_passes.extend(r2_passes)
        r2_pub = eval_public_checks(r2_dir)

        timed_out = r1_to or r2_to
        winner_round = select_public_argmax(r1_pub, r2_pub, r1_dir, r2_dir)
        eval_target = r1_dir if winner_round == 1 else r2_dir

    else:
        raise ValueError(f"Unsupported arm: {arm}")

    # Official held-out evaluation (ONLY on the final / winning candidate!)
    ev = eval_heldout_cp3(eval_target, run_root / "official_eval")

    total_tokens = sum(int(p.get("total_tokens") or 0) for p in all_passes)
    total_agent_wall = round(sum(float(p.get("wall_s") or 0.0) for p in all_passes), 2)
    total_wall = round(total_agent_wall + float(ev["eval_wall_s"]), 2)
    passed = int(ev["passed"])
    pass_rate = float(ev["pass_rate"])
    infra_fail = bool(ev["infrastructure_failure"])
    run_status = "failed" if infra_fail else "ok"

    if ledger is not None:
        outcomes = make_outcomes(passed, PINNED_TOTAL)
        ledger.append_outcomes(run_id, outcomes)
        comp_res = ledger.complete_run(
            run_id,
            status=run_status,
            tokens=total_tokens,
            agent_time_s=total_agent_wall,
            failure_reason="infrastructure_failure or eval timeout" if infra_fail else None,
        )
        if comp_res is None:
            log(f"[WARN] [{run_id}] ledger.complete_run failed (fail_open); will need backfill")

    rec: dict[str, Any] = {
        "run_id": run_id,
        "benchmark_id": BENCHMARK_ID,
        "benchmark_rev": BENCHMARK_REV,
        "wave": WAVE,
        "model": model,
        "arm": arm,
        "theory_id": arm,
        "sample": sample,
        "status": run_status,
        "final_passed": passed,
        "final_total": PINNED_TOTAL,
        "final_pass_rate": pass_rate,
        "pass_counts": ev["pass_counts"],
        "total_counts": ev["total_counts"],
        "infrastructure_failure": infra_fail,
        "timed_out": timed_out,
        "total_tokens": total_tokens,
        "total_agent_wall_s": total_agent_wall,
        "eval_wall_s": ev["eval_wall_s"],
        "total_wall_s": total_wall,
        "winner_round": winner_round,
        "round1_public": r1_pub,
        "round2_public": r2_pub,
        "passes": [
            {
                "pass_name": p["pass_name"],
                "rc": p["rc"],
                "timed_out": p["timed_out"],
                "wall_s": p["wall_s"],
                "turns": p["turns"],
                "total_tokens": p["total_tokens"],
            }
            for p in all_passes
        ],
    }

    with LOCK:
        results[:] = [r for r in results if r.get("run_id") != run_id]
        results.append(rec)
        results.sort(key=lambda r: (SUPPORTED_ARMS.index(r["arm"]) if r["arm"] in SUPPORTED_ARMS else 99, r["sample"]))
        results_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = results_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_path, results_path)

    extra = ""
    if winner_round is not None and r1_pub is not None and r2_pub is not None:
        extra = f" winner=R{winner_round} pub=(R1:{r1_pub['passed']}/{r1_pub['total']},R2:{r2_pub['passed']}/{r2_pub['total']})"
    log(
        f"[{run_id}] {passed}/{PINNED_TOTAL} ({pass_rate * 100:.1f}%) status={run_status}"
        f"{extra} agent_s={total_agent_wall} eval_s={ev['eval_wall_s']} tok={total_tokens} to={timed_out}"
    )
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description="Wave 16 Track 16A SlopCodeBench scb-dag_execution Runner")
    ap.add_argument("--arms", nargs="+", default=list(SUPPORTED_ARMS), choices=list(SUPPORTED_ARMS))
    ap.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:4190")
    ap.add_argument("--no-ledger", action="store_true", help="Disable Theorycraft ledger streaming")
    ap.add_argument("--force", action="store_true", help="Re-run even if run_id already ok in results JSON")
    args = ap.parse_args()

    results_path = args.results or (args.work_dir / "w16a_scb_dag_execution_results.json")
    args.work_dir.mkdir(parents=True, exist_ok=True)

    _, prompt_texts, full_spec = load_prompts()

    ledger: LedgerClient | None = None
    if not args.no_ledger:
        ledger = LedgerClient(base_url=args.ledger_url, fail_open=True)
        health = ledger.health()
        log(f"Ledger {args.ledger_url} health: {health}")

    results: list[dict[str, Any]] = []
    if results_path.exists() and not args.force:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    done_ids = {r["run_id"] for r in results if r.get("status") == "ok"}

    # Interleave arms across samples so all arms stream live early
    jobs: list[tuple[str, int]] = []
    for sample in args.samples:
        for arm in args.arms:
            rid = f"w16a-{arm.lower()}-{BENCHMARK_ID}-s{sample}"
            if rid in done_ids:
                log(f"[SKIP] {rid} already ok in {results_path}")
                continue
            jobs.append((arm, sample))

    log(
        f"Launching {len(jobs)} runs across arms={args.arms} samples={args.samples} "
        f"model={args.model} workers={args.workers}"
    )
    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [
            pool.submit(
                run_one,
                arm,
                sample,
                model=args.model,
                work_dir=args.work_dir,
                prompt_texts=prompt_texts,
                full_spec=full_spec,
                ledger=ledger,
                results=results,
                results_path=results_path,
            )
            for arm, sample in jobs
        ]
        for fut in concurrent.futures.as_completed(futs):
            fut.result()

    log(f"\n=== WAVE 16A scb-dag_execution COMPLETE in {time.monotonic() - t0:.1f}s ===")
    for arm in args.arms:
        rows = [r for r in results if r["arm"] == arm]
        if not rows:
            continue
        rates = [r["final_pass_rate"] for r in rows]
        toks = [r["total_tokens"] for r in rows]
        walls = [r["total_agent_wall_s"] for r in rows]
        log(
            f"  {arm:6s} | n={len(rows)} rates={[round(x*100,1) for x in rates]} "
            f"med={statistics.median(rates)*100:.1f}% "
            f"mean_tok={statistics.mean(toks):.0f} mean_wall={statistics.mean(walls):.1f}s"
        )


if __name__ == "__main__":
    main()
