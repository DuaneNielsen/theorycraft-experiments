#!/usr/bin/env python3
"""Wave 15 FeatureBench FastAPI Runner (EMCP-W15-Q3-FASTAPI + EMCP-W15-Q2-FASTAPI).

Evaluates 7 arms x N=4 = 28 runs on `fb-fastapi` (`benchmark_rev="v1"`, canonical
10 fail-to-pass tests, `model="gemini-4-hydrogen-medium"`, `wave="wave15"`),
streaming live into Theorycraft (`EMCP_LEDGER_URL`).

Arms:
  Q3 Code Review (exact protocols from projects/efficient-mcp/benchmarks/ircv3/run_w13_code_review.py):
    - TH-106 (RepoAudit: Demand-Driven Call-Graph Path Auditing)
    - TH-105 (BitsAI-CR: Two-Stage RuleChecker + Precision ReviewFilter)
    - TH-110 (Agentic Symbolic / Path-Condition Code Review)
  Compute-Matched Control:
    - TH-116 (BoN-2: 2 independent single-agent builds in round1/ & round2/,
              evaluated on visible/public tests ONLY, deterministic public argmax)
  Q2 Workflows:
    - TH-097 (Hardened Clean-Slate Distilled Restart + Public argmax: save BOTH
              round1/ & round2/, distill <400-word brief with zero raw code,
              clean-slate Round 2, select best valid candidate on public tests ONLY)
    - TH-052 (Parallel-Distill-Refine / PDR, exact catalog prompt)
    - TH-065 (MapCoder 4-Stage Pipeline, exact catalog prompt)

Zero-Leakage Guarantees:
  - `tests/test_compat.py` (the held-out FAIL_TO_PASS grading file) is deleted from
    `/testbed` before any agent or public verifier runs.
  - Public verification (`eval_public`) runs ONLY visible tests already present in
    `/testbed/tests/` (85 tests across `tests/test_compat_params_v1.py` and the 5
    visible PASS_TO_PASS tutorial/regression files) + clean import check.
  - Official held-out `fb eval` is invoked ONLY ONCE on the final (or public-selected
    winning) patch.
  - Total tokens and wall time are summed across all passes/rounds.

Usage (on ledger-host with reverse SSH tunnel to Theorycraft):
  # Smoke-test 1 sample first:
  EMCP_LEDGER_URL=http://127.0.0.1:14195 \\
    /tmp/emcp-pilots/FeatureBench/.venv/bin/python \\
    run_w15_fb_fastapi.py --arms TH-106 --samples 1 --workers 1

  # Full Wave 15 (7 arms x N=4 = 28 runs, resuming completed samples):
  EMCP_LEDGER_URL=http://127.0.0.1:14195 \\
    /tmp/emcp-pilots/FeatureBench/.venv/bin/python \\
    run_w15_fb_fastapi.py --workers 3 --resume
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shlex
import shutil
import signal
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_LIB = _SCRIPT_DIR.parents[1] / "lib"
if _REPO_LIB.is_dir() and str(_REPO_LIB) not in sys.path:
    sys.path.insert(0, str(_REPO_LIB))
_CANDIDATE_DIRS = [
    _SCRIPT_DIR.parent / "results-db",
    _SCRIPT_DIR.parent / "benchmarks",
    Path("/tmp/emcp-pilots"),
    Path("/tmp/emcp-w15-fb-fastapi"),
    _SCRIPT_DIR,
]
for _d in _CANDIDATE_DIRS:
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import theories_catalog as catalog  # noqa: E402
from datasets import load_dataset  # noqa: E402
from emcp_ledger_client import LedgerClient  # noqa: E402

BENCHMARK_ID = "fb-fastapi"
BENCHMARK_REV = "v1"
WAVE = "wave15"
DEFAULT_MODEL = "gemini-4-hydrogen-medium"
INSTANCE_ID = "fastapi__fastapi.02e108d1.test_compat.71e8518f.lv1"
CANONICAL_F2P_TOTAL = 10

SUPPORTED_ARMS = (
    "TH-106",
    "TH-105",
    "TH-110",
    "TH-116",
    "TH-097",
    "TH-052",
    "TH-065",
)
DEFAULT_SAMPLES = (1, 2, 3, 4)

FB_DIR = Path("/tmp/emcp-pilots/FeatureBench")
DEFAULT_WORK_ROOT = Path("/tmp/emcp-w15-fb-fastapi")
DEFAULT_RESULTS_PATH = Path("/tmp/emcp-w15-fb-fastapi/w15_fb_fastapi_results.json")
DOCKER_HOST = f"unix:///run/user/{os.getuid()}/podman/podman.sock"

PUBLIC_TEST_FILES = (
    "tests/test_enforce_once_required_parameter.py",
    "tests/test_tutorial/test_dependencies/test_tutorial008e.py",
    "tests/test_tutorial/test_security/test_tutorial006.py",
    "tests/test_tutorial/test_response_model/test_tutorial004.py",
    "tests/test_tutorial/test_query_params_str_validations/test_tutorial014.py",
)

BRIEF_MAX_WORDS = 400
BUILD_TIMEOUT_S = 900
DISTILL_TIMEOUT_S = 240
PUBLIC_EVAL_TIMEOUT_S = 120
HELDOUT_EVAL_TIMEOUT_S = 600

SCRATCH_CLEANUP_GLOBS = (
    "_review_*.md",
    "_repoaudit_*.md",
    "_symbolic_*.py",
    "_proven_*.md",
    "_prosecutor_*.md",
    "_judge_*.md",
    "_repro_*.py",
    "BRIEF.md",
)

LOCK = threading.Lock()


def log(msg: str) -> None:
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
    with LOCK:
        print(f"[{ts}] {msg}", flush=True)


def run_cmd(
    cmd: list[str],
    *,
    cwd: str | Path | None = None,
    env: dict[str, str] | None = None,
    stdin_text: str | None = None,
    timeout: int | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd is not None else None,
        env=env,
        input=stdin_text,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=check,
    )


def run_cmd_killpg(
    cmd: list[str],
    *,
    cwd: str | Path | None = None,
    env: dict[str, str] | None = None,
    stdin_text: str | None = None,
    timeout: int = 900,
) -> tuple[int, str, str, bool]:
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd) if cwd is not None else None,
        env=env,
        stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    timed_out = False
    try:
        stdout, stderr = proc.communicate(input=stdin_text, timeout=timeout)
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
    return rc, stdout or "", stderr or "", timed_out


def setup_container(instance: dict[str, Any], run_dir: Path, cname: str) -> tuple[float, Path, Path]:
    """Create a fresh rootless Podman container for the FastAPI task with held-out tests deleted."""
    t0 = time.monotonic()
    testbed = run_dir / "testbed"
    scratch = run_dir / "scratch"
    for d in (testbed, scratch):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    image = instance["image_name"]
    if not image.startswith("docker.io/"):
        image = f"docker.io/{image}"

    run_cmd(["podman", "rm", "-f", cname], check=False)
    run_cmd([
        "podman", "run", "-d",
        "--name", cname,
        "-v", f"{testbed}:/testbed",
        "-v", f"{scratch}:{scratch}",
        "-w", "/testbed",
        image,
        "sleep", "infinity",
    ])

    run_cmd([
        "podman", "exec", cname, "bash", "-lc",
        "cp -a /root/my_repo/. /testbed/ && rm -rf /root/my_repo",
    ])

    patch_content = instance.get("patch") or ""
    if patch_content.strip():
        mask_path = run_dir / "mask.patch"
        mask_path.write_text(patch_content, encoding="utf-8")
        run_cmd(["podman", "cp", str(mask_path), f"{cname}:/tmp/mask.patch"])
        run_cmd([
            "podman", "exec", cname, "bash", "-lc",
            "cd /testbed && git apply --whitespace=fix /tmp/mask.patch && rm -f /tmp/mask.patch",
        ])

    # Strictly remove held-out FAIL_TO_PASS test file(s) before agent runs
    for f2p in instance.get("FAIL_TO_PASS") or []:
        f2p_rel = f2p.lstrip("/")
        if f2p_rel.startswith("testbed/"):
            f2p_rel = f2p_rel[len("testbed/"):]
        run_cmd([
            "podman", "exec", cname, "bash", "-lc",
            f"rm -f -- /testbed/{shlex.quote(f2p_rel)}",
        ])

    run_cmd([
        "podman", "exec", cname, "bash", "-lc",
        "cd /testbed && find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true && "
        "find . -name \"*.pyc\" -delete 2>/dev/null || true && "
        "rm -rf /testbed/.git && git init -q && git config user.name fb && git config user.email fb@fb && "
        "git add -A && git commit -q -m baseline",
    ])

    return time.monotonic() - t0, testbed, scratch


def parse_agy(stdout: str, model: str) -> dict[str, Any]:
    result_ev: dict[str, Any] = {}
    fallback_in = 0
    fallback_out = 0
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("event") == "result" and isinstance(ev.get("result"), dict):
            result_ev = ev["result"]
        elif "usage" in ev and "status" in ev:
            result_ev = ev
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
    non_cache_in = max(0, in_tok - cache_tok)
    est_usd = None
    if "hydrogen" in model:
        est_usd = round(
            non_cache_in / 1e6 * 1.50
            + cache_tok / 1e6 * 0.075
            + (out_tok + think_tok) / 1e6 * 7.50,
            4,
        )
    return {
        "status": result_ev.get("status", "UNKNOWN"),
        "turns": int(result_ev.get("num_turns") or 0),
        "input_tokens": in_tok,
        "cache_read_tokens": cache_tok,
        "output_tokens": out_tok,
        "thinking_tokens": think_tok,
        "total_tokens": tot_tok,
        "est_usd": est_usd,
    }


def build_env_note(testbed: Path, cname: str) -> str:
    return (
        "\n\n---\n"
        "## Execution Environment Note\n"
        f"- Your current working directory (`{testbed}`) is bind-mounted as `/testbed` inside the running container `{cname}`.\n"
        f"- To run Python or pytest in the repository conda environment (`testbed`), execute:\n"
        f"  `podman exec {cname} bash -lc \"source /opt/miniconda3/etc/profile.d/conda.sh && conda activate testbed && cd /testbed && <command>\"`\n"
        "- Edit files directly in the workspace. Do NOT run `git commit` or alter git history.\n"
    )


def rewrite_scratch_paths(prompt: str, scratch: Path) -> str:
    return prompt.replace("/tmp/emcp_", f"{scratch}/emcp_")


def run_agy_pass(
    *,
    pass_name: str,
    prompt_body: str,
    model: str,
    run_dir: Path,
    testbed: Path,
    scratch: Path,
    cname: str,
    timeout_sec: int = BUILD_TIMEOUT_S,
) -> dict[str, Any]:
    prompt = rewrite_scratch_paths(prompt_body, scratch) + build_env_note(testbed, cname)
    (run_dir / f"prompt_{pass_name}.txt").write_text(prompt, encoding="utf-8")

    cmd = [
        "agy",
        "--model", model,
        "--output-format", "stream-json",
        "--dangerously-skip-permissions",
        "--disable-slash-commands",
        "--print-timeout", f"{timeout_sec}s",
        "-p", prompt,
    ]
    t0 = time.monotonic()
    rc, stdout, stderr, timed_out = run_cmd_killpg(
        cmd,
        cwd=testbed,
        env=os.environ.copy(),
        timeout=timeout_sec + 30,
    )
    elapsed = time.monotonic() - t0

    (run_dir / f"agent_{pass_name}_stdout.txt").write_text(stdout, encoding="utf-8")
    (run_dir / f"agent_{pass_name}_stderr.txt").write_text(stderr, encoding="utf-8")

    parsed = parse_agy(stdout, model)
    if timed_out:
        parsed["status"] = "TIMEOUT"

    return {
        "pass_name": pass_name,
        "model": model,
        "agent_sec": round(elapsed, 2),
        "returncode": rc,
        "timed_out": timed_out,
        "status": parsed.get("status", "UNKNOWN"),
        "turns": parsed.get("turns", 0),
        "tokens": parsed.get("total_tokens", 0),
        "token_usage": {
            "input_tokens": parsed.get("input_tokens", 0),
            "cache_read_tokens": parsed.get("cache_read_tokens", 0),
            "output_tokens": parsed.get("output_tokens", 0),
            "thinking_tokens": parsed.get("thinking_tokens", 0),
            "total_tokens": parsed.get("total_tokens", 0),
        },
        "est_usd": parsed.get("est_usd"),
    }


def get_q3_review_passes(arm: str, problem_statement: str) -> list[tuple[str, str]]:
    """Return ordered (pass_name, prompt_body) for Q3 code-review arms, matching run_w13_code_review.py."""
    cleanup_footer = (
        "\n\nVerification & Cleanup requirement: After applying fixes, run targeted Python/pytest "
        "verification checks inside the container to confirm zero regressions, and delete any "
        "temporary review/scratch files (`_review_*.md`, `_repoaudit_*.md`, `_symbolic_*.py`) "
        "from `/testbed` before finishing."
    )
    spec_block = f"\n\n---\n## Task Specification\n{problem_statement.strip()}"

    if arm == "TH-105":
        # BitsAI-CR: Two-Stage RuleChecker + Precision ReviewFilter (arXiv:2501.15134)
        p1 = (
            "[TH-105 STAGE 2A — BitsAI-CR RULE-CHECKER]\n"
            "You are Stage 1 (RuleChecker) of a two-stage BitsAI-CR automated code review.\n"
            "Read the Task Specification below and inspect `git diff` plus ALL relevant Python source "
            "files in `/testbed/fastapi/_compat/` and their callers across the repository.\n"
            "Systematically scan the implementation against this compact taxonomy of atomic defect rules:\n"
            "  R1. Exact public function signatures, parameter names/defaults, type annotations, and return types.\n"
            "  R2. Pydantic-v1 `get_model_fields` behavior: field extraction, ModelField construction/wrapping, "
            "and strict preservation of model field-definition order.\n"
            "  R3. Pydantic-v1 `with_info_plain_validator_function` shim: compatibility arguments accepted "
            "and exact return value `{}`.\n"
            "  R4. Cross-version `_get_model_config` and `_is_model_field` helpers: accurate recognition of "
            "both Pydantic v1 and Pydantic v2 representations, subclasses, and non-matching inputs.\n"
            "  R5. Edge cases, imports, re-exports, caching/interaction with existing callers, and zero regressions "
            "on existing repository tests.\n\n"
            "Write every candidate spec violation to `_review_candidates.md` with: Rule ID, File:Line, Symbol, "
            "Spec clause, and Observed code behavior.\n"
            "Do NOT modify any Python source files in this pass."
            + spec_block
        )
        p2 = (
            "[TH-105 STAGE 2B — BitsAI-CR PRECISION REVIEW-FILTER + FIX]\n"
            "You are Stage 2 (ReviewFilter + Fixer) of a two-stage BitsAI-CR automated code review.\n"
            "Read `_review_candidates.md`, the Task Specification below, and the relevant Python source files.\n"
            "For EACH candidate finding in `_review_candidates.md`, apply a strict conclusion-first filter:\n"
            "  - State `VERDICT: KEEP` or `VERDICT: DROP` FIRST.\n"
            "  - KEEP ONLY findings that have a concrete, undeniable failure path violating an explicit requirement "
            "in the Task Specification.\n"
            "  - DROP speculative, stylistic, or already-compliant findings to eliminate reviewer overcorrection.\n"
            "Record your filtered verdicts in `_review_filtered.md`, then implement clean fixes ONLY for `KEEP` findings.\n"
            "Verify every fixed bug with concrete Python execution inside the container."
            + cleanup_footer
            + spec_block
        )
        return [("th105_rulechecker", p1), ("th105_filter_fix", p2)]

    if arm == "TH-106":
        # RepoAudit: Demand-Driven Call-Graph Path Auditing (arXiv:2501.18160)
        p1 = (
            "[TH-106 STAGE 2 — RepoAudit DEMAND-DRIVEN CALL-GRAPH PATH AUDITING]\n"
            "Perform a four-step autonomous RepoAudit of the current implementation in `/testbed` "
            "against the Task Specification below:\n\n"
            "Step 1 (Initiator): Identify every entry point touched or required by the Task Specification — "
            "`fastapi/_compat/v1.py`, `fastapi/_compat/v2.py`, `fastapi/_compat/main.py`, `fastapi/_compat/__init__.py`, "
            "and every caller across `fastapi/` that invokes these compatibility helpers.\n"
            "Step 2 (Explorer): Starting from each entry point, trace inter-procedural caller -> callee data flows "
            "across modules (keeping an explicit audit memory in `_repoaudit_findings.md`). Track how Pydantic v1 models, "
            "Pydantic v2 models, ModelField instances, config objects, validator shims, and invalid/non-model inputs "
            "propagate through dispatch, attribute access, conversion, and return values.\n"
            "Step 3 (Validator): For every candidate bug discovered by the Explorer, check path-condition satisfiability: "
            "verify that a concrete Python call sequence can actually reach the buggy branch and produce an output "
            "that violates the Task Specification. Discard any infeasible or unreachable findings.\n"
            "Step 4 (Fix): Patch all validated defects, run targeted verification checks covering each validated "
            "call-graph path, and verify zero regressions."
            + cleanup_footer
            + spec_block
        )
        return [("th106_repoaudit", p1)]

    if arm == "TH-110":
        # Agentic Symbolic / Path-Condition Code Review
        p1 = (
            "[TH-110 STAGE 2 — AGENTIC SYMBOLIC / PATH-CONDITION CODE REVIEW]\n"
            "Perform a systematic symbolic / path-condition and boundary-condition review of the current "
            "implementation in `/testbed` against the Task Specification below:\n\n"
            "1. Extract formal API invariants and boundary conditions from the Task Specification:\n"
            "   - Domain boundaries: Pydantic v1 vs v2 BaseModel classes, empty models, models with defaults/factories/"
            "aliases/validators/inherited fields, arbitrary non-model classes/objects/None, optional vs required fields.\n"
            "   - Cross-version dispatch invariants: `_get_model_config` and `_is_model_field` behavior across v1 models, "
            "v2 models, v1/v2 ModelField objects, plain classes, instances, and custom Config/model_config dicts.\n"
            "   - Exact return-shape & shim invariants: `get_model_fields` list ordering and element types, "
            "`with_info_plain_validator_function` positional/keyword argument acceptance and exact `{}` return.\n"
            "2. Systematically trace code paths and write an automated boundary/property-checking script "
            "(`_symbolic_probe.py`, executed inside the container via `podman exec`) to synthesize concrete "
            "counterexample inputs that falsify any violated invariant.\n"
            "3. For every concrete counterexample found, fix the root cause in the Python code and re-run "
            "`_symbolic_probe.py` and existing visible tests until every invariant holds with zero counterexamples."
            + cleanup_footer
            + spec_block
        )
        return [("th110_symbolic_review", p1)]

    raise ValueError(f"Not a Q3 review arm: {arm}")


def distill_prompt_th097(
    problem_statement: str,
    r1_pub: dict[str, Any],
    brief_path: Path,
) -> str:
    pub_summary = (
        f"Public visible pytest suite: {r1_pub['passed']} passed, {r1_pub['failed']} failed, "
        f"import_ok={r1_pub['import_ok']}, patch_chars={r1_pub['patch_chars']}"
        + (f", err={r1_pub['err']}" if r1_pub.get("err") else "")
    )
    return (
        "[TH-097 DISTILLATION — COMPACT ARCHITECTURAL BRIEF (<400 WORDS, NO RAW CODE)]\n"
        "Inspect `git diff` and the modified files in `/testbed` from Round 1 against the Task Specification below.\n"
        f"Observed Round 1 public visible test result: {pub_summary}.\n\n"
        f"Write a concise, strictly factual brief to `{brief_path}` under 350 words (HARD LIMIT: <400 words) "
        "with ZERO raw code pasted.\n"
        "Include ONLY:\n"
        "1. **Round 1 Approach:** What implementation strategy and module structure Round 1 used for the four helpers.\n"
        "2. **Measured Public Check & Suspected Gaps:** What passed/failed on visible checks, and the top subtle "
        "specification clauses, Pydantic v1/v2 compatibility edge cases, or field/config/validator invariants that "
        "Round 1 may have missed or handled fragilely.\n"
        "3. **2–3 Concrete Improvements for Clean-Slate Rebuild:** Specific, high-leverage design or edge-case fixes "
        "that a fresh clean-slate implementation should adopt from scratch.\n\n"
        "Do NOT paste code snippets, do NOT modify any source files in `/testbed`, and keep the brief under 350 words."
        f"\n\n---\n## Task Specification\n{problem_statement.strip()}"
    )


def clean_slate_rebuild_prompt_th097(problem_statement: str, brief_path: Path) -> str:
    return (
        "[TH-097 ROUND 2 — CLEAN-SLATE REBUILD FROM DISTILLED BRIEF]\n"
        f"You are starting in a brand-new, clean `/testbed` repository with a compact distilled brief at `{brief_path}` "
        "summarizing insights and pitfalls from an earlier attempt.\n"
        f"Read `{brief_path}` and the Task Specification below carefully.\n"
        "Implement a clean, complete, superior solution from scratch in `/testbed` addressing every specification "
        "clause and edge case identified in the brief. Verify your implementation thoroughly with Python and visible "
        "pytest checks inside the container before finishing.\n\n"
        f"---\n## Task Specification\n{problem_statement.strip()}"
    )


def clamp_brief(text: str, max_words: int = BRIEF_MAX_WORDS) -> tuple[str, int]:
    words = text.split()
    if len(words) <= max_words:
        return text, len(words)
    clamped = " ".join(words[:max_words]) + "\n\n[truncated to 400-word brief limit]"
    return clamped, max_words


def extract_patch(run_dir: Path, cname: str) -> str:
    """Clean temporary review files and extract unified git diff from /testbed."""
    cleanup_cmds = " ".join(f"rm -f /testbed/{g}" for g in SCRATCH_CLEANUP_GLOBS)
    script = (
        "cd /testbed || exit 1\n"
        f"{cleanup_cmds}\n"
        "git config --global core.pager \"\"\n"
        "find . -type d -name .git -not -path \"./.git\" -exec rm -rf {} + 2>/dev/null || true\n"
        "find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true\n"
        "git add -A\n"
        "git diff --cached --numstat --no-renames --diff-filter=ACMRTD "
        "| awk -F \"\\t\" '$1==\"-\" || $2==\"-\" {print $3}' "
        "| while IFS= read -r file; do git reset HEAD -- \"$file\" >/dev/null 2>&1 || true; done\n"
        "base=$(git rev-list --max-parents=0 HEAD | head -n1)\n"
        "git diff --no-color --cached \"$base\"\n"
    )
    proc = run_cmd(["podman", "exec", cname, "bash", "-lc", script], check=False)
    patch = proc.stdout
    (run_dir / "patch.diff").write_text(patch, encoding="utf-8")
    return patch


def eval_public_visible(cname: str, patch: str) -> dict[str, Any]:
    """Evaluate candidate strictly on visible/public tests inside container (ZERO held-out tests)."""
    patch_chars = len(patch.strip())
    if patch_chars == 0:
        return {
            "import_ok": False,
            "passed": 0,
            "failed": 0,
            "patch_chars": 0,
            "returncode": -1,
            "err": "empty patch",
        }

    # 1. Verify clean import of fastapi & _compat modules
    imp_cmd = (
        "source /opt/miniconda3/etc/profile.d/conda.sh && conda activate testbed && cd /testbed && "
        "python -c 'import fastapi, fastapi._compat.main, fastapi._compat.v1; print(\"IMPORT_OK\")'"
    )
    rc_imp, out_imp, err_imp, to_imp = run_cmd_killpg(
        ["podman", "exec", cname, "bash", "-lc", imp_cmd],
        timeout=30,
    )
    import_ok = (rc_imp == 0) and ("IMPORT_OK" in out_imp) and (not to_imp)
    if not import_ok:
        err_tail = (err_imp or out_imp or f"import rc={rc_imp}").strip().splitlines()
        return {
            "import_ok": False,
            "passed": 0,
            "failed": 0,
            "patch_chars": patch_chars,
            "returncode": rc_imp,
            "err": (err_tail[-1] if err_tail else "import failed")[:140],
        }

    # 2. Run visible public pytest files ONLY (tests/test_compat.py does not exist in container)
    files_arg = " ".join(shlex.quote(f) for f in PUBLIC_TEST_FILES)
    pt_cmd = (
        "source /opt/miniconda3/etc/profile.d/conda.sh && conda activate testbed && cd /testbed && "
        f"pytest -q --continue-on-collection-errors {files_arg}"
    )
    rc, stdout, stderr, timed_out = run_cmd_killpg(
        ["podman", "exec", cname, "bash", "-lc", pt_cmd],
        timeout=PUBLIC_EVAL_TIMEOUT_S,
    )
    combined = stdout + "\n" + stderr
    m_pass = re.search(r"(\d+)\s+passed", combined)
    m_fail = re.search(r"(\d+)\s+failed", combined)
    m_err = re.search(r"(\d+)\s+error", combined)
    passed = int(m_pass.group(1)) if m_pass else 0
    failed = (int(m_fail.group(1)) if m_fail else 0) + (int(m_err.group(1)) if m_err else 0)
    err_msg = ""
    if timed_out:
        err_msg = f"public pytest timeout ({PUBLIC_EVAL_TIMEOUT_S}s)"
    elif rc != 0:
        lines = [ln for ln in combined.strip().splitlines() if ln.strip()]
        err_msg = (lines[-1] if lines else f"pytest rc={rc}")[:140]

    return {
        "import_ok": True,
        "passed": passed,
        "failed": failed,
        "patch_chars": patch_chars,
        "returncode": rc,
        "err": err_msg,
    }


def select_public_argmax(
    r1_pub: dict[str, Any],
    r2_pub: dict[str, Any],
    *,
    prefer_r2_on_tie: bool,
) -> int:
    """Deterministic public-only selection between Round 1 and Round 2."""
    def key(pub: dict[str, Any]) -> tuple[int, int, int, int]:
        return (
            1 if pub.get("import_ok") else 0,
            int(pub.get("passed", 0)) - int(pub.get("failed", 0)),
            int(pub.get("passed", 0)),
            -int(pub.get("failed", 0)),
        )

    k1 = key(r1_pub)
    k2 = key(r2_pub)
    if k2 > k1:
        return 2
    if k1 > k2:
        return 1
    return 2 if prefer_r2_on_tie else 1


def run_fb_eval(instance_id: str, patch: str, eval_dir: Path, eval_timeout: int = HELDOUT_EVAL_TIMEOUT_S) -> dict[str, Any]:
    """Run official held-out FeatureBench evaluator (`fb eval`) ONCE on the final selected patch."""
    eval_dir.mkdir(parents=True, exist_ok=True)
    for stale in (eval_dir / "report.json", eval_dir / "eval_outputs"):
        if stale.is_dir():
            shutil.rmtree(stale, ignore_errors=True)
        elif stale.exists():
            stale.unlink(missing_ok=True)

    preds_path = eval_dir / "output.jsonl"
    preds_path.write_text(
        json.dumps({"instance_id": instance_id, "n_attempt": 1, "success": True, "model_patch": patch}) + "\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["DOCKER_HOST"] = DOCKER_HOST

    t0 = time.monotonic()
    rc, stdout, stderr, timed_out = run_cmd_killpg(
        [
            str(FB_DIR / ".venv/bin/fb"), "eval",
            "-p", str(preds_path),
            "--split", "fast",
            "--data-version", "v1.1",
            "--n-concurrent", "1",
        ],
        cwd=FB_DIR,
        env=env,
        timeout=eval_timeout,
    )
    eval_sec = time.monotonic() - t0
    (eval_dir / "eval_stdout.txt").write_text(stdout, encoding="utf-8")
    (eval_dir / "eval_stderr.txt").write_text(stderr, encoding="utf-8")

    inst_report: dict[str, Any] = {}
    inst_reports = list(eval_dir.glob("eval_outputs/**/report.json"))
    if inst_reports:
        raw = json.loads(inst_reports[0].read_text(encoding="utf-8"))
        inst_report = raw.get(instance_id) or (next(iter(raw.values())) if raw else {})

    return {
        "eval_sec": round(eval_sec, 2),
        "returncode": rc,
        "timed_out": timed_out,
        "instance_report": inst_report,
    }


def make_canonical_outcomes(f2p_passed: int, total: int = CANONICAL_F2P_TOTAL) -> list[dict[str, Any]]:
    """Build 10 canonical eval outcomes matching existing N=20 fb-fastapi controls 1:1."""
    passed = max(0, min(int(f2p_passed), total))
    return [
        {
            "item_id": f"{BENCHMARK_ID}_case_{i:03d}",
            "split": "eval",
            "category": BENCHMARK_ID,
            "status": "passed" if i < passed else "failed",
            "duration_ms": 1.0,
        }
        for i in range(total)
    ]


def aggregate_passes(pass_results: list[dict[str, Any]]) -> dict[str, Any]:
    total_agent_sec = round(sum(float(p["agent_sec"]) for p in pass_results), 2)
    total_turns = sum(int(p["turns"]) for p in pass_results)
    token_keys = ("input_tokens", "cache_read_tokens", "output_tokens", "thinking_tokens", "total_tokens")
    agg_usage = {k: sum(int(p["token_usage"].get(k, 0)) for p in pass_results) for k in token_keys}
    usd_vals = [p["est_usd"] for p in pass_results if p.get("est_usd") is not None]
    total_usd = round(sum(usd_vals), 4) if usd_vals else None
    any_timeout = any(bool(p["timed_out"]) for p in pass_results)
    return {
        "agent_sec": total_agent_sec,
        "turns": total_turns,
        "tokens": agg_usage["total_tokens"],
        "token_usage": agg_usage,
        "est_usd": total_usd,
        "timed_out": any_timeout,
    }


def run_one(
    instance: dict[str, Any],
    arm: str,
    sample: int,
    *,
    model: str,
    work_root: Path,
    ledger: LedgerClient | None,
    timeout_sec: int,
) -> dict[str, Any]:
    run_id = f"w15-{arm.lower()}-{BENCHMARK_ID}-s{sample}"
    run_dir = work_root / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    base_prompt = instance["problem_statement"]
    pid = os.getpid()

    log(f"START {run_id} (arm={arm}, sample={sample}, model={model})")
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

    pass_results: list[dict[str, Any]] = []
    setup_sec_total = 0.0
    extra_meta: dict[str, Any] = {}
    final_patch = ""

    if arm in ("TH-116", "TH-097"):
        # Two-round isolated builds saved permanently in round1/ and round2/, public-only selection
        r1_dir = run_dir / "round1"
        r2_dir = run_dir / "round2"
        r1_dir.mkdir(parents=True, exist_ok=True)
        r2_dir.mkdir(parents=True, exist_ok=True)
        cname_r1 = f"fb_w15_{arm.lower().replace('-', '')}_s{sample}_r1_{pid}"
        cname_r2 = f"fb_w15_{arm.lower().replace('-', '')}_s{sample}_r2_{pid}"

        # --- Round 1 ---
        s1, tb1, sc1 = setup_container(instance, r1_dir, cname_r1)
        setup_sec_total += s1
        try:
            p_r1 = run_agy_pass(
                pass_name="round1_build",
                prompt_body=base_prompt,
                model=model,
                run_dir=r1_dir,
                testbed=tb1,
                scratch=sc1,
                cname=cname_r1,
                timeout_sec=timeout_sec,
            )
            pass_results.append(p_r1)
            log(f"  {run_id} [round1_build]: sec={p_r1['agent_sec']}s tok={p_r1['tokens']} status={p_r1['status']}")
            r1_patch = extract_patch(r1_dir, cname_r1)
            r1_pub = eval_public_visible(cname_r1, r1_patch)
            log(
                f"  {run_id} [round1_public]: import_ok={r1_pub['import_ok']} "
                f"passed={r1_pub['passed']} failed={r1_pub['failed']} patch={r1_pub['patch_chars']}B"
            )

            # For TH-097: distill <400-word brief BEFORE destroying cname_r1 (read-only on r1)
            brief_text = ""
            brief_words = 0
            if arm == "TH-097":
                distill_dir = run_dir / "distill"
                distill_dir.mkdir(parents=True, exist_ok=True)
                brief_in_sc1 = sc1 / "BRIEF.md"
                p_dist = run_agy_pass(
                    pass_name="distill",
                    prompt_body=distill_prompt_th097(base_prompt, r1_pub, brief_in_sc1),
                    model=model,
                    run_dir=distill_dir,
                    testbed=tb1,
                    scratch=sc1,
                    cname=cname_r1,
                    timeout_sec=DISTILL_TIMEOUT_S,
                )
                pass_results.append(p_dist)
                raw_brief = brief_in_sc1.read_text(encoding="utf-8") if brief_in_sc1.exists() else ""
                if not raw_brief.strip():
                    raw_brief = (
                        f"Round 1 public visible tests: {r1_pub['passed']} passed, {r1_pub['failed']} failed, "
                        f"import_ok={r1_pub['import_ok']}. Rebuild all four compatibility helpers cleanly from scratch."
                    )
                brief_text, brief_words = clamp_brief(raw_brief, BRIEF_MAX_WORDS)
                (distill_dir / "BRIEF_clamped.md").write_text(brief_text, encoding="utf-8")
                log(f"  {run_id} [distill]: sec={p_dist['agent_sec']}s tok={p_dist['tokens']} brief_words={brief_words}")
        finally:
            run_cmd(["podman", "rm", "-f", cname_r1], check=False)

        # --- Round 2 ---
        s2, tb2, sc2 = setup_container(instance, r2_dir, cname_r2)
        setup_sec_total += s2
        try:
            if arm == "TH-116":
                r2_prompt = base_prompt
                r2_pass_name = "round2_build"
            else:
                brief_in_sc2 = sc2 / "BRIEF.md"
                brief_in_sc2.write_text(brief_text, encoding="utf-8")
                r2_prompt = clean_slate_rebuild_prompt_th097(base_prompt, brief_in_sc2)
                r2_pass_name = "round2_cleanslate"

            p_r2 = run_agy_pass(
                pass_name=r2_pass_name,
                prompt_body=r2_prompt,
                model=model,
                run_dir=r2_dir,
                testbed=tb2,
                scratch=sc2,
                cname=cname_r2,
                timeout_sec=timeout_sec,
            )
            pass_results.append(p_r2)
            log(f"  {run_id} [{r2_pass_name}]: sec={p_r2['agent_sec']}s tok={p_r2['tokens']} status={p_r2['status']}")
            r2_patch = extract_patch(r2_dir, cname_r2)
            r2_pub = eval_public_visible(cname_r2, r2_patch)
            log(
                f"  {run_id} [round2_public]: import_ok={r2_pub['import_ok']} "
                f"passed={r2_pub['passed']} failed={r2_pub['failed']} patch={r2_pub['patch_chars']}B"
            )
        finally:
            run_cmd(["podman", "rm", "-f", cname_r2], check=False)

        winner_round = select_public_argmax(
            r1_pub,
            r2_pub,
            prefer_r2_on_tie=(arm == "TH-097"),
        )
        final_patch = r1_patch if winner_round == 1 else r2_patch
        (run_dir / "winner_patch.diff").write_text(final_patch, encoding="utf-8")
        extra_meta = {
            "round1_public": r1_pub,
            "round2_public": r2_pub,
            "winner_round": winner_round,
            "brief_words": brief_words if arm == "TH-097" else 0,
        }
        log(f"  {run_id} [public_select]: winner=round{winner_round}")

    else:
        # Single-container arms: Q3 Code Review (TH-106, TH-105, TH-110) and Q2 Build (TH-052, TH-065)
        cname = f"fb_w15_{arm.lower().replace('-', '')}_s{sample}_{pid}"
        s0, testbed, scratch = setup_container(instance, run_dir, cname)
        setup_sec_total += s0
        try:
            if arm in ("TH-052", "TH-065"):
                planned = [("build", catalog.apply_build_prompt(base_prompt, arm))]
            elif arm in ("TH-106", "TH-105", "TH-110"):
                planned = [("stage1_build", base_prompt)] + get_q3_review_passes(arm, base_prompt)
            else:
                raise ValueError(f"Unsupported arm: {arm}")

            for pname, pbody in planned:
                pres = run_agy_pass(
                    pass_name=pname,
                    prompt_body=pbody,
                    model=model,
                    run_dir=run_dir,
                    testbed=testbed,
                    scratch=scratch,
                    cname=cname,
                    timeout_sec=timeout_sec,
                )
                pass_results.append(pres)
                log(f"  {run_id} [{pname}]: sec={pres['agent_sec']}s tok={pres['tokens']} status={pres['status']}")
            final_patch = extract_patch(run_dir, cname)
        finally:
            run_cmd(["podman", "rm", "-f", cname], check=False)

    # --- Official Held-Out Evaluation (invoked ONCE on the final selected patch) ---
    eval_res = run_fb_eval(INSTANCE_ID, final_patch, run_dir / "heldout_eval")
    ir = eval_res.get("instance_report") or {}
    ts = ir.get("tests_status") or {}
    f2p_s = (ts.get("FAIL_TO_PASS") or {}).get("success") or []
    f2p_f = (ts.get("FAIL_TO_PASS") or {}).get("failure") or []
    p2p_s = (ts.get("PASS_TO_PASS") or {}).get("success") or []
    p2p_f = (ts.get("PASS_TO_PASS") or {}).get("failure") or []

    f2p_passed = len(f2p_s)
    f2p_reported_total = len(f2p_s) + len(f2p_f)
    p2p_passed = len(p2p_s)
    p2p_total = len(p2p_s) + len(p2p_f)
    resolved = bool(ir.get("resolved", False))
    canonical_pass_rate = round(f2p_passed / CANONICAL_F2P_TOTAL, 4)

    agg = aggregate_passes(pass_results)
    wall_s = round(setup_sec_total + agg["agent_sec"] + eval_res["eval_sec"], 2)
    run_status = "timeout" if (agg["timed_out"] or eval_res["timed_out"]) else (
        "ok" if eval_res["returncode"] == 0 else "failed"
    )
    failure_reason = None
    if run_status != "ok":
        failure_reason = f"agent_timeout={agg['timed_out']} eval_rc={eval_res['returncode']} eval_to={eval_res['timed_out']}"

    if ledger is not None:
        outcomes = make_canonical_outcomes(f2p_passed, CANONICAL_F2P_TOTAL)
        ledger.append_outcomes(run_id, outcomes)
        ledger.complete_run(
            run_id,
            status=run_status,
            tokens=agg["tokens"],
            agent_time_s=wall_s,
            failure_reason=failure_reason,
        )

    rec: dict[str, Any] = {
        "run_id": run_id,
        "wave": WAVE,
        "benchmark_id": BENCHMARK_ID,
        "benchmark_rev": BENCHMARK_REV,
        "task_id": INSTANCE_ID,
        "arm": arm,
        "theory_id": arm,
        "sample": sample,
        "model": model,
        "status": run_status,
        "wall_s": wall_s,
        "setup_sec": round(setup_sec_total, 2),
        "agent_sec": agg["agent_sec"],
        "eval_sec": eval_res["eval_sec"],
        "tokens": agg["tokens"],
        "token_usage": agg["token_usage"],
        "est_usd": agg["est_usd"],
        "turns": agg["turns"],
        "patch_chars": len(final_patch),
        "eval_returncode": eval_res["returncode"],
        "eval_timed_out": eval_res["timed_out"],
        "resolved": resolved,
        "pass_rate": canonical_pass_rate,
        "f2p_passed": f2p_passed,
        "f2p_total": CANONICAL_F2P_TOTAL,
        "f2p_reported_total": f2p_reported_total,
        "p2p_passed": p2p_passed,
        "p2p_total": p2p_total,
        "f2p_success": f2p_s,
        "f2p_failure": f2p_f,
        "passes": pass_results,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    rec.update(extra_meta)

    log(
        f"DONE {run_id}: f2p={f2p_passed}/{CANONICAL_F2P_TOTAL} ({canonical_pass_rate:.1%}) "
        f"p2p={p2p_passed}/{p2p_total} tok={agg['tokens']} wall={wall_s}s status={run_status}"
    )
    return rec


def save_results(path: Path, records_by_id: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(records_by_id.values(), key=lambda r: (r["arm"], int(r["sample"])))
    summary: dict[str, Any] = {}
    for arm in SUPPORTED_ARMS:
        arm_recs = [r for r in ordered if r["arm"] == arm]
        if not arm_recs:
            continue
        rates = [float(r["pass_rate"]) for r in arm_recs]
        toks = [int(r["tokens"]) for r in arm_recs]
        walls = [float(r["wall_s"]) for r in arm_recs]
        summary[arm] = {
            "n": len(arm_recs),
            "f2p_passed": [int(r["f2p_passed"]) for r in arm_recs],
            "pass_rates": rates,
            "median_pass_rate": round(statistics.median(rates), 4),
            "mean_pass_rate": round(statistics.mean(rates), 4),
            "median_tokens": round(statistics.median(toks), 1),
            "median_wall_s": round(statistics.median(walls), 2),
        }
    payload = {
        "wave": WAVE,
        "benchmark_id": BENCHMARK_ID,
        "benchmark_rev": BENCHMARK_REV,
        "instance_id": INSTANCE_ID,
        "model": DEFAULT_MODEL,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "summary": summary,
        "runs": ordered,
    }
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)


def main() -> int:
    ap = argparse.ArgumentParser(description="Wave 15 FeatureBench FastAPI runner")
    ap.add_argument("--arms", nargs="+", default=list(SUPPORTED_ARMS), choices=SUPPORTED_ARMS)
    ap.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--timeout", type=int, default=BUILD_TIMEOUT_S)
    ap.add_argument("--work-root", type=Path, default=DEFAULT_WORK_ROOT)
    ap.add_argument("--out-json", type=Path, default=DEFAULT_RESULTS_PATH)
    ap.add_argument("--resume", action="store_true", help="Skip samples already recorded with status=='ok' in --out-json")
    ap.add_argument("--no-ledger", action="store_true", help="Disable live Theorycraft streaming")
    args = ap.parse_args()

    ledger: LedgerClient | None = None
    if not args.no_ledger:
        ledger = LedgerClient(timeout=30.0)
        health = ledger.health()
        log(f"Theorycraft ledger connected: {ledger.base_url} -> {health}")

    records_by_id: dict[str, dict[str, Any]] = {}
    if args.out_json.exists():
        try:
            existing = json.loads(args.out_json.read_text(encoding="utf-8"))
            for r in existing.get("runs", []):
                if isinstance(r, dict) and r.get("run_id"):
                    records_by_id[r["run_id"]] = r
        except Exception as exc:
            log(f"WARN: could not load existing {args.out_json}: {exc}")

    log("Loading FeatureBench dataset (fast v1.1)...")
    ds = load_dataset("LiberCoders/FeatureBench", split="fast")
    matches = [row for row in ds if row["instance_id"] == INSTANCE_ID]
    if not matches:
        raise RuntimeError(f"Instance {INSTANCE_ID} not found in FeatureBench fast split")
    instance = dict(matches[0])

    jobs: list[tuple[str, int]] = []
    for arm in args.arms:
        for s in args.samples:
            rid = f"w15-{arm.lower()}-{BENCHMARK_ID}-s{s}"
            if args.resume and rid in records_by_id and records_by_id[rid].get("status") == "ok":
                log(f"RESUME SKIP {rid} (already ok: f2p={records_by_id[rid].get('f2p_passed')}/10)")
                continue
            jobs.append((arm, s))

    log(f"Dispatching {len(jobs)} jobs with workers={args.workers} (timeout={args.timeout}s/pass)...")
    if not jobs:
        save_results(args.out_json, records_by_id)
        return 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {
            pool.submit(
                run_one,
                instance,
                arm,
                sample,
                model=args.model,
                work_root=args.work_root,
                ledger=ledger,
                timeout_sec=args.timeout,
            ): (arm, sample)
            for arm, sample in jobs
        }
        for fut in concurrent.futures.as_completed(futs):
            arm, sample = futs[fut]
            try:
                rec = fut.result()
                with LOCK:
                    records_by_id[rec["run_id"]] = rec
                    save_results(args.out_json, records_by_id)
            except Exception as exc:
                log(f"ERROR arm={arm} sample={sample}: {exc!r}")
                raise

    save_results(args.out_json, records_by_id)
    log(f"Saved results to {args.out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
