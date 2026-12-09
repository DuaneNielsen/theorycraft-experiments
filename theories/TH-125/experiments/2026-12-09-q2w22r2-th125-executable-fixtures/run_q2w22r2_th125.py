#!/usr/bin/env python3
"""Q2W22R2 Runner: Interleaved CONTROL + TH-125 (Monotonic Compiled Spec + Executable Prior-Checkpoint Prose Fixtures + Cross-Family Stage-2 Auditor).

Revises TH-124 based on Q2W22 forensic smoke diagnosis (SMOKE_DIAGNOSIS.md, b23aad3):
  - CONTROL: Standard multi-checkpoint SlopCodeBench build via `agy` / `gemini-4-hydrogen-medium`.
  - TH-125:
    * Stage 1 (Q2): At each checkpoint k, freezes all prior SPEC_cp1..cp{k-1}.toml AND
      prior executable CLI fixtures legacy_fixtures_cp1..cp{k-1}.py read-only (0o444);
      compiles SPEC_cp{k}.toml (with explicit [compatibility] activation rules whenever a
      later checkpoint narrows an accepted field) + legacy_fixtures_cp{k}.py (capturing
      every concrete prose example as an executable CLI pytest fixture); builds checkpoint k
      with mandatory replay of all legacy_fixtures_cp1..cp{k}.py before finishing; then
      freezes legacy_fixtures_cp{k}.py (0o444) before checkpoint k+1.
    * Stage 2 (reusing Q3's frozen run_w17_gated.py TH-123): Cross-family RepoAudit by
      `claude` / `claude-sonnet-5-5` with read-only SPEC_cp*.toml + legacy_fixtures_cp*.py,
      gated on public checks + unmodified Stage-1 self-tests + zero regressions on frozen
      legacy_fixtures_cp*.py (zero held-out leakage).

Benchmarks (N=6 interleaved per arm per benchmark = 24 runs total, sample IDs 1..6):
  - scb-file_backup   (4 checkpoints, checkpoint_4, pinned_total=89, official=jeffreys_net_bits, delta_min=11.4 bits)
  - scb-dag_execution (3 checkpoints, checkpoint_3, pinned_total=51, official=jeffreys_net_bits, delta_min=4.6 bits)
"""
from __future__ import annotations

import argparse
import concurrent.futures
import importlib.util
import json
import os
import shutil
import stat
import sys
import time
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = (
    _SCRIPT_DIR.parents[1]
    if len(_SCRIPT_DIR.parents) >= 2 and (_SCRIPT_DIR.parents[1] / "lib").is_dir()
    else _SCRIPT_DIR
)
for _p in (_REPO_ROOT / "lib", _SCRIPT_DIR):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from emcp_ledger_client import LedgerClient  # noqa: E402

os.environ.setdefault("EMCP_QUESTION", "Q2")

THEORY_ID = "TH-125"
SUPPORTED_ARMS = ("CONTROL", "TH-125")
WAVE = "wave22r2-th125-executable-fixtures"
BENCHMARK_REV = "v1"
DEFAULT_STAGE1_RUNNER = "agy"
DEFAULT_STAGE1_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_STAGE2_RUNNER = "claude"
DEFAULT_STAGE2_MODEL = "claude-sonnet-5-5"
PREGEN_TIMEOUT_S = 240
FIXTURE_REPLAY_TIMEOUT_S = 90
DEFAULT_WORK_DIR = Path("/tmp/emcp-q2w22r2-th125")
SUPPORTED_BENCHMARKS = ("scb-file_backup", "scb-dag_execution")
DEFAULT_SAMPLES = (1, 2, 3, 4, 5, 6)

BENCH_META: dict[str, dict[str, Any]] = {
    "scb-file_backup": {
        "problem": "file_backup",
        "checkpoints": 4,
        "checkpoint_name": "checkpoint_4",
        "pinned_total": 89,
    },
    "scb-dag_execution": {
        "problem": "dag_execution",
        "checkpoints": 3,
        "checkpoint_name": "checkpoint_3",
        "pinned_total": 51,
    },
}

SPEC_TOML_NAMES = tuple(f"SPEC_cp{i}.toml" for i in range(1, 5))
FIXTURE_FILE_NAMES = tuple(f"legacy_fixtures_cp{i}.py" for i in range(1, 5))
FROZEN_ARTIFACT_NAMES = SPEC_TOML_NAMES + FIXTURE_FILE_NAMES

LEAK_PATTERNS = (
    "slop-code-bench/problems",
    "test_checkpoint_",
    "eval_heldout",
    "slop-code eval",
)


def load_w17_module() -> Any:
    """Import Q3's frozen run_w17_gated.py without duplicating gate logic."""
    candidates = [
        _SCRIPT_DIR / "run_w17_gated.py",
        _REPO_ROOT / "experiments" / "2026-12-07-wave17-gated-repoaudit" / "run_w17_gated.py",
    ]
    for path in candidates:
        if path.is_file():
            spec = importlib.util.spec_from_file_location("run_w17_gated", path)
            assert spec is not None and spec.loader is not None
            mod = importlib.util.module_from_spec(spec)
            sys.modules["run_w17_gated"] = mod
            spec.loader.exec_module(mod)
            # Exclude frozen SPEC_cp*.toml and legacy_fixtures_cp*.py from code-diff & heldout staging
            for name in FROZEN_ARTIFACT_NAMES:
                mod.IGNORE_NAMES.add(name)
            return mod
    raise FileNotFoundError(f"run_w17_gated.py not found in {candidates}")


def freeze_spec_files(ws: Path, up_to_cp: int) -> list[str]:
    """Mark SPEC_cp1..SPEC_cp{up_to_cp}.toml read-only (0o444)."""
    frozen: list[str] = []
    for i in range(1, up_to_cp + 1):
        p = ws / f"SPEC_cp{i}.toml"
        if p.is_file():
            os.chmod(p, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
            frozen.append(p.name)
    return frozen


def freeze_fixture_files(ws: Path, up_to_cp: int) -> list[str]:
    """Mark legacy_fixtures_cp1..legacy_fixtures_cp{up_to_cp}.py read-only (0o444)."""
    frozen: list[str] = []
    for i in range(1, up_to_cp + 1):
        p = ws / f"legacy_fixtures_cp{i}.py"
        if p.is_file():
            os.chmod(p, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
            frozen.append(p.name)
    return frozen


def unfreeze_frozen_artifacts(ws: Path) -> None:
    """Restore owner write permission on SPEC_cp*.toml and legacy_fixtures_cp*.py (for copy/cleanup)."""
    for name in FROZEN_ARTIFACT_NAMES:
        p = ws / name
        if p.is_file():
            os.chmod(p, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)


def copy_frozen_artifacts(src_dir: Path, dst_dir: Path) -> tuple[list[str], list[str]]:
    """Explicitly copy SPEC_cp*.toml and legacy_fixtures_cp*.py (since IGNORE_NAMES skips them in copy_clean_tree)."""
    copied_specs: list[str] = []
    copied_fixtures: list[str] = []
    for name in FROZEN_ARTIFACT_NAMES:
        src = src_dir / name
        if src.is_file():
            dst = dst_dir / name
            if dst.exists():
                os.chmod(dst, stat.S_IRUSR | stat.S_IWUSR)
            shutil.copy2(src, dst)
            if name.startswith("SPEC_cp"):
                copied_specs.append(name)
            else:
                copied_fixtures.append(name)
    return copied_specs, copied_fixtures


def check_legacy_fixtures_regression(
    w17: Any,
    s1_dir: Path,
    s2_dir: Path,
    fixture_names: list[str],
) -> dict[str, Any]:
    """Run unmodified Stage-1 legacy_fixtures_cp*.py overlaid onto Stage 1 and Stage 2 using w17._run_pytest_on_tree.

    Tracks exact per-test pytest node-ID regressions (s1_passed - s2_passed) so a single failing
    Stage-1 fixture cannot disable regression protection for passing fixtures, and Stage 2 cannot
    weaken or overwrite legacy_fixtures_cp*.py.
    """
    present = [name for name in fixture_names if (s1_dir / name).is_file()]
    if not present:
        return {
            "ran": False,
            "fixtures": [],
            "s1_passed_count": 0,
            "s2_passed_count": 0,
            "regressed": [],
            "s1_error": None,
            "s2_error": None,
            "has_regression": False,
        }
    s1_passed, s1_err = w17._run_pytest_on_tree(
        s1_dir, present, overlay_src=s1_dir, timeout_s=FIXTURE_REPLAY_TIMEOUT_S
    )
    s2_passed, s2_err = w17._run_pytest_on_tree(
        s2_dir, present, overlay_src=s1_dir, timeout_s=FIXTURE_REPLAY_TIMEOUT_S
    )
    regressed = sorted(s1_passed - s2_passed)
    has_regression = bool(regressed) or (bool(s1_passed) and s2_err is not None)
    return {
        "ran": True,
        "fixtures": present,
        "s1_passed_count": len(s1_passed),
        "s2_passed_count": len(s2_passed),
        "regressed": regressed,
        "s1_error": s1_err,
        "s2_error": s2_err,
        "has_regression": has_regression,
    }


def monotonic_spec_compile_prompt(
    cp_idx: int,
    raw_prompt: str,
    prior_specs: list[str],
    prior_fixtures: list[str],
) -> str:
    prior_clause = (
        f"Prior checkpoint specs ({', '.join(prior_specs)}) and executable prose fixtures "
        f"({', '.join(prior_fixtures) if prior_fixtures else 'none'}) are FROZEN read-only invariants. "
        "Read them carefully and NEVER contradict, remove, or weaken any prior CLI flag, "
        "exit code, file format, or backward-compatibility requirement.\n"
        if prior_specs
        else "This is Checkpoint 1 (initial contract).\n"
    )
    return (
        f"[TH-125 MONOTONIC SPEC & EXECUTABLE FIXTURE COMPILER — CHECKPOINT {cp_idx}]\n"
        f"{prior_clause}"
        f"Create TWO files in the current directory for Checkpoint {cp_idx} (do NOT write implementation "
        "code yet and do NOT modify any existing `SPEC_cp*.toml` or `legacy_fixtures_cp*.py` file):\n"
        f"1. `SPEC_cp{cp_idx}.toml`: concise typed TOML capturing ONLY the additive requirements of "
        f"Checkpoint {cp_idx}. Include [meta], [cli] flags/args/exit_codes, [schema] new fields/defaults, "
        "[compatibility] (CRITICAL: whenever this checkpoint narrows or requires a field that earlier "
        "checkpoints treated as optional or unused, explicitly state the EXACT activation condition — "
        "e.g. only validate when the new CLI flag/feature is active, so earlier-checkpoint invocations "
        "with legacy values still succeed), [invariants], and [edge_cases].\n"
        f"2. `legacy_fixtures_cp{cp_idx}.py`: a runnable `pytest` file encoding EVERY concrete prose "
        f"example from Checkpoint {cp_idx}'s specification below as an executable subprocess CLI test "
        "(using `tmp_path`, writing the exact example input/config verbatim including any unused/legacy "
        "field values, invoking the CLI with the exact example flags, and asserting exit code 0 plus "
        "the documented stdout/JSONL/file output). Keep it self-contained and fast.\n\n"
        "=== CHECKPOINT SPECIFICATION ===\n"
        f"{raw_prompt}\n"
    )


def monotonic_build_prompt(
    cp_idx: int,
    raw_prompt: str,
    all_specs: list[str],
    prior_fixtures: list[str],
    current_fixture: str | None,
) -> str:
    specs_list = ", ".join(all_specs) if all_specs else f"SPEC_cp{cp_idx}.toml"
    all_fix = list(prior_fixtures) + ([current_fixture] if current_fixture else [])
    replay_cmd = f"pytest -q {' '.join(all_fix)}" if all_fix else "pytest -q"
    prior_fix_note = (
        f"Prior executable prose fixtures ({', '.join(prior_fixtures)}) are FROZEN read-only — "
        "every single test in them MUST continue passing with ZERO regressions!\n"
        if prior_fixtures
        else ""
    )
    return (
        f"[TH-125 MONOTONIC BUILD + MANDATORY FIXTURE REPLAY — CHECKPOINT {cp_idx}]\n"
        f"Read the cumulative frozen contract files ({specs_list}) together with the prose "
        "specification below.\n"
        f"{prior_fix_note}"
        "Whenever a new checkpoint introduces stricter validation on a field, obey the "
        "[compatibility] section so prior-checkpoint invocations (omitting new flags or carrying "
        "legacy/ignored values from earlier prose examples) keep exiting 0 with prior output.\n"
        f"MANDATORY BEFORE FINISHING: run `{replay_cmd}` against your CLI and verify ALL tests pass. "
        "Do NOT modify any `SPEC_cp*.toml` or prior `legacy_fixtures_cp*.py` file.\n\n"
        "=== CHECKPOINT SPECIFICATION ===\n"
        f"{raw_prompt}\n"
    )


def stage2_spec_addendum(all_specs: list[str], all_fixtures: list[str]) -> str:
    if not all_specs and not all_fixtures:
        return ""
    fix_clause = (
        f"Frozen executable prior-checkpoint prose fixtures ({', '.join(all_fixtures)}) are also "
        f"present. Run `pytest -q {' '.join(all_fixtures)}` during your audit and verify ZERO "
        "regressions on every prior-checkpoint prose example (including invocations omitting newer flags).\n"
        if all_fixtures
        else ""
    )
    return (
        "\n[TH-125 CUMULATIVE SPEC & EXECUTABLE FIXTURE CONTEXT]\n"
        f"Read-only cumulative checkpoint contracts ({', '.join(all_specs) if all_specs else 'none'}) "
        "are present in this directory alongside SPEC.md.\n"
        f"{fix_clause}"
        "Check specifically for eager validation or schema narrowing that breaks prior-checkpoint "
        "invocations. Do NOT modify any `SPEC_cp*.toml` or `legacy_fixtures_cp*.py` file.\n"
    )


def audit_transcript_for_leaks(transcript: str) -> list[str]:
    """Scan agent stdout/stderr/jsonl transcript for held-out test access."""
    low = transcript.lower()
    return [pat for pat in LEAK_PATTERNS if pat.lower() in low]


def scan_log_dir_for_leaks(log_dir: Path) -> list[str]:
    """Scan all agent logs under log_dir (matching w17 *_stream.jsonl & *_stderr.txt) for held-out leaks."""
    hits: list[str] = []
    if not log_dir.is_dir():
        return hits
    seen_files: set[Path] = set()
    for ext in ("*.jsonl", "*_stderr.txt", "*_stdout.txt", "*.stderr.txt", "*.stdout.txt"):
        for lf in sorted(log_dir.rglob(ext)):
            if lf in seen_files:
                continue
            seen_files.add(lf)
            try:
                txt = lf.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            rel = str(lf.relative_to(log_dir))
            for h in audit_transcript_for_leaks(txt):
                tag = f"{rel}:{h}"
                if tag not in hits:
                    hits.append(tag)
    return hits


def format_smoke_results(
    rows: list[dict[str, Any]],
    *,
    wave: str = WAVE,
    evidence_path: str = "/data/archive/research-evidence",
) -> dict[str, Any]:
    """Format runner results to match plans/descriptors/smoke-results.schema.json."""
    out = []
    cells_map: dict[str, list[str]] = {}
    for r in rows:
        leak_hits = r.get("leak_hits") or []
        arm = r.get("arm", THEORY_ID)
        bid = r["benchmark_id"]
        rid = r.get("run_id", "")
        cells_map.setdefault(bid, []).append(rid)
        entry: dict[str, Any] = {
            "run_id": rid,
            "arm": arm,
            "benchmark": bid,
            "model": r["model"],
            "sample": r["sample"],
            "overall_pass_rate": r["overall_pass_rate"] if r.get("status") == "ok" else None,
            "s_test": r["overall_pass_rate"] if r.get("status") == "ok" else None,
            "timed_out": bool(r.get("timed_out")),
            "round_timed_out": r.get("round_timed_out") or [],
            "leak": bool(r.get("leak") or leak_hits),
            "leak_evidence": ", ".join(leak_hits),
            "fallback": False,
            "oracle_backend_counts": {},
            "tokens": r.get("total_tokens", 0),
            "status": r.get("status"),
        }
        if r.get("error"):
            entry["error"] = r["error"]
        out.append(entry)
    gate_cells = [
        {"benchmark_id": bid, "theory_id": THEORY_ID, "run_ids": rids}
        for bid, rids in sorted(cells_map.items())
    ]
    return {
        "wave": wave,
        "evidence_path": evidence_path,
        "gate_cells": gate_cells,
        "runs": out,
    }


def run_monotonic_stage1(
    *,
    w17: Any,
    ws: Path,
    prompt_texts: list[str],
    log_dir: Path,
    runner: str,
    model: str,
) -> tuple[list[dict[str, Any]], list[bool], list[str], list[str]]:
    """Run append-only monotonic SPEC_cp{k}.toml + legacy_fixtures_cp{k}.py compilation and build."""
    passes: list[dict[str, Any]] = []
    round_tos: list[bool] = []
    created_specs: list[str] = []
    created_fixtures: list[str] = []

    for idx, raw_prompt in enumerate(prompt_texts, start=1):
        prior_specs = freeze_spec_files(ws, idx - 1)
        prior_fixtures = freeze_fixture_files(ws, idx - 1)

        spec_pass = w17.run_agent_pass(
            ws=ws,
            prompt_text=monotonic_spec_compile_prompt(idx, raw_prompt, prior_specs, prior_fixtures),
            prompt_filename="PROMPT.md",
            log_dir=log_dir,
            pass_name=f"cp{idx}_spec_fixture_compile",
            runner=runner,
            model=model,
            timeout_s=PREGEN_TIMEOUT_S,
            remove_prompt_after=True,
        )
        passes.append(spec_pass)
        spec_to = bool(spec_pass["timed_out"] or spec_pass.get("wall_s", 0.0) >= PREGEN_TIMEOUT_S - 5)
        round_tos.append(spec_to)
        if spec_to:
            break

        if (ws / f"SPEC_cp{idx}.toml").is_file():
            created_specs = freeze_spec_files(ws, idx)
        cur_fixture = f"legacy_fixtures_cp{idx}.py" if (ws / f"legacy_fixtures_cp{idx}.py").is_file() else None

        build_pass = w17.run_agent_pass(
            ws=ws,
            prompt_text=monotonic_build_prompt(idx, raw_prompt, created_specs, prior_fixtures, cur_fixture),
            prompt_filename="PROMPT.md",
            log_dir=log_dir,
            pass_name=f"cp{idx}_build",
            runner=runner,
            model=model,
            timeout_s=w17.CP_TIMEOUT_S,
            remove_prompt_after=True,
        )
        passes.append(build_pass)
        build_to = bool(build_pass["timed_out"] or build_pass.get("wall_s", 0.0) >= w17.CP_TIMEOUT_S - 5)
        round_tos.append(build_to)
        if build_to:
            break

        # Freeze checkpoint k's fixture file once checkpoint k build completes so cp k+1..N cannot weaken it
        created_fixtures = freeze_fixture_files(ws, idx)

    return passes, round_tos, created_specs, created_fixtures


def execute_one_run(
    *,
    w17: Any,
    benchmark_id: str,
    arm: str,
    sample: int,
    stage1_runner: str,
    stage1_model: str,
    stage2_runner: str,
    stage2_model: str,
    wave: str,
    work_dir: Path,
    ledger: LedgerClient | None,
) -> dict[str, Any]:
    if arm not in SUPPORTED_ARMS:
        raise ValueError(f"Unsupported arm: {arm}")
    meta = BENCH_META[benchmark_id]
    run_id = w17.allocate_run_id(
        ledger,
        benchmark_id=benchmark_id,
        benchmark_rev=BENCHMARK_REV,
        arm=arm,
        model=stage1_model,
        wave=wave,
        sample=sample,
    )
    run_root = work_dir / "runs" / run_id
    if run_root.exists():
        for pat in ("SPEC_cp*.toml", "legacy_fixtures_cp*.py"):
            for p in run_root.rglob(pat):
                os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
        shutil.rmtree(run_root)
    run_root.mkdir(parents=True, exist_ok=True)
    log_dir = run_root / "logs"

    prompt_texts, full_spec = w17.load_scb_prompts(meta["problem"], meta["checkpoints"])
    s1_dir = run_root / "stage1"
    s1_dir.mkdir(parents=True, exist_ok=True)

    created_specs: list[str] = []
    created_fixtures: list[str] = []
    fixture_regression: dict[str, Any] = {}
    gate_decision = "control_single_stage"
    gate_winner_stage = 1
    gate_reason = "control"
    s2_dir: Path | None = None

    if arm == "CONTROL":
        all_passes, s1_to = w17.run_scb_build_stages(
            ws=s1_dir,
            prompt_texts=prompt_texts,
            log_dir=log_dir / "stage1",
            runner=stage1_runner,
            model=stage1_model,
        )
        round_tos = [bool(p["timed_out"] or p.get("wall_s", 0.0) >= w17.CP_TIMEOUT_S - 5) for p in all_passes]
        if s1_to and not any(round_tos):
            round_tos.append(True)
        eval_target = s1_dir
    else:
        eval_public_fn = (
            w17.eval_public_scb_file_backup
            if benchmark_id == "scb-file_backup"
            else w17.eval_public_scb_dag_execution
        )
        repoaudit_prompt_fn = (
            w17.get_scb_file_backup_repoaudit_prompt
            if benchmark_id == "scb-file_backup"
            else w17.get_scb_dag_repoaudit_prompt
        )

        s1_passes, round_tos, created_specs, created_fixtures = run_monotonic_stage1(
            w17=w17,
            ws=s1_dir,
            prompt_texts=prompt_texts,
            log_dir=log_dir / "stage1",
            runner=stage1_runner,
            model=stage1_model,
        )
        all_passes = list(s1_passes)

        # D3 fix: skip Stage 2 if Stage 1 already timed out (avoid burning Stage-2 tokens on a failed run)
        if any(round_tos):
            gate_decision = "skipped_stage2_stage1_timeout"
            gate_winner_stage = 1
            gate_reason = "stage1 timed out"
            eval_target = s1_dir
            unfreeze_frozen_artifacts(s1_dir)
        else:
            stage1_pub = eval_public_fn(s1_dir)
            s2_dir = run_root / "stage2"
            unfreeze_frozen_artifacts(s1_dir)
            w17.copy_clean_tree(s1_dir, s2_dir)
            copy_frozen_artifacts(s1_dir, s2_dir)
            freeze_spec_files(s1_dir, meta["checkpoints"])
            freeze_fixture_files(s1_dir, meta["checkpoints"])
            freeze_spec_files(s2_dir, meta["checkpoints"])
            freeze_fixture_files(s2_dir, meta["checkpoints"])
            (s2_dir / "SPEC.md").write_text(full_spec, encoding="utf-8")

            s2_prompt = (
                repoaudit_prompt_fn(proof_gated=False)
                + "\n"
                + w17.MONOTONIC_PUBLIC_ADDENDUM
                + stage2_spec_addendum(created_specs, created_fixtures)
            )
            s2_pass = w17.run_agent_pass(
                ws=s2_dir,
                prompt_text=s2_prompt,
                prompt_filename="PROMPT.md",
                log_dir=log_dir / "stage2",
                pass_name="stage2_xfamily_repoaudit",
                runner=stage2_runner,
                model=stage2_model,
                timeout_s=w17.REVIEW_TIMEOUT_S,
                remove_prompt_after=True,
            )
            all_passes.append(s2_pass)
            s2_to = bool(s2_pass["timed_out"] or s2_pass.get("wall_s", 0.0) >= w17.REVIEW_TIMEOUT_S - 5)
            round_tos.append(s2_to)
            try:
                (s2_dir / "SPEC.md").unlink()
            except OSError:
                pass

            stage2_pub = eval_public_fn(s2_dir)
            self_test_res = w17.run_stage1_self_tests(s1_dir, s2_dir, benchmark_id)
            repro_res = w17.verify_reproducer_and_diff(s1_dir, s2_dir, benchmark_id)
            fixture_regression = check_legacy_fixtures_regression(w17, s1_dir, s2_dir, created_fixtures)
            gate_res = w17.evaluate_regression_gate(
                stage1_pub,
                stage2_pub,
                self_tests=self_test_res,
                reproducer=repro_res,
                require_reproducer=False,
            )
            # D2 fix: reject Stage 2 on any per-test node-ID regression in overlaid Stage-1 legacy fixtures
            if gate_res.winner_stage == 2 and fixture_regression.get("has_regression"):
                gate_decision = "rejected_stage2_legacy_fixture_regression"
                gate_winner_stage = 1
                gate_reason = (
                    f"legacy_fixtures regressed in stage2: regressed={fixture_regression.get('regressed')}, "
                    f"s2_error={fixture_regression.get('s2_error')}"
                )
            else:
                gate_decision = gate_res.decision
                gate_winner_stage = gate_res.winner_stage
                gate_reason = gate_res.reason
            eval_target = s2_dir if gate_winner_stage == 2 else s1_dir
            # D3 fix: unfreeze BOTH s1_dir and s2_dir so rsync/archiving never hits 0444 permission friction
            unfreeze_frozen_artifacts(s1_dir)
            unfreeze_frozen_artifacts(s2_dir)

    heldout = w17.eval_heldout_scb(
        ws=eval_target,
        eval_root=run_root / "official_eval",
        problem=meta["problem"],
        checkpoint_name=meta["checkpoint_name"],
        pinned_total=meta["pinned_total"],
    )
    passed = int(heldout.get("passed", 0))
    pinned_total = int(meta["pinned_total"])
    pass_rate = round(passed / pinned_total, 6) if pinned_total > 0 else 0.0
    infra_fail = bool(heldout.get("infrastructure_failure", False))

    total_tokens = sum(int(p.get("total_tokens", p.get("tokens", 0))) for p in all_passes)
    total_wall = round(sum(float(p.get("wall_s", 0.0)) for p in all_passes), 1)
    timed_out = any(round_tos)
    leak_hits = scan_log_dir_for_leaks(log_dir)

    err_parts: list[str] = []
    if infra_fail:
        err_parts.append(str(heldout.get("failure_reason") or "official evaluator infrastructure failure"))
    if leak_hits:
        err_parts.append(f"leak detected: {', '.join(leak_hits)}")
    err = "; ".join(err_parts)

    is_ok = not infra_fail and not timed_out and not leak_hits
    status = "ok" if is_ok else "failed"

    if ledger is not None:
        outcomes = w17.make_scb_outcomes(benchmark_id, passed, pinned_total)
        ledger.append_outcomes(run_id, outcomes)
        ledger.complete_run(
            run_id,
            status=status,
            tokens=total_tokens,
            agent_time_s=total_wall,
            failure_reason=err or ("timed out" if timed_out else None),
        )

    summary = {
        "run_id": run_id,
        "benchmark_id": benchmark_id,
        "arm": arm,
        "theory_id": arm,
        "wave": wave,
        "model": stage1_model,
        "stage2_runner": stage2_runner if arm == THEORY_ID else None,
        "stage2_model": stage2_model if arm == THEORY_ID else None,
        "sample": sample,
        "passed": passed,
        "pinned_total": pinned_total,
        "overall_pass_rate": pass_rate,
        "pass_counts": heldout.get("pass_counts", {}),
        "total_counts": heldout.get("total_counts", {}),
        "status": status,
        "error": err,
        "timed_out": timed_out,
        "round_timed_out": round_tos,
        "leak": bool(leak_hits),
        "leak_hits": leak_hits,
        "created_specs": created_specs,
        "created_fixtures": created_fixtures,
        "fixture_regression": fixture_regression,
        "gate_decision": gate_decision,
        "gate_winner_stage": gate_winner_stage,
        "gate_reason": gate_reason,
        "total_tokens": total_tokens,
        "total_wall_s": total_wall,
    }
    (run_root / "run_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Q2W22R2 Interleaved CONTROL + TH-125 Runner")
    ap.add_argument("--benchmarks", nargs="+", default=list(SUPPORTED_BENCHMARKS), choices=list(SUPPORTED_BENCHMARKS))
    ap.add_argument("--arms", nargs="+", default=list(SUPPORTED_ARMS), choices=list(SUPPORTED_ARMS))
    ap.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--model", default=DEFAULT_STAGE1_MODEL)
    ap.add_argument("--runner", default=DEFAULT_STAGE1_RUNNER)
    ap.add_argument("--stage2-runner", default=DEFAULT_STAGE2_RUNNER)
    ap.add_argument("--stage2-model", default=DEFAULT_STAGE2_MODEL)
    ap.add_argument("--wave", default=WAVE)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:4190")
    ap.add_argument("--no-ledger", action="store_true")
    args = ap.parse_args()

    w17 = load_w17_module()
    ledger = None if args.no_ledger else LedgerClient(base_url=args.ledger_url)
    if ledger is not None:
        print(f"Ledger {args.ledger_url} health: {ledger.health()}", flush=True)

    jobs = [(b, a, s) for s in args.samples for b in args.benchmarks for a in args.arms]
    results: list[dict[str, Any]] = []
    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {
            ex.submit(
                execute_one_run,
                w17=w17,
                benchmark_id=b,
                arm=a,
                sample=s,
                stage1_runner=args.runner,
                stage1_model=args.model,
                stage2_runner=args.stage2_runner,
                stage2_model=args.stage2_model,
                wave=args.wave,
                work_dir=args.work_dir,
                ledger=ledger,
            ): (b, a, s)
            for b, a, s in jobs
        }
        for fut in concurrent.futures.as_completed(futs):
            rec = fut.result()
            results.append(rec)
            print(
                f"[{rec['run_id']}] {rec['benchmark_id']} {rec['arm']} s{rec['sample']} "
                f"pass={rec['passed']}/{rec['pinned_total']} ({100*rec['overall_pass_rate']:.2f}%) "
                f"gate={rec['gate_decision']} status={rec['status']} "
                f"to={rec['timed_out']} leak={rec['leak']} tok={rec['total_tokens']}",
                flush=True,
            )

    out_path = args.results or (args.work_dir / "q2w22r2_th125_results.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Q2W22R2 complete ({len(results)} runs) in {time.monotonic() - t0:.1f}s -> {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
