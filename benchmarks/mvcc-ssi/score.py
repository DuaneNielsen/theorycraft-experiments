#!/usr/bin/env python3
"""MVCC + Serializable Snapshot Isolation (SSI) Benchmark Scorer.

Black-box conformance scorer for any NDJSON MVCC + SSI KV engine implementing
spec.md. Runs all tests in suite.json (Hermitage schedules, liveness checks,
and 160+ deterministic seeded histories), verifying:
  1. Exact MVCC Snapshot Isolation visibility & RYOW
  2. First-Committer-Wins (ww-conflict detection)
  3. Black-box Adya Direct Serialization Graph (DSG: ww/wr/rw) acyclicity
     including point and half-open range [lo, hi) predicate antidependencies
  4. Final committed state consistency via an appended read-only observer
  5. Conflict-free commit-rate floor (100% on disjoint/liveness schedules)

Usage:
    python3 score.py --bin dist/mvcc-ssi --json-out out.json --md-out out.md
    python3 score.py --bin ./oracle.py --json-out results/oracle.json --md-out results/oracle.md
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

BENCH_DIR = Path(__file__).resolve().parent
DEFAULT_SUITE = BENCH_DIR / "suite.json"
TOMBSTONE = object()

CATEGORY_ORDER = (
    "protocol_and_mvcc",
    "hermitage_si",
    "liveness_nonblocking",
    "hermitage_ssi",
    "randomized_conflict_free",
    "randomized_ssi_dsg",
)


@dataclass
class TxnTrace:
    alias: str
    tid: int
    begin_step: int
    status: str = "active"  # active | committed | aborted
    commit_step: Optional[int] = None
    write_set: Dict[str, object] = field(default_factory=dict)
    point_reads: Set[str] = field(default_factory=set)
    range_reads: List[Tuple[Optional[str], Optional[str], Set[str]]] = field(default_factory=list)


def snapshot_value(
    committed_versions: Dict[str, List[Tuple[int, str, object]]],
    key: str,
    begin_step: int,
) -> object:
    chain = committed_versions.get(key)
    if not chain:
        return TOMBSTONE
    for commit_step, _alias, val in reversed(chain):
        if commit_step < begin_step:
            return val
    return TOMBSTONE


def expected_range(
    committed_versions: Dict[str, List[Tuple[int, str, object]]],
    write_set: Dict[str, object],
    begin_step: int,
    lo: Optional[str],
    hi: Optional[str],
) -> List[List[str]]:
    if lo is not None and hi is not None and lo >= hi:
        return []
    all_keys = set(committed_versions.keys()) | set(write_set.keys())
    out: List[List[str]] = []
    for k in sorted(all_keys):
        if lo is not None and k < lo:
            continue
        if hi is not None and k >= hi:
            continue
        val = write_set[k] if k in write_set else snapshot_value(committed_versions, k, begin_step)
        if val is not TOMBSTONE:
            out.append([k, str(val)])
    return out


def find_dsg_cycle(
    committed: List[TxnTrace],
    committed_versions: Dict[str, List[Tuple[int, str, object]]],
) -> Optional[str]:
    """Build black-box Adya DSG (ww, wr, rw) over committed txns and detect any cycle."""
    if len(committed) < 2:
        return None

    adj: Dict[str, Dict[str, str]] = {t.alias: {} for t in committed}

    def add_edge(u: str, v: str, label: str) -> None:
        if u == v:
            return
        if v not in adj[u]:
            adj[u][v] = label

    # 1. ww edges: consecutive committed writers of each key
    for key, chain in committed_versions.items():
        for i in range(len(chain) - 1):
            add_edge(chain[i][1], chain[i + 1][1], f"ww({key})")

    # 2. wr and rw edges (point reads + range predicate reads)
    for tr in committed:
        # Point reads
        for key in tr.point_reads:
            chain = committed_versions.get(key)
            if not chain:
                continue
            latest_before: Optional[str] = None
            for commit_step, writer_alias, _val in chain:
                if commit_step < tr.begin_step:
                    latest_before = writer_alias
                elif commit_step > tr.begin_step:
                    add_edge(tr.alias, writer_alias, f"rw({key})")
            if latest_before is not None:
                add_edge(latest_before, tr.alias, f"wr({key})")

        # Range predicate reads
        for lo, hi, excluded in tr.range_reads:
            for key, chain in committed_versions.items():
                if key in excluded:
                    continue
                if lo is not None and key < lo:
                    continue
                if hi is not None and key >= hi:
                    continue
                latest_before = None
                for commit_step, writer_alias, _val in chain:
                    if commit_step < tr.begin_step:
                        latest_before = writer_alias
                    elif commit_step > tr.begin_step:
                        add_edge(tr.alias, writer_alias, f"rw(range:{key})")
                if latest_before is not None:
                    add_edge(latest_before, tr.alias, f"wr(range:{key})")

    # 3. DFS cycle detection with exact cycle extraction
    WHITE, GRAY, BLACK = 0, 1, 2
    color: Dict[str, int] = {t.alias: WHITE for t in committed}
    stack: List[str] = []
    stack_pos: Dict[str, int] = {}

    def dfs(u: str) -> Optional[str]:
        color[u] = GRAY
        stack_pos[u] = len(stack)
        stack.append(u)
        for v in sorted(adj[u].keys()):
            if color[v] == GRAY:
                cycle_nodes = stack[stack_pos[v]:] + [v]
                parts = []
                for idx in range(len(cycle_nodes) - 1):
                    a, b = cycle_nodes[idx], cycle_nodes[idx + 1]
                    parts.append(f"{a} --{adj[a][b]}--> ")
                parts.append(cycle_nodes[-1])
                return "".join(parts)
            if color[v] == WHITE:
                res = dfs(v)
                if res is not None:
                    return res
        stack.pop()
        del stack_pos[u]
        color[u] = BLACK
        return None

    for t in committed:
        if color[t.alias] == WHITE:
            cyc = dfs(t.alias)
            if cyc is not None:
                return cyc
    return None


def run_single_test(bin_path: str, test: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    test_id = test["id"]
    category = test["category"]
    checks = test.get("checks", {})
    check_snapshot = checks.get("check_snapshot", True)
    check_fcw = checks.get("check_fcw", True)
    check_dsg = checks.get("check_dsg", True)

    t0 = time.monotonic()
    proc: Optional[subprocess.Popen[str]] = None
    try:
        proc = subprocess.Popen(
            [bin_path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        assert proc.stdin is not None and proc.stdout is not None

        def send(req: Dict[str, Any]) -> Dict[str, Any]:
            assert proc is not None and proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(json.dumps(req, separators=(",", ":")) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            if not line:
                err_out = proc.stderr.read() if proc.stderr else ""
                raise RuntimeError(f"SUT closed stdout unexpectedly (stderr={err_out.strip()!r})")
            try:
                resp = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Invalid JSON from SUT: {line.strip()!r}: {exc}") from exc
            if not isinstance(resp, dict) or "ok" not in resp:
                raise RuntimeError(f"Malformed response object: {resp!r}")
            return resp

        alias_to_tid: Dict[str, int] = {}
        seen_tids: Set[int] = set()
        txns: Dict[str, TxnTrace] = {}
        committed_versions: Dict[str, List[Tuple[int, str, object]]] = {}
        commit_attempts = 0

        for step_idx, step in enumerate(test["steps"]):
            op = step["op"]

            # Raw txn ID error tests (e.g. invalid_txn)
            if "raw_txn" in step:
                req = {"op": op, "txn": step["raw_txn"]}
                if "key" in step:
                    req["key"] = step["key"]
                if "value" in step:
                    req["value"] = step["value"]
                resp = send(req)
                exp_err = step.get("expect_error")
                if resp.get("ok") is not False or resp.get("error") != exp_err:
                    return _fail(test_id, category, t0,
                                 f"step {step_idx} ({op}): expected error={exp_err!r}, got {resp!r}")
                continue

            if op == "begin":
                alias = step["alias"]
                resp = send({"op": "begin"})
                if resp.get("ok") is not True:
                    return _fail(test_id, category, t0, f"step {step_idx} begin({alias}) failed: {resp!r}")
                tid = resp.get("txn")
                if not isinstance(tid, int) or isinstance(tid, bool) or tid <= 0:
                    return _fail(test_id, category, t0, f"step {step_idx} begin({alias}) invalid txn id: {tid!r}")
                if tid in seen_tids:
                    return _fail(test_id, category, t0, f"step {step_idx} begin({alias}) duplicate txn id: {tid}")
                seen_tids.add(tid)
                alias_to_tid[alias] = tid
                txns[alias] = TxnTrace(alias=alias, tid=tid, begin_step=step_idx)
                continue

            alias = step["txn"]
            rec = txns[alias]
            exp_err = step.get("expect_error")

            if op == "commit" and exp_err is None:
                commit_attempts += 1

            # If txn already aborted eagerly via conflict, skip remaining normal ops
            if rec.status != "active" and exp_err is None:
                continue

            req: Dict[str, Any] = {"op": op, "txn": rec.tid}
            if op in ("get", "put", "delete"):
                req["key"] = step["key"]
            if op == "put":
                req["value"] = step["value"]
            if op == "range":
                req["lo"] = step.get("lo")
                req["hi"] = step.get("hi")

            resp = send(req)

            if exp_err is not None:
                # Special case: if txn was already eagerly aborted by conflict, and this step
                # expected "conflict" on commit, allow either "conflict" or "not_active".
                if exp_err == "conflict" and rec.status == "aborted" and resp.get("ok") is False and resp.get("error") == "not_active":
                    continue
                if resp.get("ok") is not False or resp.get("error") != exp_err:
                    return _fail(test_id, category, t0,
                                 f"step {step_idx} {op}({alias}): expected error={exp_err!r}, got {resp!r}")
                if exp_err == "conflict":
                    rec.status = "aborted"
                    rec.write_set.clear()
                continue

            if resp.get("ok") is False:
                err_code = resp.get("error")
                if err_code == "conflict" and op in ("get", "put", "delete", "range", "commit"):
                    rec.status = "aborted"
                    rec.write_set.clear()
                    continue
                return _fail(test_id, category, t0,
                             f"step {step_idx} {op}({alias}): unexpected error {resp!r}")

            # Handle ok: true
            if op == "get":
                key = step["key"]
                if "value" not in resp:
                    return _fail(test_id, category, t0, f"step {step_idx} get({alias}, {key!r}) missing 'value': {resp!r}")
                got_val = resp["value"]
                if check_snapshot:
                    exp_raw = rec.write_set[key] if key in rec.write_set else snapshot_value(committed_versions, key, rec.begin_step)
                    exp_val = None if exp_raw is TOMBSTONE else exp_raw
                    if got_val != exp_val:
                        return _fail(test_id, category, t0,
                                     f"step {step_idx} get({alias}, {key!r}) snapshot mismatch: expected {exp_val!r}, got {got_val!r}")
                if "expect" in step and got_val != step["expect"]:
                    return _fail(test_id, category, t0,
                                 f"step {step_idx} get({alias}, {key!r}): expected {step['expect']!r}, got {got_val!r}")
                if key not in rec.write_set:
                    rec.point_reads.add(key)

            elif op == "put":
                rec.write_set[step["key"]] = step["value"]

            elif op == "delete":
                rec.write_set[step["key"]] = TOMBSTONE

            elif op == "range":
                lo = step.get("lo")
                hi = step.get("hi")
                entries = resp.get("entries")
                if not isinstance(entries, list):
                    return _fail(test_id, category, t0, f"step {step_idx} range({alias}) missing list 'entries': {resp!r}")
                if check_snapshot:
                    exp_entries = expected_range(committed_versions, rec.write_set, rec.begin_step, lo, hi)
                    if entries != exp_entries:
                        return _fail(test_id, category, t0,
                                     f"step {step_idx} range({alias}, {lo!r}, {hi!r}) mismatch: expected {exp_entries!r}, got {entries!r}")
                if "expect" in step and entries != step["expect"]:
                    return _fail(test_id, category, t0,
                                 f"step {step_idx} range({alias}): expected {step['expect']!r}, got {entries!r}")
                if not (lo is not None and hi is not None and lo >= hi):
                    rec.range_reads.append((lo, hi, set(rec.write_set.keys())))

            elif op == "commit":
                if check_fcw:
                    for key in rec.write_set:
                        chain = committed_versions.get(key)
                        if chain and chain[-1][0] > rec.begin_step:
                            return _fail(test_id, category, t0,
                                         f"step {step_idx} commit({alias}): FCW ww-conflict violation on key {key!r} (already written by {chain[-1][1]})")
                rec.status = "committed"
                rec.commit_step = step_idx
                for key, val in rec.write_set.items():
                    committed_versions.setdefault(key, []).append((step_idx, alias, val))

            elif op == "abort":
                rec.status = "aborted"
                rec.write_set.clear()

        # Final observer check: verify committed DB state matches committed_versions
        obs_begin = send({"op": "begin"})
        if obs_begin.get("ok") is not True:
            return _fail(test_id, category, t0, f"final observer begin failed: {obs_begin!r}")
        obs_tid = obs_begin["txn"]
        obs_range = send({"op": "range", "txn": obs_tid, "lo": None, "hi": None})
        if obs_range.get("ok") is not True:
            return _fail(test_id, category, t0, f"final observer range failed: {obs_range!r}")
        exp_final = expected_range(committed_versions, {}, 10**9, None, None)
        if obs_range.get("entries") != exp_final:
            return _fail(test_id, category, t0,
                         f"final observer state mismatch: expected {exp_final!r}, got {obs_range.get('entries')!r}")
        send({"op": "commit", "txn": obs_tid})

        proc.stdin.close()
        proc.wait(timeout=timeout)
        if proc.returncode != 0:
            err_out = proc.stderr.read() if proc.stderr else ""
            return _fail(test_id, category, t0, f"SUT exited with code {proc.returncode}: {err_out.strip()}")

        # Black-box Adya DSG cycle check
        committed_list = [t for t in txns.values() if t.status == "committed"]
        committed_aliases = {t.alias for t in committed_list}

        if check_dsg:
            cycle = find_dsg_cycle(committed_list, committed_versions)
            if cycle is not None:
                return _fail(test_id, category, t0, f"Adya DSG cycle detected: {cycle}",
                             committed=len(committed_list), attempted=commit_attempts)

        # Liveness / commit-set assertions
        for req_alias in checks.get("must_commit", []):
            if req_alias not in committed_aliases:
                return _fail(test_id, category, t0,
                             f"liveness violation: {req_alias} must commit, but status={txns[req_alias].status}",
                             committed=len(committed_list), attempted=commit_attempts)

        at_least_one = checks.get("at_least_one_commit", [])
        if at_least_one and not any(a in committed_aliases for a in at_least_one):
            return _fail(test_id, category, t0,
                         f"liveness violation: at least one of {at_least_one} must commit, got 0",
                         committed=len(committed_list), attempted=commit_attempts)

        not_all = checks.get("not_all_commit", [])
        if not_all and all(a in committed_aliases for a in not_all):
            return _fail(test_id, category, t0,
                         f"isolation violation: all of {not_all} committed concurrently",
                         committed=len(committed_list), attempted=commit_attempts)

        min_commits = checks.get("min_commits")
        if min_commits is not None and len(committed_list) < min_commits:
            return _fail(test_id, category, t0,
                         f"liveness violation: expected >= {min_commits} commits, got {len(committed_list)}",
                         committed=len(committed_list), attempted=commit_attempts)

        return {
            "id": test_id,
            "category": category,
            "passed": True,
            "reason": None,
            "committed": len(committed_list),
            "attempted": commit_attempts,
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
        }

    except Exception as exc:
        return _fail(test_id, category, t0, f"runner exception: {exc}")
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=1.0)
            except Exception:
                pass


def _fail(
    test_id: str,
    category: str,
    t0: float,
    reason: str,
    committed: int = 0,
    attempted: int = 0,
) -> Dict[str, Any]:
    return {
        "id": test_id,
        "category": category,
        "passed": False,
        "reason": reason,
        "committed": committed,
        "attempted": attempted,
        "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
    }


def render_markdown(report: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append("# MVCC + SSI Benchmark Score Report")
    lines.append("")
    lines.append(f"- **Binary:** `{report['bin']}`")
    lines.append(f"- **Score:** **{report['passed']}/{report['total']} ({report['pct']:.1f}%)**")
    lines.append(f"- **Runtime:** `{report['runtime_s']:.2f}s`")
    lines.append(f"- **Conflict-Free Commit Rate:** `{report['conflict_free_commit_rate']:.1f}%`")
    lines.append(f"- **Randomized SSI Commit Rate:** `{report['randomized_ssi_commit_rate']:.1f}%`")
    lines.append(f"- **Timestamp:** `{report['timestamp']}`")
    lines.append("")
    lines.append("## Category Breakdown")
    lines.append("")
    lines.append("| Category | Passed | Total | Pass % |")
    lines.append("| --- | ---: | ---: | ---: |")
    for cat in CATEGORY_ORDER:
        info = report["categories"].get(cat)
        if not info:
            continue
        lines.append(f"| `{cat}` | {info['passed']} | {info['total']} | {info['pct']:.1f}% |")
    lines.append("")

    failures = [r for r in report["results"] if not r["passed"]]
    if failures:
        lines.append(f"## Failures ({len(failures)})")
        lines.append("")
        lines.append("| Test ID | Category | Reason |")
        lines.append("| --- | --- | --- |")
        for f in failures[:50]:
            reason = str(f["reason"]).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| `{f['id']}` | `{f['category']}` | {reason} |")
        if len(failures) > 50:
            lines.append(f"| ... | ... | *(and {len(failures) - 50} more failures; see JSON report)* |")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Score an MVCC + SSI KV engine binary.")
    parser.add_argument("--bin", required=True, help="Path to SUT executable (e.g. dist/mvcc-ssi or ./oracle.py)")
    parser.add_argument("--suite", default=str(DEFAULT_SUITE), help="Path to suite.json")
    parser.add_argument("--json-out", help="Optional path to write JSON report")
    parser.add_argument("--md-out", help="Optional path to write Markdown report")
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 4), help="Parallel worker threads")
    parser.add_argument("--timeout", type=float, default=5.0, help="Per-test timeout in seconds")
    args = parser.parse_args()

    bin_path = str(Path(args.bin).resolve())
    if not Path(bin_path).is_file() or not os.access(bin_path, os.X_OK):
        print(f"ERROR: --bin {bin_path!r} does not exist or is not executable", file=sys.stderr)
        sys.exit(2)

    suite = json.loads(Path(args.suite).read_text(encoding="utf-8"))
    tests: List[Dict[str, Any]] = suite["tests"]

    t_start = time.monotonic()
    results_by_idx: List[Optional[Dict[str, Any]]] = [None] * len(tests)
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        fut_to_idx = {
            pool.submit(run_single_test, bin_path, test, args.timeout): idx
            for idx, test in enumerate(tests)
        }
        for fut in concurrent.futures.as_completed(fut_to_idx):
            idx = fut_to_idx[fut]
            results_by_idx[idx] = fut.result()

    runtime_s = time.monotonic() - t_start
    results = [r for r in results_by_idx if r is not None]

    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    pct = (passed / total * 100.0) if total else 0.0

    cat_summary: Dict[str, Dict[str, Any]] = {}
    for cat in CATEGORY_ORDER:
        cat_res = [r for r in results if r["category"] == cat]
        if not cat_res:
            continue
        c_pass = sum(1 for r in cat_res if r["passed"])
        c_tot = len(cat_res)
        cat_summary[cat] = {
            "passed": c_pass,
            "total": c_tot,
            "pct": round(c_pass / c_tot * 100.0, 2) if c_tot else 0.0,
        }

    def commit_rate(cats: Tuple[str, ...]) -> float:
        sub = [r for r in results if r["category"] in cats]
        att = sum(r["attempted"] for r in sub)
        com = sum(r["committed"] for r in sub)
        return round((com / att * 100.0), 2) if att else 100.0

    report = {
        "benchmark": "mvcc-ssi",
        "bin": bin_path,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "passed": passed,
        "total": total,
        "pct": round(pct, 2),
        "runtime_s": round(runtime_s, 3),
        "conflict_free_commit_rate": commit_rate(("liveness_nonblocking", "randomized_conflict_free")),
        "randomized_ssi_commit_rate": commit_rate(("randomized_ssi_dsg",)),
        "categories": cat_summary,
        "results": results,
    }

    if args.json_out:
        out_p = Path(args.json_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.md_out:
        out_p = Path(args.md_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(render_markdown(report), encoding="utf-8")

    cat_brief = " ".join(f"{c}={cat_summary[c]['passed']}/{cat_summary[c]['total']}" for c in CATEGORY_ORDER if c in cat_summary)
    print(f"MVCC_SCORE passed={passed}/{total} ({pct:.1f}%) runtime={runtime_s:.2f}s {cat_brief}")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
