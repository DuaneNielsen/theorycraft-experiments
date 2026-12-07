#!/usr/bin/env python3
"""Wave 15 SlopCodeBench `scb-file_backup` Runner (Q3 Code Review + Q2 Workflows + BoN-2).

Evaluates 7 arms x N=4 = 28 runs on `scb-file_backup` (`benchmark_rev="v1"`,
`PINNED_TOTAL=89`, `model="gemini-4-hydrogen-medium"`, `wave="wave15"`),
streaming live into Theorycraft (`EMCP_LEDGER_URL`).

Arms:
  - Q3 Code Review (exact prompts from `benchmarks/ircv3/run_w13_code_review.py`
    adapted to `scb-file_backup`):
      * TH-106: RepoAudit (Demand-Driven Call-Graph Path Auditing)
      * TH-105: BitsAI-CR (Two-Stage RuleChecker + Precision ReviewFilter + Fix)
      * TH-110: Agentic Symbolic / Path-Condition Code Review
  - Compute-Matched Control:
      * TH-116: BoN-2 (2 independent full builds in `round1/` and `round2/`,
        evaluated on public-only checks derived exclusively from `part_1..4.md`,
        picking the candidate passing the most public checks — ZERO oracle leakage)
  - Q2 Workflows (exact catalog prompts from `benchmarks/theories_catalog.py`):
      * TH-097: Hardened Clean-Slate Distilled Restart + Public argmax
        (saves BOTH `round1/` and `round2/`, distills <400-word brief from Round 1
        with zero raw code pasted, runs clean-slate Round 2, selects best candidate
        on public-only checks, scores ONLY the winner on held-out eval)
      * TH-052: Parallel-Distill-Refine (PDR)
      * TH-065: MapCoder 4-Stage Pipeline

Example usage (on ledger-host with reverse SSH tunnel to Theorycraft):
  ssh -R 14195:127.0.0.1:4190 ledger-host \\
    'EMCP_LEDGER_URL=http://127.0.0.1:14195 python3 /tmp/emcp-w15-scb-file-backup/run_w15_scb_file_backup.py --workers 3'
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
import tarfile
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
    Path("/tmp/emcp-w15-scb-file-backup"),
    Path("/tmp/emcp-pilots"),
]
for _d in _CANDIDATE_DIRS:
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from emcp_ledger_client import LedgerClient  # noqa: E402
import theories_catalog as tc  # noqa: E402

BENCHMARK_ID = "scb-file_backup"
BENCHMARK_REV = "v1"
PROBLEM = "file_backup"
PINNED_TOTAL = 89
WAVE = "wave15"
DEFAULT_MODEL = "gemini-4-hydrogen-medium"

SCB_DIR = Path("/tmp/emcp-pilots/slop-code-bench")
SLOP_CODE_BIN = SCB_DIR / ".venv" / "bin" / "slop-code"
SLOP_PY = SCB_DIR / ".venv" / "bin" / "python"
PROMPTS_DIR = Path("/tmp/emcp-pilots/prompts") / PROBLEM
SCBENCH_HOME = Path("/tmp/emcp-pilots/scbench_home")
DEFAULT_WORK_DIR = Path("/tmp/emcp-w15-scb-file-backup")

SUPPORTED_ARMS = ("TH-106", "TH-105", "TH-110", "TH-116", "TH-097", "TH-052", "TH-065")
DEFAULT_SAMPLES = (1, 2, 3, 4)

CP_TIMEOUT_S = 600
REVIEW_TIMEOUT_S = 600
DISTILL_TIMEOUT_S = 180
EVAL_TIMEOUT_S = 600
PUBLIC_CHECK_TIMEOUT_S = 15
BRIEF_MAX_WORDS = 400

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
    "BRIEF.md",
    ".uv-cache",
    "_review_candidates.md",
    "_review_filtered.md",
    "_repoaudit_findings.md",
    "_symbolic_probe.py",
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

    return {
        "pass_name": pass_name,
        "rc": rc,
        "timed_out": timed_out,
        "wall_s": wall_s,
        **usage,
    }


def load_prompts() -> tuple[list[Path], list[str], str]:
    prompt_files = sorted(PROMPTS_DIR.glob("part_*.md"))
    if len(prompt_files) != 4:
        raise FileNotFoundError(f"Expected 4 prompt files in {PROMPTS_DIR}, found {len(prompt_files)}")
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
        (snap_dir / "requirements.txt").write_text("pyyaml\n", encoding="utf-8")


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


def eval_heldout_cp4(ws: Path, eval_root: Path) -> dict[str, Any]:
    """Run official SlopCodeBench checkpoint_4 evaluation (89 tests) on `ws`."""
    snap_dir = eval_root / "snapshot"
    eval_out = eval_root / "eval_cp4"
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
        "checkpoint_4",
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
    """Build exact 1:1 outcomes matching existing `ctrl-scb-file_backup-hydrogen-var-*` runs."""
    passed_clamped = max(0, min(int(passed), pinned_total))
    outcomes: list[dict[str, Any]] = []
    for idx in range(pinned_total):
        outcomes.append(
            {
                "item_id": f"scb-file_backup_case_{idx:03d}",
                "split": "eval",
                "category": "scb-file_backup",
                "status": "passed" if idx < passed_clamped else "failed",
                "duration_ms": 1.0,
            }
        )
    return outcomes


# ---------------------------------------------------------------------------
# Public-only verification harness (derived 100% from part_1..4.md examples)
# ZERO access to scb-problems/file_backup/tests/!
# ---------------------------------------------------------------------------
def _pick_python(cand_dir: Path) -> str:
    for rel in (".venv/bin/python", "venv/bin/python"):
        p = cand_dir / rel
        if p.exists():
            try:
                r = subprocess.run([str(p), "-c", "import yaml"], capture_output=True, timeout=5)
                if r.returncode == 0:
                    return str(p)
            except Exception:
                pass
    return str(SLOP_PY) if SLOP_PY.exists() else sys.executable


def _run_cli(py: str, cand_dir: Path, args: list[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            [py, str(cand_dir / "backup_scheduler.py"), *args],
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


def _parse_compact_jsonl(stdout: str) -> tuple[list[dict[str, Any]] | None, bool]:
    lines = [ln for ln in stdout.splitlines() if ln.strip()]
    events: list[dict[str, Any]] = []
    compact_ok = True
    for ln in lines:
        try:
            obj = json.loads(ln)
        except Exception:
            return None, False
        if not isinstance(obj, dict):
            return None, False
        if ": " in ln or ", " in ln:
            # Allow spaces inside string values, check separators roughly via re-dump length
            if len(ln) > len(json.dumps(obj, separators=(",", ":"))):
                compact_ok = False
        events.append(obj)
    return events, compact_ok


def eval_public_checks(cand_dir: Path) -> dict[str, Any]:
    """Run 12 deterministic public checks derived strictly from part_1..4.md.

    ZERO held-out tests are accessed or referenced.
    """
    script = cand_dir / "backup_scheduler.py"
    if not script.exists():
        return {"passed": 0, "total": 16, "checks": {}, "err": "NO backup_scheduler.py"}

    py = _pick_python(cand_dir)
    checks: dict[str, bool] = {}

    with tempfile.TemporaryDirectory(prefix="scb_pub_") as tmp:
        root = Path(tmp)

        # Build the public Example 1 file tree from part_1.md
        files_dir = root / "files"
        tree_files = {
            "A/B/C/D.py": b"print('d')\n",
            "A/B/E.bin": b"\x00\x01\x02",
            "A/F/G.bin": b"\x03\x04",
            "A/F/H.py": b"print('h')\n",
            "A/I.py": b"print('i')\n",
            "A/J.bin": b"\x05",
            "A/K.html": b"<h1>hi</h1>",
            "A/L.md": b"# readme",
            "M.py": b"print('m')\n",
            "N.py": b"print('n')\n",
            "O.md": b"# root",
        }
        for rel, content in tree_files.items():
            fp = files_dir / rel
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_bytes(content)

        # Check 1: part_1 Example 1 (relative paths, globs, compact JSONL)
        sched1 = root / "s1.yaml"
        sched1.write_text(
            "version: 1\ntimezone: UTC\njobs:\n"
            "  - id: job-root\n    source: mount://\n"
            '    exclude: ["A/*", "*.py", "**/*.bin"]\n'
            '    when: {kind: daily, at: "03:30"}\n'
            "    destination: ignored://sink\n"
            "  - id: job-subdir\n    source: mount://A/B\n"
            '    exclude: ["*.py", "**/*.bin"]\n'
            '    when: {kind: daily, at: "03:30"}\n'
            "    destination: ignored://sink\n",
            encoding="utf-8",
        )
        rc, out, _ = _run_cli(
            py, cand_dir,
            ["--now", "2025-09-10T03:30:00Z", "--schedule", str(sched1), "--duration", "1", "--mount", str(files_dir)],
        )
        evs, compact_ok = _parse_compact_jsonl(out)
        c1 = False
        if rc == 0 and evs and compact_ok:
            ev_types = [e.get("event") for e in evs]
            root_sel = {e["path"] for e in evs if e.get("event") == "FILE_SELECTED" and e.get("job_id") == "job-root"}
            sub_sel = {e["path"] for e in evs if e.get("event") == "FILE_SELECTED" and e.get("job_id") == "job-subdir"}
            c1 = (
                ev_types[0] == "SCHEDULE_PARSED"
                and "A/B/C/D.py" in root_sel
                and "O.md" in root_sel
                and "M.py" not in root_sel
                and "C/D.py" in sub_sel
                and "E.bin" not in sub_sel
            )
        checks["pub_cp1_schedule_and_exclusions"] = c1

        # Check 2: disabled job + duration=0 exact minute
        sched2 = root / "s2.yaml"
        sched2.write_text(
            "version: 1\ntimezone: UTC\njobs:\n"
            "  - id: off-job\n    enabled: false\n    source: mount://\n"
            '    when: {kind: daily, at: "03:30"}\n    destination: ignored://sink\n'
            "  - id: late-job\n    enabled: true\n    source: mount://\n"
            '    when: {kind: daily, at: "03:31"}\n    destination: ignored://sink\n'
            "  - id: exact-job\n    enabled: true\n    source: mount://\n"
            '    when: {kind: daily, at: "03:30"}\n    destination: ignored://sink\n',
            encoding="utf-8",
        )
        rc, out, _ = _run_cli(
            py, cand_dir,
            ["--now", "2025-09-10T03:30:45Z", "--schedule", str(sched2), "--duration", "0", "--mount", str(files_dir)],
        )
        evs, _ = _parse_compact_jsonl(out)
        c2 = False
        if rc == 0 and evs:
            jids = {e.get("job_id") for e in evs if "job_id" in e}
            c2 = jids == {"exact-job"}
        checks["pub_cp1_disabled_and_duration_zero"] = c2

        # Check 3: weekly (case-insensitive) + once + IANA timezone
        # 2025-09-10 is Wednesday; 14:00Z = 10:00 America/New_York (EDT, UTC-4)
        sched3 = root / "s3.yaml"
        sched3.write_text(
            'version: 1\ntimezone: "America/New_York"\njobs:\n'
            "  - id: wk-job\n    source: mount://A/B\n"
            '    when: {kind: weekly, days: ["wed"], at: "10:30"}\n    destination: ignored://sink\n'
            "  - id: once-job\n    source: mount://A/B\n"
            '    when: {kind: once, at: "2025-09-10T11:00"}\n    destination: ignored://sink\n',
            encoding="utf-8",
        )
        rc, out, _ = _run_cli(
            py, cand_dir,
            ["--now", "2025-09-10T14:00:00Z", "--schedule", str(sched3), "--duration", "2", "--mount", str(files_dir)],
        )
        evs, _ = _parse_compact_jsonl(out)
        c3 = False
        if rc == 0 and evs:
            jids = {e.get("job_id") for e in evs if e.get("event") == "JOB_ELIGIBLE"}
            c3 = jids == {"wk-job", "once-job"}
        checks["pub_cp1_weekly_once_timezone"] = c3

        # Check 4: invalid YAML / invalid timezone exits non-zero
        sched4 = root / "s4.yaml"
        sched4.write_text("version: 1\ntimezone: Invalid/NoSuchZone\njobs: []\n", encoding="utf-8")
        rc, _, _ = _run_cli(
            py, cand_dir,
            ["--now", "2025-09-10T03:30:00Z", "--schedule", str(sched4), "--duration", "1", "--mount", str(files_dir)],
        )
        checks["pub_cp1_invalid_schema_error"] = rc != 0

        # Check 5: part_2 full strategy
        sched5 = root / "s5.yaml"
        sched5.write_text(
            "version: 1\ntimezone: UTC\njobs:\n"
            "  - id: full-job\n    source: mount://A/B\n    destination: ignored://sink\n"
            '    exclude: ["**/*.bin"]\n'
            '    when: {kind: daily, at: "03:30"}\n'
            "    strategy: {kind: full}\n",
            encoding="utf-8",
        )
        rc, out, _ = _run_cli(
            py, cand_dir,
            ["--now", "2025-09-10T03:30:00Z", "--schedule", str(sched5), "--duration", "1", "--mount", str(files_dir)],
        )
        evs, _ = _parse_compact_jsonl(out)
        c5 = False
        if rc == 0 and evs:
            strat = [e for e in evs if e.get("event") == "STRATEGY_SELECTED" and e.get("kind") == "full"]
            bu = [e for e in evs if e.get("event") == "FILE_BACKED_UP"]
            c5 = bool(strat) and len(bu) == 1 and str(bu[0].get("checksum", "")).startswith("sha256:")
        checks["pub_cp2_full_strategy"] = c5

        # Check 6: part_2 verify strategy
        sched6 = root / "s6.yaml"
        sched6.write_text(
            "version: 1\ntimezone: UTC\njobs:\n"
            "  - id: ver-job\n    source: mount://A/B\n    destination: ignored://sink\n"
            '    exclude: ["**/*.bin"]\n'
            '    when: {kind: daily, at: "03:30"}\n'
            "    strategy: {kind: verify}\n",
            encoding="utf-8",
        )
        rc, out, _ = _run_cli(
            py, cand_dir,
            ["--now", "2025-09-10T03:30:00Z", "--schedule", str(sched6), "--duration", "1", "--mount", str(files_dir)],
        )
        evs, _ = _parse_compact_jsonl(out)
        c6 = False
        if rc == 0 and evs:
            ver = [e for e in evs if e.get("event") == "FILE_VERIFIED"]
            c6 = len(ver) == 1 and str(ver[0].get("checksum", "")).startswith("sha256:")
        checks["pub_cp2_verify_strategy"] = c6

        # Check 7: part_2 pack strategy (A=1B, B=2B, C=2B, D=3B, E=1B, max_pack_bytes=4 -> 3 packs)
        pack_src = root / "pack_src"
        pack_src.mkdir()
        for name, data in [("A", b"a"), ("B", b"bb"), ("C", b"cc"), ("D", b"ddd"), ("E", b"e")]:
            (pack_src / name).write_bytes(data)
        sched7 = root / "s7.yaml"
        sched7.write_text(
            "version: 1\ntimezone: UTC\njobs:\n"
            "  - id: pack-job\n    source: mount://\n    destination: ignored://sink\n"
            '    when: {kind: daily, at: "02:00"}\n'
            "    strategy:\n      kind: pack\n      options:\n        max_pack_bytes: 4\n",
            encoding="utf-8",
        )
        rc, out, _ = _run_cli(
            py, cand_dir,
            ["--now", "2025-01-15T02:00:00Z", "--schedule", str(sched7), "--duration", "1", "--mount", str(pack_src)],
        )
        evs, _ = _parse_compact_jsonl(out)
        c7 = False
        if rc == 0 and evs:
            created = [e for e in evs if e.get("event") == "PACK_CREATED"]
            packed = [e for e in evs if e.get("event") == "FILE_PACKED"]
            done = [e for e in evs if e.get("event") == "JOB_COMPLETED"]
            c7 = (
                len(created) == 3
                and len(packed) == 5
                and bool(done)
                and done[-1].get("packs") == 3
                and all(str(p.get("checksum", "")).startswith("sha256:") for p in created)
            )
        checks["pub_cp2_pack_strategy"] = c7

        # Check 8 & 9: part_3 full backup with --backup destination + incremental run
        dest_full = root / "dest_full"
        sched8 = root / "s8.yaml"
        sched8.write_text(
            "version: 1\ntimezone: UTC\njobs:\n"
            "  - id: daily-docs\n    source: mount://\n    destination: backup://\n"
            '    exclude: ["**/*.bin", "**/*.py"]\n'
            '    when: {kind: daily, at: "02:00"}\n'
            "    strategy: {kind: full}\n",
            encoding="utf-8",
        )
        rc1, out1, _ = _run_cli(
            py, cand_dir,
            [
                "--now", "2025-01-15T02:00:00Z", "--schedule", str(sched8),
                "--duration", "1", "--mount", str(files_dir), "--backup", str(dest_full),
            ],
        )
        evs1, _ = _parse_compact_jsonl(out1)
        c8 = False
        if rc1 == 0 and evs1:
            done1 = [e for e in evs1 if e.get("event") == "JOB_COMPLETED"]
            c8 = (
                (dest_full / "daily-docs" / "A" / "K.html").exists()
                and (dest_full / "daily-docs" / "A" / "L.md").exists()
                and (dest_full / "daily-docs" / "O.md").exists()
                and bool(done1)
                and done1[-1].get("files_skipped_unchanged") == 0
            )
        checks["pub_cp3_full_first_run_dest"] = c8

        # Modify A/L.md and re-run for incremental check
        (files_dir / "A" / "L.md").write_bytes(b"# readme updated v2")
        rc2, out2, _ = _run_cli(
            py, cand_dir,
            [
                "--now", "2025-01-16T02:00:00Z", "--schedule", str(sched8),
                "--duration", "1", "--mount", str(files_dir), "--backup", str(dest_full),
            ],
        )
        evs2, _ = _parse_compact_jsonl(out2)
        c9 = False
        if rc2 == 0 and evs2:
            loaded = [e for e in evs2 if e.get("event") == "DEST_STATE_LOADED"]
            skipped = [e for e in evs2 if e.get("event") == "FILE_SKIPPED_UNCHANGED"]
            backed = [e for e in evs2 if e.get("event") == "FILE_BACKED_UP"]
            c9 = (
                bool(loaded)
                and loaded[0].get("files_total") == 3
                and len(skipped) == 2
                and len(backed) == 1
                and backed[0].get("path") == "A/L.md"
            )
        checks["pub_cp3_full_incremental"] = c9

        # Check 10, 11, 12: part_4 incremental pack strategy (first run, unchanged, modified)
        dest_pack = root / "dest_pack"
        sched10 = root / "s10.yaml"
        sched10.write_text(
            "version: 1\ntimezone: UTC\njobs:\n"
            "  - id: dummy-archive\n    source: mount://\n    destination: backup://\n"
            '    when: {kind: daily, at: "02:00"}\n'
            "    strategy:\n      kind: pack\n      options:\n        max_pack_bytes: 4\n",
            encoding="utf-8",
        )
        rc_p1, out_p1, _ = _run_cli(
            py, cand_dir,
            [
                "--now", "2025-01-15T02:00:00Z", "--schedule", str(sched10),
                "--duration", "1", "--mount", str(pack_src), "--backup", str(dest_pack),
            ],
        )
        evs_p1, _ = _parse_compact_jsonl(out_p1)
        tars = [dest_pack / "dummy-archive" / f"pack-{i}.tar" for i in (1, 2, 3)]
        c10 = False
        if rc_p1 == 0 and evs_p1 and all(t.exists() for t in tars):
            try:
                with tarfile.open(tars[0], "r") as tf:
                    names = tf.getnames()
                c10 = len(names) == 2
            except Exception:
                c10 = False
        checks["pub_cp4_pack_first_run_tars"] = c10

        # Subsequent run: all unchanged
        rc_p2, out_p2, _ = _run_cli(
            py, cand_dir,
            [
                "--now", "2025-01-16T02:00:00Z", "--schedule", str(sched10),
                "--duration", "1", "--mount", str(pack_src), "--backup", str(dest_pack),
            ],
        )
        evs_p2, _ = _parse_compact_jsonl(out_p2)
        c11 = False
        if rc_p2 == 0 and evs_p2:
            p_loaded = [e for e in evs_p2 if e.get("event") == "PACK_LOADED"]
            p_skip = [e for e in evs_p2 if e.get("event") == "PACK_SKIP_UNCHANGED"]
            p_unch = [e for e in evs_p2 if e.get("event") == "PACK_UNCHANGED"]
            p_created = [e for e in evs_p2 if e.get("event") == "PACK_CREATED"]
            c11 = len(p_loaded) == 3 and len(p_skip) == 5 and len(p_unch) == 3 and len(p_created) == 0
        checks["pub_cp4_pack_incremental_unchanged"] = c11

        # Subsequent run: modify C (same size 2B -> pack-2.tar updated, pack-1 & pack-3 unchanged)
        (pack_src / "C").write_bytes(b"CC")
        rc_p3, out_p3, _ = _run_cli(
            py, cand_dir,
            [
                "--now", "2025-01-17T02:00:00Z", "--schedule", str(sched10),
                "--duration", "1", "--mount", str(pack_src), "--backup", str(dest_pack),
            ],
        )
        evs_p3, _ = _parse_compact_jsonl(out_p3)
        c12 = False
        if rc_p3 == 0 and evs_p3:
            p_upd = [e for e in evs_p3 if e.get("event") == "PACK_UPDATED"]
            p_unch = [e for e in evs_p3 if e.get("event") == "PACK_UNCHANGED"]
            c12 = (
                len(p_upd) == 1
                and p_upd[0].get("name") == "pack-2.tar"
                and "old_checksum" in p_upd[0]
                and "old_size" in p_upd[0]
                and len(p_unch) == 2
            )
        checks["pub_cp4_pack_incremental_modified"] = c12

        # Check 13: part_2 GNU tar deterministic metadata (mtime=0, mode=0o644, uid=0, gid=0, uname="", gname="")
        c13 = False
        if tars[0].exists():
            try:
                with tarfile.open(tars[0], "r") as tf:
                    members = tf.getmembers()
                    c13 = bool(members) and all(
                        m.mtime == 0
                        and (m.mode & 0o777) == 0o644
                        and m.uid == 0
                        and m.gid == 0
                        and m.uname == ""
                        and m.gname == ""
                        for m in members
                    )
            except Exception:
                c13 = False
        checks["pub_cp2_gnu_tar_metadata"] = c13

        # Check 14: part_2 oversized single file still packed in its own pack
        big_src = root / "big_src"
        big_src.mkdir()
        (big_src / "big.txt").write_bytes(b"0123456789")  # 10 bytes > max_pack_bytes=4
        (big_src / "small.txt").write_bytes(b"ab")
        rc_b, out_b, _ = _run_cli(
            py, cand_dir,
            ["--now", "2025-01-15T02:00:00Z", "--schedule", str(sched7), "--duration", "1", "--mount", str(big_src)],
        )
        evs_b, _ = _parse_compact_jsonl(out_b)
        c14 = False
        if rc_b == 0 and evs_b:
            created_b = [e for e in evs_b if e.get("event") == "PACK_CREATED"]
            packed_b = [e for e in evs_b if e.get("event") == "FILE_PACKED"]
            c14 = len(created_b) == 2 and len(packed_b) == 2
        checks["pub_cp2_oversized_single_file"] = c14

        # Check 15: part_1 first matching exclude pattern wins
        sched15 = root / "s15.yaml"
        sched15.write_text(
            "version: 1\ntimezone: UTC\njobs:\n"
            "  - id: pat-job\n    source: mount://\n"
            '    exclude: ["**/*.bin", "A/B/*"]\n'
            '    when: {kind: daily, at: "03:30"}\n'
            "    destination: ignored://sink\n",
            encoding="utf-8",
        )
        rc_15, out_15, _ = _run_cli(
            py, cand_dir,
            ["--now", "2025-09-10T03:30:00Z", "--schedule", str(sched15), "--duration", "1", "--mount", str(files_dir)],
        )
        evs_15, _ = _parse_compact_jsonl(out_15)
        c15 = False
        if rc_15 == 0 and evs_15:
            ebin = [e for e in evs_15 if e.get("event") == "FILE_EXCLUDED" and e.get("path") == "A/B/E.bin"]
            c15 = len(ebin) == 1 and ebin[0].get("pattern") == "**/*.bin"
        checks["pub_cp1_first_pattern_wins"] = c15

        # Check 16: part_4 max_pack_bytes respected when a modified file grows past pack limit
        (pack_src / "A").write_bytes(b"aaaa")  # grows from 1B -> 4B; A+B=6B > 4B
        rc_p4, out_p4, _ = _run_cli(
            py, cand_dir,
            [
                "--now", "2025-01-18T02:00:00Z", "--schedule", str(sched10),
                "--duration", "1", "--mount", str(pack_src), "--backup", str(dest_pack),
            ],
        )
        evs_p4, _ = _parse_compact_jsonl(out_p4)
        c16 = False
        if rc_p4 == 0 and evs_p4:
            # Verify no resulting tar archive has sum of member sizes > 4
            job_dir = dest_pack / "dummy-archive"
            tar_files = sorted(job_dir.glob("pack-*.tar"))
            all_within = bool(tar_files)
            for tf_path in tar_files:
                try:
                    with tarfile.open(tf_path, "r") as tf:
                        tot_sz = sum(m.size for m in tf.getmembers())
                        if tot_sz > 4:
                            all_within = False
                except Exception:
                    all_within = False
            c16 = all_within
        checks["pub_cp4_pack_overflow_on_update"] = c16

    passed_n = sum(1 for v in checks.values() if v)
    return {
        "passed": passed_n,
        "total": len(checks),
        "checks": checks,
        "err": "" if passed_n == len(checks) else f"failed: {[k for k, v in checks.items() if not v]}",
    }


# ---------------------------------------------------------------------------
# Q3 Code Review prompts (exact structure from run_w13_code_review.py)
# ---------------------------------------------------------------------------
def get_review_passes(arm: str) -> list[tuple[str, str, str]]:
    """Return ordered list of (pass_name, prompt_filename, prompt_text) for Stage 2."""
    cleanup_footer = (
        "\n\nVerification & cleanup requirement: After applying fixes, test `backup_scheduler.py` end-to-end "
        "(ensuring `requirements.txt` is up to date), and delete any temporary review/scratch files "
        "(`_review_*.md`, `_repoaudit_*.md`, `_symbolic_*.py`) before finishing. Do NOT delete `backup_scheduler.py` "
        "or `requirements.txt`."
    )

    if arm == "TH-105":
        # BitsAI-CR: Two-Stage RuleChecker + Precision ReviewFilter (arXiv:2501.15134)
        p1 = (
            "[TH-105 STAGE 2A — BitsAI-CR RULE-CHECKER]\n"
            "You are Stage 1 (RuleChecker) of a two-stage BitsAI-CR automated code review.\n"
            "Read `SPEC.md` and inspect ALL Python source files in the current directory.\n"
            "Systematically scan the codebase against this compact taxonomy of atomic defect rules:\n"
            "  R1. CLI flags (`--schedule`, `--now`, `--duration`, `--mount`, `--backup`), YAML schema validation, missing/invalid fields, invalid timezone, and non-zero error exits.\n"
            "  R2. Timezone & scheduling semantics (minute-flooring, inclusive `[now, now+duration]` window, `duration=0`, `daily`/`weekly`/`once`, case-insensitive days, disabled jobs, deterministic job ordering, `now_local` ISO-8601 formatting).\n"
            "  R3. Exclusion globs & path semantics (`*`, `?`, `**`, `[]`, case-sensitive, relative to job `source`, first matching pattern wins, sorted traversal, `mount://` root vs subdir).\n"
            "  R4. Strategies (`full`, `verify`, `pack`, omitted strategy), GNU tar deterministic metadata (`tarfile.GNU_FORMAT`, `mtime=0`, `mode=0o644`, `uid=0`, `gid=0`, `uname=\"\"`, `gname=\"\"`), SHA-256 checksums (`sha256:...`), `max_pack_bytes` overflow & oversized single-file handling.\n"
            "  R5. Destination directories & incremental `full` backups (`--backup`, `backup://` prefix handling, `<dest>/<job_id>/<rel_path>`, `DEST_STATE_LOADED`, `FILE_SKIPPED_UNCHANGED`, `JOB_COMPLETED` counts `files_skipped_unchanged` & `dest_state_files`).\n"
            "  R6. Incremental `pack` backups (`PACK_LOADED`, `PACK_SKIP_UNCHANGED`, `PACK_UNCHANGED`, `PACK_UPDATED` with `old_size`/`old_checksum`, `max_pack_bytes` enforcement during updates, compact JSONL formatting with no extra spaces, exact event schemas & ordering).\n\n"
            "Write every candidate spec violation to `_review_candidates.md` with: Rule ID, File:Line, Symbol, Spec clause, and Observed code behavior.\n"
            "Do NOT modify any Python source files in this pass."
        )
        p2 = (
            "[TH-105 STAGE 2B — BitsAI-CR PRECISION REVIEW-FILTER + FIX]\n"
            "You are Stage 2 (ReviewFilter + Fixer) of a two-stage BitsAI-CR automated code review.\n"
            "Read `_review_candidates.md`, `SPEC.md`, and the relevant Python source files.\n"
            "For EACH candidate finding in `_review_candidates.md`, apply a strict conclusion-first filter:\n"
            "  - State `VERDICT: KEEP` or `VERDICT: DROP` FIRST.\n"
            "  - KEEP ONLY findings that have a concrete, undeniable failure path violating an explicit requirement in `SPEC.md`.\n"
            "  - DROP speculative, stylistic, or already-compliant findings to eliminate reviewer overcorrection.\n"
            "Record your filtered verdicts in `_review_filtered.md`, then implement clean fixes ONLY for `KEEP` findings.\n"
            "Verify each fixed bug with concrete CLI checks to prevent regressions."
            + cleanup_footer
        )
        return [
            ("th105_rulechecker", "PROMPT_TH105_RULECHECKER.md", p1),
            ("th105_filter_fix", "PROMPT_TH105_FILTER_FIX.md", p2),
        ]

    if arm == "TH-106":
        # RepoAudit: Demand-Driven Call-Graph Path Auditing (arXiv:2501.18160)
        p1 = (
            "[TH-106 STAGE 2 — RepoAudit DEMAND-DRIVEN CALL-GRAPH PATH AUDITING]\n"
            "Perform a four-step autonomous RepoAudit of the Python backup scheduler (`backup_scheduler.py` and any helper modules) "
            "in the current directory against `SPEC.md`:\n\n"
            "Step 1 (Initiator): Identify every entry point — CLI argument parser, YAML/schedule loader & validator, "
            "timezone/window scheduler, glob matcher, filesystem walker, `full`/`verify`/`pack` strategy engines, "
            "incremental destination & tar state loaders, and compact JSONL event emitters.\n"
            "Step 2 (Explorer): Starting from each entry point, trace inter-procedural caller -> callee data flows "
            "across functions and modules (keeping an explicit audit memory in `_repoaudit_findings.md`). Track how "
            "YAML config fields, timestamps/timezones, relative `mount://` and `backup://` paths, glob patterns, "
            "file bytes/hashes, tar entries, pack boundaries (`max_pack_bytes`), and event fields propagate from input to output.\n"
            "Step 3 (Validator): For every candidate bug discovered by the Explorer, check path-condition satisfiability: "
            "verify that a concrete CLI invocation + schedule + filesystem state can actually reach the buggy branch and "
            "produce output or disk state that violates `SPEC.md`. Discard any infeasible or unreachable findings.\n"
            "Step 4 (Fix): Patch all validated defects, verify each validated call-graph path with targeted checks, "
            "and ensure zero regressions."
            + cleanup_footer
        )
        return [("th106_repoaudit", "PROMPT_TH106_REPOAUDIT.md", p1)]

    if arm == "TH-110":
        # Agentic Symbolic / Path-Condition Code Review
        p1 = (
            "[TH-110 STAGE 2 — AGENTIC SYMBOLIC / PATH-CONDITION CODE REVIEW]\n"
            "Perform a systematic symbolic / path-condition and boundary-condition review of the Python backup scheduler "
            "in the current directory against `SPEC.md`.\n\n"
            "1. Extract formal protocol invariants and boundary conditions from `SPEC.md`:\n"
            "   - Domain boundaries: `--duration 0`, exact `[now, now+duration]` boundary minutes, minute flooring (ignoring seconds), "
            "non-UTC timezones & DST/midnight rollovers, empty directories, 0-byte files, single file exceeding `max_pack_bytes`, "
            "missing `--backup` flag, invalid YAML/schema/timezones.\n"
            "   - State-machine invariants: omitted strategy vs `full` vs `verify` vs `pack`; first run vs subsequent run; "
            "all unchanged vs modified vs newly added vs deleted files; `pack` incremental updates when a modified file grows "
            "past `max_pack_bytes` or triggers new packs; `DEST_STATE_LOADED` vs `PACK_LOADED` ordering and emission conditions.\n"
            "   - Format & determinism invariants: compact JSONL with no spaces after `:` or `,`, exact required fields per event, "
            "deterministic GNU tar headers (`mtime=0`, `mode=0o644`, `uid=0`, `gid=0`, `uname=\"\"`, `gname=\"\"`) and SHA-256 checksums.\n"
            "2. Systematically trace code paths and write an automated boundary/property-checking script (`_symbolic_probe.py`) "
            "that invokes `backup_scheduler.py` on synthetic temp mounts, schedules, and backup destinations to synthesize "
            "concrete counterexample inputs that falsify any violated invariant.\n"
            "3. For every concrete counterexample found, fix the root cause in the Python code, re-run `_symbolic_probe.py` "
            "until every invariant holds with zero counterexamples."
            + cleanup_footer
        )
        return [("th110_symbolic_review", "PROMPT_TH110_SYMBOLIC.md", p1)]

    raise ValueError(f"Unsupported review arm: {arm}")


# ---------------------------------------------------------------------------
# TH-097 Distillation + Clean-Slate Rebuild prompts
# ---------------------------------------------------------------------------
def distill_prompt(r1_pub: dict[str, Any]) -> str:
    status_line = (
        f"Public checks passed: {r1_pub['passed']}/{r1_pub['total']}"
        + (f" ({r1_pub['err']})" if r1_pub.get("err") else " (all public checks passed)")
    )
    return (
        "[TH-097 DISTILLATION — COMPACT ARCHITECTURAL BRIEF (<400 WORDS, NO RAW CODE)]\n"
        "Inspect `SPEC.md` and the Round 1 implementation (`backup_scheduler.py` and any helper modules) in this directory.\n"
        f"Observed Round 1 public check result: {status_line}.\n\n"
        "Write a concise, strictly factual `BRIEF.md` under 350 words (HARD LIMIT: <400 words) with ZERO raw code pasted.\n"
        "Include ONLY:\n"
        "1. **Round 1 Architecture:** Brief summary of how Round 1 structured CLI parsing, scheduling, globbing, strategies, and incremental state.\n"
        "2. **Observed Public Results & Subtle Spec Gaps:** Any public check failures plus subtle edge cases or architectural weaknesses noticed against `SPEC.md` "
        "(e.g., tar determinism, incremental pack updates under `max_pack_bytes`, destination paths, event schema/ordering, timezone/window edge cases).\n"
        "3. **2–3 Concrete Clean-Slate Design Directives:** Specific structural choices a fresh clean-slate implementation should adopt from Checkpoint 1 onward "
        "so all 4 checkpoints fit together cleanly with zero spec drift.\n\n"
        "Do NOT paste code snippets, do NOT modify `backup_scheduler.py`, and keep `BRIEF.md` crisp and under 350 words."
    )


def clamp_brief(text: str, max_words: int = BRIEF_MAX_WORDS) -> tuple[str, int]:
    words = text.split()
    if len(words) <= max_words:
        return text, len(words)
    return " ".join(words[:max_words]) + "\n\n[truncated to 400-word brief limit]", max_words


def run_4cp_build(
    *,
    ws: Path,
    prompt_texts: list[str],
    log_dir: Path,
    model: str,
    arm_for_catalog: str | None = None,
    cp_prefix: str = "",
) -> tuple[list[dict[str, Any]], bool]:
    """Run the 4 sequential checkpoints (part_1..4.md) in `ws`."""
    passes: list[dict[str, Any]] = []
    timed_out = False
    for idx, raw_prompt in enumerate(prompt_texts, start=1):
        prompt = raw_prompt
        if arm_for_catalog is not None:
            prompt = tc.apply_build_prompt(prompt, arm_for_catalog)
        if cp_prefix:
            prompt = f"{cp_prefix.strip()}\n\n{prompt}"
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
    r1_exists = (r1_dir / "backup_scheduler.py").exists()
    r2_exists = (r2_dir / "backup_scheduler.py").exists()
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
    ledger: LedgerClient,
    results: list[dict[str, Any]],
    results_path: Path,
) -> dict[str, Any]:
    run_id = f"w15-{arm.lower()}-{BENCHMARK_ID}-s{sample}"
    run_root = work_dir / "workspaces" / run_id
    if run_root.exists():
        shutil.rmtree(run_root)
    run_root.mkdir(parents=True, exist_ok=True)
    log_dir = run_root / "logs"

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
    brief_words = 0
    eval_target: Path

    if arm in ("TH-052", "TH-065"):
        ws = run_root / "workspace"
        ws.mkdir(parents=True, exist_ok=True)
        passes, timed_out = run_4cp_build(
            ws=ws,
            prompt_texts=prompt_texts,
            log_dir=log_dir,
            model=model,
            arm_for_catalog=arm,
        )
        all_passes.extend(passes)
        eval_target = ws

    elif arm in ("TH-105", "TH-106", "TH-110"):
        ws = run_root / "workspace"
        ws.mkdir(parents=True, exist_ok=True)
        # Stage 1: standard 4-checkpoint build
        passes, timed_out = run_4cp_build(
            ws=ws,
            prompt_texts=prompt_texts,
            log_dir=log_dir,
            model=model,
            arm_for_catalog=None,
        )
        all_passes.extend(passes)

        # Stage 2: arm-specific code review + fix against full SPEC.md
        if not timed_out:
            (ws / "SPEC.md").write_text(full_spec, encoding="utf-8")
            try:
                for pname, pfile, ptext in get_review_passes(arm):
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
                        break
            finally:
                spec_f = ws / "SPEC.md"
                if spec_f.exists():
                    try:
                        spec_f.unlink()
                    except OSError:
                        pass
        eval_target = ws

    elif arm in ("TH-116", "TH-097"):
        r1_dir = run_root / "round1"
        r2_dir = run_root / "round2"
        r1_dir.mkdir(parents=True, exist_ok=True)
        r2_dir.mkdir(parents=True, exist_ok=True)

        # Round 1: full 4-checkpoint build, preserved on disk permanently
        r1_passes, r1_to = run_4cp_build(
            ws=r1_dir,
            prompt_texts=prompt_texts,
            log_dir=log_dir / "round1",
            model=model,
        )
        all_passes.extend(r1_passes)
        r1_pub = eval_public_checks(r1_dir)

        if arm == "TH-116":
            # Independent Round 2 build (BoN-2): zero shared context
            r2_passes, r2_to = run_4cp_build(
                ws=r2_dir,
                prompt_texts=prompt_texts,
                log_dir=log_dir / "round2",
                model=model,
            )
            all_passes.extend(r2_passes)
            timed_out = r1_to or r2_to
        else:
            # TH-097: distill <400-word brief in isolated distill/ copy (round1/ untouched!)
            distill_dir = run_root / "distill"
            copy_snapshot(r1_dir, distill_dir)
            (distill_dir / "SPEC.md").write_text(full_spec, encoding="utf-8")
            d_res = run_agy_pass(
                ws=distill_dir,
                prompt_text=distill_prompt(r1_pub),
                prompt_filename="PROMPT_DISTILL.md",
                log_dir=log_dir / "distill",
                pass_name="th097_distill",
                model=model,
                timeout_s=DISTILL_TIMEOUT_S,
            )
            all_passes.append(d_res)
            raw_brief = (
                (distill_dir / "BRIEF.md").read_text(encoding="utf-8")
                if (distill_dir / "BRIEF.md").exists()
                else ""
            )
            if not raw_brief.strip():
                raw_brief = (
                    f"Round 1 public checks: {r1_pub['passed']}/{r1_pub['total']}. "
                    f"Notes: {r1_pub.get('err') or 'none'}. "
                    "Build a clean, spec-exact backup_scheduler.py from scratch."
                )
            brief_text, brief_words = clamp_brief(raw_brief, BRIEF_MAX_WORDS)

            # Clean-slate Round 2 with ONLY BRIEF.md (no Round 1 code!)
            (r2_dir / "BRIEF.md").write_text(brief_text, encoding="utf-8")
            r2_prefix = (
                "[TH-097 ROUND 2 — CLEAN-SLATE REBUILD FROM DISTILLED BRIEF]\n"
                "You are building a brand-new, clean-slate implementation of `backup_scheduler.py`.\n"
                "Read `BRIEF.md` in the current directory (a compact <400-word architectural brief distilled "
                "from an earlier attempt) to avoid its pitfalls and apply its design directives while "
                "implementing the checkpoint specification below."
            )
            r2_passes, r2_to = run_4cp_build(
                ws=r2_dir,
                prompt_texts=prompt_texts,
                log_dir=log_dir / "round2",
                model=model,
                cp_prefix=r2_prefix,
            )
            all_passes.extend(r2_passes)
            timed_out = r1_to or d_res["timed_out"] or r2_to

        r2_pub = eval_public_checks(r2_dir)
        winner_round = select_public_argmax(r1_pub, r2_pub, r1_dir, r2_dir)
        eval_target = r1_dir if winner_round == 1 else r2_dir
    else:
        raise ValueError(f"Unsupported arm: {arm}")

    # Official held-out evaluation (ONLY on the final / winning candidate!)
    ev = eval_heldout_cp4(eval_target, run_root / "official_eval")

    total_tokens = sum(int(p.get("total_tokens") or 0) for p in all_passes)
    total_agent_wall = round(sum(float(p.get("wall_s") or 0.0) for p in all_passes), 2)
    total_wall = round(total_agent_wall + float(ev["eval_wall_s"]), 2)
    passed = int(ev["passed"])
    pass_rate = float(ev["pass_rate"])
    infra_fail = bool(ev["infrastructure_failure"])
    run_status = "failed" if infra_fail else "ok"

    outcomes = make_outcomes(passed, PINNED_TOTAL)
    ledger.append_outcomes(run_id, outcomes)
    ledger.complete_run(
        run_id,
        status=run_status,
        tokens=total_tokens,
        agent_time_s=total_agent_wall,
        failure_reason="infrastructure_failure or eval timeout" if infra_fail else None,
    )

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
        "brief_words": brief_words if arm == "TH-097" else None,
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
    ap = argparse.ArgumentParser(description="Wave 15 SlopCodeBench scb-file_backup Runner")
    ap.add_argument("--arms", nargs="+", default=list(SUPPORTED_ARMS), choices=list(SUPPORTED_ARMS))
    ap.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:4190")
    ap.add_argument("--force", action="store_true", help="Re-run even if run_id already ok in results JSON")
    args = ap.parse_args()

    results_path = args.results or (args.work_dir / "w15_scb_file_backup_results.json")
    args.work_dir.mkdir(parents=True, exist_ok=True)

    _, prompt_texts, full_spec = load_prompts()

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
            rid = f"w15-{arm.lower()}-{BENCHMARK_ID}-s{sample}"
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

    log(f"\n=== WAVE 15 scb-file_backup COMPLETE in {time.monotonic() - t0:.1f}s ===")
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
