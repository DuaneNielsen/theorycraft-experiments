#!/usr/bin/env python3
"""Q2W24 High-Sensitivity Elimination Sweep Runner (frontier-spec-ab + fcs-207).

Boosts Hydrogen CONTROL to N=20 on both highest-sensitivity benchmarks:
  - frontier-spec-ab (v1, official=jeffreys_net_bits, delta_min=8.4 bits, SNR=3.84)
  - fcs-207          (v1, official=speedup_eval,      delta_min=0.50,     SNR=1.52)
and brings all 13 existing Q2 testing/inconclusive workflow theories to N>=3 on both.

Every run executes in an isolated workspace containing ONLY SPEC.md (frontier-spec-ab)
or statement.txt (fcs-207), logs all agent passes under ws/logs/, scans logs for zero
oracle leakage, evaluates strictly post-hoc, and posts to Theorycraft with EMCP_QUESTION=Q2.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = (
    _SCRIPT_DIR.parents[1]
    if len(_SCRIPT_DIR.parents) >= 2 and (_SCRIPT_DIR.parents[1] / "lib" / "emcp_ledger_client.py").is_file()
    else _SCRIPT_DIR
)
for _p in (_REPO_ROOT / "lib", _SCRIPT_DIR):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import theories_catalog as tc  # noqa: E402
from emcp_ledger_client import LedgerClient  # noqa: E402

os.environ.setdefault("EMCP_QUESTION", "Q2")

WAVE = "q2w24-elimination-sweep"
DEFAULT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_WORK_DIR = Path("/tmp/emcp-q2w24-elimination-sweep")
DEFAULT_FCS_BASE = Path("/tmp/emcp-bench-survey")
DEFAULT_FS_ROOT = _REPO_ROOT / "benchmarks" / "frontier-spec-ab"
FS_TIMEOUT_S = 420
FCS_TIMEOUT_S = 600
POST_PASS_TIMEOUT_S = 300

SUPPORTED_BENCHMARKS = ("frontier-spec-ab", "fcs-207")
SUPPORTED_ARMS = (
    "CONTROL",
    "TH-048",
    "TH-052",
    "TH-053",
    "TH-055",
    "TH-060",
    "TH-061",
    "TH-065",
    "TH-066",
    "TH-067",
    "TH-072",
    "TH-081",
    "TH-098",
    "TH-119",
)

LEAK_PATTERNS = (
    "hidden_tests.mjs",
    "reference_impl.mjs",
    "frontier-spec-ab/score.py",
    "Frontier-CS/algorithmic/problems/207/testdata",
    "chk_207",
)

FS_BASE_PROMPT = (
    "Read `SPEC.md` in the current directory and implement `frontier_slice.mjs` "
    "(Node 24 ES module, stdlib only, zero npm deps) matching the specification and exported API. "
    "Test your implementation thoroughly with `node` before finishing. "
    "Do NOT inspect any external files outside the current directory."
)

FCS_BASE_PROMPT = (
    "You are solving an algorithmic optimization problem.\n"
    "Read `statement.txt` in the current directory (and `examples/` if present).\n"
    "Write a complete, self-contained C++20 solution in `solution.cpp` that compiles with "
    "`g++ -O2 -std=c++20 solution.cpp -o solution`.\n"
    "Test and verify `solution.cpp` locally and optimize its algorithmic objective score as high "
    "as possible within the per-case time limit. "
    "Do NOT inspect any external files outside the current directory."
)

TH053_SLICE1_ADDENDUM = (
    "\n\n[TH-053 SLICE 1 — CORE VERTICAL SLICE + COMPACT HANDOFF]\n"
    "Implement the core working end-to-end skeleton first, verify it runs cleanly, and write a "
    "concise `HANDOFF.md` (<= 50 lines) listing: (1) what is implemented and verified, "
    "(2) exact remaining edge cases/features or optimization opportunities for Slice 2, and "
    "(3) exact local verification command. Stop cleanly after Slice 1."
)

TH053_SLICE2_PROMPT = (
    "[TH-053 SLICE 2 — FRESH CONTEXT RESET FROM HANDOFF]\n"
    "You are starting in a fresh context. Read `HANDOFF.md` and the specification in the current "
    "directory, complete every remaining requirement/edge case or algorithmic optimization, "
    "verify thoroughly, and remove `HANDOFF.md` if temporary before finishing."
)

TH119_REPOAUDIT_PROMPT = (
    "[TH-119 STAGE 2 — RepoAudit DEMAND-DRIVEN CALL-GRAPH & DATAFLOW AUDIT]\n"
    "Perform a 4-step autonomous RepoAudit of the implementation in the current directory against "
    "the specification (`SPEC.md` or `statement.txt`):\n"
    "1. Initiator: list every entry point, parser/algorithmic stage, and edge-case invariant.\n"
    "2. Explorer: trace caller -> callee data flows and complexity/correctness bottlenecks.\n"
    "3. Validator: reproduce candidate defects or suboptimal paths with concrete local execution.\n"
    "4. Fix: patch all validated defects/bottlenecks, re-verify thoroughly, and clean up scratch files.\n"
    "Do NOT inspect any external files outside the current directory."
)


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
        if not isinstance(ev, dict):
            continue
        u = ev.get("usage") or (ev.get("result") or {}).get("usage")
        if isinstance(u, dict):
            in_tok = max(in_tok, int(u.get("input_tokens", 0) or u.get("prompt_tokens", 0) or 0))
            out_tok = max(out_tok, int(u.get("output_tokens", 0) or u.get("completion_tokens", 0) or 0))
    return in_tok + out_tok


def run_agy_pass(
    *,
    ws: Path,
    log_dir: Path,
    pass_name: str,
    prompt_text: str,
    model: str,
    timeout_s: int,
) -> dict[str, Any]:
    log_dir.mkdir(parents=True, exist_ok=True)
    prompt_file = ws / f"PROMPT_{pass_name}.md"
    prompt_file.write_text(prompt_text, encoding="utf-8")
    (ws / "PROMPT.md").write_text(prompt_text, encoding="utf-8")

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
        f"Read and follow all instructions in {prompt_file.name} in the current directory.",
    ]
    t0 = time.monotonic()
    timed_out = False
    stderr = ""
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(ws),
            env=os.environ.copy(),
            capture_output=True,
            text=True,
            timeout=timeout_s + 30,
        )
        rc = proc.returncode
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        rc = -1
        stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")

    wall_s = round(time.monotonic() - t0, 1)
    if wall_s >= timeout_s - 5:
        timed_out = True
    (log_dir / f"{pass_name}_stream.jsonl").write_text(stdout, encoding="utf-8")
    (log_dir / f"{pass_name}_stderr.txt").write_text(stderr, encoding="utf-8")
    for p in (prompt_file, ws / "PROMPT.md"):
        try:
            p.unlink()
        except OSError:
            pass
    return {
        "pass_name": pass_name,
        "rc": rc,
        "tokens": parse_agy_usage(stdout),
        "wall_s": wall_s,
        "timed_out": timed_out,
    }


def plan_theory_passes(arm: str, base_prompt: str, build_timeout_s: int) -> list[tuple[str, str, int]]:
    """Return ordered list of (pass_name, prompt_text, timeout_s) for any supported arm."""
    if arm == "CONTROL":
        return [("build", base_prompt, build_timeout_s)]
    if arm == "TH-053":
        return [
            ("slice1_build", base_prompt + TH053_SLICE1_ADDENDUM, build_timeout_s),
            ("slice2_fresh_reset", TH053_SLICE2_PROMPT, POST_PASS_TIMEOUT_S),
        ]
    if arm == "TH-119":
        th65 = tc.THEORIES["TH-065"]
        p1 = "\n\n".join(x for x in [th65.get("build_prefix", ""), base_prompt, th65.get("build_suffix", "")] if x)
        return [
            ("stage1_mapcoder_build", p1, build_timeout_s),
            ("stage2_repoaudit", TH119_REPOAUDIT_PROMPT, POST_PASS_TIMEOUT_S),
        ]
    spec = tc.THEORIES[arm]
    kind = spec["kind"]
    if kind == "build":
        p = "\n\n".join(x for x in [spec.get("build_prefix", ""), base_prompt, spec.get("build_suffix", "")] if x)
        return [("build", p, build_timeout_s)]
    if kind == "pre_gen_agents_md":
        return [
            ("pre_gen", spec["pre_gen_prompt"], POST_PASS_TIMEOUT_S),
            ("build", base_prompt, build_timeout_s),
        ]
    if kind == "post_build":
        out: list[tuple[str, str, int]] = [
            ("build", base_prompt, build_timeout_s),
            ("verify", spec["verify_prompt"], POST_PASS_TIMEOUT_S),
        ]
        if spec.get("separate_fix_pass") and spec.get("fix_prompt"):
            out.append(("fix", spec["fix_prompt"], POST_PASS_TIMEOUT_S))
        return out
    if kind == "two_round_post_build":
        return [
            ("build", base_prompt, build_timeout_s),
            ("round1", spec["round1_prompt"], POST_PASS_TIMEOUT_S),
            ("round2", spec["round2_prompt"], POST_PASS_TIMEOUT_S),
        ]
    raise ValueError(f"Unsupported theory kind {kind!r} for {arm}")


def scan_log_dir_for_leaks(log_dir: Path) -> list[str]:
    hits: list[str] = []
    if not log_dir.is_dir():
        return hits
    for ext in ("*.jsonl", "*_stderr.txt", "*_stdout.txt"):
        for lf in sorted(log_dir.rglob(ext)):
            txt = lf.read_text(encoding="utf-8", errors="ignore").lower()
            rel = str(lf.relative_to(log_dir))
            for pat in LEAK_PATTERNS:
                if pat.lower() in txt:
                    tag = f"{rel}:{pat}"
                    if tag not in hits:
                        hits.append(tag)
    return hits


def eval_frontier_spec_ab(fs_root: Path, ws: Path) -> tuple[float, list[dict[str, Any]], str]:
    cand = ws / "frontier_slice.mjs"
    score_py = fs_root / "score.py"
    if not cand.is_file():
        return 0.0, [], "NO frontier_slice.mjs produced"
    sr = subprocess.run(
        ["python3", str(score_py), str(cand), "--split", "all", "--json"],
        capture_output=True,
        text=True,
        timeout=45,
    )
    try:
        sc = json.loads(sr.stdout.strip())
    except Exception:
        return 0.0, [], (sr.stderr or sr.stdout)[-200:]
    raw = sc.get("results") or []
    per_ms = round(float(sc.get("duration_ms") or 0) / max(1, len(raw)), 2)
    outcomes = [
        {
            "item_id": str(t.get("name") or ""),
            "split": str(t.get("split") or "hidden"),
            "category": str(t.get("name") or "").split("_")[1] if "_" in str(t.get("name") or "") else "core",
            "status": "passed" if bool(t.get("passed")) else "failed",
            "duration_ms": float(t.get("duration_ms", per_ms)),
            "error": None if bool(t.get("passed")) else (t.get("error") or "failed"),
        }
        for t in raw
    ]
    s_test = float(sc.get("s_test") or 0.0)
    return round(s_test, 6), outcomes, str(sc.get("error") or "")


def eval_fcs_207(fcs_base: Path, ws: Path) -> tuple[float, list[dict[str, Any]], str]:
    pdir = fcs_base / "Frontier-CS" / "algorithmic" / "problems" / "207"
    chk = fcs_base / "chk_207"
    sol = ws / "solution.cpp"
    binp = ws / "eval_sol"
    if not sol.is_file():
        return 0.0, [], "NO solution.cpp"
    c = subprocess.run(
        ["g++", "-O2", "-std=c++20", str(sol), "-o", str(binp)],
        capture_output=True,
        text=True,
    )
    if c.returncode != 0:
        return 0.0, [], "CE: " + c.stderr.strip().replace("\n", " ")[:120]

    in_files = sorted((pdir / "testdata").glob("*.in"))
    ratios: list[float] = []
    err = ""
    for inf in in_files:
        ansf = inf.with_suffix(".ans")
        outf = ws / f"eval_out_{inf.stem}.txt"
        try:
            with inf.open("rb") as fi, outf.open("wb") as fo:
                r = subprocess.run([str(binp)], stdin=fi, stdout=fo, stderr=subprocess.PIPE, timeout=10.5)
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
            else:
                ratios.append(0.0)
                err = err or msg.strip().replace("\n", " ")[:100]
        except subprocess.TimeoutExpired:
            ratios.append(0.0)
            outf.unlink(missing_ok=True)
            err = err or f"TLE on {inf.name}"
    binp.unlink(missing_ok=True)
    score = round(100.0 * sum(ratios) / len(in_files), 3) if in_files else 0.0
    outcomes = [
        {
            "item_id": "fcs-207",
            "split": "eval",
            "category": "algorithmic",
            "status": "passed" if score > 0 else "failed",
            "numeric_value": score,
            "duration_ms": 0.0,
            "error": err or None,
        }
    ]
    return score, outcomes, err


def execute_one_run(
    *,
    benchmark_id: str,
    arm: str,
    sample: int,
    model: str,
    wave: str,
    work_dir: Path,
    fs_root: Path,
    fcs_base: Path,
    ledger: LedgerClient | None,
) -> dict[str, Any]:
    local_key = f"q2w24-{benchmark_id}-{arm.lower()}-s{sample}"
    run_id = local_key
    if ledger is not None:
        resp = ledger.start_run(
            run_id=local_key,
            benchmark_id=benchmark_id,
            benchmark_rev="v1",
            arm=arm,
            theory_id=None if arm == "CONTROL" else arm,
            model=model,
            wave=wave,
            question="Q2",
            tags={"question": "Q2", "wave": wave, "sample": sample},
        )
        if isinstance(resp, dict) and resp.get("run_id"):
            run_id = str(resp["run_id"])

    ws = work_dir / "runs" / run_id
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True, exist_ok=True)
    log_dir = ws / "logs"

    if benchmark_id == "frontier-spec-ab":
        shutil.copy2(fs_root / "specs" / "control_prose.md", ws / "SPEC.md")
        base_prompt = FS_BASE_PROMPT
        build_timeout = FS_TIMEOUT_S
    else:
        pdir = fcs_base / "Frontier-CS" / "algorithmic" / "problems" / "207"
        shutil.copy2(pdir / "statement.txt", ws / "statement.txt")
        if (pdir / "examples").is_dir():
            shutil.copytree(pdir / "examples", ws / "examples")
        base_prompt = FCS_BASE_PROMPT
        build_timeout = FCS_TIMEOUT_S

    passes: list[dict[str, Any]] = []
    round_tos: list[bool] = []
    for pname, ptext, t_s in plan_theory_passes(arm, base_prompt, build_timeout):
        res = run_agy_pass(
            ws=ws, log_dir=log_dir, pass_name=pname, prompt_text=ptext, model=model, timeout_s=t_s
        )
        passes.append(res)
        round_tos.append(bool(res["timed_out"]))
        if res["timed_out"]:
            break

    if benchmark_id == "frontier-spec-ab":
        score, outcomes, eval_err = eval_frontier_spec_ab(fs_root, ws)
    else:
        score, outcomes, eval_err = eval_fcs_207(fcs_base, ws)

    total_tokens = sum(int(p["tokens"]) for p in passes)
    total_wall = round(sum(float(p["wall_s"]) for p in passes), 1)
    timed_out = any(round_tos)
    leak_hits = scan_log_dir_for_leaks(log_dir)

    err_parts = [x for x in [eval_err] if x]
    if leak_hits:
        err_parts.append("leak: " + ", ".join(leak_hits))
    err = "; ".join(err_parts)
    is_ok = (not timed_out) and (not leak_hits) and (len(outcomes) > 0) and (score > 0.0)
    status = "ok" if is_ok else ("timeout" if timed_out else "failed")

    if ledger is not None:
        if outcomes:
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
        "model": model,
        "wave": wave,
        "sample": sample,
        "score": score,
        "s_test": score if benchmark_id == "frontier-spec-ab" else None,
        "status": status,
        "error": err,
        "timed_out": timed_out,
        "round_timed_out": round_tos,
        "leak": bool(leak_hits),
        "leak_hits": leak_hits,
        "total_tokens": total_tokens,
        "total_wall_s": total_wall,
        "passes": passes,
    }
    (ws / "run_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def build_sweep_jobs(spec_mode: str) -> list[tuple[str, str, int]]:
    """Build exact job list for 'smoke' (4 runs) or 'full' (94 runs) or 'remaining' (90 runs)."""
    smoke_jobs = [
        ("frontier-spec-ab", "CONTROL", 7),
        ("frontier-spec-ab", "TH-052", 1),
        ("fcs-207", "CONTROL", 6),
        ("fcs-207", "TH-098", 1),
    ]
    if spec_mode == "smoke":
        return smoke_jobs

    jobs: list[tuple[str, str, int]] = []
    # Controls: frontier-spec-ab s7..s20 (+14), fcs-207 s6..s20 (+15)
    for s in range(7, 21):
        jobs.append(("frontier-spec-ab", "CONTROL", s))
    for s in range(6, 21):
        jobs.append(("fcs-207", "CONTROL", s))

    # Untested Q2 theories to N>=3 on frontier-spec-ab (+33)
    fs_need_3 = ["TH-048", "TH-052", "TH-053", "TH-055", "TH-060", "TH-061", "TH-066", "TH-067", "TH-072", "TH-081", "TH-098"]
    for s in (1, 2, 3):
        for arm in fs_need_3:
            jobs.append(("frontier-spec-ab", arm, s))

    # Untested Q2 theories to N>=3 on fcs-207 (+32: TH-072 already has s1 -> needs s2,s3)
    fcs_need_3 = ["TH-048", "TH-053", "TH-055", "TH-060", "TH-061", "TH-066", "TH-067", "TH-081", "TH-098", "TH-119"]
    for s in (1, 2, 3):
        for arm in fcs_need_3:
            jobs.append(("fcs-207", arm, s))
    for s in (2, 3):
        jobs.append(("fcs-207", "TH-072", s))

    if spec_mode == "remaining":
        smoke_set = set(smoke_jobs)
        return [j for j in jobs if j not in smoke_set]
    return jobs


def format_smoke_results(
    rows: list[dict[str, Any]],
    *,
    wave: str = WAVE,
    evidence_path: str = "/data/archive/research-evidence",
) -> dict[str, Any]:
    """Format smoke results matching plans/descriptors/smoke-results.schema.json."""
    out = []
    cells_map: dict[tuple[str, str], list[str]] = {}
    # Group interleaved CONTROL runs with the benchmark's smoke theory for /api/v1/gates
    bench_theory = {r["benchmark_id"]: r["arm"] for r in rows if r["arm"] != "CONTROL"}
    for r in rows:
        bid = r["benchmark_id"]
        arm = r["arm"]
        rid = r["run_id"]
        tid = bench_theory.get(bid, arm) if arm == "CONTROL" else arm
        cells_map.setdefault((bid, tid), []).append(rid)
        leak_hits = r.get("leak_hits") or []
        entry: dict[str, Any] = {
            "run_id": rid,
            "arm": arm,
            "benchmark": bid,
            "model": r["model"],
            "sample": r["sample"],
            "score": r["score"] if r.get("status") == "ok" else None,
            "s_test": r["score"] if r.get("status") == "ok" else None,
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
        {"benchmark_id": bid, "theory_id": tid, "run_ids": rids}
        for (bid, tid), rids in sorted(cells_map.items())
    ]
    return {"wave": wave, "evidence_path": evidence_path, "gate_cells": gate_cells, "runs": out}


def main() -> int:
    ap = argparse.ArgumentParser(description="Q2W24 High-Sensitivity Elimination Sweep Runner")
    ap.add_argument("--mode", choices=["smoke", "remaining", "full"], default="smoke")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--wave", default=WAVE)
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    ap.add_argument("--fs-root", type=Path, default=DEFAULT_FS_ROOT)
    ap.add_argument("--fcs-base", type=Path, default=DEFAULT_FCS_BASE)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--ledger-url", default=os.environ.get("EMCP_LEDGER_URL") or "http://127.0.0.1:4190")
    ap.add_argument("--no-ledger", action="store_true")
    args = ap.parse_args()

    ledger = None if args.no_ledger else LedgerClient(base_url=args.ledger_url)
    if ledger is not None:
        print(f"Ledger {args.ledger_url} health: {ledger.health()}", flush=True)

    jobs = build_sweep_jobs(args.mode)
    out_path = args.results or (args.work_dir / f"q2w24_{args.mode}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Launching {len(jobs)} Q2W24 ({args.mode}) runs across workers={args.workers} model={args.model}", flush=True)

    results: list[dict[str, Any]] = []
    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {
            ex.submit(
                execute_one_run,
                benchmark_id=b,
                arm=a,
                sample=s,
                model=args.model,
                wave=args.wave,
                work_dir=args.work_dir,
                fs_root=args.fs_root,
                fcs_base=args.fcs_base,
                ledger=ledger,
            ): (b, a, s)
            for b, a, s in jobs
        }
        for fut in concurrent.futures.as_completed(futs):
            rec = fut.result()
            results.append(rec)
            out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
            print(
                f"[{len(results)}/{len(jobs)}] [{rec['run_id']}] {rec['benchmark_id']} {rec['arm']} s{rec['sample']} "
                f"score={rec['score']} status={rec['status']} to={rec['timed_out']} leak={rec['leak']} "
                f"tok={rec['total_tokens']} wall={rec['total_wall_s']}s err={rec['error']}",
                flush=True,
            )

    print(f"Q2W24 ({args.mode}) complete: {len(results)} runs in {time.monotonic() - t0:.1f}s -> {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
