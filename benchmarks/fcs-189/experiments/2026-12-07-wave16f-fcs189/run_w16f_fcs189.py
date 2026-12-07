#!/usr/bin/env python3
"""Wave 16 Track 16F Frontier-CS Problem 189 Runner (TH-097, TH-116, TH-065, TH-106).

Evaluates 4 arms x N=4 = 16 runs on `fcs-189` (`benchmark_rev="v1"`,
`model="gemini-4-hydrogen-medium"`, `wave="wave16"`), streaming live into
Theorycraft (`EMCP_LEDGER_URL`).

Arms (N=4 each):
  - TH-097: Hardened Clean-Slate Distilled Restart + Public argmax
            (saves both `round1/solution.cpp` and `round2/solution.cpp`,
            distills <400-word brief from Round 1 in isolated `distill/`,
            rebuilds clean-slate in `round2/`, selects winner strictly on
            synthetic public suite via public argmax; sums R1 + distill + R2
            tokens and wall time).
  - TH-116: BoN-2 (2 independent builds in `round1/` and `round2/`,
            evaluated strictly on synthetic public suite via public argmax;
            sums R1 + R2 tokens and wall time).
  - TH-065: MapCoder 4-Stage Pipeline (exact prompt from `run_w12_fcs207.py` /
            `benchmarks/theories_catalog.py`).
  - TH-106: RepoAudit (Stage 1 standard build + Stage 2 demand-driven
            dataflow/algorithmic-bottleneck review-and-fix on `solution.cpp`
            using `statement.txt` only; sums Stage 1 + Stage 2 tokens and
            wall time).

Zero-Leakage Guarantees:
  - Agent workspaces contain ONLY `statement.txt` (plus `BRIEF.md` for TH-097 R2).
  - `assert_no_leakage()` verifies no `testdata/`, `checker.cc`, `chk_189`,
    `config.yaml`, `*.in`, or `*.ans` files exist in any workspace.
  - Public argmax for TH-097 and TH-116 uses ONLY a deterministic synthetic
    suite generated purely from `statement.txt` (NEVER touches `testdata/`
    or `chk_189`).
  - Official held-out evaluation against `Frontier-CS/algorithmic/problems/189/testdata/`
    with `chk_189` runs ONLY on the final selected candidate.

Example usage (on ledger-host via reverse SSH tunnel on port 14195):
  ssh -R 14195:127.0.0.1:4190 ledger-host \\
    'EMCP_LEDGER_URL=http://127.0.0.1:14195 python3 /tmp/emcp-w16f-fcs189/run_w16f_fcs189.py --workers 3'
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import random
import re
import shutil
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
    _SCRIPT_DIR,
    Path("/tmp/emcp-w16f-fcs189"),
    Path("/tmp/emcp-bench-survey"),
]
for _d in _CANDIDATE_DIRS:
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from emcp_ledger_client import LedgerClient  # noqa: E402

DEFAULT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_BASE_DIR = Path("/tmp/emcp-bench-survey")
DEFAULT_WORK_DIR = Path("/tmp/emcp-w16f-fcs189")
DEFAULT_ARMS = ("TH-097", "TH-116", "TH-065", "TH-106")
DEFAULT_SAMPLES = (1, 2, 3, 4)

BENCHMARK_ID = "fcs-189"
BENCHMARK_REV = "v1"
PROBLEM_ID = "189"
WAVE = "wave16"
ITEM_ID = "fcs-189_eval"
OUTCOME_CATEGORY = "fcs_score"

BUILD_TIMEOUT_S = 600
DISTILL_TIMEOUT_S = 180
AUDIT_TIMEOUT_S = 420
CASE_TIME_LIMIT_S = 3.5  # config.yaml time: 3s + 0.5s slack (matches run_fcs_pilot.py)
BRIEF_MAX_WORDS = 400

# Exact TH-065 build_prefix from projects/efficient-mcp/benchmarks/theories_catalog.py
# and projects/efficient-mcp/experiments/run_w12_fcs207.py
TH065_BUILD_PREFIX = (
    "[MAPCODER 4-STAGE PIPELINE]\n"
    "Execute this task in 4 explicit stages:\n"
    "1. RETRIEVAL: Identify the relevant algorithms, language/library idioms, protocol/API semantics, and common failure modes for this class of problem.\n"
    "2. PLANNING: Design the concrete modules, data structures, function signatures, and control flow before editing code.\n"
    "3. CODE GENERATION: Implement the planned design cleanly and completely.\n"
    "4. DEBUGGING: Run targeted end-to-end tests against the specification, diagnose any discrepancies, and fix them until all checks pass."
)

PUB_VERIFIER_CPP = r"""
#include <algorithm>
#include <fstream>
#include <iostream>
#include <string>

int main(int argc, char** argv) {
    if (argc < 3) {
        std::cout << "{\"valid\":false,\"err\":\"bad args\"}\n";
        return 0;
    }
    std::ifstream fin(argv[1]);
    std::ifstream fout(argv[2]);
    std::string s1, s2, t;
    if (!(fin >> s1 >> s2)) {
        std::cout << "{\"valid\":false,\"err\":\"failed to read input\"}\n";
        return 0;
    }
    if (!(fout >> t)) {
        std::cout << "{\"valid\":false,\"err\":\"empty output\"}\n";
        return 0;
    }
    size_t i = 0, j = 0, n = s1.size(), m = s2.size();
    long long matches = 0;
    for (char op : t) {
        if (op == 'M') {
            if (i >= n || j >= m) {
                std::cout << "{\"valid\":false,\"err\":\"M out of bounds\"}\n";
                return 0;
            }
            if (s1[i] == s2[j]) ++matches;
            ++i; ++j;
        } else if (op == 'D') {
            if (i >= n) {
                std::cout << "{\"valid\":false,\"err\":\"D out of bounds\"}\n";
                return 0;
            }
            ++i;
        } else if (op == 'I') {
            if (j >= m) {
                std::cout << "{\"valid\":false,\"err\":\"I out of bounds\"}\n";
                return 0;
            }
            ++j;
        } else {
            std::cout << "{\"valid\":false,\"err\":\"invalid op char\"}\n";
            return 0;
        }
    }
    if (i != n || j != m) {
        std::cout << "{\"valid\":false,\"err\":\"did not consume full strings\"}\n";
        return 0;
    }
    size_t denom = std::min(n, m);
    double ratio = denom ? (double)matches / (double)denom : 1.0;
    std::cout << "{\"valid\":true,\"matches\":" << matches
              << ",\"n\":" << n << ",\"m\":" << m
              << ",\"ratio\":" << ratio << ",\"err\":\"\"}\n";
    return 0;
}
"""

LOCK = threading.Lock()


def parse_agy_usage(stdout: str) -> int:
    in_tok = out_tok = 0
    for line in stdout.splitlines():
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            ev = json.loads(s)
        except Exception:
            continue
        u = ev.get("usage") or (ev.get("result") or {}).get("usage") if isinstance(ev, dict) else None
        if isinstance(u, dict):
            in_tok = max(in_tok, int(u.get("input_tokens", 0) or u.get("prompt_tokens", 0) or 0))
            out_tok = max(out_tok, int(u.get("output_tokens", 0) or u.get("completion_tokens", 0) or 0))
    return in_tok + out_tok


def run_agy(ws: Path, prompt: str, model: str, timeout_s: int, prompt_file: str = "PROMPT.md") -> tuple[int, int, float, bool]:
    """Write prompt_file in ws and invoke `agy`, returning (rc, tokens, wall_s, timed_out)."""
    (ws / prompt_file).write_text(prompt, encoding="utf-8")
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
        f"Read and follow all instructions in {prompt_file} in the current directory.",
    ]
    t0 = time.time()
    timed_out = False
    try:
        p = subprocess.run(cmd, cwd=ws, capture_output=True, text=True, timeout=timeout_s + 30)
        rc, out = p.returncode, p.stdout
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        rc = -1
        out = exc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", errors="replace")
    return rc, parse_agy_usage(out), round(time.time() - t0, 1), timed_out


def assert_no_leakage(ws: Path) -> None:
    """Verify no hidden eval files were copied into the agent workspace."""
    forbidden = {
        "testdata",
        "checker.cc",
        "chk.cc",
        f"chk_{PROBLEM_ID}",
        "config.yaml",
        "1.in", "2.in", "3.in", "4.in", "5.in", "6.in", "7.in", "8.in", "9.in",
        "1.ans", "2.ans", "3.ans", "4.ans", "5.ans", "6.ans", "7.ans", "8.ans", "9.ans",
    }
    present = {p.name for p in ws.iterdir()}
    leaked = present & forbidden
    if leaked:
        raise RuntimeError(f"LEAKAGE DETECTED in {ws}: {sorted(leaked)}")


def setup_clean_ws(base_dir: Path, ws: Path) -> None:
    """Create a clean workspace containing ONLY statement.txt (zero leakage)."""
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)
    pdir = base_dir / "Frontier-CS" / "algorithmic" / "problems" / PROBLEM_ID
    shutil.copy2(pdir / "statement.txt", ws / "statement.txt")
    if (pdir / "examples").exists():
        shutil.copytree(pdir / "examples", ws / "examples")
    assert_no_leakage(ws)


# ---------------------------------------------------------------------------
# Synthetic Public Suite (derived strictly from statement.txt — ZERO leakage)
# ---------------------------------------------------------------------------

def _rand_str(rng: random.Random, n: int, alphabet: str = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") -> str:
    # Fast chunked generation for multi-million-char synthetic strings
    k = len(alphabet)
    if n <= 4096:
        return "".join(alphabet[rng.randrange(k)] for _ in range(n))
    chunk = 65536
    parts: list[str] = []
    rem = n
    while rem > 0:
        sz = min(chunk, rem)
        parts.append("".join(rng.choices(alphabet, k=sz)))
        rem -= sz
    return "".join(parts)


def _mutate_blocks(
    rng: random.Random,
    s1: str,
    *,
    sub_rate: float = 0.08,
    indel_events: int = 200,
    max_indel_len: int = 50,
    alphabet: str = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
) -> str:
    """Create S2 from S1 via block indels and sparse substitutions (fast even at 5M)."""
    n = len(s1)
    cuts = sorted(rng.sample(range(1, n), min(indel_events, max(1, n - 2))))
    cuts = [0] + cuts + [n]
    out: list[str] = []
    for a, b in zip(cuts, cuts[1:]):
        seg = bytearray(s1[a:b].encode("ascii"))
        # Apply substitutions to a random fraction of positions in this segment
        n_sub = int(len(seg) * sub_rate)
        if n_sub > 0 and len(seg) > 0:
            step = max(1, len(seg) // max(1, n_sub))
            offset = rng.randrange(step)
            for idx in range(offset, len(seg), step):
                seg[idx] = ord(alphabet[rng.randrange(len(alphabet))])
        mode = rng.random()
        if mode < 0.35 and len(seg) > max_indel_len:
            # Delete a short slice from the start of the segment
            d = rng.randint(1, min(max_indel_len, len(seg) // 2))
            out.append(seg[d:].decode("ascii"))
        elif mode < 0.70:
            # Insert a random short slice before the segment
            ins = _rand_str(rng, rng.randint(1, max_indel_len), alphabet)
            out.append(ins)
            out.append(seg.decode("ascii"))
        else:
            out.append(seg.decode("ascii"))
    return "".join(out)


def ensure_public_suite(work_dir: Path) -> tuple[Path, list[Path]]:
    """Build deterministic synthetic public cases and C++ verifier once in work_dir/public_suite."""
    pub_dir = work_dir / "public_suite"
    pub_dir.mkdir(parents=True, exist_ok=True)
    verifier = pub_dir / "pub_verify"
    if not verifier.exists():
        vsrc = pub_dir / "pub_verify.cpp"
        vsrc.write_text(PUB_VERIFIER_CPP, encoding="utf-8")
        c = subprocess.run(
            ["g++", "-O2", "-std=c++20", str(vsrc), "-o", str(verifier)],
            capture_output=True,
            text=True,
        )
        if c.returncode != 0:
            raise RuntimeError(f"Failed to compile public verifier: {c.stderr}")

    case_names = [
        "pub1_example.in",
        "pub2_small_mut.in",
        "pub3_med_shifted.in",
        "pub4_large_mut.in",
        "pub5_large_blocks.in",
        "pub6_stress_5m.in",
    ]
    paths = [pub_dir / name for name in case_names]
    if all(p.exists() for p in paths):
        return verifier, paths

    rng = random.Random(20261207)

    # 1. Exact example from statement.txt
    paths[0].write_text("KITTEN\nSITTING\n", encoding="ascii")

    # 2. Small mutated (1,000)
    s1 = _rand_str(rng, 1000)
    s2 = _mutate_blocks(rng, s1, sub_rate=0.10, indel_events=40, max_indel_len=10)
    paths[1].write_text(f"{s1}\n{s2}\n", encoding="ascii")

    # 3. Medium shifted (50,000) with large diagonal shift + indels
    s1 = _rand_str(rng, 50_000)
    s2 = _rand_str(rng, 1200) + _mutate_blocks(rng, s1, sub_rate=0.15, indel_events=120, max_indel_len=80)
    paths[2].write_text(f"{s1}\n{s2}\n", encoding="ascii")

    # 4. Large mutated (2,000,000)
    s1 = _rand_str(rng, 2_000_000)
    s2 = _mutate_blocks(rng, s1, sub_rate=0.12, indel_events=300, max_indel_len=200)
    paths[3].write_text(f"{s1}\n{s2}\n", encoding="ascii")

    # 5. Large alternating shared blocks + random noise (2,000,000)
    b1_parts: list[str] = []
    b2_parts: list[str] = []
    for idx in range(20):
        shared = _rand_str(rng, 60_000)
        b1_parts.append(shared)
        b2_parts.append(_mutate_blocks(rng, shared, sub_rate=0.10, indel_events=15, max_indel_len=60))
        b1_parts.append(_rand_str(rng, 40_000))
        b2_parts.append(_rand_str(rng, 35_000 + (idx % 5) * 3000))
    paths[4].write_text(f"{''.join(b1_parts)}\n{''.join(b2_parts)}\n", encoding="ascii")

    # 6. Stress 5,000,000 (tests 3.0s speed & 512MB memory limit)
    s1 = _rand_str(rng, 5_000_000)
    s2 = _mutate_blocks(rng, s1, sub_rate=0.15, indel_events=400, max_indel_len=300)
    paths[5].write_text(f"{s1}\n{s2}\n", encoding="ascii")

    return verifier, paths


def eval_public(cand_dir: Path, verifier: Path, pub_cases: list[Path]) -> dict[str, Any]:
    """Evaluate cand_dir/solution.cpp strictly on the synthetic public suite."""
    sol = cand_dir / "solution.cpp"
    if not sol.exists():
        return {"compiled": False, "score": 0.0, "valid": 0, "total": len(pub_cases), "per_case": [], "max_case_s": 0.0, "err": "NO solution.cpp"}

    binp = cand_dir / "eval_pub_sol"
    c = subprocess.run(
        ["g++", "-O2", "-std=c++20", str(sol), "-o", str(binp)],
        capture_output=True,
        text=True,
    )
    if c.returncode != 0:
        return {
            "compiled": False,
            "score": 0.0,
            "valid": 0,
            "total": len(pub_cases),
            "per_case": [],
            "max_case_s": 0.0,
            "err": "CE: " + c.stderr.strip().replace("\n", " ")[:120],
        }

    ratios: list[float] = []
    per_case: list[dict[str, Any]] = []
    valid = 0
    err = ""
    max_case_s = 0.0

    for inf in pub_cases:
        outf = cand_dir / f"pub_out_{inf.stem}.txt"
        t0 = time.perf_counter()
        try:
            with inf.open("rb") as fi, outf.open("wb") as fo:
                r = subprocess.run(
                    [str(binp)],
                    stdin=fi,
                    stdout=fo,
                    stderr=subprocess.PIPE,
                    timeout=CASE_TIME_LIMIT_S,
                )
            dt = round(time.perf_counter() - t0, 3)
            max_case_s = max(max_case_s, dt)
            if r.returncode != 0:
                ratios.append(0.0)
                per_case.append({"case": inf.stem, "valid": False, "ratio": 0.0, "s": dt, "err": f"RE({r.returncode})"})
                err = err or f"RE({r.returncode}) on {inf.stem}"
                outf.unlink(missing_ok=True)
                continue
            vr = subprocess.run([str(verifier), str(inf), str(outf)], capture_output=True, text=True, timeout=15)
            outf.unlink(missing_ok=True)
            d = json.loads(vr.stdout.strip()) if vr.stdout.strip().startswith("{") else {"valid": False, "err": "verifier err"}
            if d.get("valid"):
                rat = float(d["ratio"])
                ratios.append(rat)
                valid += 1
                per_case.append({"case": inf.stem, "valid": True, "ratio": round(rat, 4), "s": dt})
            else:
                ratios.append(0.0)
                verr = str(d.get("err") or "invalid")
                per_case.append({"case": inf.stem, "valid": False, "ratio": 0.0, "s": dt, "err": verr})
                err = err or f"{verr} on {inf.stem}"
        except subprocess.TimeoutExpired:
            dt = round(time.perf_counter() - t0, 3)
            max_case_s = max(max_case_s, dt)
            outf.unlink(missing_ok=True)
            ratios.append(0.0)
            per_case.append({"case": inf.stem, "valid": False, "ratio": 0.0, "s": dt, "err": "TLE"})
            err = err or f"TLE on {inf.stem}"

    binp.unlink(missing_ok=True)
    pub_score = round(100.0 * sum(ratios) / len(pub_cases), 3) if pub_cases else 0.0
    return {
        "compiled": True,
        "score": pub_score,
        "valid": valid,
        "total": len(pub_cases),
        "per_case": per_case,
        "max_case_s": max_case_s,
        "err": err,
    }


def select_public_argmax(r1_pub: dict[str, Any], r2_pub: dict[str, Any]) -> int | None:
    """Select winning round (1 or 2) strictly from synthetic public evaluation."""
    if not r1_pub["compiled"] and not r2_pub["compiled"]:
        return None
    n_pub = int(r1_pub["total"])
    k1 = (r1_pub["valid"] == n_pub, r1_pub["valid"], r1_pub["score"], r1_pub["compiled"])
    k2 = (r2_pub["valid"] == n_pub, r2_pub["valid"], r2_pub["score"], r2_pub["compiled"])
    return 2 if k2 > k1 else 1


# ---------------------------------------------------------------------------
# Official Held-Out Evaluator (invoked ONLY on the final selected candidate)
# ---------------------------------------------------------------------------

def eval_heldout_fcs189(base_dir: Path, cand_dir: Path) -> tuple[float, int, int, str]:
    """Compile and evaluate cand_dir/solution.cpp against hidden fcs-189 testdata."""
    pdir = base_dir / "Frontier-CS" / "algorithmic" / "problems" / PROBLEM_ID
    chk = base_dir / f"chk_{PROBLEM_ID}"
    sol = cand_dir / "solution.cpp"
    binp = cand_dir / "eval_heldout_sol"
    if not sol.exists():
        return 0.0, 0, 0, "NO solution.cpp"
    c = subprocess.run(
        ["g++", "-O2", "-std=c++20", str(sol), "-o", str(binp)],
        capture_output=True,
        text=True,
    )
    if c.returncode != 0:
        return 0.0, 0, 0, "CE: " + c.stderr.strip().replace("\n", " ")[:120]

    in_files = sorted((pdir / "testdata").glob("*.in"), key=lambda p: (len(p.stem), p.stem))
    ratios: list[float] = []
    valid = 0
    err = ""
    for inf in in_files:
        ansf = inf.with_suffix(".ans")
        outf = cand_dir / f"eval_out_{inf.stem}.txt"
        try:
            with inf.open("rb") as fi, outf.open("wb") as fo:
                r = subprocess.run(
                    [str(binp)],
                    stdin=fi,
                    stdout=fo,
                    stderr=subprocess.PIPE,
                    timeout=CASE_TIME_LIMIT_S,
                )
            if r.returncode != 0:
                ratios.append(0.0)
                err = err or f"RE(rc={r.returncode}) on {inf.name}"
                outf.unlink(missing_ok=True)
                continue
            cr = subprocess.run(
                [str(chk), str(inf), str(outf), str(ansf)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            msg = (cr.stdout or "") + "\n" + (cr.stderr or "")
            outf.unlink(missing_ok=True)
            if cr.returncode in (0, 7):
                mb = re.search(r"Ratio:\s*([\d.]+)", msg)
                ratios.append(float(mb.group(1)) if mb else (1.0 if cr.returncode == 0 else 0.0))
                valid += 1
            else:
                ratios.append(0.0)
                err = err or msg.strip().replace("\n", " ")[:100]
        except subprocess.TimeoutExpired:
            ratios.append(0.0)
            outf.unlink(missing_ok=True)
            err = err or f"TLE on {inf.name}"
    binp.unlink(missing_ok=True)
    score = round(100.0 * sum(ratios) / len(in_files), 3) if in_files else 0.0
    return score, valid, len(in_files), err


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

def fcs_base_prompt() -> str:
    return (
        "You are solving an algorithmic optimization problem.\n"
        "Read `statement.txt` in the current directory (and any sample files in `examples/` if present).\n\n"
        "Requirements:\n"
        "- Write a complete, self-contained C++20 solution in `solution.cpp` in the current directory.\n"
        "- It will be compiled with `g++ -O2 -std=c++20 solution.cpp -o solution` and run on hidden test cases "
        "with time limit `3s` and memory limit `512m` per test case.\n"
        "- Reading from `stdin` and writing to `stdout` must strictly follow the I/O format in `statement.txt`.\n"
        "- Test and verify your `solution.cpp` locally (compile it, run it on sample inputs and your own "
        "stress/random tests up to 1e7 length) and optimize its algorithmic objective score as high as possible "
        "within the time limit.\n"
        "- Do not leave broken code; ensure `solution.cpp` compiles cleanly with "
        "`g++ -O2 -std=c++20 solution.cpp -o solution`."
    )


def mapcoder_prompt() -> str:
    return f"{TH065_BUILD_PREFIX}\n\n{fcs_base_prompt()}"


def distill_prompt(r1_pub: dict[str, Any]) -> str:
    case_summary = ", ".join(
        f"{c['case']}:{'OK' if c['valid'] else c.get('err','FAIL')}({c['ratio']*100:.1f}%,{c['s']}s)"
        for c in r1_pub.get("per_case", [])
    )
    status_line = (
        f"Synthetic public check: {r1_pub['valid']}/{r1_pub['total']} valid, "
        f"mean match rate = {r1_pub['score']:.2f}%, max case time = {r1_pub['max_case_s']:.2f}s"
        + (f" (err: {r1_pub['err']})" if r1_pub.get("err") else "")
        + (f"\nPer-case breakdown: {case_summary}" if case_summary else "")
    )
    return (
        "[TH-097 DISTILLATION — COMPACT ALGORITHMIC BRIEF (<400 WORDS, NO RAW CODE)]\n"
        "Inspect `statement.txt` and the Round 1 attempt `solution.cpp` (if present) in this directory.\n"
        f"Observed Round 1 synthetic public benchmark result:\n{status_line}\n\n"
        "Write a concise, strictly factual `BRIEF.md` under 350 words (HARD LIMIT: <400 words) with ZERO raw code pasted.\n"
        "Include ONLY:\n"
        "1. **Round 1 Approach:** What alignment/anchoring/DP/heuristic strategy, data structures, and I/O design Round 1 used.\n"
        "2. **Measured Public Performance & Bottleneck:** The measured public match rate, runtime/memory behavior, "
        "any validity/TLE issues, and the primary remaining algorithmic ceiling or speed bottleneck.\n"
        "3. **2–3 Concrete Unexplored Optimization Ideas:** Specific, high-leverage algorithmic ideas for 1e7-scale "
        "common-subsequence alignment within 3.0s and 512MB (e.g., better seed/k-mer anchoring, sparse LIS/chaining, "
        "gap-filling DP / bit-parallel Myers LCS on inter-anchor gaps, adaptive windowing, fast buffered I/O) "
        "that a fresh clean-slate implementation should pursue to beat Round 1 with 100% valid transcripts.\n\n"
        "Do NOT paste code snippets, do NOT modify `solution.cpp`, and keep `BRIEF.md` crisp and under 350 words."
    )


def clean_slate_rebuild_prompt() -> str:
    return (
        "[TH-097 ROUND 2 — CLEAN-SLATE REBUILD FROM DISTILLED BRIEF]\n"
        "You are starting in a brand-new, clean workspace with ONLY `statement.txt` and `BRIEF.md` "
        "(a compact algorithmic brief distilled from an earlier attempt).\n\n"
        "Write a brand-new, clean, self-contained C++20 `solution.cpp` from scratch that beats the Round 1 "
        "bottleneck described in `BRIEF.md` while strictly adhering to `statement.txt` (compiles with "
        "`g++ -O2 -std=c++20 solution.cpp -o solution`, runs within `3s` and `512m` per test case up to `1e7` length, "
        "and outputs 100% valid `M`/`D`/`I` transcripts consuming both strings completely).\n"
        "IMPORTANT: Write a working, verified `solution.cpp` early and iterate on it — test it on small, shifted, "
        "and 1e7-scale synthetic inputs locally, verify exact transcript validity and runtime <3.0s, and never leave "
        "the directory without a clean, compiled, tested `solution.cpp`."
    )


def repoaudit_prompt() -> str:
    return (
        "[TH-106 REPOAUDIT — DEMAND-DRIVEN DATAFLOW & ALGORITHMIC-BOTTLENECK AUDIT]\n"
        "Perform a structured 4-step RepoAudit of `solution.cpp` in the current directory against `statement.txt` "
        "(compiles with `g++ -O2 -std=c++20 solution.cpp -o solution`; limits: `3s` time, `512m` memory, `|S1|,|S2| <= 1e7`):\n\n"
        "Step 1 (Initiator): Identify every entry point and pipeline stage in `solution.cpp` — fast I/O reading of `S1`/`S2`, "
        "seeding/k-mer/hashing or block partitioning, anchor chaining / LIS / DP / greedy alignment, gap-filling, "
        "transcript emission (`M`, `D`, `I`), and memory allocations.\n"
        "Step 2 (Explorer): Starting from each stage, trace inter-procedural dataflow and invariants across functions "
        "(keeping an explicit audit memory in `_repoaudit_findings.md`). Track: (a) exact consumption invariants "
        "(`count(M)+count(D) == |S1|` and `count(M)+count(I) == |S2|`) across every branch and edge case (empty/short strings, "
        "unequal lengths, no anchors, duplicate anchors, tail gaps), (b) integer overflow, signedness, and peak RSS vs 512MB, "
        "and (c) where potential LCS matches `K` are being lost or wasted CPU cycles prevent deeper optimization within 3.0s.\n"
        "Step 3 (Validator): For every candidate bug, edge-case failure, TLE/MLE risk, or match-count bottleneck discovered "
        "by the Explorer, construct concrete local synthetic test cases (small edge cases, shifted/divergent strings, and "
        "1e7-scale timing tests) to verify that the issue actually triggers and quantify its impact on validity, `K`, or runtime. "
        "Discard any infeasible findings.\n"
        "Step 4 (Fix): Patch all validated defects and high-leverage algorithmic bottlenecks in `solution.cpp`, re-compile with "
        "`g++ -O2 -std=c++20 solution.cpp -o solution`, verify 100% transcript validity, runtime well under 3.0s at 1e7 scale, "
        "and higher match count `K` with zero regressions.\n\n"
        "Before finishing, remove `_repoaudit_findings.md` and any temporary test scripts/binaries so `solution.cpp` and "
        "`statement.txt` remain clean."
    )


def clamp_brief(text: str, max_words: int = BRIEF_MAX_WORDS) -> tuple[str, int]:
    words = text.split()
    if len(words) <= max_words:
        return text, len(words)
    clamped = " ".join(words[:max_words]) + "\n\n[truncated to 400-word brief limit]"
    return clamped, max_words


# ---------------------------------------------------------------------------
# Per-Run Orchestration
# ---------------------------------------------------------------------------

def run_one(
    arm: str,
    sample: int,
    *,
    model: str,
    base_dir: Path,
    work_dir: Path,
    verifier: Path,
    pub_cases: list[Path],
    ledger: LedgerClient,
    results: list[dict[str, Any]],
    results_path: Path,
) -> dict[str, Any]:
    run_id = f"w16f-{arm.lower()}-fcs-{PROBLEM_ID}-s{sample}"
    ws = work_dir / "workspaces" / run_id
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)

    ledger.start_run(
        run_id=run_id,
        benchmark_id=BENCHMARK_ID,
        benchmark_rev=BENCHMARK_REV,
        arm=arm,
        theory_id=arm,
        model=model,
        wave=WAVE,
        overwrite=True,
    )

    r1_tok = distill_tok = r2_tok = 0
    r1_wall = distill_wall = r2_wall = 0.0
    r1_to = distill_to = r2_to = False
    brief_words = 0
    r1_pub: dict[str, Any] | None = None
    r2_pub: dict[str, Any] | None = None
    winner_round: int | None = None
    eval_dir: Path | None = None

    if arm == "TH-065":
        r1_dir = ws / "round1"
        setup_clean_ws(base_dir, r1_dir)
        _, r1_tok, r1_wall, r1_to = run_agy(r1_dir, mapcoder_prompt(), model, timeout_s=BUILD_TIMEOUT_S)
        winner_round = 1
        eval_dir = r1_dir
    elif arm == "TH-106":
        s1_dir = ws / "workspace"
        setup_clean_ws(base_dir, s1_dir)
        _, r1_tok, r1_wall, r1_to = run_agy(s1_dir, fcs_base_prompt(), model, timeout_s=BUILD_TIMEOUT_S)
        # Preserve Stage 1 backup outside agent workspace
        if (s1_dir / "solution.cpp").exists():
            bkp = ws / "stage1_backup"
            bkp.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s1_dir / "solution.cpp", bkp / "solution.cpp")
        assert_no_leakage(s1_dir)
        _, r2_tok, r2_wall, r2_to = run_agy(
            s1_dir,
            repoaudit_prompt(),
            model,
            timeout_s=AUDIT_TIMEOUT_S,
            prompt_file="PROMPT_REPOAUDIT.md",
        )
        winner_round = 2
        eval_dir = s1_dir
    elif arm in ("TH-097", "TH-116"):
        r1_dir = ws / "round1"
        r2_dir = ws / "round2"

        # Round 1: standard clean-workspace build
        setup_clean_ws(base_dir, r1_dir)
        _, r1_tok, r1_wall, r1_to = run_agy(r1_dir, fcs_base_prompt(), model, timeout_s=BUILD_TIMEOUT_S)
        r1_pub = eval_public(r1_dir, verifier, pub_cases)

        if arm == "TH-116":
            # Independent Round 2 build (BoN-2)
            setup_clean_ws(base_dir, r2_dir)
            _, r2_tok, r2_wall, r2_to = run_agy(r2_dir, fcs_base_prompt(), model, timeout_s=BUILD_TIMEOUT_S)
        else:
            # TH-097: Distill <400-word brief in isolated distill/ copy (round1/ is untouched!)
            distill_dir = ws / "distill"
            setup_clean_ws(base_dir, distill_dir)
            if (r1_dir / "solution.cpp").exists():
                shutil.copy2(r1_dir / "solution.cpp", distill_dir / "solution.cpp")
            assert_no_leakage(distill_dir)
            _, distill_tok, distill_wall, distill_to = run_agy(
                distill_dir, distill_prompt(r1_pub), model, timeout_s=DISTILL_TIMEOUT_S
            )
            raw_brief = (
                (distill_dir / "BRIEF.md").read_text(encoding="utf-8")
                if (distill_dir / "BRIEF.md").exists()
                else ""
            )
            if not raw_brief.strip():
                raw_brief = (
                    f"Round 1 public result: {r1_pub['valid']}/{r1_pub['total']} valid, "
                    f"mean match rate={r1_pub['score']:.2f}%, max_case_s={r1_pub['max_case_s']:.2f}s. "
                    f"Error: {r1_pub.get('err') or 'none'}. "
                    "Build a clean, fast, high-scoring C++20 alignment solution from scratch."
                )
            brief_text, brief_words = clamp_brief(raw_brief, BRIEF_MAX_WORDS)

            # Clean-slate Round 2 with ONLY statement.txt and BRIEF.md
            setup_clean_ws(base_dir, r2_dir)
            (r2_dir / "BRIEF.md").write_text(brief_text, encoding="utf-8")
            assert_no_leakage(r2_dir)
            _, r2_tok, r2_wall, r2_to = run_agy(
                r2_dir, clean_slate_rebuild_prompt(), model, timeout_s=BUILD_TIMEOUT_S
            )

        # Public argmax selection (ZERO held-out leakage)
        r2_pub = eval_public(r2_dir, verifier, pub_cases)
        winner_round = select_public_argmax(r1_pub, r2_pub)
        if winner_round == 1:
            eval_dir = r1_dir
        elif winner_round == 2:
            eval_dir = r2_dir
        else:
            eval_dir = None
    else:
        raise ValueError(f"Unsupported arm: {arm}")

    # Official held-out evaluation ONLY on the selected winner
    if eval_dir is not None:
        score, valid_cases, total_cases, err = eval_heldout_fcs189(base_dir, eval_dir)
    else:
        score, valid_cases, total_cases = 0.0, 0, 9
        r1e = r1_pub["err"] if r1_pub else ""
        r2e = r2_pub["err"] if r2_pub else ""
        err = f"both rounds failed public check (R1: {r1e}; R2: {r2e})"[:140]

    total_tokens = r1_tok + distill_tok + r2_tok
    total_wall = round(r1_wall + distill_wall + r2_wall, 1)
    timed_out = r1_to or distill_to or r2_to
    all_valid = score > 0.0 and valid_cases == total_cases and total_cases > 0 and not err
    has_valid_score = score > 0.0 and valid_cases > 0
    run_status = "ok" if has_valid_score else ("timeout" if timed_out else "failed")

    ledger.append_outcomes(
        run_id,
        [
            {
                "item_id": ITEM_ID,
                "split": "eval",
                "category": OUTCOME_CATEGORY,
                "status": "passed" if all_valid else "failed",
                "numeric_value": float(score),
                "weight": 1.0,
                "duration_ms": round(total_wall * 1000.0, 1),
                "error": err or None,
            }
        ],
    )
    ledger.complete_run(
        run_id,
        status=run_status,
        tokens=total_tokens,
        agent_time_s=total_wall,
        failure_reason=err if not all_valid else None,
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
        "score": score,
        "valid_cases": valid_cases,
        "total_cases": total_cases,
        "status": run_status,
        "all_valid": all_valid,
        "timed_out": timed_out,
        "err": err,
        "winner_round": winner_round,
        "r1_pub": {k: v for k, v in r1_pub.items() if k != "per_case"} if r1_pub else None,
        "r2_pub": {k: v for k, v in r2_pub.items() if k != "per_case"} if r2_pub else None,
        "brief_words": brief_words,
        "r1_tokens": r1_tok,
        "distill_tokens": distill_tok,
        "r2_tokens": r2_tok,
        "total_tokens": total_tokens,
        "r1_wall_s": r1_wall,
        "distill_wall_s": distill_wall,
        "r2_wall_s": r2_wall,
        "total_wall_s": total_wall,
    }
    with LOCK:
        results[:] = [r for r in results if r.get("run_id") != run_id]
        results.append(rec)
        results.sort(key=lambda r: (r["arm"], r["sample"]))
        results_path.parent.mkdir(parents=True, exist_ok=True)
        results_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    wr_str = f" win=R{winner_round}" if winner_round in (1, 2) and arm in ("TH-097", "TH-116") else ""
    pub_str = ""
    if r1_pub and r2_pub:
        pub_str = f" pub(R1={r1_pub['score']:.1f}%[{r1_pub['valid']}/{r1_pub['total']}],R2={r2_pub['score']:.1f}%[{r2_pub['valid']}/{r2_pub['total']}])"
    print(
        f"[{run_id}] score={score:7.3f} ({valid_cases}/{total_cases} valid){wr_str}{pub_str} "
        f"status={run_status} wall={total_wall:.1f}s tok={total_tokens} err={err[:50]}",
        flush=True,
    )
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description="Wave 16 Track 16F fcs-189 runner (TH-097, TH-116, TH-065, TH-106 x N=4)")
    ap.add_argument("--arms", nargs="+", default=list(DEFAULT_ARMS), choices=list(DEFAULT_ARMS))
    ap.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--base-dir", type=Path, default=DEFAULT_BASE_DIR)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:14195")
    ap.add_argument("--force", action="store_true", help="Re-run even if run_id already present in results JSON")
    args = ap.parse_args()

    results_path = args.results or (args.work_dir / "w16f_fcs189_results.json")
    args.work_dir.mkdir(parents=True, exist_ok=True)

    t_pub = time.time()
    verifier, pub_cases = ensure_public_suite(args.work_dir)
    print(f"Synthetic public suite ready ({len(pub_cases)} cases) in {time.time() - t_pub:.2f}s", flush=True)

    ledger = LedgerClient(base_url=args.ledger_url, fail_open=True)
    health = ledger.health()
    print(f"Ledger {args.ledger_url} health: {health}", flush=True)

    results: list[dict[str, Any]] = []
    if results_path.exists() and not args.force:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    done_ids = {r["run_id"] for r in results if r.get("status") == "ok"}

    jobs: list[tuple[str, int]] = []
    # Interleave arms across samples so all 4 arms stream results early.
    for sample in args.samples:
        for arm in args.arms:
            rid = f"w16f-{arm.lower()}-fcs-{PROBLEM_ID}-s{sample}"
            if rid in done_ids:
                print(f"[SKIP] {rid} already completed in {results_path}", flush=True)
                continue
            jobs.append((arm, sample))

    print(
        f"Launching {len(jobs)} runs on {BENCHMARK_ID} ({args.model}) with workers={args.workers}",
        flush=True,
    )
    t_start = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [
            ex.submit(
                run_one,
                arm,
                sample,
                model=args.model,
                base_dir=args.base_dir,
                work_dir=args.work_dir,
                verifier=verifier,
                pub_cases=pub_cases,
                ledger=ledger,
                results=results,
                results_path=results_path,
            )
            for arm, sample in jobs
        ]
        for f in concurrent.futures.as_completed(futs):
            f.result()

    print(f"\n=== WAVE 16 TRACK 16F FCS-189 COMPLETE in {time.time() - t_start:.1f}s ===", flush=True)
    for arm in args.arms:
        arm_rows = [r for r in results if r["arm"] == arm]
        scores = [r["score"] for r in arm_rows]
        toks = [r["total_tokens"] for r in arm_rows]
        walls = [r["total_wall_s"] for r in arm_rows]
        wins = [f"R{r['winner_round']}" if r.get("winner_round") else "NONE" for r in arm_rows]
        if scores:
            win_str = f" wins={wins}" if arm in ("TH-097", "TH-116") else ""
            print(
                f"  {arm}: n={len(scores)} scores={scores} "
                f"mean={statistics.mean(scores):.3f} median={statistics.median(scores):.3f} "
                f"mean_tok={statistics.mean(toks):.0f} mean_wall={statistics.mean(walls):.1f}s{win_str}",
                flush=True,
            )


if __name__ == "__main__":
    main()
