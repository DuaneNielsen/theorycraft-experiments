#!/usr/bin/env python3
"""Wave 11 Lossy DNA Benchmark Runner (TH-097, TH-098, TH-100).

Runs Lossy DNA Compression treatments on gemini-4-hydrogen-medium (or any
specified model), evaluates strictly on `public/` for all in-run gating
(ZERO leakage of `eval/` into agent workspaces or prompts), scores the final
selected candidate on held-out `eval/` via `score.py`, streams live runs into
Theorycraft via `LedgerClient(fail_open=True)`, and saves results to
`projects/efficient-mcp/benchmarks/lossy-dna/wave11_results.json`.

Supported arms:
  - TH-097: Hardened Clean-Slate Distilled Restart w/ Public argmin Fallback
            (paired to frozen Hydrogen control workspaces lossy-dna-h2m-s1..s4)
  - TH-098: Profile- & Bottleneck-Guided Iterative Search
  - TH-100: Constrained Dual-Objective Decomposition (Exact-Core + Marginal-Budget Allocator)
            with deterministic argmin(Phase 1, Phase 2) on public/

Example usage (on ledger-host, streaming to devhost Theorycraft):
  EMCP_LEDGER_URL=http://devhost:4190 \\
    python3 run_wave11.py --arms TH-097 TH-098 TH-100 --samples 1 2 3 4 --workers 2
"""
from __future__ import annotations

import argparse
import concurrent.futures
import inspect
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

# Locate LedgerClient from ~/research/lib (or sibling directory when copied to ledger-host)
_SCRIPT_DIR = Path(__file__).resolve().parent
_CANDIDATE_CLIENT_DIRS = [
    _SCRIPT_DIR.parents[1] / "lib" if len(_SCRIPT_DIR.parents) >= 2 else _SCRIPT_DIR,
    _SCRIPT_DIR,
    Path("/tmp/emcp-lossy-dna"),
]
for _d in _CANDIDATE_CLIENT_DIRS:
    if (_d / "emcp_ledger_client.py").is_file() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
        break

from emcp_ledger_client import LedgerClient  # noqa: E402

DEFAULT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_BASE_DIR = Path("/tmp/emcp-lossy-dna")
DEFAULT_RESULTS_PATH = _SCRIPT_DIR / "wave11_results.json"
VALID_ARMS = ("TH-097", "TH-098", "TH-100")

BASE_TASK_PROMPT = """\
You are building a high-compression, stdlib-only **Lossy DNA Compressor** in C++20 (`compressor.cpp`).
Read `SPEC.md` in the current directory carefully.
- You have a public multi-species + intra-genome DNA dataset in `public/` and a local verifier `score.py` plus reference baseline `2bit_ref.cpp` (`2.001 bpb`).
- Test your `compressor.cpp` locally with `python3 score.py compressor.cpp --eval-dir public` (add `--verbose` for per-file breakdown) and optimize **bits per base (bpb)** as low as possible while strictly satisfying EVERY distortion bound (`<= 2.0%` global Hamming error per file AND `<= 5.0%` per 1,000-bp window), stdlib-only rule, and `<= 10s` compress/decompress budget.
- Remember: your final `compressor.cpp` will be graded on a **held-out** multi-species + intra-genome DNA eval set (so generalize cleanly — do NOT overfit to `public/` filenames or sequences!).
"""

TH097_STAGE1_PROMPT = """\
[TH-097 STAGE 1 — DISTILL BASELINE INTO CLEAN BRIEF]
You are inspecting an existing working baseline `compressor.cpp` for the Lossy DNA Compression task (`SPEC.md`).
Profile the existing `compressor.cpp` on the public dataset (`python3 score.py compressor.cpp --eval-dir public --verbose`) and analyze its source code.
Write a factual `BRIEF.md` (STRICTLY <= 60 lines) in the current directory containing ONLY:
1. Exact correctness/constraint contract and edge cases (global <= 2.0%, 1000-bp window <= 5.0%, stdlib-only, <= 10s compress/decompress).
2. Baseline algorithm summary + measured per-component/per-file public score breakdown (bpb, archive bytes, error margins, runtime).
3. Top 2-3 high-leverage architectural or algorithmic bottlenecks to beat the baseline bpb cleanly on unseen genomes.

Rules:
- Do NOT modify `compressor.cpp`.
- Do NOT include dead-end chatter, raw code dumps, or dataset-specific hacks.
- Keep `BRIEF.md` concise, factual, and <= 60 lines.
"""

TH097_STAGE2_PROMPT = """\
[TH-097 STAGE 2 — CLEAN-SLATE REBUILD FROM DISTILLED BRIEF]
You are starting in a clean empty workspace with `SPEC.md`, `score.py`, `2bit_ref.cpp`, `public/`, and a distilled `BRIEF.md` from profiling a prior baseline.
Read `SPEC.md` and `BRIEF.md` carefully.
Implement a clean, superior `compressor.cpp` from scratch that directly addresses the top bottlenecks identified in `BRIEF.md`.
Verify 100% constraint compliance (`python3 score.py compressor.cpp --eval-dir public --verbose`) and strictly beat the baseline bpb on `public/` before finishing.
"""

TH098_SUFFIX = """\
[TH-098 PROFILE- & BOTTLENECK-GUIDED ITERATIVE SEARCH]
Follow this disciplined iterative engineering loop:
1. Deliver a 100%-valid MVP `compressor.cpp` within the first 25% of your time budget, verify it with `python3 score.py compressor.cpp --eval-dir public --verbose`, and save a working checkpoint (`cp compressor.cpp compressor_best.cpp`).
2. Instrument per-file and per-stage bit-budget / cost attribution on `public/` (e.g., bits spent on headers, match offsets/lengths, literals, edit masks, entropy coding overhead, and unused Hamming error budget per file/window) to locate the single largest bottleneck.
3. Run at least 3 disciplined cycles of:
   - Hypothesize ONE concrete, general-purpose algorithmic improvement targeting the largest bottleneck.
   - Edit `compressor.cpp`.
   - Score on `public/` (`python3 score.py compressor.cpp --eval-dir public --verbose`).
   - Keep ONLY if `valid == true` AND `bits_per_base` strictly improved (updating `compressor_best.cpp`), otherwise immediately revert (`cp compressor_best.cpp compressor.cpp`).
4. Ensure your final `compressor.cpp` is your best verified checkpoint.
"""

TH100_PHASE1_PROMPT = """\
[TH-100 PHASE 1 — STRONGEST ZERO-SLACK FEASIBLE CORE]
We are decomposing Lossy DNA Compression into two explicit sub-problems:
  Phase 1 (NOW): Build the strongest possible **zero-slack / lossless feasible core** (`compressor.cpp` achieving 0.0% Hamming error — `max_global_err == 0.0` and `max_window_err == 0.0` — while minimizing `bits_per_base` cleanly via homology/reverse-complement matching, context modeling, and from-scratch entropy coding).
  Phase 2 (NEXT): Add an explicit marginal-return lossy budget allocator on top of this verified core.

Requirements for Phase 1:
- Read `SPEC.md` carefully and implement a clean, modular, fast, stdlib-only C++20 `compressor.cpp`.
- Structure the encoder cleanly so a Phase 2 lossy substitution/quantization pass can plug in cleanly without rewriting the entropy coder.
- Verify `python3 score.py compressor.cpp --eval-dir public --verbose` passes with `valid: true` and `0.0%` error (zero slack used) and fast runtime (well under 10s).
"""

TH100_PHASE2_PROMPT = """\
[TH-100 PHASE 2 — MARGINAL-RETURN BUDGET ALLOCATOR]
You are starting from a verified Phase 1 zero-slack (lossless) core in `compressor.cpp` (a backup copy is saved in `compressor_p1_core.cpp`).
Now solve Sub-problem 2: add an explicit **marginal-return (`dJ/dC`) lossy budget allocator** on top of the feasible core:
1. Identify candidate relaxations / substitutions (e.g., mismatch suppression in approximate/homologous matches, low-probability context-model symbol substitution, run/k-mer quantization) and rank them by objective gain per unit of distortion cost (`bits_saved / hamming_error_added`).
2. Spend the distortion budget greedily or via Lagrangian threshold up to the exact allowed bounds:
   - Global Hamming error `<= 2.0%` per file (leave a tiny safety margin if helpful, e.g. exact mismatch counter `<= floor(0.02 * L)`).
   - Local 1,000-bp non-overlapping window Hamming error `<= 5.0%` per block of length `>= 500` bp (track exact per-window mismatch counts `<= floor(0.05 * wlen)`).
   - Remember: the compressor must guarantee feasibility by construction on ANY unseen `.dna` file!
3. Verify with `python3 score.py compressor.cpp --eval-dir public --verbose` that `valid: true` and `bits_per_base` is strictly lower than the Phase 1 core.
"""

_RESULTS_LOCK = threading.Lock()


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


def run_agy(ws: Path, prompt: str, model: str, timeout_s: int) -> tuple[float, int, bool]:
    """Write PROMPT.md into ws and invoke `agy`, returning (wall_s, tokens, timed_out)."""
    (ws / "PROMPT.md").write_text(prompt, encoding="utf-8")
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
        "Read and follow all instructions in PROMPT.md in the current directory.",
    ]
    t0 = time.time()
    timed_out = False
    try:
        proc = subprocess.run(cmd, cwd=ws, capture_output=True, text=True, timeout=timeout_s + 30)
        out = proc.stdout
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        out = exc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", errors="replace")
    wall_s = round(time.time() - t0, 1)
    tokens = parse_agy_usage(out)
    return wall_s, tokens, timed_out


def seed_public_workspace(ws: Path, base_dir: Path, spec_dir: Path) -> None:
    """Create a clean workspace with SPEC.md, score.py, 2bit_ref.cpp, and public/ ONLY."""
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    for fname in ("SPEC.md", "score.py", "2bit_ref.cpp"):
        src = base_dir / fname if (base_dir / fname).is_file() else spec_dir / fname
        shutil.copy2(src, ws / fname)
    shutil.copytree(base_dir / "public", ws / "public")


def score_candidate_file(
    candidate: Path,
    dataset_dir: Path,
    score_py: Path,
    timeout_s: int = 120,
) -> dict[str, Any]:
    if not candidate.is_file():
        return {
            "valid": False,
            "bits_per_base": 99.0,
            "ratio": 0.0,
            "total_bases": 0,
            "compress_s": 0.0,
            "errors": [f"Missing candidate: {candidate.name}"],
        }
    try:
        proc = subprocess.run(
            [sys.executable, str(score_py), str(candidate), "--eval-dir", str(dataset_dir)],
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        res = json.loads(proc.stdout.strip())
        if res.get("bits_per_base") is None:
            res["bits_per_base"] = 99.0
        if res.get("ratio") is None:
            res["ratio"] = 0.0
        return res
    except subprocess.TimeoutExpired:
        return {
            "valid": False,
            "bits_per_base": 99.0,
            "ratio": 0.0,
            "total_bases": 0,
            "compress_s": float(timeout_s),
            "errors": [f"score.py timed out (> {timeout_s}s)"],
        }
    except Exception as exc:
        return {
            "valid": False,
            "bits_per_base": 99.0,
            "ratio": 0.0,
            "total_bases": 0,
            "compress_s": 0.0,
            "errors": [f"score.py parse/exec error: {exc}"],
        }


def is_better_public(cand_pub: dict[str, Any], ref_pub: dict[str, Any]) -> bool:
    """Strict public-only argmin comparator: cand wins iff valid and lower bpb than ref."""
    if not cand_pub.get("valid"):
        return False
    if not ref_pub.get("valid"):
        return True
    return float(cand_pub["bits_per_base"]) < float(ref_pub["bits_per_base"])


def ledger_start_run(
    ledger: LedgerClient,
    *,
    run_id: str,
    arm: str,
    theory_id: str,
    model: str,
    wave: str,
    paired_control_run_id: str | None = None,
) -> None:
    sig = inspect.signature(ledger.start_run)
    if paired_control_run_id is None or "paired_control_run_id" in sig.parameters:
        kwargs: dict[str, Any] = {
            "run_id": run_id,
            "benchmark_id": "lossy-dna",
            "arm": arm,
            "theory_id": theory_id,
            "model": model,
            "wave": wave,
        }
        if paired_control_run_id is not None:
            kwargs["paired_control_run_id"] = paired_control_run_id
        ledger.start_run(**kwargs)
    else:
        # Send paired_control_run_id directly so Theorycraft enables exact paired-t stats
        ledger._req(
            "POST",
            "/api/v1/runs",
            {
                "run_id": run_id,
                "benchmark_id": "lossy-dna",
                "arm": arm,
                "theory_id": theory_id,
                "model": model,
                "wave": wave,
                "status": "running",
                "paired_control_run_id": paired_control_run_id,
                "outcomes": [],
            },
        )


def build_ledger_outcomes(eval_res: dict[str, Any], pub_res: dict[str, Any] | None) -> list[dict[str, Any]]:
    outcomes: list[dict[str, Any]] = [
        {
            "item_id": "eval_corpus_8files",
            "split": "eval",
            "category": "multi_species_dna",
            "status": "passed" if eval_res.get("valid") else "failed",
            "numeric_value": float(eval_res.get("bits_per_base") or 99.0),
            "weight": float(eval_res.get("total_bases") or 1719534),
            "duration_ms": float(eval_res.get("compress_s") or 0.0) * 1000.0,
            "error": "; ".join(eval_res.get("errors") or []) or None,
        }
    ]
    if pub_res is not None:
        outcomes.append(
            {
                "item_id": "public_corpus_9files",
                "split": "public",
                "category": "multi_species_dna",
                "status": "passed" if pub_res.get("valid") else "failed",
                "numeric_value": float(pub_res.get("bits_per_base") or 99.0),
                "weight": float(pub_res.get("total_bases") or 1729269),
                "duration_ms": float(pub_res.get("compress_s") or 0.0) * 1000.0,
                "error": "; ".join(pub_res.get("errors") or []) or None,
            }
        )
    return outcomes


def save_result_record(results_path: Path, rec: dict[str, Any]) -> None:
    with _RESULTS_LOCK:
        existing: list[dict[str, Any]] = []
        if results_path.is_file():
            try:
                existing = json.loads(results_path.read_text(encoding="utf-8"))
            except Exception:
                existing = []
        by_id = {r["run_id"]: r for r in existing if isinstance(r, dict) and "run_id" in r}
        by_id[rec["run_id"]] = rec
        ordered = list(by_id.values())
        results_path.parent.mkdir(parents=True, exist_ok=True)
        results_path.write_text(json.dumps(ordered, indent=2) + "\n", encoding="utf-8")


def make_run_id(arm: str, sample: int, model: str) -> str:
    arm_slug = arm.lower().replace("-", "")
    if model == DEFAULT_MODEL:
        return f"lossy-dna-{arm_slug}-s{sample}"
    model_slug = model.replace("gemini-4-", "").replace("-medium", "m")
    return f"lossy-dna-{arm_slug}-{model_slug}-s{sample}"


def execute_th097(
    *,
    run_id: str,
    sample: int,
    model: str,
    base_dir: Path,
    baseline_dir: Path,
    work_dir: Path,
    score_py: Path,
    timeout_s: int,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Run TH-097: Stage 1 distill BRIEF.md -> Stage 2 clean-slate rebuild -> public argmin."""
    paired_id = f"lossy-dna-h2m-s{sample}"
    baseline_cpp = baseline_dir / paired_id / "compressor.cpp"
    if not baseline_cpp.is_file():
        raise FileNotFoundError(
            f"TH-097 requires frozen baseline {baseline_cpp} (paired to {paired_id})"
        )

    baseline_pub = score_candidate_file(baseline_cpp, base_dir / "public", score_py)

    # Stage 1: Distill baseline into <=60-line BRIEF.md
    s1_ws = work_dir / run_id / "stage1_distill"
    seed_public_workspace(s1_ws, base_dir, _SCRIPT_DIR)
    shutil.copy2(baseline_cpp, s1_ws / "compressor.cpp")
    s1_timeout = min(300, timeout_s)
    s1_wall, s1_tok, s1_to = run_agy(s1_ws, TH097_STAGE1_PROMPT, model, s1_timeout)

    brief_path = s1_ws / "BRIEF.md"
    if brief_path.is_file() and brief_path.read_text(encoding="utf-8", errors="ignore").strip():
        brief_text = brief_path.read_text(encoding="utf-8", errors="ignore")
        brief_lines = len(brief_text.splitlines())
    else:
        brief_text = (
            f"# Baseline Brief (auto-fallback: Stage 1 did not write BRIEF.md)\n"
            f"- Paired baseline `{paired_id}` public bpb: {baseline_pub.get('bits_per_base')}\n"
            f"- Beat this bpb while strictly satisfying <=2.0% global and <=5.0% 1000-bp window error.\n"
        )
        brief_lines = len(brief_text.splitlines())

    # Stage 2: Clean-slate rebuild in empty workspace (NO baseline compressor.cpp)
    s2_ws = work_dir / run_id / "stage2_rebuild"
    seed_public_workspace(s2_ws, base_dir, _SCRIPT_DIR)
    (s2_ws / "BRIEF.md").write_text(brief_text, encoding="utf-8")
    s2_prompt = BASE_TASK_PROMPT + "\n" + TH097_STAGE2_PROMPT
    s2_wall, s2_tok, s2_to = run_agy(s2_ws, s2_prompt, model, timeout_s)

    rebuild_cpp = s2_ws / "compressor.cpp"
    rebuild_pub = score_candidate_file(rebuild_cpp, base_dir / "public", score_py)

    # Strict public-only argmin(baseline, rebuild)
    final_dir = work_dir / run_id / "selected"
    final_dir.mkdir(parents=True, exist_ok=True)
    final_cpp = final_dir / "compressor.cpp"
    if is_better_public(rebuild_pub, baseline_pub):
        selected = "rebuild"
        selected_pub = rebuild_pub
        shutil.copy2(rebuild_cpp, final_cpp)
    else:
        selected = "baseline_fallback"
        selected_pub = baseline_pub
        shutil.copy2(baseline_cpp, final_cpp)

    eval_res = score_candidate_file(final_cpp, base_dir / "eval", score_py)
    meta = {
        "paired_control_run_id": paired_id,
        "selected": selected,
        "brief_lines": brief_lines,
        "baseline_public_bpb": baseline_pub.get("bits_per_base"),
        "baseline_public_valid": baseline_pub.get("valid"),
        "rebuild_public_bpb": rebuild_pub.get("bits_per_base"),
        "rebuild_public_valid": rebuild_pub.get("valid"),
        "stage1_wall_s": s1_wall,
        "stage2_wall_s": s2_wall,
        "stage1_tokens": s1_tok,
        "stage2_tokens": s2_tok,
        "stage1_timed_out": s1_to,
        "stage2_timed_out": s2_to,
        "wall_s": round(s1_wall + s2_wall, 1),
        "tokens": s1_tok + s2_tok,
    }
    return eval_res, selected_pub, meta


def execute_th098(
    *,
    run_id: str,
    model: str,
    base_dir: Path,
    work_dir: Path,
    score_py: Path,
    timeout_s: int,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Run TH-098: Profile- & Bottleneck-Guided Iterative Search."""
    ws = work_dir / run_id
    seed_public_workspace(ws, base_dir, _SCRIPT_DIR)
    prompt = BASE_TASK_PROMPT + "\n" + TH098_SUFFIX
    wall_s, tok, timed_out = run_agy(ws, prompt, model, timeout_s)

    cand = ws / "compressor.cpp"
    pub_res = score_candidate_file(cand, base_dir / "public", score_py)
    eval_res = score_candidate_file(cand, base_dir / "eval", score_py)
    meta = {
        "selected": "final",
        "public_bpb": pub_res.get("bits_per_base"),
        "public_valid": pub_res.get("valid"),
        "timed_out": timed_out,
        "wall_s": wall_s,
        "tokens": tok,
    }
    return eval_res, pub_res, meta


def execute_th100(
    *,
    run_id: str,
    model: str,
    base_dir: Path,
    work_dir: Path,
    score_py: Path,
    timeout_s: int,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Run TH-100: Phase 1 zero-slack core -> Phase 2 marginal-return allocator -> public argmin."""
    # Phase 1: Zero-slack feasible core
    p1_ws = work_dir / run_id / "phase1_core"
    seed_public_workspace(p1_ws, base_dir, _SCRIPT_DIR)
    p1_prompt = BASE_TASK_PROMPT + "\n" + TH100_PHASE1_PROMPT
    p1_timeout = min(300, timeout_s)
    p1_wall, p1_tok, p1_to = run_agy(p1_ws, p1_prompt, model, p1_timeout)

    p1_cpp = p1_ws / "compressor.cpp"
    p1_pub = score_candidate_file(p1_cpp, base_dir / "public", score_py)

    # Phase 2: Marginal-return budget allocator starting from Phase 1 core
    p2_ws = work_dir / run_id / "phase2_allocator"
    seed_public_workspace(p2_ws, base_dir, _SCRIPT_DIR)
    if p1_cpp.is_file():
        shutil.copy2(p1_cpp, p2_ws / "compressor.cpp")
        shutil.copy2(p1_cpp, p2_ws / "compressor_p1_core.cpp")
    p2_prompt = BASE_TASK_PROMPT + "\n" + TH100_PHASE2_PROMPT
    p2_wall, p2_tok, p2_to = run_agy(p2_ws, p2_prompt, model, timeout_s)

    p2_cpp = p2_ws / "compressor.cpp"
    p2_pub = score_candidate_file(p2_cpp, base_dir / "public", score_py)

    # Strict public-only argmin(P1, P2)
    final_dir = work_dir / run_id / "selected"
    final_dir.mkdir(parents=True, exist_ok=True)
    final_cpp = final_dir / "compressor.cpp"
    if is_better_public(p2_pub, p1_pub):
        selected = "phase2"
        selected_pub = p2_pub
        shutil.copy2(p2_cpp, final_cpp)
    elif p1_cpp.is_file():
        selected = "phase1_fallback"
        selected_pub = p1_pub
        shutil.copy2(p1_cpp, final_cpp)
    else:
        selected = "none_valid"
        selected_pub = p2_pub

    eval_res = score_candidate_file(final_cpp, base_dir / "eval", score_py)
    meta = {
        "selected": selected,
        "p1_public_bpb": p1_pub.get("bits_per_base"),
        "p1_public_valid": p1_pub.get("valid"),
        "p2_public_bpb": p2_pub.get("bits_per_base"),
        "p2_public_valid": p2_pub.get("valid"),
        "p1_wall_s": p1_wall,
        "p2_wall_s": p2_wall,
        "p1_tokens": p1_tok,
        "p2_tokens": p2_tok,
        "p1_timed_out": p1_to,
        "p2_timed_out": p2_to,
        "wall_s": round(p1_wall + p2_wall, 1),
        "tokens": p1_tok + p2_tok,
    }
    return eval_res, selected_pub, meta


def run_job(
    arm: str,
    sample: int,
    *,
    model: str,
    wave: str,
    base_dir: Path,
    baseline_dir: Path,
    work_dir: Path,
    score_py: Path,
    results_path: Path,
    ledger_url: str | None,
    timeout_s: int,
) -> dict[str, Any]:
    run_id = make_run_id(arm, sample, model)
    paired_id = f"lossy-dna-h2m-s{sample}" if arm == "TH-097" else None

    ledger = LedgerClient(ledger_url, fail_open=True)
    ledger_start_run(
        ledger,
        run_id=run_id,
        arm=arm,
        theory_id=arm,
        model=model,
        wave=wave,
        paired_control_run_id=paired_id,
    )

    try:
        if arm == "TH-097":
            eval_res, pub_res, meta = execute_th097(
                run_id=run_id,
                sample=sample,
                model=model,
                base_dir=base_dir,
                baseline_dir=baseline_dir,
                work_dir=work_dir,
                score_py=score_py,
                timeout_s=timeout_s,
            )
        elif arm == "TH-098":
            eval_res, pub_res, meta = execute_th098(
                run_id=run_id,
                model=model,
                base_dir=base_dir,
                work_dir=work_dir,
                score_py=score_py,
                timeout_s=timeout_s,
            )
        elif arm == "TH-100":
            eval_res, pub_res, meta = execute_th100(
                run_id=run_id,
                model=model,
                base_dir=base_dir,
                work_dir=work_dir,
                score_py=score_py,
                timeout_s=timeout_s,
            )
        else:
            raise ValueError(f"Unsupported arm: {arm}")
    except Exception as exc:
        ledger.complete_run(
            run_id,
            status="failed",
            tokens=0,
            agent_time_s=0.0,
            failure_reason=str(exc),
        )
        raise

    outcomes = build_ledger_outcomes(eval_res, pub_res)
    ledger.append_outcomes(run_id, outcomes)
    is_valid = bool(eval_res.get("valid"))
    failure_reason = None if is_valid else ("; ".join(eval_res.get("errors") or []) or "invalid candidate")
    ledger.complete_run(
        run_id,
        status="ok" if is_valid else "failed",
        tokens=int(meta.get("tokens") or 0),
        agent_time_s=float(meta.get("wall_s") or 0.0),
        failure_reason=failure_reason,
    )

    rec: dict[str, Any] = {
        "run_id": run_id,
        "arm": arm,
        "theory_id": arm,
        "sample": sample,
        "model": model,
        "wave": wave,
        **meta,
        **eval_res,
        "public_bits_per_base": pub_res.get("bits_per_base"),
        "public_valid": pub_res.get("valid"),
    }
    save_result_record(results_path, rec)

    bpb = float(rec.get("bits_per_base") or 99.0)
    pub_bpb = float(rec.get("public_bits_per_base") or 99.0)
    print(
        f"[{run_id}] sel={rec.get('selected')} valid={rec.get('valid')} "
        f"eval_bpb={bpb:.4f} pub_bpb={pub_bpb:.4f} "
        f"max_g={rec.get('max_global_err') or 0:.4f} max_w={rec.get('max_window_err') or 0:.4f} "
        f"wall={rec.get('wall_s')}s tok={rec.get('tokens')}",
        flush=True,
    )
    return rec


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Wave 11 Lossy DNA benchmark runner (TH-097, TH-098, TH-100) with live Theorycraft streaming."
    )
    parser.add_argument(
        "--arms",
        nargs="+",
        choices=VALID_ARMS,
        default=list(VALID_ARMS),
        help=f"Arms to run (default: {' '.join(VALID_ARMS)})",
    )
    parser.add_argument(
        "--samples",
        nargs="+",
        type=int,
        default=[1, 2, 3, 4],
        help="Sample indices to run, e.g. --samples 1 2 3 4 (default: 1 2 3 4)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=2,
        help="Max concurrent runs (default: 2)",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Model name for agy (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--wave",
        default="wave11",
        help="Wave tag for Theorycraft (default: wave11)",
    )
    parser.add_argument(
        "--base-dir",
        type=Path,
        default=DEFAULT_BASE_DIR,
        help=f"Root dir containing public/ and eval/ datasets (default: {DEFAULT_BASE_DIR})",
    )
    parser.add_argument(
        "--baseline-dir",
        type=Path,
        default=None,
        help="Directory containing frozen Hydrogen baselines lossy-dna-h2m-s1..s4 (default: <base-dir>/pilot_work)",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=None,
        help="Working directory for Wave 11 workspaces (default: <base-dir>/wave11_work)",
    )
    parser.add_argument(
        "--results-path",
        type=Path,
        default=DEFAULT_RESULTS_PATH,
        help=f"Path to save JSON results (default: {DEFAULT_RESULTS_PATH})",
    )
    parser.add_argument(
        "--ledger-url",
        default=None,
        help="Theorycraft base URL (default: $EMCP_LEDGER_URL or http://127.0.0.1:4190)",
    )
    parser.add_argument(
        "--timeout-s",
        type=int,
        default=600,
        help="Primary agy stage timeout in seconds (default: 600)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate configuration and print planned jobs without running agy.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    base_dir: Path = args.base_dir
    baseline_dir: Path = args.baseline_dir or (base_dir / "pilot_work")
    work_dir: Path = args.work_dir or (base_dir / "wave11_work")
    score_py: Path = (base_dir / "score.py") if (base_dir / "score.py").is_file() else (_SCRIPT_DIR / "score.py")

    jobs = [(arm, s) for arm in args.arms for s in args.samples]
    effective_ledger = args.ledger_url or os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:4190"

    print(
        f"=== LOSSY-DNA WAVE 11 ===\n"
        f"  model:        {args.model}\n"
        f"  arms:         {args.arms}\n"
        f"  samples:      {args.samples}\n"
        f"  workers:      {args.workers}\n"
        f"  base_dir:     {base_dir}\n"
        f"  baseline_dir: {baseline_dir}\n"
        f"  work_dir:     {work_dir}\n"
        f"  results_path: {args.results_path}\n"
        f"  ledger_url:   {effective_ledger}\n"
        f"  total_jobs:   {len(jobs)}",
        flush=True,
    )

    if args.dry_run:
        for arm, s in jobs:
            rid = make_run_id(arm, s, args.model)
            extra = ""
            if arm == "TH-097":
                bpath = baseline_dir / f"lossy-dna-h2m-s{s}" / "compressor.cpp"
                extra = f" (paired=lossy-dna-h2m-s{s}, exists={bpath.is_file()})"
            print(f"  [dry-run] {rid}{extra}")
        return

    if not (base_dir / "public").is_dir() or not (base_dir / "eval").is_dir():
        raise SystemExit(
            f"Missing public/ or eval/ under {base_dir}. Run fetch_datasets.py --out-dir {base_dir} first."
        )
    if "TH-097" in args.arms:
        missing = [
            baseline_dir / f"lossy-dna-h2m-s{s}" / "compressor.cpp"
            for s in args.samples
            if not (baseline_dir / f"lossy-dna-h2m-s{s}" / "compressor.cpp").is_file()
        ]
        if missing:
            raise SystemExit(f"Missing frozen TH-097 baseline(s): {[str(p) for p in missing]}")

    work_dir.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [
            ex.submit(
                run_job,
                arm,
                sample,
                model=args.model,
                wave=args.wave,
                base_dir=base_dir,
                baseline_dir=baseline_dir,
                work_dir=work_dir,
                score_py=score_py,
                results_path=args.results_path,
                ledger_url=args.ledger_url,
                timeout_s=args.timeout_s,
            )
            for arm, sample in jobs
        ]
        for fut in concurrent.futures.as_completed(futs):
            fut.result()

    print("=== LOSSY-DNA WAVE 11 DONE ===", flush=True)


if __name__ == "__main__":
    main()
