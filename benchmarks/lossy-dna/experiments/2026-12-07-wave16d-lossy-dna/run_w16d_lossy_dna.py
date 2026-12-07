#!/usr/bin/env python3
"""Wave 16 Track 16D Lossy DNA Benchmark Runner (TH-116, TH-065, TH-106, TH-119).

Evaluates 4 arms x N=4 = 16 runs on `lossy-dna` (`benchmark_rev="v1"`,
`model="gemini-4-hydrogen-medium"`, `wave="wave16"`), streaming live into
Theorycraft (`EMCP_LEDGER_URL`).

Arms:
  - TH-116 (BoN-2): 2 independent single-agent builds in `round1/` and `round2/`,
      evaluated strictly on `public/` ONLY — select lowest valid `bpb` via public
      argmin; sum R1 + R2 tokens & agent wall time; evaluate ONLY the winner on `eval/`.
  - TH-065 (MapCoder 4-Stage Pipeline): exact catalog prompt from `theories_catalog.py`.
  - TH-106 (RepoAudit): Stage 1 standard build + Stage 2 RepoAudit dataflow/bottleneck
      review-and-fix against `SPEC.md` + `public/` only; sum Stage 1 + Stage 2 tokens & wall time.
  - TH-119 (Stacked Champions: MapCoder Build + RepoAudit Review): Stage 1 TH-065 MapCoder
      build + Stage 2 TH-106 RepoAudit review-and-fix; sum Stage 1 + Stage 2 tokens & wall time.

Zero `eval/` leakage:
  - Agent workspaces contain ONLY `SPEC.md` (scrubbed of any `/eval` path), `score.py`,
    `2bit_ref.cpp`, and `public/`.
  - Held-out `eval/` is invoked strictly by this harness outside agent workspaces after
    all agent stages complete.

Example usage (on ledger-host with reverse SSH tunnel to Theorycraft on port 14194):
  ssh -R 14194:127.0.0.1:4190 ledger-host \\
    'EMCP_LEDGER_URL=http://127.0.0.1:14194 python3 /tmp/emcp-w16d-lossy-dna/run_w16d_lossy_dna.py --workers 3'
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
    Path("/tmp/emcp-w16d-lossy-dna"),
]
for _d in _CANDIDATE_DIRS:
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from emcp_ledger_client import LedgerClient  # noqa: E402
import theories_catalog as tc  # noqa: E402

BENCHMARK_ID = "lossy-dna"
BENCHMARK_REV = "v1"
WAVE = "wave16"
DEFAULT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_DATASET_DIR = Path("/tmp/emcp-lossy-dna")
DEFAULT_WORK_DIR = Path("/tmp/emcp-w16d-lossy-dna")
DEFAULT_RESULTS_PATH = DEFAULT_WORK_DIR / "w16d_lossy_dna_results.json"

SUPPORTED_ARMS = ("TH-116", "TH-065", "TH-106", "TH-119")
DEFAULT_SAMPLES = (1, 2, 3, 4)

STAGE_TIMEOUT_S = 600
SCORE_TIMEOUT_S = 120

BASE_TASK_PROMPT = """\
You are building a high-compression, stdlib-only **Lossy DNA Compressor** in C++20 (`compressor.cpp`).
Read `SPEC.md` in the current directory carefully.
- You have a public multi-species + intra-genome DNA dataset in `public/` and a local verifier `score.py` plus reference baseline `2bit_ref.cpp` (`2.001 bpb`).
- Test your `compressor.cpp` locally with `python3 score.py compressor.cpp --eval-dir public` (add `--verbose` for per-file breakdown) and optimize **bits per base (bpb)** as low as possible while strictly satisfying EVERY distortion bound (`<= 2.0%` global Hamming error per file AND `<= 5.0%` per 1,000-bp window), stdlib-only rule, and `<= 10s` compress/decompress budget.
- Remember: your final `compressor.cpp` will be graded on a **held-out** multi-species + intra-genome DNA eval set (so generalize cleanly — do NOT overfit to `public/` filenames or sequences!).
"""

REPOAUDIT_STAGE2_PROMPT = """\
[TH-106 STAGE 2 — RepoAudit DEMAND-DRIVEN CALL-GRAPH PATH & BOTTLENECK AUDITING]
Perform a four-step autonomous RepoAudit of `compressor.cpp` in the current directory against `SPEC.md` and the `public/` dataset:

Step 1 (Initiator): Identify every entry point and pipeline stage in `compressor.cpp` — CLI argument & `.dna` directory scanner, reference/homology & reverse-complement matcher, context/k-mer model, lossy distortion-budget allocator (global `<= 2.0%` and 1,000-bp window `<= 5.0%`), entropy coder (range/arithmetic/ANS/Huffman) and bitstream serializer, and the self-contained decompressor.
Step 2 (Explorer): Starting from each entry point, trace inter-procedural caller -> callee data flows across functions and structs (keeping an explicit audit memory in `_repoaudit_findings.md`). Trace:
  (a) Correctness & generalization paths: filename handling, arbitrary sequence lengths, ACGT alphabet invariants, exact global & 1,000-bp window Hamming error bounds (including tail blocks `>= 500` bp), compress/decompress symmetry, memory/runtime limits (`<= 10s`), and stdlib-only compliance on unseen genomes.
  (b) Compression bit-budget & rate-distortion data flows: where bits are being wasted (unexploited homology/reverse-complement matches, suboptimal context/probability modeling, unused global/window Hamming error budget, or header/entropy-coding overhead).
Step 3 (Validator): For every candidate defect or compression bottleneck discovered by the Explorer, verify it concretely by running `python3 score.py compressor.cpp --eval-dir public --verbose` (and targeted diagnostic measurements on `public/` only). Confirm that the path is genuinely reachable/material and not a false positive or `public/`-specific overfit. Discard infeasible findings.
Step 4 (Fix): Patch all validated correctness/generalization defects and high-leverage compression bottlenecks in `compressor.cpp`. Re-verify with `python3 score.py compressor.cpp --eval-dir public --verbose` that `valid == true`, runtime is well under `10s`, and `bits_per_base` is maintained or improved with zero regressions.

Verification & cleanup requirement: Before finishing, verify `python3 score.py compressor.cpp --eval-dir public --verbose` passes with `valid: true`, and delete `_repoaudit_findings.md` and any temporary scratch files (do NOT delete `compressor.cpp`, `SPEC.md`, `score.py`, `2bit_ref.cpp`, or `public/`).
"""

LOCK = threading.Lock()


def log(msg: str) -> None:
    with LOCK:
        print(msg, flush=True)


def parse_agy_usage(stdout: str) -> dict[str, Any]:
    """Parse `agy --output-format stream-json` usage consistently across Wave 16 runners."""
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


def seed_public_workspace(ws: Path, dataset_dir: Path) -> None:
    """Create a clean workspace with scrubbed SPEC.md, score.py, 2bit_ref.cpp, and public/ ONLY."""
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)
    spec_text = (dataset_dir / "SPEC.md").read_text(encoding="utf-8")
    # Scrub any hardcoded path to held-out eval/ so agents NEVER see or touch eval/
    spec_text = spec_text.replace("--eval-dir /tmp/emcp-lossy-dna/eval", "--eval-dir public")
    (ws / "SPEC.md").write_text(spec_text, encoding="utf-8")
    for fname in ("score.py", "2bit_ref.cpp"):
        shutil.copy2(dataset_dir / fname, ws / fname)
    shutil.copytree(dataset_dir / "public", ws / "public")


def score_candidate_file(
    candidate: Path,
    dataset_dir: Path,
    score_py: Path,
    timeout_s: int = SCORE_TIMEOUT_S,
) -> dict[str, Any]:
    if not candidate.is_file():
        return {
            "valid": False,
            "bits_per_base": 99.0,
            "ratio": 0.0,
            "total_bases": 0,
            "compress_s": 0.0,
            "decompress_s": 0.0,
            "max_global_err": None,
            "max_window_err": None,
            "archive_bytes": None,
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
            "decompress_s": 0.0,
            "max_global_err": None,
            "max_window_err": None,
            "archive_bytes": None,
            "errors": [f"score.py timed out (> {timeout_s}s)"],
        }
    except Exception as exc:
        return {
            "valid": False,
            "bits_per_base": 99.0,
            "ratio": 0.0,
            "total_bases": 0,
            "compress_s": 0.0,
            "decompress_s": 0.0,
            "max_global_err": None,
            "max_window_err": None,
            "archive_bytes": None,
            "errors": [f"score.py parse/exec error: {exc}"],
        }


def is_better_public(cand_pub: dict[str, Any], ref_pub: dict[str, Any]) -> bool:
    """Strict public-only argmin comparator: cand wins iff valid and lower bpb than ref."""
    if not cand_pub.get("valid"):
        return False
    if not ref_pub.get("valid"):
        return True
    return float(cand_pub["bits_per_base"]) < float(ref_pub["bits_per_base"])


def build_ledger_outcomes(eval_res: dict[str, Any]) -> list[dict[str, Any]]:
    """Exact 1:1 outcome schema matching existing `lossy-dna` v1 controls & Wave 11 runs."""
    return [
        {
            "item_id": "eval_corpus_8files",
            "split": "eval",
            "category": "multi_species_dna",
            "status": "passed" if eval_res.get("valid") else "failed",
            "numeric_value": float(eval_res.get("bits_per_base") or 99.0),
            "weight": float(eval_res.get("total_bases") or 1719534),
            "duration_ms": round(float(eval_res.get("compress_s") or 0.0) * 1000.0, 1),
            "error": "; ".join(eval_res.get("errors") or []) or None,
        }
    ]


def save_result_record(results_path: Path, rec: dict[str, Any]) -> None:
    with LOCK:
        existing: list[dict[str, Any]] = []
        if results_path.is_file():
            try:
                existing = json.loads(results_path.read_text(encoding="utf-8"))
            except Exception:
                existing = []
        by_id = {r["run_id"]: r for r in existing if isinstance(r, dict) and "run_id" in r}
        by_id[rec["run_id"]] = rec
        ordered = sorted(by_id.values(), key=lambda r: (r.get("arm", ""), r.get("sample", 0)))
        results_path.parent.mkdir(parents=True, exist_ok=True)
        results_path.write_text(json.dumps(ordered, indent=2) + "\n", encoding="utf-8")


def make_run_id(arm: str, sample: int) -> str:
    arm_slug = arm.lower().replace("-", "")
    return f"w16d-{arm_slug}-lossy-dna-s{sample}"


def execute_th116(
    *,
    run_id: str,
    model: str,
    dataset_dir: Path,
    work_dir: Path,
    score_py: Path,
    timeout_s: int,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """TH-116 BoN-2: 2 independent single-agent builds, public-only argmin, sum R1+R2 cost."""
    run_dir = work_dir / "workspaces" / run_id
    log_dir = run_dir / "logs"
    r1_ws = run_dir / "round1"
    r2_ws = run_dir / "round2"
    seed_public_workspace(r1_ws, dataset_dir)
    seed_public_workspace(r2_ws, dataset_dir)

    p1 = run_agy_pass(
        ws=r1_ws,
        prompt_text=BASE_TASK_PROMPT,
        prompt_filename="PROMPT.md",
        log_dir=log_dir,
        pass_name="round1_build",
        model=model,
        timeout_s=timeout_s,
    )
    r1_pub = score_candidate_file(r1_ws / "compressor.cpp", dataset_dir / "public", score_py)

    p2 = run_agy_pass(
        ws=r2_ws,
        prompt_text=BASE_TASK_PROMPT,
        prompt_filename="PROMPT.md",
        log_dir=log_dir,
        pass_name="round2_build",
        model=model,
        timeout_s=timeout_s,
    )
    r2_pub = score_candidate_file(r2_ws / "compressor.cpp", dataset_dir / "public", score_py)

    # Strict public-only argmin selection
    if is_better_public(r2_pub, r1_pub):
        selected_round = 2
        selected_pub = r2_pub
        winner_cpp = r2_ws / "compressor.cpp"
    else:
        selected_round = 1
        selected_pub = r1_pub
        winner_cpp = r1_ws / "compressor.cpp"

    selected_dir = run_dir / "selected"
    selected_dir.mkdir(parents=True, exist_ok=True)
    final_cpp = selected_dir / "compressor.cpp"
    if winner_cpp.is_file():
        shutil.copy2(winner_cpp, final_cpp)

    eval_res = score_candidate_file(final_cpp, dataset_dir / "eval", score_py)
    meta = {
        "selected": f"round{selected_round}",
        "selected_round": selected_round,
        "r1_public_bpb": r1_pub.get("bits_per_base"),
        "r1_public_valid": r1_pub.get("valid"),
        "r2_public_bpb": r2_pub.get("bits_per_base"),
        "r2_public_valid": r2_pub.get("valid"),
        "r1_wall_s": p1["wall_s"],
        "r2_wall_s": p2["wall_s"],
        "r1_tokens": p1["total_tokens"],
        "r2_tokens": p2["total_tokens"],
        "r1_timed_out": p1["timed_out"],
        "r2_timed_out": p2["timed_out"],
        "wall_s": round(p1["wall_s"] + p2["wall_s"], 2),
        "tokens": int(p1["total_tokens"] + p2["total_tokens"]),
        "passes": [p1, p2],
    }
    return eval_res, selected_pub, meta


def execute_th065(
    *,
    run_id: str,
    model: str,
    dataset_dir: Path,
    work_dir: Path,
    score_py: Path,
    timeout_s: int,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """TH-065 MapCoder 4-Stage Pipeline using exact catalog prompt."""
    run_dir = work_dir / "workspaces" / run_id
    log_dir = run_dir / "logs"
    ws = run_dir / "build"
    seed_public_workspace(ws, dataset_dir)

    prompt = tc.apply_build_prompt(BASE_TASK_PROMPT, "TH-065")
    p1 = run_agy_pass(
        ws=ws,
        prompt_text=prompt,
        prompt_filename="PROMPT.md",
        log_dir=log_dir,
        pass_name="mapcoder_build",
        model=model,
        timeout_s=timeout_s,
    )
    cand = ws / "compressor.cpp"
    pub_res = score_candidate_file(cand, dataset_dir / "public", score_py)
    eval_res = score_candidate_file(cand, dataset_dir / "eval", score_py)
    meta = {
        "selected": "final",
        "timed_out": p1["timed_out"],
        "wall_s": p1["wall_s"],
        "tokens": int(p1["total_tokens"]),
        "passes": [p1],
    }
    return eval_res, pub_res, meta


def execute_two_stage_repoaudit(
    *,
    run_id: str,
    stage1_prompt: str,
    stage1_pass_name: str,
    model: str,
    dataset_dir: Path,
    work_dir: Path,
    score_py: Path,
    timeout_s: int,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Shared two-stage runner for TH-106 (standard + RepoAudit) and TH-119 (MapCoder + RepoAudit)."""
    run_dir = work_dir / "workspaces" / run_id
    log_dir = run_dir / "logs"
    ws = run_dir / "work"
    seed_public_workspace(ws, dataset_dir)

    p1 = run_agy_pass(
        ws=ws,
        prompt_text=stage1_prompt,
        prompt_filename="PROMPT.md",
        log_dir=log_dir,
        pass_name=stage1_pass_name,
        model=model,
        timeout_s=timeout_s,
    )
    s1_cpp = ws / "compressor.cpp"
    s1_pub = score_candidate_file(s1_cpp, dataset_dir / "public", score_py)
    if s1_cpp.is_file():
        s1_bak = run_dir / "stage1_backup"
        s1_bak.mkdir(parents=True, exist_ok=True)
        shutil.copy2(s1_cpp, s1_bak / "compressor.cpp")

    p2 = run_agy_pass(
        ws=ws,
        prompt_text=REPOAUDIT_STAGE2_PROMPT,
        prompt_filename="PROMPT_REPOAUDIT.md",
        log_dir=log_dir,
        pass_name="stage2_repoaudit",
        model=model,
        timeout_s=timeout_s,
    )
    final_cpp = ws / "compressor.cpp"
    pub_res = score_candidate_file(final_cpp, dataset_dir / "public", score_py)
    eval_res = score_candidate_file(final_cpp, dataset_dir / "eval", score_py)

    meta = {
        "selected": "stage2_final",
        "stage1_public_bpb": s1_pub.get("bits_per_base"),
        "stage1_public_valid": s1_pub.get("valid"),
        "stage1_wall_s": p1["wall_s"],
        "stage2_wall_s": p2["wall_s"],
        "stage1_tokens": p1["total_tokens"],
        "stage2_tokens": p2["total_tokens"],
        "stage1_timed_out": p1["timed_out"],
        "stage2_timed_out": p2["timed_out"],
        "wall_s": round(p1["wall_s"] + p2["wall_s"], 2),
        "tokens": int(p1["total_tokens"] + p2["total_tokens"]),
        "passes": [p1, p2],
    }
    return eval_res, pub_res, meta


def run_job(
    arm: str,
    sample: int,
    *,
    model: str,
    wave: str,
    dataset_dir: Path,
    work_dir: Path,
    score_py: Path,
    results_path: Path,
    ledger_url: str | None,
    timeout_s: int,
) -> dict[str, Any]:
    run_id = make_run_id(arm, sample)
    ledger = LedgerClient(ledger_url, fail_open=True)
    ledger.start_run(
        run_id=run_id,
        benchmark_id=BENCHMARK_ID,
        benchmark_rev=BENCHMARK_REV,
        arm=arm,
        theory_id=arm,
        model=model,
        wave=wave,
        overwrite=True,
    )
    log(f"START [{run_id}] arm={arm} sample={sample}")

    try:
        if arm == "TH-116":
            eval_res, pub_res, meta = execute_th116(
                run_id=run_id,
                model=model,
                dataset_dir=dataset_dir,
                work_dir=work_dir,
                score_py=score_py,
                timeout_s=timeout_s,
            )
        elif arm == "TH-065":
            eval_res, pub_res, meta = execute_th065(
                run_id=run_id,
                model=model,
                dataset_dir=dataset_dir,
                work_dir=work_dir,
                score_py=score_py,
                timeout_s=timeout_s,
            )
        elif arm == "TH-106":
            eval_res, pub_res, meta = execute_two_stage_repoaudit(
                run_id=run_id,
                stage1_prompt=BASE_TASK_PROMPT,
                stage1_pass_name="stage1_standard_build",
                model=model,
                dataset_dir=dataset_dir,
                work_dir=work_dir,
                score_py=score_py,
                timeout_s=timeout_s,
            )
        elif arm == "TH-119":
            eval_res, pub_res, meta = execute_two_stage_repoaudit(
                run_id=run_id,
                stage1_prompt=tc.apply_build_prompt(BASE_TASK_PROMPT, "TH-065"),
                stage1_pass_name="stage1_mapcoder_build",
                model=model,
                dataset_dir=dataset_dir,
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
        log(f"ERROR [{run_id}] {exc}")
        raise

    outcomes = build_ledger_outcomes(eval_res)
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
        "benchmark_id": BENCHMARK_ID,
        "benchmark_rev": BENCHMARK_REV,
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
    log(
        f"DONE  [{run_id}] sel={rec.get('selected')} valid={rec.get('valid')} "
        f"eval_bpb={bpb:.4f} pub_bpb={pub_bpb:.4f} "
        f"max_g={rec.get('max_global_err') or 0:.4f} max_w={rec.get('max_window_err') or 0:.4f} "
        f"wall={rec.get('wall_s')}s tok={rec.get('tokens')}"
    )
    return rec


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Wave 16 Track 16D Lossy DNA runner (TH-116, TH-065, TH-106, TH-119)."
    )
    parser.add_argument("--arms", nargs="+", choices=SUPPORTED_ARMS, default=list(SUPPORTED_ARMS))
    parser.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--wave", default=WAVE)
    parser.add_argument("--dataset-dir", type=Path, default=DEFAULT_DATASET_DIR)
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    parser.add_argument("--results-path", type=Path, default=DEFAULT_RESULTS_PATH)
    parser.add_argument("--ledger-url", default=None)
    parser.add_argument("--timeout-s", type=int, default=STAGE_TIMEOUT_S)
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    dataset_dir: Path = args.dataset_dir
    work_dir: Path = args.work_dir
    score_py: Path = dataset_dir / "score.py"
    effective_ledger = args.ledger_url or os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:4190"

    # Interleave across arms so all 4 arms make parallel progress
    jobs = [(arm, s) for s in args.samples for arm in args.arms]

    print(
        f"=== WAVE 16 TRACK 16D: LOSSY-DNA ===\n"
        f"  model:        {args.model}\n"
        f"  arms:         {args.arms}\n"
        f"  samples:      {args.samples}\n"
        f"  workers:      {args.workers}\n"
        f"  dataset_dir:  {dataset_dir}\n"
        f"  work_dir:     {work_dir}\n"
        f"  results_path: {args.results_path}\n"
        f"  ledger_url:   {effective_ledger}\n"
        f"  total_jobs:   {len(jobs)}",
        flush=True,
    )

    if args.dry_run:
        for arm, s in jobs:
            print(f"  [dry-run] {make_run_id(arm, s)} ({arm}, s{s})")
        return

    if not (dataset_dir / "public").is_dir() or not (dataset_dir / "eval").is_dir():
        raise SystemExit(f"Missing public/ or eval/ under {dataset_dir}")
    if not score_py.is_file():
        raise SystemExit(f"Missing score.py at {score_py}")

    ledger_check = LedgerClient(args.ledger_url, fail_open=True).health()
    print(f"  ledger_health: {ledger_check}", flush=True)

    work_dir.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [
            ex.submit(
                run_job,
                arm,
                sample,
                model=args.model,
                wave=args.wave,
                dataset_dir=dataset_dir,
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

    # Print quick summary
    if args.results_path.is_file():
        all_recs = json.loads(args.results_path.read_text(encoding="utf-8"))
        print("\n=== SUMMARY BY ARM ===", flush=True)
        for arm in args.arms:
            recs = [r for r in all_recs if r.get("arm") == arm]
            valid_bpbs = [float(r["bits_per_base"]) for r in recs if r.get("valid")]
            med = statistics.median(valid_bpbs) if valid_bpbs else float("nan")
            print(
                f"  {arm}: valid={len(valid_bpbs)}/{len(recs)} "
                f"median_bpb={med:.4f} samples={[round(x, 4) for x in sorted(valid_bpbs)]}",
                flush=True,
            )
    print("=== WAVE 16 TRACK 16D DONE ===", flush=True)


if __name__ == "__main__":
    main()
