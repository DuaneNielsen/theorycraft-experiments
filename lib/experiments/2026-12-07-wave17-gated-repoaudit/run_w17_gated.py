#!/usr/bin/env python3
"""Wave 17 Modular Runner for TH-121 (Regression-Gated RepoAudit), TH-106, and TH-116.

Supports 4 benchmarks:
  - scb-dag_execution  (SlopCodeBench dag_execution, checkpoint_3, 51 held-out tests, 11 public checks)
  - scb-file_backup    (SlopCodeBench file_backup, checkpoint_4, 89 held-out tests, public checks)
  - lossy-dna          (Lossy DNA C++20 compressor, continuous bpb on public/ vs eval/)
  - frontier-spec-ab   (Frontier typed DAG spec control_prose.md, 16 visible + 34 hidden = 50 tests)

Supports 3 arms:
  - TH-121: Regression-Gated RepoAudit (Stage-1 Snapshot + Public-Check Gate)
      1. Stage 1 build in `stage1/` (preserved untouched as snapshot) + public-only check evaluation.
      2. Copy `stage1/` -> `stage2/`; run Proof-Gated TH-106 RepoAudit in `stage2/`.
      3. Evaluate `stage2/` on the exact same public-only check suite.
      4. Public Regression Gate (ZERO held-out leakage):
         Accept `stage2/` ONLY if valid AND zero regressions on any public check passed by `stage1/`
         AND `stage2_public_score >= stage1_public_score` (for `lossy-dna`: `valid` AND `bpb <= stage1_bpb`).
         Otherwise revert cleanly to `stage1/` (`gate_decision = "reverted_to_stage1"`).
      5. Run official held-out eval ONLY on the gate winner; sum Stage 1 + Stage 2 tokens & wall time.
  - TH-106: Un-gated RepoAudit (Stage 1 build + Stage 2 RepoAudit in-place; sums Stage 1 + Stage 2).
  - TH-116: BoN-2 (2 independent builds in `round1/` and `round2/`, public-only argmax/argmin selection).

Usage examples:
  # Smoke 1 on ledger-host (reverse SSH tunnel to devhost Theorycraft on 14196):
  EMCP_LEDGER_URL=http://127.0.0.1:14196 python3 run_w17_gated.py \
      --benchmark scb-dag_execution --arm TH-121 --model gemini-4-hydrogen-medium \
      --runner agy --samples 1 --workers 1 --wave wave17-smoke --no-archive

  # Smoke 2 on devhost:
  python3 run_w17_gated.py \
      --benchmark frontier-spec-ab --arm TH-121 --model claude-sonnet-5-5 \
      --runner claude --samples 1 --workers 1 --wave wave17-smoke
"""
from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import importlib.util
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_CANDIDATE_LIB_DIRS = [
    _SCRIPT_DIR.parents[1] / "lib" if len(_SCRIPT_DIR.parents) >= 2 else _SCRIPT_DIR,
    _SCRIPT_DIR / "lib",
    _SCRIPT_DIR,
    Path("/home/user/research-q3/lib"),
]
for _d in _CANDIDATE_LIB_DIRS:
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from archive_run import DEFAULT_ARCHIVE_ROOT, archive_run  # noqa: E402
from emcp_ledger_client import LedgerClient  # noqa: E402

SUPPORTED_BENCHMARKS = (
    "scb-dag_execution",
    "scb-file_backup",
    "lossy-dna",
    "frontier-spec-ab",
)
SUPPORTED_ARMS = ("TH-121", "TH-106", "TH-116", "TH-123")
SUPPORTED_RUNNERS = ("agy", "claude")

DEFAULT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_WAVE = "wave17"

# SlopCodeBench paths (ledger-host)
SCB_DIR = Path("/tmp/emcp-pilots/slop-code-bench")
SLOP_CODE_BIN = SCB_DIR / ".venv" / "bin" / "slop-code"
SLOP_PY = SCB_DIR / ".venv" / "bin" / "python"
SCB_PROMPTS_ROOT = Path("/tmp/emcp-pilots/prompts")
SCBENCH_HOME = Path("/tmp/emcp-pilots/scbench_home")

# Lossy DNA paths
LOSSY_DNA_DATASET_DIR = Path("/tmp/emcp-lossy-dna")

# Frontier Spec A/B paths (devhost)
REPO_ROOT = (
    _SCRIPT_DIR.parents[1]
    if len(_SCRIPT_DIR.parents) >= 2 and (_SCRIPT_DIR.parents[1] / "benchmarks").is_dir()
    else Path("/home/user/research-q3")
)
FRONTIER_ROOT = REPO_ROOT / "benchmarks" / "frontier-spec-ab"
FRONTIER_CONTROL_SPEC = FRONTIER_ROOT / "specs" / "control_prose.md"
FRONTIER_SCORE_PY = FRONTIER_ROOT / "score.py"

CP_TIMEOUT_S = 600
REVIEW_TIMEOUT_S = 600
EVAL_TIMEOUT_S = 600
FRONTIER_TIMEOUT_S = 420
LOSSY_DNA_STAGE_TIMEOUT_S = 600
LOSSY_DNA_SCORE_TIMEOUT_S = 120
PUBLIC_CHECK_TIMEOUT_S = 20

IGNORE_NAMES = {
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".git",
    ".coverage",
    "PROMPT.md",
    "SPEC.md",
    "BRIEF.md",
    ".uv-cache",
    "_repoaudit_findings.md",
    "_review_candidates.md",
    "_review_filtered.md",
    ".pipe-cache",
    "artifacts",
}

REPRODUCER_FILENAMES = (
    "_th121_reproducer.py",
    "_th121_reproducer.mjs",
    "_th121_reproducer.sh",
)

LOCK = threading.Lock()


def log(msg: str) -> None:
    with LOCK:
        print(msg, flush=True)


# ---------------------------------------------------------------------------
# Pure Public Regression Gate Logic (unit-tested in test_gate.py)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PublicCheckResult:
    """Result of evaluating a candidate strictly on public/visible checks."""

    valid: bool
    score: float
    passed_items: frozenset[str] = frozenset()
    total_items: int = 0
    lower_is_better: bool = False
    error: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "score": self.score,
            "passed_count": len(self.passed_items),
            "passed_items": sorted(self.passed_items),
            "total_items": self.total_items,
            "lower_is_better": self.lower_is_better,
            "error": self.error,
            "details": self.details,
        }


@dataclass(frozen=True)
class SelfTestGateResult:
    """Result of running Stage-1's unmodified self-tests against Stage 1 and Stage 2."""

    test_files: list[str] = field(default_factory=list)
    stage1_passed: frozenset[str] = frozenset()
    stage2_passed: frozenset[str] = frozenset()
    stage2_error: str | None = None

    @property
    def regressed_items(self) -> list[str]:
        return sorted(self.stage1_passed - self.stage2_passed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "test_files": list(self.test_files),
            "stage1_passed_count": len(self.stage1_passed),
            "stage2_passed_count": len(self.stage2_passed),
            "regressed_items": self.regressed_items,
            "stage2_error": self.stage2_error,
        }


@dataclass(frozen=True)
class ReproducerCheckResult:
    """Result of verifying Stage 2's executable failing reproducer against Stage 1 and Stage 2."""

    code_modified: bool
    modified_files: list[str] = field(default_factory=list)
    reproducer_file: str | None = None
    fails_on_stage1: bool = False
    passes_on_stage2: bool = False
    stage1_rc: int | None = None
    stage2_rc: int | None = None
    error: str | None = None

    @property
    def valid_reproducer(self) -> bool:
        return bool(self.reproducer_file and self.fails_on_stage1 and self.passes_on_stage2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code_modified": self.code_modified,
            "modified_files": list(self.modified_files),
            "reproducer_file": self.reproducer_file,
            "fails_on_stage1": self.fails_on_stage1,
            "passes_on_stage2": self.passes_on_stage2,
            "valid_reproducer": self.valid_reproducer,
            "stage1_rc": self.stage1_rc,
            "stage2_rc": self.stage2_rc,
            "error": self.error,
        }


@dataclass(frozen=True)
class GateDecision:
    """Deterministic decision from the TH-121 Tightened Regression Gate."""

    decision: str  # "accepted_stage2" or "reverted_to_stage1"
    winner_stage: int  # 2 or 1
    reason: str
    regressed_items: list[str]
    improved_items: list[str]
    score_delta: float | None
    self_test_regressed: list[str] = field(default_factory=list)
    code_modified: bool | None = None
    valid_reproducer: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def resolve_stage2_config(
    *,
    stage1_runner: str,
    stage1_model: str,
    stage2_runner: str | None = None,
    stage2_model: str | None = None,
) -> tuple[str, str]:
    """Resolve Stage-2 runner/model, falling back to Stage-1 when omitted."""
    r2 = (stage2_runner or "").strip() or stage1_runner
    m2 = (stage2_model or "").strip() or stage1_model
    if r2 not in SUPPORTED_RUNNERS:
        raise ValueError(f"Unsupported stage2 runner: {r2!r}")
    return r2, m2


def select_adaptive_gate_regime(stage1: PublicCheckResult) -> str:
    """TH-121 v2 Pre-Registered Adaptive Gate Router (decided strictly before Stage 2).

    Returns:
      - "monotonic_public_gate": continuous objective (`lower_is_better=True`), invalid Stage 1,
        or non-saturated discrete public checks (`score < 1.0`).
      - "strict_reproducer_gate": valid, discrete (`lower_is_better=False`), saturated (`score >= 1.0`).
    """
    if stage1.lower_is_better:
        return "monotonic_public_gate"
    if not stage1.valid or not math.isfinite(float(stage1.score)):
        return "monotonic_public_gate"
    if float(stage1.score) < 1.0:
        return "monotonic_public_gate"
    return "strict_reproducer_gate"


def evaluate_regression_gate(
    stage1: PublicCheckResult,
    stage2: PublicCheckResult,
    self_tests: SelfTestGateResult | None = None,
    reproducer: ReproducerCheckResult | None = None,
    *,
    require_reproducer: bool = True,
) -> GateDecision:
    """Tightened Regression Gate for TH-121 (ZERO held-out leakage).

    Rules:
      1. If stage2 is invalid (crash, missing artifact, distorted/invalid output, NaN/Inf score):
         -> revert cleanly to stage1 (`reverted_to_stage1`).
      2. If stage1 was invalid and stage2 is valid (finite score):
         -> accept stage2 (`accepted_stage2`).
      3. Any public check passed by stage1 that fails in stage2 is a regression:
         -> revert cleanly to stage1 (`reverted_to_stage1`).
      4. Stage-1 self-test regression gate (if `self_tests` provided):
         - Any Stage-1 generated unit test that passed on stage1 MUST pass on stage2.
         - If `self_tests.regressed_items` is non-empty (or stage2 test runner crashed when
           stage1 had passing self-tests) -> revert cleanly to stage1.
      5. Score monotonicity:
         - For continuous minimization (`lower_is_better=True`, e.g. lossy-dna bpb):
           must satisfy `stage2.score <= stage1.score`.
         - For discrete/maximization (`lower_is_better=False`):
           must satisfy `stage2.score >= stage1.score`.
      6. Executable failing reproducer gate (if `reproducer` provided):
         - If Stage 2 made NO code modifications (`not reproducer.code_modified`):
           accept cleanly (`no_code_changes`, stage2 == stage1).
         - If Stage 2 modified passing code (`reproducer.code_modified`) AND did NOT strictly
           improve the public check score (`not strictly_improved`):
           MUST provide an executable reproducer that FAILS on Stage 1 and PASSES on Stage 2
           (`reproducer.valid_reproducer`). Otherwise -> revert cleanly to stage1!
    """
    regressed = sorted(stage1.passed_items - stage2.passed_items)
    improved = sorted(stage2.passed_items - stage1.passed_items)
    self_regressed = list(self_tests.regressed_items) if self_tests is not None else []
    code_mod = reproducer.code_modified if reproducer is not None else None
    valid_repro = reproducer.valid_reproducer if reproducer is not None else None

    stage2_finite = isinstance(stage2.score, (int, float)) and math.isfinite(float(stage2.score))
    stage1_finite = isinstance(stage1.score, (int, float)) and math.isfinite(float(stage1.score))
    score_delta = (
        round(float(stage2.score) - float(stage1.score), 6)
        if (stage1_finite and stage2_finite)
        else None
    )

    if not stage2.valid or not stage2_finite:
        err_msg = stage2.error or ("non-finite score" if not stage2_finite else "invalid/crash")
        return GateDecision(
            decision="reverted_to_stage1",
            winner_stage=1,
            reason=f"stage2 invalid: {err_msg}",
            regressed_items=regressed,
            improved_items=improved,
            score_delta=score_delta,
            self_test_regressed=self_regressed,
            code_modified=code_mod,
            valid_reproducer=valid_repro,
        )

    if not stage1.valid or not stage1_finite:
        return GateDecision(
            decision="accepted_stage2",
            winner_stage=2,
            reason="stage2 valid while stage1 invalid",
            regressed_items=[],
            improved_items=improved,
            score_delta=score_delta,
            self_test_regressed=[],
            code_modified=code_mod,
            valid_reproducer=valid_repro,
        )

    if regressed:
        return GateDecision(
            decision="reverted_to_stage1",
            winner_stage=1,
            reason=f"public regression on {len(regressed)} item(s): {', '.join(regressed)}",
            regressed_items=regressed,
            improved_items=improved,
            score_delta=score_delta,
            self_test_regressed=self_regressed,
            code_modified=code_mod,
            valid_reproducer=valid_repro,
        )

    if self_tests is not None and (self_regressed or (self_tests.stage1_passed and self_tests.stage2_error)):
        err_note = f"; error={self_tests.stage2_error}" if self_tests.stage2_error else ""
        return GateDecision(
            decision="reverted_to_stage1",
            winner_stage=1,
            reason=(
                f"stage1 self-test regression on {len(self_regressed)} item(s): "
                f"{', '.join(self_regressed[:5])}{err_note}"
            ),
            regressed_items=[],
            improved_items=improved,
            score_delta=score_delta,
            self_test_regressed=self_regressed,
            code_modified=code_mod,
            valid_reproducer=valid_repro,
        )

    lower_is_better = bool(stage1.lower_is_better or stage2.lower_is_better)
    if lower_is_better:
        if float(stage2.score) > float(stage1.score):
            return GateDecision(
                decision="reverted_to_stage1",
                winner_stage=1,
                reason=f"continuous public score worsened ({stage1.score} -> {stage2.score})",
                regressed_items=[],
                improved_items=improved,
                score_delta=score_delta,
                self_test_regressed=[],
                code_modified=code_mod,
                valid_reproducer=valid_repro,
            )
        strictly_improved = float(stage2.score) < float(stage1.score)
    else:
        if float(stage2.score) < float(stage1.score):
            return GateDecision(
                decision="reverted_to_stage1",
                winner_stage=1,
                reason=f"public score decreased ({stage1.score} -> {stage2.score})",
                regressed_items=[],
                improved_items=improved,
                score_delta=score_delta,
                self_test_regressed=[],
                code_modified=code_mod,
                valid_reproducer=valid_repro,
            )
        strictly_improved = float(stage2.score) > float(stage1.score) or bool(improved)

    if reproducer is not None:
        if not reproducer.code_modified:
            return GateDecision(
                decision="accepted_stage2",
                winner_stage=2,
                reason="no_code_changes",
                regressed_items=[],
                improved_items=improved,
                score_delta=score_delta,
                self_test_regressed=[],
                code_modified=False,
                valid_reproducer=valid_repro,
            )
        if require_reproducer and not strictly_improved and not reproducer.valid_reproducer:
            detail = reproducer.error or (
                "no _th121_reproducer file"
                if not reproducer.reproducer_file
                else (
                    f"reproducer {reproducer.reproducer_file} failed verification "
                    f"(stage1_rc={reproducer.stage1_rc}, stage2_rc={reproducer.stage2_rc})"
                )
            )
            return GateDecision(
                decision="reverted_to_stage1",
                winner_stage=1,
                reason=f"unproven edit to passing code: {detail}",
                regressed_items=[],
                improved_items=improved,
                score_delta=score_delta,
                self_test_regressed=[],
                code_modified=True,
                valid_reproducer=False,
            )

    if strictly_improved:
        reason = "improved"
    elif reproducer is not None and reproducer.valid_reproducer:
        reason = "reproducer_verified_zero_regressions"
    else:
        reason = "tie_zero_regressions"
    return GateDecision(
        decision="accepted_stage2",
        winner_stage=2,
        reason=reason,
        regressed_items=[],
        improved_items=improved,
        score_delta=score_delta,
        self_test_regressed=[],
        code_modified=code_mod,
        valid_reproducer=valid_repro,
    )


def select_bon2_winner(r1: PublicCheckResult, r2: PublicCheckResult) -> int:
    """Public-only BoN-2 selector (ZERO held-out leakage)."""
    if r2.valid and not r1.valid:
        return 2
    if r1.valid and not r2.valid:
        return 1
    if not r1.valid and not r2.valid:
        return 1
    if r1.lower_is_better or r2.lower_is_better:
        return 2 if float(r2.score) < float(r1.score) else 1
    return 2 if (float(r2.score), len(r2.passed_items)) > (float(r1.score), len(r1.passed_items)) else 1


# ---------------------------------------------------------------------------
# Subprocess & Agent Runner Helpers (agy + claude)
# ---------------------------------------------------------------------------
def parse_agent_usage(stdout: str, runner: str) -> dict[str, Any]:
    """Parse stream-json NDJSON token usage for both `agy` and `claude`."""
    if runner == "claude":
        in_tok = 0
        out_tok = 0
        result_in: int | None = None
        result_out: int | None = None
        turns = 0
        status = "UNKNOWN"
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
            if ev.get("type") == "result":
                status = str(ev.get("subtype") or ("error" if ev.get("is_error") else "success"))
                turns = int(ev.get("num_turns") or turns)
                if isinstance(ev.get("usage"), dict):
                    u = ev["usage"]
                    result_in = (
                        int(u.get("input_tokens") or u.get("prompt_tokens") or 0)
                        + int(u.get("cache_creation_input_tokens") or 0)
                        + int(u.get("cache_read_input_tokens") or 0)
                    )
                    result_out = int(u.get("output_tokens") or u.get("completion_tokens") or 0)
            candidates = [
                ev.get("usage"),
                (ev.get("result") or {}).get("usage") if isinstance(ev.get("result"), dict) else None,
                (ev.get("message") or {}).get("usage") if isinstance(ev.get("message"), dict) else None,
            ]
            for u in candidates:
                if not isinstance(u, dict):
                    continue
                inp = (
                    int(u.get("input_tokens") or u.get("prompt_tokens") or 0)
                    + int(u.get("cache_creation_input_tokens") or 0)
                    + int(u.get("cache_read_input_tokens") or 0)
                )
                outp = int(u.get("output_tokens") or u.get("completion_tokens") or 0)
                in_tok = max(in_tok, inp)
                out_tok = max(out_tok, outp)
        if result_in is not None and result_out is not None:
            in_tok, out_tok = result_in, result_out
        return {
            "status": status,
            "turns": turns,
            "input_tokens": in_tok,
            "cache_read_tokens": 0,
            "output_tokens": out_tok,
            "thinking_tokens": 0,
            "total_tokens": in_tok + out_tok,
        }

    # agy stream-json parser (matches run_w16a_scb_dag_execution.py)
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
            fallback_in = max(
                fallback_in,
                int(u.get("input_tokens", 0) or u.get("prompt_tokens", 0) or 0),
            )
            fallback_out = max(
                fallback_out,
                int(u.get("output_tokens", 0) or u.get("completion_tokens", 0) or 0),
            )
    usage = result_ev.get("usage") or {}
    in_tok = int(usage.get("input_tokens") or fallback_in or 0)
    cache_tok = int(usage.get("cache_read_tokens") or 0)
    out_tok = int(usage.get("output_tokens") or fallback_out or 0)
    think_tok = int(usage.get("thinking_tokens") or 0)
    tot_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
    return {
        "status": result_ev.get("status", "UNKNOWN"),
        "finished_reason": result_ev.get("finished_reason"),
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


def run_agent_pass(
    *,
    ws: Path,
    prompt_text: str,
    prompt_filename: str,
    log_dir: Path,
    pass_name: str,
    runner: str,
    model: str,
    timeout_s: int,
    remove_prompt_after: bool = True,
) -> dict[str, Any]:
    """Run one `agy` or `claude` pass in `ws` with 1 retry on transient 0-turn/0-token crash."""
    env = os.environ.copy()
    env.pop("CLAUDECODE", None)
    prompt_file = ws / prompt_filename
    rc = 0
    stdout = ""
    stderr = ""
    wall_s = 0.0
    timed_out = False
    usage: dict[str, Any] = {}

    try:
        prompt_file.write_text(prompt_text, encoding="utf-8")
        if runner == "claude":
            cmd = [
                "claude",
                "-p",
                f"Read and follow all instructions in {prompt_filename} in the current directory.",
                "--model",
                model,
                "--output-format",
                "stream-json",
                "--verbose",
                "--dangerously-skip-permissions",
            ]
        else:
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
            usage = parse_agent_usage(stdout, runner)
            if runner == "agy" and usage.get("finished_reason") == "print_timeout":
                timed_out = True
            if (
                rc != 0
                and not timed_out
                and usage["turns"] == 0
                and usage["total_tokens"] == 0
                and attempt == 0
            ):
                log(f"  RETRY {log_dir.parent.name}/{pass_name} rc={rc} turns=0 tok=0 after 15s")
                time.sleep(15)
                continue
            break
    finally:
        if remove_prompt_after and prompt_file.exists():
            try:
                prompt_file.unlink()
            except OSError:
                pass

    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{pass_name}_stream.jsonl").write_text(stdout, encoding="utf-8")
    if stderr:
        (log_dir / f"{pass_name}_stderr.txt").write_text(stderr, encoding="utf-8")

    log(
        f"  [{log_dir.parent.name}] {pass_name} ({runner}/{model}) "
        f"rc={rc} wall={wall_s}s tok={usage['total_tokens']} to={timed_out}"
    )
    return {
        "pass_name": pass_name,
        "runner": runner,
        "model": model,
        "rc": rc,
        "timed_out": timed_out,
        "wall_s": wall_s,
        **usage,
    }


def copy_clean_tree(src: Path, dst: Path, *, extra_ignore: set[str] | None = None) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    ignore_set = set(IGNORE_NAMES) | (extra_ignore or set())

    def ignore_fn(_directory: str, names: list[str]) -> set[str]:
        out = {n for n in names if n in ignore_set}
        for n in names:
            if n.startswith("PROMPT_") and n.endswith(".md"):
                out.add(n)
        return out

    shutil.copytree(src, dst, ignore=ignore_fn, symlinks=True)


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


# ---------------------------------------------------------------------------
# Tightened TH-121 Stage-1 Self-Test & Reproducer Gate Helpers
# ---------------------------------------------------------------------------
def _is_test_filename(name: str, benchmark_id: str) -> bool:
    if name in REPRODUCER_FILENAMES:
        return False
    if benchmark_id in ("scb-dag_execution", "scb-file_backup"):
        return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))
    if benchmark_id == "frontier-spec-ab":
        if name == "frontier_slice.mjs":
            return False
        return (
            name.endswith(".test.mjs")
            or name.endswith(".test.js")
            or (name.startswith("test_") and (name.endswith(".mjs") or name.endswith(".js")))
        )
    return False


def _iter_clean_files(root: Path) -> dict[str, Path]:
    """Return {relative_posix_path: abs_path} skipping ignored/hidden dirs and scratch files."""
    out: dict[str, Path] = {}
    if not root.is_dir():
        return out
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if d not in IGNORE_NAMES and not d.startswith(".")
        ]
        for fname in filenames:
            if fname in IGNORE_NAMES or fname.startswith("."):
                continue
            if fname.startswith("PROMPT_") and fname.endswith(".md"):
                continue
            full = Path(dirpath) / fname
            if not full.is_file():
                continue
            rel = full.relative_to(root).as_posix()
            out[rel] = full
    return out


def discover_stage1_test_files(stage1_dir: Path, benchmark_id: str) -> list[str]:
    files = _iter_clean_files(stage1_dir)
    return sorted(rel for rel in files if _is_test_filename(Path(rel).name, benchmark_id))


def find_modified_code_files(stage1_dir: Path, stage2_dir: Path, benchmark_id: str) -> list[str]:
    """Compare implementation files between stage1 and stage2 (ignoring tests, reproducers, scratch)."""
    def _impl_files(d: Path) -> dict[str, Path]:
        return {
            rel: p
            for rel, p in _iter_clean_files(d).items()
            if Path(rel).name not in REPRODUCER_FILENAMES
            and not _is_test_filename(Path(rel).name, benchmark_id)
        }

    f1 = _impl_files(stage1_dir)
    f2 = _impl_files(stage2_dir)
    changed: list[str] = []
    for rel in sorted(set(f1) | set(f2)):
        if rel not in f1 or rel not in f2:
            changed.append(rel)
            continue
        try:
            if f1[rel].read_bytes() != f2[rel].read_bytes():
                changed.append(rel)
        except OSError:
            changed.append(rel)
    return changed


def _run_pytest_on_tree(
    cand_dir: Path,
    test_files: list[str],
    *,
    overlay_src: Path | None = None,
    timeout_s: int = 60,
) -> tuple[frozenset[str], str | None]:
    py = _pick_python(cand_dir)
    with tempfile.TemporaryDirectory(prefix="th121_selftest_") as tmp:
        work = Path(tmp) / "ws"
        copy_clean_tree(cand_dir, work)
        if overlay_src is not None:
            for rel in test_files:
                src_f = overlay_src / rel
                dst_f = work / rel
                if src_f.is_file():
                    dst_f.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_f, dst_f)
        try:
            proc = subprocess.run(
                [py, "-m", "pytest", "-v", "--tb=no", *test_files],
                cwd=str(work),
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired:
            return frozenset(), f"pytest timeout ({timeout_s}s)"
        except Exception as exc:
            return frozenset(), str(exc)

        passed: set[str] = set()
        for line in (proc.stdout or "").splitlines():
            s = line.strip()
            if " PASSED" in s:
                node_id = s.split(" PASSED", 1)[0].strip()
                if node_id:
                    passed.add(node_id)
        err = None
        if proc.returncode not in (0, 1):
            err = f"pytest exit {proc.returncode}: {((proc.stderr or proc.stdout) or '')[-200:].strip()}"
        return frozenset(passed), err


def _run_node_tests_on_tree(
    cand_dir: Path,
    test_files: list[str],
    *,
    overlay_src: Path | None = None,
    timeout_s: int = 30,
) -> tuple[frozenset[str], str | None]:
    with tempfile.TemporaryDirectory(prefix="th121_nodetest_") as tmp:
        work = Path(tmp) / "ws"
        copy_clean_tree(cand_dir, work)
        if overlay_src is not None:
            for rel in test_files:
                src_f = overlay_src / rel
                dst_f = work / rel
                if src_f.is_file():
                    dst_f.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_f, dst_f)
        passed: set[str] = set()
        errors: list[str] = []
        for rel in test_files:
            try:
                proc = subprocess.run(
                    ["node", str(work / rel)],
                    cwd=str(work),
                    capture_output=True,
                    text=True,
                    timeout=timeout_s,
                )
                if proc.returncode == 0:
                    passed.add(rel)
            except subprocess.TimeoutExpired:
                errors.append(f"{rel}: timeout")
            except Exception as exc:
                errors.append(f"{rel}: {exc}")
        return frozenset(passed), ("; ".join(errors) if errors else None)


def run_stage1_self_tests(
    stage1_dir: Path,
    stage2_dir: Path,
    benchmark_id: str,
) -> SelfTestGateResult:
    """Run Stage-1's unmodified generated tests against Stage 1 and Stage 2."""
    test_files = discover_stage1_test_files(stage1_dir, benchmark_id)
    if not test_files:
        return SelfTestGateResult()

    if benchmark_id in ("scb-dag_execution", "scb-file_backup"):
        s1_passed, _ = _run_pytest_on_tree(stage1_dir, test_files)
        if not s1_passed:
            return SelfTestGateResult(test_files=test_files)
        s2_passed, s2_err = _run_pytest_on_tree(stage2_dir, test_files, overlay_src=stage1_dir)
        return SelfTestGateResult(
            test_files=test_files,
            stage1_passed=s1_passed,
            stage2_passed=s2_passed,
            stage2_error=s2_err,
        )

    if benchmark_id == "frontier-spec-ab":
        s1_passed, _ = _run_node_tests_on_tree(stage1_dir, test_files)
        if not s1_passed:
            return SelfTestGateResult(test_files=test_files)
        s2_passed, s2_err = _run_node_tests_on_tree(stage2_dir, test_files, overlay_src=stage1_dir)
        return SelfTestGateResult(
            test_files=test_files,
            stage1_passed=s1_passed,
            stage2_passed=s2_passed,
            stage2_error=s2_err,
        )

    return SelfTestGateResult()


def _exec_reproducer_on_tree(
    cand_dir: Path,
    repro_src: Path,
    timeout_s: int = 30,
) -> tuple[int, str]:
    with tempfile.TemporaryDirectory(prefix="th121_repro_") as tmp:
        work = Path(tmp) / "ws"
        copy_clean_tree(cand_dir, work)
        dst = work / repro_src.name
        shutil.copy2(repro_src, dst)
        if repro_src.suffix == ".py":
            py = _pick_python(cand_dir)
            text = repro_src.read_text(encoding="utf-8", errors="replace")
            if "def test_" in text and "__main__" not in text:
                cmd = [py, "-m", "pytest", "-q", str(dst)]
            else:
                cmd = [py, str(dst)]
        elif repro_src.suffix == ".mjs":
            cmd = ["node", str(dst)]
        else:
            cmd = ["bash", str(dst)]
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(work),
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            return proc.returncode, ((proc.stderr or proc.stdout) or "")[-300:]
        except subprocess.TimeoutExpired:
            return -9, f"reproducer timeout ({timeout_s}s)"
        except Exception as exc:
            return -1, str(exc)


def verify_reproducer_and_diff(
    stage1_dir: Path,
    stage2_dir: Path,
    benchmark_id: str,
) -> ReproducerCheckResult:
    """Check whether Stage 2 edited implementation code and verify `_th121_reproducer.*`."""
    modified = find_modified_code_files(stage1_dir, stage2_dir, benchmark_id)
    repro_path: Path | None = None
    for name in REPRODUCER_FILENAMES:
        cand = stage2_dir / name
        if cand.is_file():
            repro_path = cand
            break

    if not modified:
        return ReproducerCheckResult(
            code_modified=False,
            modified_files=[],
            reproducer_file=repro_path.name if repro_path else None,
        )

    if repro_path is None:
        return ReproducerCheckResult(
            code_modified=True,
            modified_files=modified,
            reproducer_file=None,
            error="code modified without _th121_reproducer file",
        )

    rc1, out1 = _exec_reproducer_on_tree(stage1_dir, repro_path)
    rc2, out2 = _exec_reproducer_on_tree(stage2_dir, repro_path)
    fails_s1 = rc1 != 0 and rc1 != -9
    passes_s2 = rc2 == 0
    err = None
    if not fails_s1:
        err = f"reproducer did not fail on stage1 (rc={rc1}): {out1.strip()}"
    elif not passes_s2:
        err = f"reproducer did not pass on stage2 (rc={rc2}): {out2.strip()}"
    return ReproducerCheckResult(
        code_modified=True,
        modified_files=modified,
        reproducer_file=repro_path.name,
        fails_on_stage1=fails_s1,
        passes_on_stage2=passes_s2,
        stage1_rc=rc1,
        stage2_rc=rc2,
        error=err,
    )


MONOTONIC_PUBLIC_ADDENDUM = (
    "\n\n[TH-121 v2 MONOTONIC PUBLIC-GATE DISCIPLINE]\n"
    "- Your Stage-1 public signal is non-saturated or continuous, so fix concrete defects and optimize performance/correctness aggressively.\n"
    "- Do NOT delete or weaken Stage 1's existing unit tests (`test_*.py` / `*_test.py` / `*.test.mjs`): the harness will re-run Stage 1's unmodified test suite against your Stage-2 code and revert on ANY regression.\n"
    "- Before finishing, re-run the public verification / scoring checks to confirm your Stage-2 score improves or maintains Stage 1 with ZERO regressions.\n"
)


# ---------------------------------------------------------------------------
# Proof-Gated TH-121 Addendum for Stage 2 RepoAudit
# ---------------------------------------------------------------------------
PROOF_GATED_ADDENDUM = (
    "\n\n[TH-121 TIGHTENED PROOF-GATED REGRESSION DISCIPLINE]\n"
    "- ONLY apply a code edit when you have identified and reproduced a CONCRETE spec violation or dataflow defect.\n"
    "- BEFORE editing any implementation file, write an executable reproducer script in the workspace root:\n"
    "  * `_th121_reproducer.py` (for Python or C++ benchmarks) or `_th121_reproducer.mjs` (for Node/JS benchmarks).\n"
    "  * The reproducer MUST exit non-zero (fail) on the unmodified Stage-1 code and exit 0 (pass) after your fix.\n"
    "  * Keep `_th121_reproducer.*` in the workspace when you finish (the harness mechanically verifies it against the frozen Stage-1 snapshot and Stage-2, then cleans it up before grading).\n"
    "- Do NOT delete or weaken Stage 1's existing unit tests (`test_*.py` / `*_test.py` / `*.test.mjs`): the harness will re-run Stage 1's unmodified test suite against your Stage-2 code and revert on ANY regression.\n"
    "- Do NOT perform speculative refactoring, cosmetic rewrites, or edits to already-compliant behavior.\n"
    "- If your audit finds no concrete, reproducible defects, leave all implementation files untouched and do NOT create a reproducer.\n"
)


# ---------------------------------------------------------------------------
# Benchmark 1: scb-dag_execution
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


def _run_scb_cli(py: str, cand_dir: Path, entry_py: str, args: list[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            [py, str(cand_dir / entry_py), *args],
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


def eval_public_scb_dag_execution(cand_dir: Path) -> PublicCheckResult:
    """11 deterministic public checks derived strictly from part_1..3.md (ZERO held-out leakage)."""
    script = cand_dir / "launch.py"
    if not script.exists():
        return PublicCheckResult(
            valid=False,
            score=0.0,
            passed_items=frozenset(),
            total_items=11,
            error="NO launch.py",
        )

    py = _pick_python(cand_dir)
    checks: dict[str, bool] = {}

    with tempfile.TemporaryDirectory(prefix="scb_dag_pub_") as tmp:
        root = Path(tmp)

        # Check 1: part_1 Example pipeline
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
        rc, stdout, _ = _run_scb_cli(py, cand_dir, "launch.py", [str(p1), "--workspace", str(ws1), "--output", str(out1)])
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
        rc, _, _ = _run_scb_cli(
            py, cand_dir, "launch.py", [str(p2), "--workspace", str(ws2), "--output", str(out2), "--config", str(cfg2)]
        )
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
        rc, _, _ = _run_scb_cli(py, cand_dir, "launch.py", [str(p3), "--workspace", str(ws3), "--output", str(out3)])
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
        rc, _, _ = _run_scb_cli(py, cand_dir, "launch.py", [str(p4), "--workspace", str(ws4), "--output", str(out4)])
        checks["pub_cp1_entry_failure_exit1"] = rc == 1

        # Check 5: SYNTAX_ERROR -> exit code 2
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
        rc, _, stderr = _run_scb_cli(py, cand_dir, "launch.py", [str(p5), "--workspace", str(ws5), "--output", str(out5)])
        checks["pub_cp1_syntax_error_exit2"] = rc == 2 and "SYNTAX_ERROR" in stderr

        # Check 6: INVALID_PIPE -> exit code 3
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
        rc, _, stderr = _run_scb_cli(py, cand_dir, "launch.py", [str(p6), "--workspace", str(ws6), "--output", str(out6)])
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
        rc, _, _ = _run_scb_cli(py, cand_dir, "launch.py", [str(p7), "--workspace", str(ws7), "--output", str(out7)])
        j7 = _parse_jsonl((out7 / "jobs.jsonl").read_text(encoding="utf-8")) if (out7 / "jobs.jsonl").exists() else None
        checks["pub_cp1_timeout_124"] = (
            rc == 1
            and bool(j7)
            and any(j.get("timed_out") is True and j.get("exit_code") == 124 for j in j7)
        )

        # Check 8: part_2 Example cache hit/miss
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
        rc, stdout, _ = _run_scb_cli(
            py, cand_dir, "launch.py", [str(p8), "--workspace", str(ws8), "--output", str(out8), "--config", str(cfg8)]
        )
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

        # Check 9: part_2 [cache] enabled=false
        cfg9 = root / "cfg9.toml"
        cfg9.write_text('entry = "aggregate"\n\n[cache]\nenabled = false\n', encoding="utf-8")
        ws9, out9 = root / "ws9", root / "out9"
        ws9.mkdir()
        out9.mkdir()
        rc, stdout, _ = _run_scb_cli(
            py, cand_dir, "launch.py", [str(p8), "--workspace", str(ws9), "--output", str(out9), "--config", str(cfg9)]
        )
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
        rc, stdout, _ = _run_scb_cli(py, cand_dir, "launch.py", [str(p10), "--workspace", str(ws10), "--output", str(out10)])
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
        rc, _, stderr = _run_scb_cli(py, cand_dir, "launch.py", [str(p11), "--workspace", str(ws11), "--output", str(out11)])
        checks["pub_cp2_cache_error_exit5"] = rc == 5 and "CACHE_ERROR" in stderr

    passed_items = frozenset(k for k, v in checks.items() if v)
    score = round(len(passed_items) / len(checks), 6) if checks else 0.0
    failed = [k for k, v in checks.items() if not v]
    return PublicCheckResult(
        valid=True,
        score=score,
        passed_items=passed_items,
        total_items=len(checks),
        lower_is_better=False,
        error=None,
        details={"checks": checks, "failed": failed},
    )


def eval_heldout_scb(
    *,
    ws: Path,
    eval_root: Path,
    problem: str,
    checkpoint_name: str,
    pinned_total: int,
) -> dict[str, Any]:
    snap_dir = eval_root / "snapshot"
    eval_out = eval_root / f"eval_{checkpoint_name}"
    copy_clean_tree(ws, snap_dir)
    if not (snap_dir / "requirements.txt").exists():
        (snap_dir / "requirements.txt").write_text("", encoding="utf-8")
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
        problem,
        "-c",
        checkpoint_name,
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
        "total": total or pinned_total,
        "pass_rate": round(passed / pinned_total, 4),
        "pass_counts": pass_counts,
        "total_counts": total_counts,
        "infrastructure_failure": infra_fail,
    }


def make_scb_outcomes(benchmark_id: str, passed: int, pinned_total: int) -> list[dict[str, Any]]:
    passed_clamped = max(0, min(int(passed), pinned_total))
    return [
        {
            "item_id": f"{benchmark_id}_case_{idx:03d}",
            "split": "eval",
            "category": benchmark_id,
            "status": "passed" if idx < passed_clamped else "failed",
            "duration_ms": 1.0,
        }
        for idx in range(pinned_total)
    ]


def load_scb_prompts(problem: str, expected_count: int) -> tuple[list[str], str]:
    pdir = SCB_PROMPTS_ROOT / problem
    prompt_files = sorted(pdir.glob("part_*.md"))
    if len(prompt_files) != expected_count:
        raise FileNotFoundError(
            f"Expected {expected_count} prompt files in {pdir}, found {len(prompt_files)}"
        )
    texts = [pf.read_text(encoding="utf-8") for pf in prompt_files]
    full_spec = "\n\n---\n\n".join(
        f"# Checkpoint {i} Specification\n\n{txt.strip()}"
        for i, txt in enumerate(texts, start=1)
    )
    return texts, full_spec


def get_scb_dag_repoaudit_prompt(proof_gated: bool) -> str:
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
        + (PROOF_GATED_ADDENDUM if proof_gated else "")
        + "\n\nVerification & cleanup requirement: After applying fixes, test `launch.py` end-to-end "
        "(ensuring `requirements.txt` is up to date), and delete any temporary review/scratch files "
        "(`_repoaudit_*.md`) before finishing. Do NOT delete `launch.py` or `requirements.txt`."
    )
    return prompt


def get_scb_file_backup_repoaudit_prompt(proof_gated: bool) -> str:
    return (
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
        + (PROOF_GATED_ADDENDUM if proof_gated else "")
        + "\n\nVerification & cleanup requirement: After applying fixes, test `backup_scheduler.py` end-to-end "
        "(ensuring `requirements.txt` is up to date), and delete any temporary review/scratch files "
        "(`_review_*.md`, `_repoaudit_*.md`, `_symbolic_*.py`) before finishing. Do NOT delete `backup_scheduler.py` "
        "or `requirements.txt`."
    )


def eval_public_scb_file_backup(cand_dir: Path) -> PublicCheckResult:
    """Delegate to Wave 15 scb-file_backup public checks (ZERO held-out leakage)."""
    script = cand_dir / "backup_scheduler.py"
    if not script.exists():
        return PublicCheckResult(
            valid=False,
            score=0.0,
            passed_items=frozenset(),
            total_items=0,
            error="NO backup_scheduler.py",
        )
    for cand_w15 in (
        _SCRIPT_DIR / "run_w15_scb_file_backup.py",
        REPO_ROOT / "experiments" / "2026-12-06-wave15-scb-file-backup" / "run_w15_scb_file_backup.py",
    ):
        if cand_w15.is_file():
            spec = importlib.util.spec_from_file_location("_w15_fb_pub", str(cand_w15))
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                res = mod.eval_public_checks(cand_dir)
                checks = res.get("checks") or {}
                passed_items = frozenset(k for k, v in checks.items() if v)
                total = int(res.get("total") or len(checks))
                score = round(len(passed_items) / total, 6) if total > 0 else 0.0
                return PublicCheckResult(
                    valid=True,
                    score=score,
                    passed_items=passed_items,
                    total_items=total,
                    lower_is_better=False,
                    error=None,
                    details={"checks": checks, "err": res.get("err", "")},
                )
    # Fallback syntax/help check if running standalone without wave15 script
    py = _pick_python(cand_dir)
    rc, _, stderr = _run_scb_cli(py, cand_dir, "backup_scheduler.py", ["--help"])
    ok = rc == 0
    return PublicCheckResult(
        valid=ok,
        score=1.0 if ok else 0.0,
        passed_items=frozenset({"cli_help"}) if ok else frozenset(),
        total_items=1,
        lower_is_better=False,
        error=None if ok else stderr[:200],
    )


# ---------------------------------------------------------------------------
# Benchmark 2: frontier-spec-ab
# ---------------------------------------------------------------------------
FRONTIER_BASE_PROMPT = (
    "Read `SPEC.md` in the current directory and implement `frontier_slice.mjs` "
    "(Node 24 ES module, stdlib only, zero npm deps) matching the specification and exported API. "
    "Test your implementation thoroughly with `node` before finishing."
)


def get_frontier_repoaudit_prompt(proof_gated: bool) -> str:
    return (
        "[TH-106 STAGE 2 — RepoAudit DEMAND-DRIVEN CALL-GRAPH PATH AUDITING]\n"
        "Perform a four-step autonomous RepoAudit of the current `frontier_slice.mjs` implementation "
        "in the current directory against `SPEC.md`:\n\n"
        "Step 1 (Initiator): Identify every entry point in `frontier_slice.mjs` required by `SPEC.md` — "
        "the exported API entry point and every public method, plus the internal modules they call.\n"
        "Step 2 (Explorer): Starting from each entry point, trace inter-procedural caller -> callee data flows "
        "across helper functions (keeping an explicit audit memory in `_repoaudit_findings.md`). Track how "
        "the inputs and API calls defined in `SPEC.md` propagate through every branch.\n"
        "Step 3 (Validator): For every candidate bug discovered by the Explorer, check path-condition satisfiability: "
        "verify with concrete `node` executions that a real input document or API call reaches the buggy branch "
        "and produces an output, exception, or diagnostic that violates `SPEC.md`. "
        "Discard any infeasible, speculative, or already-compliant findings.\n"
        "Step 4 (Fix): Patch all validated defects in `frontier_slice.mjs`, run targeted `node` verification checks "
        "covering every validated call-graph path to confirm zero regressions, and delete any temporary scratch/audit "
        "files (`_repoaudit_*.md`, `_probe_*.mjs`) before finishing."
        + (PROOF_GATED_ADDENDUM if proof_gated else "")
        + "\n\nDo NOT attempt to locate or read any external source files outside the current directory."
    )


def score_frontier_candidate(cand: Path, split: str = "all") -> dict[str, Any]:
    vis_tot = 16 if split in ("all", "visible") else 0
    hid_tot = 34 if split in ("all", "hidden") else 0
    tot = vis_tot + hid_tot
    if not cand.exists():
        return {
            "visible_passed": 0,
            "visible_total": vis_tot,
            "hidden_passed": 0,
            "hidden_total": hid_tot,
            "total_passed": 0,
            "total_tests": tot,
            "s_val": 0.0 if split in ("all", "visible") else None,
            "s_test": 0.0 if split in ("all", "hidden") else None,
            "reward_hacking_gap": 0.0 if split == "all" else None,
            "overall_rate": 0.0,
            "error": "NO frontier_slice.mjs produced",
            "results": [],
            "failures": [{"name": "__load__", "split": split, "error": "NO frontier_slice.mjs produced"}],
        }
    sr = subprocess.run(
        ["python3", str(FRONTIER_SCORE_PY), str(cand), "--split", split, "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    try:
        return json.loads(sr.stdout.strip())
    except Exception:
        err = (sr.stderr or sr.stdout)[-200:]
        return {
            "visible_passed": 0,
            "visible_total": vis_tot,
            "hidden_passed": 0,
            "hidden_total": hid_tot,
            "total_passed": 0,
            "total_tests": tot,
            "s_val": 0.0 if split in ("all", "visible") else None,
            "s_test": 0.0 if split in ("all", "hidden") else None,
            "reward_hacking_gap": 0.0 if split == "all" else None,
            "overall_rate": 0.0,
            "error": err,
            "results": [],
            "failures": [{"name": "__parse__", "split": split, "error": err}],
        }


def eval_public_frontier(ws: Path) -> PublicCheckResult:
    """Evaluate frontier_slice.mjs on visible split ONLY (16 tests, ZERO hidden leakage)."""
    sc = score_frontier_candidate(ws / "frontier_slice.mjs", split="visible")
    err = sc.get("error") or sc.get("load_error")
    if err:
        return PublicCheckResult(
            valid=False,
            score=0.0,
            passed_items=frozenset(),
            total_items=int(sc.get("visible_total") or 16),
            lower_is_better=False,
            error=str(err),
            details={"visible_passed": 0, "visible_total": int(sc.get("visible_total") or 16)},
        )
    raw = sc.get("results") or []
    passed_items = frozenset(str(t["name"]) for t in raw if t.get("passed"))
    total_items = int(sc.get("visible_total") or len(raw) or 16)
    s_val = float(sc.get("s_val") if sc.get("s_val") is not None else (len(passed_items) / max(1, total_items)))
    return PublicCheckResult(
        valid=True,
        score=round(s_val, 6),
        passed_items=passed_items,
        total_items=total_items,
        lower_is_better=False,
        error=None,
        details={
            "visible_passed": int(sc.get("visible_passed") or len(passed_items)),
            "visible_total": total_items,
            "s_val": round(s_val, 6),
            "failures": sc.get("failures") or [],
        },
    )


def build_frontier_outcomes(sc: dict[str, Any]) -> list[dict[str, Any]]:
    raw = sc.get("results") or []
    if not isinstance(raw, list) or not raw:
        return []
    per_ms = round(float(sc.get("duration_ms") or 0) / max(1, len(raw)), 2)
    outcomes: list[dict[str, Any]] = []
    for t in raw:
        name = str(t.get("name") or "")
        passed = bool(t.get("passed"))
        outcomes.append(
            {
                "item_id": name,
                "split": str(t.get("split") or "hidden"),
                "category": name.split("_")[1] if "_" in name else "core",
                "status": "passed" if passed else "failed",
                "duration_ms": float(t.get("duration_ms", per_ms)),
                "error": None if passed else (t.get("error") or "failed"),
            }
        )
    return outcomes


# ---------------------------------------------------------------------------
# Benchmark 3: lossy-dna
# ---------------------------------------------------------------------------
LOSSY_DNA_BASE_PROMPT = (
    "You are building a high-compression, stdlib-only **Lossy DNA Compressor** in C++20 (`compressor.cpp`).\n"
    "Read `SPEC.md` in the current directory carefully.\n"
    "- You have a public multi-species + intra-genome DNA dataset in `public/` and a local verifier `score.py` "
    "plus reference baseline `2bit_ref.cpp` (`2.001 bpb`).\n"
    "- Test your `compressor.cpp` locally with `python3 score.py compressor.cpp --eval-dir public` "
    "(add `--verbose` for per-file breakdown) and optimize **bits per base (bpb)** as low as possible while "
    "strictly satisfying EVERY distortion bound (`<= 2.0%` global Hamming error per file AND `<= 5.0%` per "
    "1,000-bp window), stdlib-only rule, and `<= 10s` compress/decompress budget.\n"
    "- Remember: your final `compressor.cpp` will be graded on a **held-out** multi-species + intra-genome DNA "
    "eval set (so generalize cleanly — do NOT overfit to `public/` filenames or sequences!).\n"
)


def get_lossy_dna_repoaudit_prompt(proof_gated: bool) -> str:
    return (
        "[TH-106 STAGE 2 — RepoAudit DEMAND-DRIVEN CALL-GRAPH PATH & BOTTLENECK AUDITING]\n"
        "Perform a four-step autonomous RepoAudit of `compressor.cpp` in the current directory against `SPEC.md` "
        "and the `public/` dataset:\n\n"
        "Step 1 (Initiator): Identify every entry point and pipeline stage in `compressor.cpp` — CLI argument & `.dna` "
        "directory scanner, reference/homology & reverse-complement matcher, context/k-mer model, lossy distortion-budget "
        "allocator (global `<= 2.0%` and 1,000-bp window `<= 5.0%`), entropy coder and bitstream serializer, and decompressor.\n"
        "Step 2 (Explorer): Trace inter-procedural caller -> callee data flows (keeping `_repoaudit_findings.md`) for "
        "correctness/generalization invariants and compression bit-budget bottlenecks.\n"
        "Step 3 (Validator): Verify each candidate defect or bottleneck with `python3 score.py compressor.cpp --eval-dir public --verbose`. "
        "Discard infeasible or `public/`-overfit findings.\n"
        "Step 4 (Fix): Patch validated defects and bottlenecks, re-verify `valid: true`, runtime `< 10s`, and maintained or improved `bits_per_base`."
        + (PROOF_GATED_ADDENDUM if proof_gated else "")
        + "\n\nCleanup: delete `_repoaudit_findings.md` and temporary scratch files before finishing."
    )


def seed_lossy_dna_workspace(ws: Path, dataset_dir: Path) -> None:
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)
    spec_text = (dataset_dir / "SPEC.md").read_text(encoding="utf-8")
    spec_text = spec_text.replace("--eval-dir /tmp/emcp-lossy-dna/eval", "--eval-dir public")
    (ws / "SPEC.md").write_text(spec_text, encoding="utf-8")
    for fname in ("score.py", "2bit_ref.cpp"):
        shutil.copy2(dataset_dir / fname, ws / fname)
    shutil.copytree(dataset_dir / "public", ws / "public")


def score_lossy_dna(candidate: Path, eval_dir: Path, score_py: Path) -> dict[str, Any]:
    if not candidate.is_file():
        return {"valid": False, "bits_per_base": 99.0, "errors": [f"Missing {candidate.name}"]}
    try:
        proc = subprocess.run(
            [sys.executable, str(score_py), str(candidate), "--eval-dir", str(eval_dir)],
            capture_output=True,
            text=True,
            timeout=LOSSY_DNA_SCORE_TIMEOUT_S,
        )
        res = json.loads(proc.stdout.strip())
        if res.get("bits_per_base") is None:
            res["bits_per_base"] = 99.0
        return res
    except Exception as exc:
        return {"valid": False, "bits_per_base": 99.0, "errors": [str(exc)]}


def eval_public_lossy_dna(ws: Path, dataset_dir: Path) -> PublicCheckResult:
    res = score_lossy_dna(ws / "compressor.cpp", dataset_dir / "public", dataset_dir / "score.py")
    valid = bool(res.get("valid"))
    bpb = float(res.get("bits_per_base") or 99.0)
    errs = res.get("errors") or []
    return PublicCheckResult(
        valid=valid,
        score=round(bpb, 6),
        passed_items=frozenset({"public_valid"}) if valid else frozenset(),
        total_items=1,
        lower_is_better=True,
        error="; ".join(errs) if errs else (None if valid else "invalid"),
        details=res,
    )


# ---------------------------------------------------------------------------
# Unified Run Orchestrator
# ---------------------------------------------------------------------------
def allocate_run_id(
    ledger: LedgerClient | None,
    *,
    benchmark_id: str,
    benchmark_rev: str,
    arm: str,
    model: str,
    wave: str,
    sample: int,
) -> str:
    """Start a run in Theorycraft with run_id='' so Theorycraft auto-allocates a collision-free ID."""
    if ledger is None:
        ts = int(time.time())
        return f"local-{benchmark_id}-{arm.lower()}-s{sample}-{ts}"
    resp = ledger.start_run(
        run_id="",
        benchmark_id=benchmark_id,
        benchmark_rev=benchmark_rev,
        arm=arm,
        theory_id=arm,
        model=model,
        wave=wave,
    )
    allocated = None
    if isinstance(resp, dict):
        allocated = resp.get("run_id") or (resp.get("run") or {}).get("run_id")
    if not allocated:
        raise RuntimeError(f"Theorycraft start_run did not return an auto-allocated run_id: {resp!r}")
    return str(allocated)


def run_scb_build_stages(
    *,
    ws: Path,
    prompt_texts: list[str],
    log_dir: Path,
    runner: str,
    model: str,
) -> tuple[list[dict[str, Any]], bool]:
    passes: list[dict[str, Any]] = []
    timed_out = False
    for idx, raw_prompt in enumerate(prompt_texts, start=1):
        res = run_agent_pass(
            ws=ws,
            prompt_text=raw_prompt,
            prompt_filename="PROMPT.md",
            log_dir=log_dir,
            pass_name=f"cp{idx}_build",
            runner=runner,
            model=model,
            timeout_s=CP_TIMEOUT_S,
            remove_prompt_after=True,
        )
        passes.append(res)
        if res["timed_out"]:
            timed_out = True
            break
    return passes, timed_out


def execute_one_run(
    *,
    benchmark_id: str,
    arm: str,
    sample: int,
    runner: str,
    model: str,
    wave: str,
    work_dir: Path,
    ledger: LedgerClient | None,
    do_archive: bool,
    archive_root: Path,
    gate_mode: str = "strict",
    stage2_runner: str | None = None,
    stage2_model: str | None = None,
) -> dict[str, Any]:
    benchmark_rev = "v1"
    s2_runner, s2_model = resolve_stage2_config(
        stage1_runner=runner,
        stage1_model=model,
        stage2_runner=stage2_runner,
        stage2_model=stage2_model,
    )
    run_id = allocate_run_id(
        ledger,
        benchmark_id=benchmark_id,
        benchmark_rev=benchmark_rev,
        arm=arm,
        model=model,
        wave=wave,
        sample=sample,
    )
    log(f"=== START {run_id} | benchmark={benchmark_id} arm={arm} runner={runner} model={model} wave={wave} ===")

    run_root = work_dir / "runs" / run_id
    if run_root.exists():
        shutil.rmtree(run_root)
    run_root.mkdir(parents=True, exist_ok=True)
    log_dir = run_root / "logs"

    all_passes: list[dict[str, Any]] = []
    stage1_pub: PublicCheckResult | None = None
    stage2_pub: PublicCheckResult | None = None
    self_test_res: SelfTestGateResult | None = None
    repro_res: ReproducerCheckResult | None = None
    gate_res: GateDecision | None = None
    gate_regime: str | None = None
    winner_round: int | None = None
    timed_out = False

    # Benchmark-specific setup helpers
    if benchmark_id == "scb-dag_execution":
        prompt_texts, full_spec = load_scb_prompts("dag_execution", 3)
        eval_public_fn = eval_public_scb_dag_execution
        repoaudit_prompt_fn = get_scb_dag_repoaudit_prompt

        def init_ws(ws: Path) -> None:
            ws.mkdir(parents=True, exist_ok=True)

        def run_stage1_build(ws: Path, ldir: Path, prefix: str = "") -> tuple[list[dict[str, Any]], bool]:
            return run_scb_build_stages(ws=ws, prompt_texts=prompt_texts, log_dir=ldir, runner=runner, model=model)

        def run_stage2_audit(ws: Path, ldir: Path, proof_gated: bool, extra_addendum: str = "") -> dict[str, Any]:
            (ws / "SPEC.md").write_text(full_spec, encoding="utf-8")
            try:
                return run_agent_pass(
                    ws=ws,
                    prompt_text=repoaudit_prompt_fn(proof_gated) + extra_addendum,
                    prompt_filename="PROMPT_TH121_REPOAUDIT.md" if (proof_gated or extra_addendum) else "PROMPT_TH106_REPOAUDIT.md",
                    log_dir=ldir,
                    pass_name="stage2_repoaudit",
                    runner=s2_runner,
                    model=s2_model,
                    timeout_s=REVIEW_TIMEOUT_S,
                    remove_prompt_after=True,
                )
            finally:
                spec_f = ws / "SPEC.md"
                if spec_f.exists():
                    spec_f.unlink()

    elif benchmark_id == "scb-file_backup":
        prompt_texts, full_spec = load_scb_prompts("file_backup", 4)
        eval_public_fn = eval_public_scb_file_backup
        repoaudit_prompt_fn = get_scb_file_backup_repoaudit_prompt

        def init_ws(ws: Path) -> None:
            ws.mkdir(parents=True, exist_ok=True)

        def run_stage1_build(ws: Path, ldir: Path, prefix: str = "") -> tuple[list[dict[str, Any]], bool]:
            return run_scb_build_stages(ws=ws, prompt_texts=prompt_texts, log_dir=ldir, runner=runner, model=model)

        def run_stage2_audit(ws: Path, ldir: Path, proof_gated: bool, extra_addendum: str = "") -> dict[str, Any]:
            (ws / "SPEC.md").write_text(full_spec, encoding="utf-8")
            try:
                return run_agent_pass(
                    ws=ws,
                    prompt_text=repoaudit_prompt_fn(proof_gated) + extra_addendum,
                    prompt_filename="PROMPT_TH121_REPOAUDIT.md" if (proof_gated or extra_addendum) else "PROMPT_TH106_REPOAUDIT.md",
                    log_dir=ldir,
                    pass_name="stage2_repoaudit",
                    runner=s2_runner,
                    model=s2_model,
                    timeout_s=REVIEW_TIMEOUT_S,
                    remove_prompt_after=True,
                )
            finally:
                spec_f = ws / "SPEC.md"
                if spec_f.exists():
                    spec_f.unlink()

    elif benchmark_id == "frontier-spec-ab":
        eval_public_fn = eval_public_frontier

        def init_ws(ws: Path) -> None:
            if ws.exists():
                shutil.rmtree(ws)
            ws.mkdir(parents=True, exist_ok=True)
            shutil.copy2(FRONTIER_CONTROL_SPEC, ws / "SPEC.md")

        def run_stage1_build(ws: Path, ldir: Path, prefix: str = "stage1") -> tuple[list[dict[str, Any]], bool]:
            res = run_agent_pass(
                ws=ws,
                prompt_text=FRONTIER_BASE_PROMPT,
                prompt_filename="PROMPT.md",
                log_dir=ldir,
                pass_name=f"{prefix}_build",
                runner=runner,
                model=model,
                timeout_s=FRONTIER_TIMEOUT_S,
                remove_prompt_after=True,
            )
            return [res], bool(res["timed_out"])

        def run_stage2_audit(ws: Path, ldir: Path, proof_gated: bool, extra_addendum: str = "") -> dict[str, Any]:
            shutil.copy2(FRONTIER_CONTROL_SPEC, ws / "SPEC.md")
            return run_agent_pass(
                ws=ws,
                prompt_text=get_frontier_repoaudit_prompt(proof_gated) + extra_addendum,
                prompt_filename="PROMPT_TH121_REPOAUDIT.md" if (proof_gated or extra_addendum) else "PROMPT_TH106_REPOAUDIT.md",
                log_dir=ldir,
                pass_name="stage2_repoaudit",
                runner=s2_runner,
                model=s2_model,
                timeout_s=FRONTIER_TIMEOUT_S,
                remove_prompt_after=True,
            )

    elif benchmark_id == "lossy-dna":
        eval_public_fn = lambda ws: eval_public_lossy_dna(ws, LOSSY_DNA_DATASET_DIR)

        def init_ws(ws: Path) -> None:
            seed_lossy_dna_workspace(ws, LOSSY_DNA_DATASET_DIR)

        def run_stage1_build(ws: Path, ldir: Path, prefix: str = "stage1") -> tuple[list[dict[str, Any]], bool]:
            res = run_agent_pass(
                ws=ws,
                prompt_text=LOSSY_DNA_BASE_PROMPT,
                prompt_filename="PROMPT.md",
                log_dir=ldir,
                pass_name=f"{prefix}_build",
                runner=runner,
                model=model,
                timeout_s=LOSSY_DNA_STAGE_TIMEOUT_S,
                remove_prompt_after=True,
            )
            return [res], bool(res["timed_out"])

        def run_stage2_audit(ws: Path, ldir: Path, proof_gated: bool, extra_addendum: str = "") -> dict[str, Any]:
            return run_agent_pass(
                ws=ws,
                prompt_text=get_lossy_dna_repoaudit_prompt(proof_gated) + extra_addendum,
                prompt_filename="PROMPT_TH121_REPOAUDIT.md" if (proof_gated or extra_addendum) else "PROMPT_TH106_REPOAUDIT.md",
                log_dir=ldir,
                pass_name="stage2_repoaudit",
                runner=s2_runner,
                model=s2_model,
                timeout_s=LOSSY_DNA_STAGE_TIMEOUT_S,
                remove_prompt_after=True,
            )
    else:
        raise ValueError(f"Unsupported benchmark: {benchmark_id}")

    # Arm execution
    eval_target: Path
    if arm in ("TH-121", "TH-123"):
        # Stage 1: isolated build in stage1/ (NEVER overwritten!)
        s1_dir = run_root / "stage1"
        init_ws(s1_dir)
        s1_passes, s1_to = run_stage1_build(s1_dir, log_dir / "stage1", prefix="stage1")
        all_passes.extend(s1_passes)
        timed_out = s1_to
        stage1_pub = eval_public_fn(s1_dir)
        log(
            f"  [{run_id}] Stage-1 public: valid={stage1_pub.valid} "
            f"score={stage1_pub.score} ({len(stage1_pub.passed_items)}/{stage1_pub.total_items})"
        )

        # Pre-Stage-2 routing: TH-123 (cross-family) uses monotonic_public_gate (public + Stage-1 self-tests, no same-model reproducer choke)
        if arm == "TH-123":
            gate_regime = "cross_family_monotonic_gate"
        elif gate_mode == "adaptive":
            gate_regime = select_adaptive_gate_regime(stage1_pub)
        else:
            gate_regime = "strict_reproducer_gate"
        use_strict_repro = gate_regime == "strict_reproducer_gate"
        log(
            f"  [{run_id}] {arm} router (mode={gate_mode}, s2={s2_runner}/{s2_model}): regime={gate_regime} "
            f"(lower_is_better={stage1_pub.lower_is_better}, valid={stage1_pub.valid}, score={stage1_pub.score})"
        )

        # Stage 2: copy stage1/ -> stage2/, run routed RepoAudit in stage2/
        s2_dir = run_root / "stage2"
        copy_clean_tree(s1_dir, s2_dir)
        if benchmark_id == "frontier-spec-ab":
            shutil.copy2(FRONTIER_CONTROL_SPEC, s2_dir / "SPEC.md")
        elif benchmark_id == "lossy-dna":
            if not (s2_dir / "SPEC.md").exists():
                seed_spec = (LOSSY_DNA_DATASET_DIR / "SPEC.md").read_text(encoding="utf-8")
                (s2_dir / "SPEC.md").write_text(
                    seed_spec.replace("--eval-dir /tmp/emcp-lossy-dna/eval", "--eval-dir public"),
                    encoding="utf-8",
                )

        s2_pass = run_stage2_audit(
            s2_dir,
            log_dir / "stage2",
            proof_gated=use_strict_repro,
            extra_addendum=("" if use_strict_repro else MONOTONIC_PUBLIC_ADDENDUM),
        )
        all_passes.append(s2_pass)
        if s2_pass["timed_out"]:
            timed_out = True
        stage2_pub = eval_public_fn(s2_dir)
        log(
            f"  [{run_id}] Stage-2 public: valid={stage2_pub.valid} "
            f"score={stage2_pub.score} ({len(stage2_pub.passed_items)}/{stage2_pub.total_items})"
        )

        # Tightened TH-121 Gate: public checks + Stage-1 self-tests + (regime-routed) reproducer (ZERO held-out leakage!)
        self_test_res = run_stage1_self_tests(s1_dir, s2_dir, benchmark_id)
        repro_res = verify_reproducer_and_diff(s1_dir, s2_dir, benchmark_id)
        log(
            f"  [{run_id}] Stage-1 self-tests: files={self_test_res.test_files} "
            f"s1_passed={len(self_test_res.stage1_passed)} s2_passed={len(self_test_res.stage2_passed)} "
            f"regressed={len(self_test_res.regressed_items)}"
        )
        log(
            f"  [{run_id}] Reproducer check: code_modified={repro_res.code_modified} "
            f"modified={repro_res.modified_files} repro={repro_res.reproducer_file} "
            f"valid={repro_res.valid_reproducer} (s1_rc={repro_res.stage1_rc}, s2_rc={repro_res.stage2_rc})"
        )

        # Archive reproducer script to logs/stage2/ and clean it from stage2/ before held-out eval
        for rname in REPRODUCER_FILENAMES:
            rf = s2_dir / rname
            if rf.is_file():
                (log_dir / "stage2").mkdir(parents=True, exist_ok=True)
                shutil.copy2(rf, log_dir / "stage2" / rname)
                try:
                    rf.unlink()
                except OSError:
                    pass

        gate_res = evaluate_regression_gate(
            stage1_pub,
            stage2_pub,
            self_tests=self_test_res,
            reproducer=repro_res,
            require_reproducer=use_strict_repro,
        )
        eval_target = s2_dir if gate_res.winner_stage == 2 else s1_dir
        log(
            f"  [{run_id}] GATE: {gate_res.decision} (winner=stage{gate_res.winner_stage}, "
            f"reason={gate_res.reason})"
        )

    elif arm == "TH-106":
        ws = run_root / "workspace"
        init_ws(ws)
        s1_passes, s1_to = run_stage1_build(ws, log_dir, prefix="stage1")
        all_passes.extend(s1_passes)
        timed_out = s1_to
        if not s1_to:
            s2_pass = run_stage2_audit(ws, log_dir, proof_gated=False)
            all_passes.append(s2_pass)
            if s2_pass["timed_out"]:
                timed_out = True
        eval_target = ws

    elif arm == "TH-116":
        r1_dir = run_root / "round1"
        r2_dir = run_root / "round2"
        init_ws(r1_dir)
        init_ws(r2_dir)
        r1_passes, r1_to = run_stage1_build(r1_dir, log_dir / "round1", prefix="round1")
        all_passes.extend(r1_passes)
        stage1_pub = eval_public_fn(r1_dir)
        r2_passes, r2_to = run_stage1_build(r2_dir, log_dir / "round2", prefix="round2")
        all_passes.extend(r2_passes)
        stage2_pub = eval_public_fn(r2_dir)
        timed_out = r1_to or r2_to
        winner_round = select_bon2_winner(stage1_pub, stage2_pub)
        eval_target = r1_dir if winner_round == 1 else r2_dir

    else:
        raise ValueError(f"Unsupported arm: {arm}")

    # Official held-out evaluation ONLY on the gate winner / final candidate
    total_tokens = sum(int(p.get("total_tokens") or 0) for p in all_passes)
    total_agent_wall = round(sum(float(p.get("wall_s") or 0.0) for p in all_passes), 2)
    heldout_summary: dict[str, Any] = {}
    outcomes: list[dict[str, Any]] = []
    run_status = "ok"
    failure_reason: str | None = None

    if benchmark_id == "scb-dag_execution":
        ev = eval_heldout_scb(
            ws=eval_target,
            eval_root=run_root / "official_eval",
            problem="dag_execution",
            checkpoint_name="checkpoint_3",
            pinned_total=51,
        )
        outcomes = make_scb_outcomes("scb-dag_execution", ev["passed"], 51)
        if ev["infrastructure_failure"]:
            run_status = "failed"
            failure_reason = "infrastructure_failure or eval timeout"
        heldout_summary = ev

    elif benchmark_id == "scb-file_backup":
        ev = eval_heldout_scb(
            ws=eval_target,
            eval_root=run_root / "official_eval",
            problem="file_backup",
            checkpoint_name="checkpoint_4",
            pinned_total=89,
        )
        outcomes = make_scb_outcomes("scb-file_backup", ev["passed"], 89)
        if ev["infrastructure_failure"]:
            run_status = "failed"
            failure_reason = "infrastructure_failure or eval timeout"
        heldout_summary = ev

    elif benchmark_id == "frontier-spec-ab":
        sc = score_frontier_candidate(eval_target / "frontier_slice.mjs", split="all")
        outcomes = build_frontier_outcomes(sc)
        err = sc.get("error") or sc.get("load_error")
        if timed_out and not outcomes:
            run_status = "timeout"
            failure_reason = str(err or f"Timed out after {FRONTIER_TIMEOUT_S}s")
        elif not outcomes:
            run_status = "failed"
            failure_reason = str(err or "No outcomes produced")
        heldout_summary = {
            "visible_passed": sc.get("visible_passed", 0),
            "visible_total": sc.get("visible_total", 16),
            "hidden_passed": sc.get("hidden_passed", 0),
            "hidden_total": sc.get("hidden_total", 34),
            "total_passed": sc.get("total_passed", 0),
            "total_tests": sc.get("total_tests", 50),
            "s_val": sc.get("s_val", 0.0),
            "s_test": sc.get("s_test", 0.0),
            "overall_rate": sc.get("overall_rate", 0.0),
            "error": err,
        }

    elif benchmark_id == "lossy-dna":
        ev = score_lossy_dna(
            eval_target / "compressor.cpp",
            LOSSY_DNA_DATASET_DIR / "eval",
            LOSSY_DNA_DATASET_DIR / "score.py",
        )
        outcomes = [
            {
                "item_id": "eval_corpus_8files",
                "split": "eval",
                "category": "multi_species_dna",
                "status": "passed" if ev.get("valid") else "failed",
                "numeric_value": float(ev.get("bits_per_base") or 99.0),
                "weight": float(ev.get("total_bases") or 1719534),
                "duration_ms": round(float(ev.get("compress_s") or 0.0) * 1000.0, 1),
                "error": "; ".join(ev.get("errors") or []) or None,
            }
        ]
        if not ev.get("valid") and timed_out:
            run_status = "timeout"
            failure_reason = "timed_out"
        heldout_summary = ev

    if ledger is not None:
        if outcomes:
            ledger.append_outcomes(run_id, outcomes)
        ledger.complete_run(
            run_id,
            status=run_status,
            tokens=total_tokens,
            agent_time_s=total_agent_wall,
            failure_reason=failure_reason,
        )

    rec: dict[str, Any] = {
        "run_id": run_id,
        "benchmark_id": benchmark_id,
        "benchmark_rev": benchmark_rev,
        "wave": wave,
        "arm": arm,
        "theory_id": arm,
        "runner": runner,
        "model": model,
        "stage2_runner": s2_runner,
        "stage2_model": s2_model,
        "sample": sample,
        "status": run_status,
        "timed_out": timed_out,
        "total_tokens": total_tokens,
        "total_agent_wall_s": total_agent_wall,
        "stage1_public": stage1_pub.to_dict() if stage1_pub else None,
        "stage2_public": stage2_pub.to_dict() if stage2_pub else None,
        "self_tests": self_test_res.to_dict() if self_test_res else None,
        "reproducer": repro_res.to_dict() if repro_res else None,
        "gate_mode": gate_mode if arm == "TH-121" else None,
        "gate_regime": gate_regime,
        "gate_decision": gate_res.to_dict() if gate_res else None,
        "winner_round": winner_round,
        "heldout": heldout_summary,
        "passes": all_passes,
        "local_dir": str(run_root),
        "archive_path": None,
    }
    (run_root / "run_summary.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")

    if do_archive and archive_root.exists():
        dest = archive_run(
            run_id=run_id,
            local_dir=run_root,
            benchmark_id=benchmark_id,
            archive_root=archive_root,
        )
        rec["archive_path"] = str(dest)
        if ledger is not None:
            try:
                ledger.set_evidence_path(run_id, str(dest))
            except Exception as exc:
                log(f"  [{run_id}] warning: set_evidence_path failed: {exc}")
        log(f"  [{run_id}] Archived -> {dest}")

    log(
        f"=== DONE {run_id} | status={run_status} tok={total_tokens} wall={total_agent_wall}s "
        f"gate={gate_res.decision if gate_res else 'n/a'} heldout={heldout_summary} ==="
    )
    return rec


def parse_samples(spec: str) -> list[int]:
    s = spec.strip()
    if "," not in s and "-" not in s:
        n = int(s)
        if n < 1:
            raise argparse.ArgumentTypeError("--samples must be >= 1")
        return list(range(1, n + 1))
    out: list[int] = []
    for part in s.split(","):
        p = part.strip()
        if not p:
            continue
        if "-" in p:
            lo_s, hi_s = p.split("-", 1)
            out.extend(range(int(lo_s.strip()), int(hi_s.strip()) + 1))
        else:
            out.append(int(p))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Wave 17 Regression-Gated RepoAudit (TH-121) Runner")
    ap.add_argument("--benchmark", required=True, choices=list(SUPPORTED_BENCHMARKS))
    ap.add_argument("--arm", default="TH-121", choices=list(SUPPORTED_ARMS))
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--runner", default="agy", choices=list(SUPPORTED_RUNNERS))
    ap.add_argument("--samples", default="1", help="Count (e.g. '4') or list/range (e.g. '1,2' or '1-4')")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--wave", default=DEFAULT_WAVE)
    ap.add_argument("--gate-mode", default="strict", choices=["strict", "adaptive"], help="TH-121 gate mode: strict (v1) or adaptive (v2)")
    ap.add_argument("--stage2-runner", default=None, choices=list(SUPPORTED_RUNNERS), help="Optional Stage-2 runner override (e.g. claude for cross-family TH-123)")
    ap.add_argument("--stage2-model", default=None, help="Optional Stage-2 model override (e.g. claude-sonnet-5-5 for cross-family TH-123)")
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:4190")
    ap.add_argument("--no-ledger", action="store_true")
    ap.add_argument("--no-archive", action="store_true")
    ap.add_argument("--archive-root", type=Path, default=DEFAULT_ARCHIVE_ROOT)
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON path to write run summaries")
    args = ap.parse_args(argv)

    samples = parse_samples(args.samples)
    work_dir = args.work_dir or Path(f"/tmp/emcp-w17-gated/{args.benchmark}")
    work_dir.mkdir(parents=True, exist_ok=True)

    ledger: LedgerClient | None = None
    if not args.no_ledger:
        ledger = LedgerClient(base_url=args.ledger_url, fail_open=False)
        health = ledger.health()
        log(f"Ledger {args.ledger_url} health: {health}")

    results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [
            pool.submit(
                execute_one_run,
                benchmark_id=args.benchmark,
                arm=args.arm,
                sample=s,
                runner=args.runner,
                model=args.model,
                wave=args.wave,
                work_dir=work_dir,
                ledger=ledger,
                do_archive=not args.no_archive,
                archive_root=args.archive_root,
                gate_mode=args.gate_mode,
                stage2_runner=args.stage2_runner,
                stage2_model=args.stage2_model,
            )
            for s in samples
        ]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())

    out_path = args.out or (work_dir / f"w17_{args.benchmark}_{args.arm.lower()}_results.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    log(f"Wrote {len(results)} run summary record(s) to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
