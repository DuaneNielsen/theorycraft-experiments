#!/usr/bin/env python3
"""Q2W22R2 (TH-125 Executable Prior-Checkpoint Prose Fixtures + Cross-Family RepoAudit) analysis.

Pulls live official jeffreys_net_bits scores and Theorycraft rule-advice on scb-file_backup
(delta_min=11.4 bits) and scb-dag_execution (delta_min=4.6 bits), comparing TH-125 against
CONTROL, TH-123 (cross-family RepoAudit without fixtures), and TH-116 (BoN-2).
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
ARMS = ["CONTROL", "TH-125", "TH-123", "TH-116", "TH-065"]
BENCHMARKS = {
    "scb-file_backup": {"delta_min": 11.4, "scorer": "jeffreys_net_bits"},
    "scb-dag_execution": {"delta_min": 4.6, "scorer": "jeffreys_net_bits"},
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
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) >= 1e-30 else 1e-30)
    h = d
    for m in range(1, 200):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 / (1.0 + aa * d if abs(1.0 + aa * d) >= 1e-30 else 1e-30)
        c = 1.0 + aa / c if abs(1.0 + aa / c) >= 1e-30 else 1e-30
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 / (1.0 + aa * d if abs(1.0 + aa * d) >= 1e-30 else 1e-30)
        c = 1.0 + aa / c if abs(1.0 + aa / c) >= 1e-30 else 1e-30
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


def contrast(treat: list[float], ctrl: list[float], delta_min: float) -> dict[str, Any]:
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
    hl_lo = diffs[min(max(k_lo, 0), len(diffs) - 1)]
    hl_hi = diffs[min(max(len(diffs) - 1 - k_lo, 0), len(diffs) - 1)]
    u_stat = sum(1.0 if t > c else (0.5 if t == c else 0.0) for t in treat for c in ctrl)
    u_min = int(math.floor(min(u_stat, m * n - u_stat)))
    mwu_p = min(1.0, 2.0 * sum(counts[: u_min + 1]) / total)
    gt = sum(1 for t in treat for c in ctrl if t > c)
    lt = sum(1 for t in treat for c in ctrl if t < c)
    cd = (gt - lt) / (m * n)

    mt, mc = statistics.mean(treat), statistics.mean(ctrl)
    vt = statistics.variance(treat) if m > 1 else 0.0
    vc = statistics.variance(ctrl) if n > 1 else 0.0
    se = math.sqrt(vt / m + vc / n)
    w_diff = mt - mc
    if se > 0:
        num = (vt / m + vc / n) ** 2
        den = ((vt / m) ** 2 / max(m - 1, 1)) + ((vc / n) ** 2 / max(n - 1, 1))
        df = num / den if den > 0 else max(m + n - 2, 1)
        crit = student_t_ppf_95(df)
        w_lo, w_hi = w_diff - crit * se, w_diff + crit * se
    else:
        w_lo = w_hi = w_diff

    def verd(lo: float, hi: float) -> str:
        if lo >= delta_min:
            return "ACCEPT"
        if hi < delta_min:
            return "REJECT"
        return "INCONCLUSIVE"

    return {
        "n_treat": m,
        "n_ctrl": n,
        "treat_med": statistics.median(treat),
        "ctrl_med": statistics.median(ctrl),
        "treat_mean": mt,
        "ctrl_mean": mc,
        "hl": hl,
        "hl_ci90": [hl_lo, hl_hi],
        "welch_diff": w_diff,
        "welch_ci90": [w_lo, w_hi],
        "cliffs_delta": cd,
        "mwu_p": mwu_p,
        "verdict_hl": verd(hl_lo, hl_hi),
        "verdict_welch": verd(w_lo, w_hi),
    }


def main() -> None:
    manifest = json.loads((Path(__file__).parent / "manifest.json").read_text())
    q2w22r2_ids = {r["run_id"] for r in manifest["runs"]}

    ra_125 = get_json("/api/v1/theories/TH-125/rule-advice")
    out: dict[str, Any] = {
        "wave": "Q2W22R2",
        "theory_id": "TH-125",
        "current_status": ra_125.get("current_status") or ra_125.get("status"),
        "implied_status": ra_125.get("implied_status"),
        "rule_advice_cells": ra_125.get("cells", []),
        "benchmarks": {},
    }

    print(f"TH-125 current_status={out['current_status']} implied_status={out['implied_status']}\n")

    for bench, cfg in BENCHMARKS.items():
        dmin = cfg["delta_min"]
        sc = post_json(
            f"/api/v1/benchmarks/{bench}/score",
            {"scorer_id": cfg["scorer"], "model": MODEL},
        )
        by_arm: dict[str, list[dict[str, Any]]] = {}
        for p in sc.get("points", []):
            arm = p.get("theory_id") or p.get("arm") or "CONTROL"
            if arm in ARMS and p.get("score") is not None:
                by_arm.setdefault(arm, []).append(p)

        th125_rows = by_arm.get("TH-125", [])
        ctrl_all = by_arm.get("CONTROL", [])
        ctrl_concurrent = [p for p in ctrl_all if p["run_id"] in q2w22r2_ids]
        th125_vals = [float(p["score"]) for p in th125_rows]
        th125_toks = [float(p["tokens"]) for p in th125_rows if p.get("tokens")]

        b_rec: dict[str, Any] = {
            "delta_min": dmin,
            "th125_run_ids": [p["run_id"] for p in th125_rows],
            "th125_scores": th125_vals,
            "th125_med_tok": statistics.median(th125_toks) if th125_toks else None,
            "contrasts": {},
        }
        print(f"=== {bench} (jeffreys_net_bits, delta_min={dmin} bits) ===")
        print(f"  TH-125 (n={len(th125_vals)}): med={statistics.median(th125_vals):+.2f}, mean={statistics.mean(th125_vals):+.2f}, scores={[round(v,2) for v in th125_vals]}, med_tok={statistics.median(th125_toks):.0f}")

        for label, ref_rows in [
            ("vs_CONTROL_all", ctrl_all),
            ("vs_CONTROL_concurrent", ctrl_concurrent),
            ("vs_TH-123", by_arm.get("TH-123", [])),
            ("vs_TH-116", by_arm.get("TH-116", [])),
            ("vs_TH-065", by_arm.get("TH-065", [])),
        ]:
            if not ref_rows:
                continue
            ref_vals = [float(p["score"]) for p in ref_rows]
            ref_toks = [float(p["tokens"]) for p in ref_rows if p.get("tokens")]
            c = contrast(th125_vals, ref_vals, dmin)
            c["tok_ratio"] = (statistics.median(th125_toks) / statistics.median(ref_toks)) if (th125_toks and ref_toks) else None
            b_rec["contrasts"][label] = c
            tr = f"{c['tok_ratio']:.2f}x" if c["tok_ratio"] is not None else "n/a"
            print(
                f"  {label:<22} (n={c['n_treat']}v{c['n_ctrl']}): "
                f"ref_med={c['ctrl_med']:+.2f} | HL={c['hl']:+.2f} [{c['hl_ci90'][0]:+.2f},{c['hl_ci90'][1]:+.2f}] ({c['verdict_hl']}) | "
                f"W={c['welch_diff']:+.2f} [{c['welch_ci90'][0]:+.2f},{c['welch_ci90'][1]:+.2f}] ({c['verdict_welch']}) | "
                f"p={c['mwu_p']:.3f} d={c['cliffs_delta']:+.2f} tok={tr}"
            )
        out["benchmarks"][bench] = b_rec
        print()

    out_path = Path(__file__).parent / "analysis_q2w22r2.json"
    out_path.write_text(json.dumps(out, indent=2) + "\n")
    print(f"Saved {out_path}")


if __name__ == "__main__":
    main()
