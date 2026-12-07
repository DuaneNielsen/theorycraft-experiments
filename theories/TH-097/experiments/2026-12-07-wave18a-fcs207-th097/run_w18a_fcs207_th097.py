#!/usr/bin/env python3
"""Wave 18A TH-097 vs Compute-Matched TH-116 (BoN-2) Transfer on fcs-207.

Tests the Q2 working hypothesis: TH-097 (Hardened Clean-Slate Distilled Restart +
Public argmin) transfers to continuous optimization benchmarks with a clean public
scoring signal (`fcs-207`, Efficient Sorting, CV=0.81%), comparing against:
  - Existing Hydrogen CONTROL (N=5, median 40.76, 148k tok)
  - Compute-matched TH-116 (BoN-2: 2 independent builds + Public argmin, N=4)
  - TH-097 (Round 1 -> <400-word algorithmic BRIEF.md -> Clean-Slate Round 2 + Public argmin, N=4)

Experimental Design Guarantees:
  1. Isolated `round1/` and `round2/` directories preserving both `solution.cpp` files permanently.
  2. Strict public-only selection (ZERO hidden testdata/chk_207 leakage):
     - Evaluates candidates on 6 deterministic synthetic public cases derived strictly from
       `statement.txt` using a standalone C++20 verifier (`pub_verify`).
     - Selects `argmin` of geometric mean `(V_case + 1)` among rounds passing 6/6 public cases.
     - Official held-out evaluator (`chk_207` on `testdata/*.in`) runs ONLY on the winning round.
  3. Live Theorycraft streaming via LedgerClient with atomic auto-allocated run_id.

Example usage (on ledger-host via reverse SSH tunnel):
  EMCP_LEDGER_URL=http://127.0.0.1:14298 \\
    python3 run_w18a_fcs207_th097.py --arms TH-097 TH-116 --samples 1 --workers 2
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
import random
import re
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
for _d in (Path("/tmp/emcp-bench-survey"), Path("/tmp/emcp-w18a-fcs207-th097"), _REPO_LIB, _SCRIPT_DIR):
    if _d.is_dir():
        sys.path.insert(0, str(_d))

from emcp_ledger_client import LedgerClient  # noqa: E402

BENCHMARK_ID = "fcs-207"
PROBLEM_ID = "207"
ITEM_ID = "fcs_207_suite"
WAVE = "wave18a"
DEFAULT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_BASE_DIR = Path("/tmp/emcp-bench-survey")
DEFAULT_WORK_DIR = Path("/tmp/emcp-w18a-fcs207-th097")
SUPPORTED_ARMS = ("TH-097", "TH-116")
DEFAULT_SAMPLES = (1, 2, 3, 4)

BUILD_TIMEOUT_S = 600
DISTILL_TIMEOUT_S = 180
CASE_TIMEOUT_S = 10.5
BRIEF_MAX_WORDS = 400

LOCK = threading.Lock()
PUB_LOCK = threading.Lock()

PUB_VERIFIER_CPP = r"""
#include <bits/stdc++.h>
using namespace std;

int main(int argc, char** argv) {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    if (argc < 3) {
        cout << "{\"valid\":false,\"err\":\"usage: pub_verify in out\"}\n";
        return 0;
    }
    ifstream fin(argv[1]);
    ifstream fout(argv[2]);
    if (!fin || !fout) {
        cout << "{\"valid\":false,\"err\":\"cannot open files\"}\n";
        return 0;
    }
    int N, M;
    if (!(fin >> N)) {
        cout << "{\"valid\":false,\"err\":\"bad input N\"}\n";
        return 0;
    }
    vector<int> S(N);
    for (int i = 0; i < N; ++i) fin >> S[i];
    fin >> M;
    vector<pair<int,int>> jerry(M);
    for (int j = 0; j < M; ++j) fin >> jerry[j].first >> jerry[j].second;

    long long R;
    if (!(fout >> R) || R < 0 || R > M) {
        cout << "{\"valid\":false,\"err\":\"invalid R\"}\n";
        return 0;
    }
    __int128 sum_dist = 0;
    for (long long k = 0; k < R; ++k) {
        swap(S[jerry[k].first], S[jerry[k].second]);
        int u, v;
        if (!(fout >> u >> v) || u < 0 || u >= N || v < 0 || v >= N) {
            cout << "{\"valid\":false,\"err\":\"invalid swap at round " << k << "\"}\n";
            return 0;
        }
        swap(S[u], S[v]);
        sum_dist += llabs((long long)u - (long long)v);
    }
    string v_str;
    if (!(fout >> v_str)) {
        cout << "{\"valid\":false,\"err\":\"missing V\"}\n";
        return 0;
    }
    for (int i = 0; i < N; ++i) {
        if (S[i] != i) {
            cout << "{\"valid\":false,\"err\":\"array not sorted at index " << i << "\"}\n";
            return 0;
        }
    }
    __int128 V = (__int128)R * sum_dist;
    // Convert __int128 to string
    string expected_v;
    if (V == 0) expected_v = "0";
    else {
        __int128 tmp = V;
        while (tmp > 0) {
            expected_v.push_back(char('0' + (int)(tmp % 10)));
            tmp /= 10;
        }
        reverse(expected_v.begin(), expected_v.end());
    }
    if (v_str != expected_v) {
        cout << "{\"valid\":false,\"err\":\"V mismatch printed=" << v_str << " actual=" << expected_v << "\"}\n";
        return 0;
    }
    double v_dbl = (double)V;
    cout << fixed << setprecision(3)
         << "{\"valid\":true,\"R\":" << R << ",\"V\":" << v_dbl << ",\"err\":\"\"}\n";
    return 0;
}
"""


def log(msg: str) -> None:
    with LOCK:
        print(msg, flush=True)


def parse_agy_usage(stdout: str) -> dict[str, Any]:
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
    out_tok = int(usage.get("output_tokens") or fallback_out or 0)
    tot_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
    return {
        "turns": int(result_ev.get("num_turns") or 0),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": tot_tok,
    }


def run_proc_with_pg_timeout(
    cmd: list[str], cwd: Path, timeout_s: int
) -> tuple[int, str, str, float, bool]:
    t0 = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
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
    wall_s = round(time.monotonic() - t0, 1)
    return rc, stdout or "", stderr or "", wall_s, timed_out


def run_agy(ws: Path, prompt: str, model: str, timeout_s: int, log_prefix: Path) -> tuple[int, int, float, bool]:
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
    rc, stdout, stderr, wall_s, timed_out = 0, "", "", 0.0, False
    usage: dict[str, Any] = {"turns": 0, "total_tokens": 0}
    for attempt in range(2):
        rc, stdout, stderr, wall_s, timed_out = run_proc_with_pg_timeout(cmd, ws, timeout_s + 30)
        usage = parse_agy_usage(stdout)
        if rc != 0 and not timed_out and usage["turns"] == 0 and usage["total_tokens"] == 0 and attempt == 0:
            time.sleep(15)
            continue
        break
    log_prefix.parent.mkdir(parents=True, exist_ok=True)
    log_prefix.with_suffix(".jsonl").write_text(stdout, encoding="utf-8")
    if stderr:
        log_prefix.with_suffix(".stderr.txt").write_text(stderr, encoding="utf-8")
    return rc, int(usage["total_tokens"]), wall_s, timed_out


def assert_no_leakage(ws: Path) -> None:
    forbidden = {"testdata", "chk.cc", "chk_207", "config.yaml", "1.in", "2.in", "3.in", "1.ans", "2.ans", "3.ans"}
    present = {p.name for p in ws.iterdir()}
    leaked = present & forbidden
    if leaked:
        raise RuntimeError(f"LEAKAGE DETECTED in {ws}: {sorted(leaked)}")


def setup_clean_ws(base_dir: Path, ws: Path) -> None:
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)
    pdir = base_dir / "Frontier-CS" / "algorithmic" / "problems" / PROBLEM_ID
    shutil.copy2(pdir / "statement.txt", ws / "statement.txt")
    if (pdir / "examples").exists():
        shutil.copytree(pdir / "examples", ws / "examples")
    assert_no_leakage(ws)


def _write_case(path: Path, perm: list[int], jerry: list[tuple[int, int]]) -> None:
    lines = [str(len(perm)), " ".join(map(str, perm)), str(len(jerry))]
    lines.extend(f"{x} {y}" for x, y in jerry)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def ensure_public_suite(work_dir: Path) -> tuple[Path, list[Path]]:
    """Build 6 deterministic synthetic public cases + C++ verifier strictly from statement.txt."""
    with PUB_LOCK:
        pub_dir = work_dir / "public_suite"
        pub_dir.mkdir(parents=True, exist_ok=True)
        verifier = pub_dir / "pub_verify"
        if not verifier.exists():
            vsrc = pub_dir / "pub_verify.cpp"
            vsrc.write_text(PUB_VERIFIER_CPP, encoding="utf-8")
            c = subprocess.run(["g++", "-O2", "-std=c++20", str(vsrc), "-o", str(verifier)], capture_output=True, text=True)
            if c.returncode != 0:
                raise RuntimeError(f"Failed to compile pub_verify: {c.stderr}")

        specs = [
            ("pub_01_example.in", "example", 5, 6, 0),
            ("pub_02_small_rand.in", "rand", 100, 300, 20701),
            ("pub_03_med_rev.in", "rev", 2000, 6000, 20702),
            ("pub_04_large_rand.in", "rand", 20000, 60000, 20703),
            ("pub_05_large_blocks.in", "blocks", 50000, 150000, 20704),
            ("pub_06_max_scale.in", "rand", 150000, 450000, 20705),
        ]
        cases: list[Path] = []
        for fname, kind, n, m, seed in specs:
            p = pub_dir / fname
            if not p.exists():
                if kind == "example":
                    _write_case(p, [4, 3, 2, 1, 0], [(0, 1), (1, 2), (2, 3), (3, 4), (0, 1), (1, 2)])
                else:
                    rng = random.Random(seed)
                    if kind == "rand":
                        perm = list(range(n))
                        rng.shuffle(perm)
                    elif kind == "rev":
                        perm = list(range(n - 1, -1, -1))
                        for _ in range(n // 4):
                            a, b = rng.randrange(n), rng.randrange(n)
                            perm[a], perm[b] = perm[b], perm[a]
                    else:  # blocks
                        shift = n // 3
                        perm = [(i + shift) % n for i in range(n)]
                        for _ in range(n // 5):
                            a = rng.randrange(n)
                            b = min(n - 1, a + rng.randrange(1, 50))
                            perm[a], perm[b] = perm[b], perm[a]
                    jerry = [(rng.randrange(n), rng.randrange(n)) for _ in range(m)]
                    _write_case(p, perm, jerry)
            cases.append(p)
        return verifier, cases


def eval_public(verifier: Path, cases: list[Path], ws: Path) -> dict[str, Any]:
    """Evaluate ws/solution.cpp strictly on synthetic public cases (ZERO held-out leakage)."""
    sol = ws / "solution.cpp"
    binp = ws / "pub_sol"
    if not sol.exists():
        return {"valid": 0, "total": len(cases), "gmean_v": float("inf"), "cases": [], "err": "NO solution.cpp"}
    c = subprocess.run(["g++", "-O2", "-std=c++20", str(sol), "-o", str(binp)], capture_output=True, text=True)
    if c.returncode != 0:
        return {"valid": 0, "total": len(cases), "gmean_v": float("inf"), "cases": [], "err": "CE: " + c.stderr.strip().replace("\n", " ")[:120]}

    valid = 0
    vs: list[float] = []
    case_rows: list[dict[str, Any]] = []
    err = ""
    for inf in cases:
        outf = ws / f"pub_out_{inf.stem}.txt"
        try:
            with inf.open("rb") as fi, outf.open("wb") as fo:
                r = subprocess.run([str(binp)], stdin=fi, stdout=fo, stderr=subprocess.PIPE, timeout=CASE_TIMEOUT_S)
            if r.returncode != 0:
                err = err or f"RE({r.returncode}) on {inf.name}"
                case_rows.append({"case": inf.name, "valid": False, "V": None, "err": f"RE({r.returncode})"})
                outf.unlink(missing_ok=True)
                continue
            vr = subprocess.run([str(verifier), str(inf), str(outf)], capture_output=True, text=True, timeout=15)
            outf.unlink(missing_ok=True)
            d = json.loads(vr.stdout.strip().splitlines()[-1]) if vr.stdout.strip() else {"valid": False, "err": "empty verifier"}
            if d.get("valid"):
                valid += 1
                v_val = float(d["V"])
                vs.append(v_val)
                case_rows.append({"case": inf.name, "valid": True, "R": d.get("R"), "V": v_val})
            else:
                err = err or f"{inf.name}: {d.get('err','')}"
                case_rows.append({"case": inf.name, "valid": False, "V": None, "err": d.get("err", "")})
        except subprocess.TimeoutExpired:
            outf.unlink(missing_ok=True)
            err = err or f"TLE on {inf.name}"
            case_rows.append({"case": inf.name, "valid": False, "V": None, "err": "TLE"})
        except Exception as exc:
            outf.unlink(missing_ok=True)
            err = err or f"{inf.name}: {exc}"
            case_rows.append({"case": inf.name, "valid": False, "V": None, "err": str(exc)[:80]})
    binp.unlink(missing_ok=True)

    if valid == len(cases) and vs:
        gmean_v = math.exp(sum(math.log(v + 1.0) for v in vs) / len(vs))
    else:
        gmean_v = float("inf")
    return {
        "valid": valid,
        "total": len(cases),
        "gmean_v": round(gmean_v, 3) if math.isfinite(gmean_v) else None,
        "cases": case_rows,
        "err": err[:140],
    }


def eval_heldout_fcs207(base_dir: Path, ws: Path) -> tuple[float, int, int, str]:
    """Official held-out evaluation against testdata/*.in via chk_207 (ONLY on winning candidate)."""
    pdir = base_dir / "Frontier-CS" / "algorithmic" / "problems" / PROBLEM_ID
    chk = base_dir / f"chk_{PROBLEM_ID}"
    sol = ws / "solution.cpp"
    binp = ws / "eval_sol"
    if not sol.exists():
        return 0.0, 0, 0, "NO solution.cpp"
    c = subprocess.run(["g++", "-O2", "-std=c++20", str(sol), "-o", str(binp)], capture_output=True, text=True)
    if c.returncode != 0:
        return 0.0, 0, 0, "CE: " + c.stderr.strip().replace("\n", " ")[:120]

    in_files = sorted((pdir / "testdata").glob("*.in"))
    ratios: list[float] = []
    valid = 0
    err = ""
    for inf in in_files:
        ansf = inf.with_suffix(".ans")
        outf = ws / f"eval_out_{inf.stem}.txt"
        try:
            with inf.open("rb") as fi, outf.open("wb") as fo:
                r = subprocess.run([str(binp)], stdin=fi, stdout=fo, stderr=subprocess.PIPE, timeout=CASE_TIMEOUT_S)
            if r.returncode != 0:
                ratios.append(0.0)
                err = err or f"RE(rc={r.returncode}) on {inf.name}"
                outf.unlink(missing_ok=True)
                continue
            cr = subprocess.run([str(chk), str(inf), str(outf), str(ansf)], capture_output=True, text=True, timeout=15)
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


def fcs_base_prompt() -> str:
    """Exact CONTROL prompt matching Wave 9 & Wave 12 on fcs-207."""
    return (
        "You are solving an algorithmic optimization problem.\n"
        "Read `statement.txt` in the current directory (and `examples/` if present).\n"
        "Write a complete, self-contained C++20 solution in `solution.cpp` that compiles with "
        "`g++ -O2 -std=c++20 solution.cpp -o solution`.\n"
        "Test and verify `solution.cpp` locally and optimize its algorithmic objective score as high "
        "as possible within the per-case time limit."
    )


def distill_prompt(r1_pub: dict[str, Any]) -> str:
    lines = [f"Public validation: {r1_pub['valid']}/{r1_pub['total']} valid, geometric-mean V = {r1_pub['gmean_v']}"]
    for c in r1_pub.get("cases", []):
        if c.get("valid"):
            lines.append(f"  - {c['case']}: valid, R={c.get('R')}, V={c.get('V'):.0f}")
        else:
            lines.append(f"  - {c['case']}: INVALID ({c.get('err')})")
    summary_block = "\n".join(lines)
    return (
        "[TH-097 DISTILLATION — COMPACT ALGORITHMIC BRIEF (<400 WORDS, NO RAW CODE)]\n"
        "Inspect `statement.txt` and the Round 1 attempt `solution.cpp` (if present) in this directory.\n"
        f"Observed Round 1 synthetic public benchmark results (remember: objective is to MINIMIZE V = R * sum(|u_k - v_k|)):\n{summary_block}\n\n"
        "Write a concise, strictly factual `BRIEF.md` under 350 words (HARD LIMIT: <400 words) with ZERO raw code pasted.\n"
        "Include ONLY:\n"
        "1. **Round 1 Approach:** What strategy Round 1 used to choose R and the swap sequence (u_k, v_k).\n"
        "2. **Measured Public Performance & Bottleneck:** Where V = R * sum(|u_k - v_k|) is being wasted "
        "(e.g., excessive R, long-distance swaps |u_k - v_k|, suboptimal cycle decomposition, ignoring Jerry's swap trajectories, "
        "not searching/optimizing R via binary search or multi-R evaluation, or validity/TLE issues).\n"
        "3. **2–3 Concrete Unexplored Optimization Ideas:** High-leverage algorithmic ideas to dramatically reduce V = R * sum(|u_k - v_k|) "
        "within the time limit while guaranteeing 100% validity across all N up to 200,000.\n\n"
        "Do NOT paste code snippets, do NOT modify `solution.cpp`, and keep `BRIEF.md` crisp and under 350 words."
    )


def clean_slate_rebuild_prompt() -> str:
    return (
        "[TH-097 ROUND 2 — CLEAN-SLATE REBUILD FROM DISTILLED BRIEF]\n"
        "You are starting in a brand-new, clean workspace with `statement.txt` and `BRIEF.md` "
        "(a compact algorithmic brief distilled from an earlier attempt).\n\n"
        "Write a brand-new, clean, self-contained C++20 `solution.cpp` that compiles with "
        "`g++ -O2 -std=c++20 solution.cpp -o solution` and achieves a strictly lower Total Efficiency Value "
        "V = R * sum(|u_k - v_k|) than Round 1 by implementing the algorithmic improvements in `BRIEF.md`.\n"
        "IMPORTANT: Verify compilation, exact sorting correctness, V calculation, and fast runtime up to N=200,000 locally before finishing."
    )


def clamp_brief(text: str, max_words: int = BRIEF_MAX_WORDS) -> tuple[str, int]:
    words = text.split()
    if len(words) <= max_words:
        return text, len(words)
    return " ".join(words[:max_words]) + "\n\n[truncated to 400-word brief limit]", max_words


def select_public_argmin(r1_pub: dict[str, Any], r2_pub: dict[str, Any]) -> int | None:
    """Return winning round (1 or 2) with lower public gmean_v among fully valid rounds."""
    r1_ok = r1_pub["valid"] == r1_pub["total"] and r1_pub["gmean_v"] is not None
    r2_ok = r2_pub["valid"] == r2_pub["total"] and r2_pub["gmean_v"] is not None
    if r1_ok and r2_ok:
        return 2 if r2_pub["gmean_v"] < r1_pub["gmean_v"] else 1
    if r2_ok:
        return 2
    if r1_ok:
        return 1
    return None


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
    local_key = f"w18a-{arm.lower()}-{BENCHMARK_ID}-s{sample}"
    start_resp = ledger.start_run(
        run_id="",
        benchmark_id=BENCHMARK_ID,
        arm=arm,
        theory_id=arm,
        model=model,
        wave=WAVE,
    )
    run_id = (start_resp or {}).get("run_id") or local_key

    ws = work_dir / "workspaces" / local_key
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)
    log_dir = ws / "logs"

    r1_dir = ws / "round1"
    r2_dir = ws / "round2"

    # Round 1 (identical independent build for both TH-097 and TH-116)
    setup_clean_ws(base_dir, r1_dir)
    _, r1_tok, r1_wall, r1_to = run_agy(r1_dir, fcs_base_prompt(), model, BUILD_TIMEOUT_S, log_dir / "round1")
    r1_pub = eval_public(verifier, pub_cases, r1_dir)

    distill_tok = 0
    distill_wall = 0.0
    distill_to = False
    brief_words = 0

    if arm == "TH-116":
        setup_clean_ws(base_dir, r2_dir)
        _, r2_tok, r2_wall, r2_to = run_agy(r2_dir, fcs_base_prompt(), model, BUILD_TIMEOUT_S, log_dir / "round2")
    elif arm == "TH-097":
        distill_dir = ws / "distill"
        setup_clean_ws(base_dir, distill_dir)
        if (r1_dir / "solution.cpp").exists():
            shutil.copy2(r1_dir / "solution.cpp", distill_dir / "solution.cpp")
        _, distill_tok, distill_wall, distill_to = run_agy(
            distill_dir, distill_prompt(r1_pub), model, DISTILL_TIMEOUT_S, log_dir / "distill"
        )
        raw_brief = (distill_dir / "BRIEF.md").read_text(encoding="utf-8") if (distill_dir / "BRIEF.md").exists() else ""
        if not raw_brief.strip():
            raw_brief = f"Round 1 public result: {r1_pub['valid']}/{r1_pub['total']} valid, gmean_v={r1_pub['gmean_v']}. Build a faster, lower-V solver from scratch."
        brief_text, brief_words = clamp_brief(raw_brief, BRIEF_MAX_WORDS)

        setup_clean_ws(base_dir, r2_dir)
        (r2_dir / "BRIEF.md").write_text(brief_text, encoding="utf-8")
        _, r2_tok, r2_wall, r2_to = run_agy(r2_dir, clean_slate_rebuild_prompt(), model, BUILD_TIMEOUT_S, log_dir / "round2")
    else:
        raise ValueError(f"Unsupported arm: {arm}")

    r2_pub = eval_public(verifier, pub_cases, r2_dir)
    winner_round = select_public_argmin(r1_pub, r2_pub)

    if winner_round == 1:
        score, valid, total, err = eval_heldout_fcs207(base_dir, r1_dir)
    elif winner_round == 2:
        score, valid, total, err = eval_heldout_fcs207(base_dir, r2_dir)
    else:
        score, valid, total, err = 0.0, 0, 0, f"both rounds failed public check (R1: {r1_pub['err']}; R2: {r2_pub['err']})"[:140]

    total_tokens = r1_tok + distill_tok + r2_tok
    total_wall = round(r1_wall + distill_wall + r2_wall, 1)
    timed_out = r1_to or distill_to or r2_to
    is_ok = valid > 0 and score > 0.0 and not err
    run_status = "ok" if is_ok else "failed"

    ledger.append_outcomes(
        run_id,
        [
            {
                "item_id": ITEM_ID,
                "split": "eval",
                "category": "fcs_score",
                "status": "passed" if is_ok else "failed",
                "numeric_value": score,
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
        failure_reason=err or (f"only {valid}/{total} held-out valid" if not is_ok else None),
    )

    rec: dict[str, Any] = {
        "local_key": local_key,
        "run_id": run_id,
        "benchmark_id": BENCHMARK_ID,
        "wave": WAVE,
        "model": model,
        "arm": arm,
        "theory_id": arm,
        "sample": sample,
        "winner_round": winner_round,
        "round1_sol_exists": (r1_dir / "solution.cpp").exists(),
        "round2_sol_exists": (r2_dir / "solution.cpp").exists(),
        "round1_public": r1_pub,
        "round2_public": r2_pub,
        "heldout_score": score,
        "heldout_valid": valid,
        "heldout_total": total,
        "status": run_status,
        "err": err,
        "round1_tokens": r1_tok,
        "distill_tokens": distill_tok,
        "round2_tokens": r2_tok,
        "brief_words": brief_words,
        "total_tokens": total_tokens,
        "total_wall_s": total_wall,
        "timed_out": timed_out,
    }
    (ws / "run_summary.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")

    with LOCK:
        results[:] = [r for r in results if r.get("local_key") != local_key]
        results.append(rec)
        results.sort(key=lambda r: (r["arm"], r["sample"]))
        results_path.parent.mkdir(parents=True, exist_ok=True)
        results_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    log(
        f"[{local_key} -> {run_id}] winner=R{winner_round} "
        f"pub=(R1:{r1_pub['gmean_v']}[{r1_pub['valid']}/6], R2:{r2_pub['gmean_v']}[{r2_pub['valid']}/6]) "
        f"heldout={score:.3f} ({valid}/{total}) status={run_status} wall={total_wall:.1f}s tok={total_tokens} err={err[:50]}"
    )
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description="Wave 18A TH-097 vs TH-116 (BoN-2) Transfer on fcs-207")
    ap.add_argument("--arms", nargs="+", default=list(SUPPORTED_ARMS), choices=list(SUPPORTED_ARMS))
    ap.add_argument("--samples", nargs="+", type=int, default=list(DEFAULT_SAMPLES))
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--base-dir", type=Path, default=DEFAULT_BASE_DIR)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:14298")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    results_path = args.results or (args.work_dir / "w18a_fcs207_th097_results.json")
    args.work_dir.mkdir(parents=True, exist_ok=True)

    ledger = LedgerClient(base_url=args.ledger_url, fail_open=True)
    log(f"Ledger {args.ledger_url} health: {ledger.health()}")

    verifier, pub_cases = ensure_public_suite(args.work_dir)
    log(f"Synthetic public suite ready: {len(pub_cases)} cases, verifier={verifier}")

    results: list[dict[str, Any]] = []
    if results_path.exists() and not args.force:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    done_keys = {r["local_key"] for r in results if r.get("status") == "ok"}

    jobs: list[tuple[str, int]] = []
    for s in args.samples:
        for arm in args.arms:
            lkey = f"w18a-{arm.lower()}-{BENCHMARK_ID}-s{s}"
            if lkey in done_keys:
                log(f"[SKIP] {lkey} already completed in {results_path}")
                continue
            jobs.append((arm, s))

    log(f"Launching {len(jobs)} Wave 18A runs across arms={args.arms} samples={args.samples} model={args.model} workers={args.workers}")
    t_start = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [
            ex.submit(
                run_one,
                arm,
                s,
                model=args.model,
                base_dir=args.base_dir,
                work_dir=args.work_dir,
                verifier=verifier,
                pub_cases=pub_cases,
                ledger=ledger,
                results=results,
                results_path=results_path,
            )
            for arm, s in jobs
        ]
        for f in concurrent.futures.as_completed(futs):
            f.result()

    log(f"\n=== WAVE 18A FCS-207 COMPLETE in {time.time() - t_start:.1f}s ===")
    for arm in args.arms:
        rows = [r for r in results if r["arm"] == arm]
        if not rows:
            continue
        vals = [r["heldout_score"] for r in rows]
        ok_n = sum(1 for r in rows if r["status"] == "ok")
        r1_w = sum(1 for r in rows if r["winner_round"] == 1)
        r2_w = sum(1 for r in rows if r["winner_round"] == 2)
        toks = [r["total_tokens"] for r in rows]
        walls = [r["total_wall_s"] for r in rows]
        log(
            f"  {BENCHMARK_ID} | {arm}: ok={ok_n}/{len(rows)} winners=(R1:{r1_w}, R2:{r2_w}) "
            f"scores={vals} median={statistics.median(vals):.3f} "
            f"med_tok={statistics.median(toks):.0f} med_wall={statistics.median(walls):.1f}s"
        )


if __name__ == "__main__":
    main()
