#!/usr/bin/env python3
"""Q2W24 High-Sensitivity Elimination Sweep analysis.

Pulls live official scores (frontier-spec-ab: jeffreys_net_bits hidden-split, delta_min=8.4 bits;
fcs-207: speedup_eval, delta_min=0.50) and Theorycraft rule-advice across all 13 Q2
testing/inconclusive theories against the boosted N=20 Hydrogen CONTROL baselines.
Computes medians, means, exact Hodges-Lehmann shift & CI90, exact Mann-Whitney U p,
Cliff's delta, Welch CI90, and token ratios.
"""

from __future__ import annotations

import json
import math
import statistics
import urllib.request
from pathlib import Path
from typing import Any

LEDGER = "http://127.0.0.1:4190"
MODEL = "gemini-4-hydrogen-medium"
THEORIES = [
    "TH-048", "TH-052", "TH-053", "TH-055", "TH-060", "TH-061",
    "TH-065", "TH-066", "TH-067", "TH-072", "TH-081", "TH-098", "TH-119",
]
BENCHMARKS = {
    "frontier-spec-ab": {"delta_min": 8.4, "scorer": "jeffreys_net_bits", "units": "bits"},
    "fcs-207": {"delta_min": 0.50, "scorer": "speedup_eval", "units": "score"},
}


def get_json(path: str) -> Any:
    with urllib.request.urlopen(f"{LEDGER}{path}", timeout=30) as resp:
        return json.loads(resp.read().decode())


def post_json(path: str, payload: dict[str, Any]) -> Any:
    req = urllib.request.Request(
        f"{LEDGER}{path}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for regularized incomplete beta I_x(a, b)."""
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    if abs(d) < 1e-30:
        d = 1e-30
    d = 1.0 / d
    h = d
    for m in range(1, 200):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-12:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_ppf_95(df: float) -> float:
    """One-sided 95th percentile (two-sided 90% CI) of Student's t(df)."""
    lo, hi = 0.0, 200.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        x = df / (df + mid * mid)
        cdf = 1.0 - 0.5 * _betainc(0.5 * df, 0.5, x)
        if cdf < 0.95:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _mwu_null_counts(m: int, n: int) -> list[int]:
    table = [[0] * (m * n + 1) for _ in range(m + 1)]
    table[0][0] = 1
    for total_pos in range(1, m + n + 1):
        for k in range(min(m, total_pos), 0, -1):
            c_before = total_pos - k
            if c_before > n:
                continue
            for u in range(m * n - c_before, -1, -1):
                if table[k - 1][u]:
                    table[k][u + c_before] += table[k - 1][u]
    return table[m]


def hodges_lehmann_ci90(treat: list[float], ctrl: list[float]) -> tuple[float, float, float, float]:
    """Exact Hodges-Lehmann shift, exact ~90% CI, and exact two-sided MW-U p."""
    diffs = sorted(t - c for t in treat for c in ctrl)
    m, n = len(treat), len(ctrl)
    hl = statistics.median(diffs)
    counts = _mwu_null_counts(m, n)
    total = sum(counts)
    cum = 0
    k_lo = 0
    for u_val, cnt in enumerate(counts):
        if (cum + cnt) / total <= 0.05:
            cum += cnt
            k_lo = u_val + 1
        else:
            break
    lo_idx = min(max(k_lo, 0), len(diffs) - 1)
    hi_idx = min(max(len(diffs) - 1 - k_lo, 0), len(diffs) - 1)
    # Exact two-sided MW-U p-value (using mid-rank U for ties, conservative exact tail)
    u_stat = sum(1.0 if t > c else (0.5 if t == c else 0.0) for t in treat for c in ctrl)
    u_min = int(math.floor(min(u_stat, m * n - u_stat)))
    p_two = min(1.0, 2.0 * sum(counts[: u_min + 1]) / total)
    return hl, diffs[lo_idx], diffs[hi_idx], p_two


def cliffs_delta(treat: list[float], ctrl: list[float]) -> float:
    gt = sum(1 for t in treat for c in ctrl if t > c)
    lt = sum(1 for t in treat for c in ctrl if t < c)
    return (gt - lt) / (len(treat) * len(ctrl))


def welch_ci90(treat: list[float], ctrl: list[float]) -> tuple[float, float, float]:
    mt, mc = statistics.mean(treat), statistics.mean(ctrl)
    vt = statistics.variance(treat) if len(treat) > 1 else 0.0
    vc = statistics.variance(ctrl) if len(ctrl) > 1 else 0.0
    nt, nc = len(treat), len(ctrl)
    se = math.sqrt(vt / nt + vc / nc)
    diff = mt - mc
    if se == 0.0:
        return diff, diff, diff
    num = (vt / nt + vc / nc) ** 2
    den = ((vt / nt) ** 2 / max(nt - 1, 1)) + ((vc / nc) ** 2 / max(nc - 1, 1))
    df = num / den if den > 0 else max(nt + nc - 2, 1)
    crit = student_t_ppf_95(df)
    return diff, diff - crit * se, diff + crit * se


def verdict(lo: float, hi: float, delta_min: float) -> str:
    if lo >= delta_min:
        return "ACCEPT"
    if hi < delta_min:
        return "REJECT"
    return "INCONCLUSIVE"


def main() -> None:
    controls_meta = {}
    run_scores: dict[str, dict[str, list[tuple[str, float, float | None]]]] = {}
    summary_out: dict[str, Any] = {
        "model": MODEL,
        "benchmarks": {},
        "theories": {},
    }

    for bench, cfg in BENCHMARKS.items():
        c_info = get_json(f"/api/v1/controls?benchmark_id={bench}&model={MODEL}")
        controls_meta[bench] = c_info
        sc_data = post_json(
            f"/api/v1/benchmarks/{bench}/score",
            {"scorer_id": cfg["scorer"], "model": MODEL},
        )
        summary_out["benchmarks"][bench] = {
            "delta_min": cfg["delta_min"],
            "scorer": cfg["scorer"],
            "control_n": sc_data.get("control_n"),
            "control_mean": sc_data.get("control_mean"),
            "control_median": sc_data.get("control_median"),
            "controls_endpoint": c_info,
        }
        arm_map: dict[str, list[tuple[str, float, float | None]]] = {}
        for r in sc_data.get("points", []):
            arm = r.get("theory_id") or r.get("arm") or "CONTROL"
            if arm != "CONTROL" and arm not in THEORIES:
                continue
            val = r.get("score")
            if val is None:
                continue
            tok = r.get("tokens")
            arm_map.setdefault(arm, []).append(
                (r["run_id"], float(val), float(tok) if tok is not None else None)
            )
        run_scores[bench] = arm_map

    rule_advice = {}
    for th in THEORIES:
        rule_advice[th] = get_json(f"/api/v1/theories/{th}/rule-advice")

    # Print control baselines
    print("\n=== CONTROL BASELINES (Hydrogen) ===")
    for bench, cfg in BENCHMARKS.items():
        c_rows = run_scores[bench].get("CONTROL", [])
        vals = [v for _, v, _ in c_rows]
        toks = [t for _, _, t in c_rows if t is not None and t > 0]
        med = statistics.median(vals) if vals else float("nan")
        mean = statistics.mean(vals) if vals else float("nan")
        sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
        med_tok = statistics.median(toks) if toks else float("nan")
        print(f"  {bench} ({cfg['scorer']}, delta_min={cfg['delta_min']}): N={len(vals)}, med={med:.3f}, mean={mean:.3f}, sd={sd:.3f}, med_tok={med_tok:.0f}")

    # Build per-theory scoreboard
    print("\n=== Q2W24 ELIMINATION SCOREBOARD (13 THEORIES) ===")
    header = (
        f"{'Theory':<7} | {'Curr':<12} | {'Implied':<12} | "
        f"{'spec-ab (n) HL [CI90] (Welch CI90) V':<44} | "
        f"{'fcs-207 (n) HL [CI90] (Welch CI90) V':<44}"
    )
    print(header)
    print("-" * len(header))

    for th in THEORIES:
        ra = rule_advice[th]
        curr_status = ra.get("current_status") or ra.get("status")
        imp_status = ra.get("implied_status")
        th_rec: dict[str, Any] = {
            "current_status": curr_status,
            "implied_status": imp_status,
            "rule_advice_cells": [],
            "cells": {},
        }
        # Extract matching rule-advice cells for Hydrogen on our two benchmarks
        ra_cells = ra.get("cells") or []
        ra_by_bench = {}
        for c in ra_cells:
            if c.get("model") == MODEL and c.get("benchmark_id") in BENCHMARKS:
                ra_by_bench[c["benchmark_id"]] = c
        th_rec["rule_advice_cells"] = ra_cells

        cell_strs = {}
        for bench, cfg in BENCHMARKS.items():
            dmin = cfg["delta_min"]
            c_rows = run_scores[bench].get("CONTROL", [])
            t_rows = run_scores[bench].get(th, [])
            c_vals = [v for _, v, _ in c_rows]
            t_vals = [v for _, v, _ in t_rows]
            c_toks = [t for _, _, t in c_rows if t is not None and t > 0]
            t_toks = [t for _, _, t in t_rows if t is not None and t > 0]
            tok_ratio = (statistics.median(t_toks) / statistics.median(c_toks)) if (t_toks and c_toks) else None

            if t_vals and c_vals:
                hl, hl_lo, hl_hi, mwu_p = hodges_lehmann_ci90(t_vals, c_vals)
                w_diff, w_lo, w_hi = welch_ci90(t_vals, c_vals)
                cd = cliffs_delta(t_vals, c_vals)
                v_hl = verdict(hl_lo, hl_hi, dmin)
                v_w = verdict(w_lo, w_hi, dmin)
            else:
                hl = hl_lo = hl_hi = w_diff = w_lo = w_hi = cd = mwu_p = float("nan")
                v_hl = v_w = "MISSING"

            ra_c = ra_by_bench.get(bench, {})
            th_rec["cells"][bench] = {
                "n_treat": len(t_vals),
                "n_ctrl": len(c_vals),
                "treat_med": statistics.median(t_vals) if t_vals else None,
                "ctrl_med": statistics.median(c_vals) if c_vals else None,
                "treat_mean": statistics.mean(t_vals) if t_vals else None,
                "ctrl_mean": statistics.mean(c_vals) if c_vals else None,
                "hl": hl,
                "hl_ci90": [hl_lo, hl_hi],
                "welch_diff": w_diff,
                "welch_ci90": [w_lo, w_hi],
                "cliffs_delta": cd,
                "mwu_p": mwu_p,
                "tok_ratio": tok_ratio,
                "verdict_hl": v_hl,
                "verdict_welch": v_w,
                "ledger_verdict": ra_c.get("verdict"),
                "ledger_powered": ra_c.get("powered"),
                "ledger_diff": ra_c.get("diff") if ra_c.get("diff") is not None else ra_c.get("delta"),
                "ledger_ci90": [ra_c.get("ci_low"), ra_c.get("ci_high")] if ra_c else None,
                "run_ids": [rid for rid, _, _ in t_rows],
            }
            lv = ra_c.get("verdict", "?")
            pw = "*" if ra_c.get("powered") else ""
            cell_strs[bench] = (
                f"n={len(t_vals)} HL={hl:+.2f}[{hl_lo:+.2f},{hl_hi:+.2f}] "
                f"W[{w_lo:+.2f},{w_hi:+.2f}] {v_hl}/{lv}{pw}"
            )

        summary_out["theories"][th] = th_rec
        print(
            f"{th:<7} | {str(curr_status):<12} | {str(imp_status):<12} | "
            f"{cell_strs['frontier-spec-ab']:<44} | {cell_strs['fcs-207']:<44}"
        )

    out_path = Path(__file__).parent / "analysis_q2w24.json"
    out_path.write_text(json.dumps(summary_out, indent=2) + "\n")
    print(f"\nSaved full analysis to {out_path}")


if __name__ == "__main__":
    main()
