#!/usr/bin/env python3
"""Wave 22 (Claude Sonnet 5.5 interleaved-control) statistical analysis.

Reads experiments/2026-12-08-wave22-claude-interleaved/manifest.json (36 runs:
6 clean smoke + 30 batch across scb-file_backup and frontier-spec-ab x
{CONTROL, TH-106, TH-116}), verifies all 36 archive-disk archives, computes:
  - Per-cell pass_rate stats: median, mean +/- SD, Welch CI90, Hedges' g,
    exact permutation MW-U p, Cliff's delta, token & wall ratios
  - DerSimonian-Laird random-effects pooled Hedges' g across both benchmarks
  - Live Theorycraft /rule-advice snapshot (official jeffreys_net_bits scorer)
"""
from __future__ import annotations

import itertools
import json
import math
import statistics
import urllib.request
from pathlib import Path
from typing import Any

LEDGER_URL = "http://127.0.0.1:4190"
DELTA_MIN_RATE = {"scb-file_backup": 0.03, "frontier-spec-ab": 0.05}

T90_CRIT = {
    1: 6.3138, 2: 2.9200, 3: 2.3534, 4: 2.1318, 5: 2.0150,
    6: 1.9432, 7: 1.8946, 8: 1.8595, 9: 1.8331, 10: 1.8125,
    11: 1.7959, 12: 1.7823, 13: 1.7709, 14: 1.7613, 15: 1.7531,
}


def t90_crit(df: float) -> float:
    if df <= 1.0:
        return T90_CRIT[1]
    if df >= 15.0:
        return 1.6449 + 1.5 / df
    lo, hi = int(math.floor(df)), int(math.ceil(df))
    if lo == hi:
        return T90_CRIT[lo]
    frac = df - lo
    return T90_CRIT[lo] * (1.0 - frac) + T90_CRIT[hi] * frac


def fetch_json(path: str) -> Any:
    with urllib.request.urlopen(f"{LEDGER_URL}{path}") as r:
        return json.loads(r.read())


def exact_mwu(x: list[float], y: list[float]) -> tuple[float, float, float]:
    nx, ny = len(x), len(y)
    gt = sum(1 for a in x for b in y if a > b)
    lt = sum(1 for a in x for b in y if a < b)
    eq = sum(1 for a in x for b in y if a == b)
    u_obs = gt + 0.5 * eq
    cliff = (gt - lt) / (nx * ny)

    combined = [(v, i) for i, v in enumerate(x + y)]
    combined.sort(key=lambda t: t[0])
    ranks = [0.0] * (nx + ny)
    i = 0
    while i < len(combined):
        j = i
        while j + 1 < len(combined) and combined[j + 1][0] == combined[i][0]:
            j += 1
        avg_r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[combined[k][1]] = avg_r
        i = j + 1

    r_obs = sum(ranks[:nx])
    mean_r = nx * (nx + ny + 1) / 2.0
    dev_obs = abs(r_obs - mean_r) - 1e-12
    total = 0
    extreme = 0
    for comb in itertools.combinations(ranks, nx):
        total += 1
        if abs(sum(comb) - mean_r) >= dev_obs:
            extreme += 1
    return u_obs, extreme / total, cliff


def welch_and_g(treat: list[float], ctrl: list[float]) -> dict[str, Any]:
    nt, nc = len(treat), len(ctrl)
    mt, mc = statistics.mean(treat), statistics.mean(ctrl)
    vt = statistics.variance(treat) if nt > 1 else 0.0
    vc = statistics.variance(ctrl) if nc > 1 else 0.0
    diff = mt - mc
    se = math.sqrt(vt / nt + vc / nc)
    if se > 0 and vt + vc > 0:
        num = (vt / nt + vc / nc) ** 2
        den = ((vt / nt) ** 2 / max(nt - 1, 1)) + ((vc / nc) ** 2 / max(nc - 1, 1))
        df = num / den
        tcrit = t90_crit(df)
        ci90 = [diff - tcrit * se, diff + tcrit * se]
    else:
        ci90 = [diff, diff]
    sp = math.sqrt(((nt - 1) * vt + (nc - 1) * vc) / max(nt + nc - 2, 1))
    j = 1.0 - 3.0 / (4.0 * (nt + nc - 2) - 1.0)
    g = (diff / sp) * j if sp > 0 else 0.0
    var_g = ((nt + nc) / (nt * nc) + (g ** 2) / (2.0 * (nt + nc))) * (j ** 2)
    return {
        "n_treat": nt,
        "n_ctrl": nc,
        "mean_treat": mt,
        "mean_ctrl": mc,
        "med_treat": statistics.median(treat),
        "med_ctrl": statistics.median(ctrl),
        "delta_mean": diff,
        "delta_med": statistics.median(treat) - statistics.median(ctrl),
        "ci90": ci90,
        "hedges_g": g,
        "var_g": var_g,
    }


def dl_pool(studies: list[tuple[float, float]]) -> dict[str, Any]:
    """DerSimonian-Laird random-effects meta-analysis on (g, var_g) pairs."""
    ws = [1.0 / v for _, v in studies]
    g_fe = sum(w * g for (g, _), w in zip(studies, ws)) / sum(ws)
    q = sum(w * ((g - g_fe) ** 2) for (g, _), w in zip(studies, ws))
    c = sum(ws) - sum(w * w for w in ws) / sum(ws)
    tau2 = max(0.0, (q - (len(studies) - 1)) / c) if c > 0 else 0.0
    w_re = [1.0 / (v + tau2) for _, v in studies]
    g_re = sum(w * g for (g, _), w in zip(studies, w_re)) / sum(w_re)
    se_re = math.sqrt(1.0 / sum(w_re))
    return {
        "k": len(studies),
        "g": round(g_re, 4),
        "ci90": [round(g_re - 1.6449 * se_re, 4), round(g_re + 1.6449 * se_re, 4)],
        "tau2": round(tau2, 4),
    }


def classify(ci90: list[float], dmin: float) -> str:
    if ci90[0] >= dmin:
        return "ACCEPT"
    if ci90[1] < 0.0:
        return "SIGNIFICANT_HARM"
    if ci90[1] < dmin:
        return "REJECT"
    return "INCONCLUSIVE"


def main() -> int:
    exp_dir = Path(__file__).resolve().parent
    manifest = json.loads((exp_dir / "manifest.json").read_text())
    all_runs = manifest["smoke_runs"] + manifest["batch_runs"]
    assert len(all_runs) == 36, f"Expected 36 runs, got {len(all_runs)}"

    archived_ok = sum(1 for r in all_runs if Path(r["archive_path"]).exists())
    print(f"Verified archive-disk archives: {archived_ok}/{len(all_runs)}")

    cells: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in all_runs:
        cells.setdefault((r["benchmark"], r["arm"]), []).append(r)

    print("\n=== Wave 22 Interleaved Cell Summaries (pass_rate) ===")
    cell_stats: dict[str, Any] = {}
    for bm in ("scb-file_backup", "frontier-spec-ab"):
        ctrl_tok = statistics.mean(r["tokens"] for r in cells[(bm, "CONTROL")])
        for arm in ("CONTROL", "TH-106", "TH-116"):
            rs = cells[(bm, arm)]
            vals = [float(r["pass_rate"]) for r in rs]
            toks = [int(r["tokens"]) for r in rs]
            sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
            key = f"{bm}|{arm}"
            cell_stats[key] = {
                "n": len(vals),
                "scores": sorted(vals),
                "median": statistics.median(vals),
                "mean": statistics.mean(vals),
                "sd": sd,
                "mean_tokens": statistics.mean(toks),
                "token_ratio": statistics.mean(toks) / ctrl_tok,
            }
            print(
                f"{bm:18s} | {arm:7s} | n={len(vals)} | med={statistics.median(vals)*100:5.2f}% "
                f"mean={statistics.mean(vals)*100:5.2f}% sd={sd*100:4.2f}% | "
                f"tok={statistics.mean(toks)/1e3:6.1f}k ({statistics.mean(toks)/ctrl_tok:.2f}x) | "
                f"vals={[round(v*100,2) for v in sorted(vals)]}"
            )

    print("\n=== Pairwise Interleaved Comparisons (pass_rate) ===")
    comparisons: list[dict[str, Any]] = []
    for bm in ("scb-file_backup", "frontier-spec-ab"):
        dmin = DELTA_MIN_RATE[bm]
        c_vals = [float(r["pass_rate"]) for r in cells[(bm, "CONTROL")]]
        t106_vals = [float(r["pass_rate"]) for r in cells[(bm, "TH-106")]]
        t116_vals = [float(r["pass_rate"]) for r in cells[(bm, "TH-116")]]
        for label, tv, cv in (
            (f"{bm}: TH-106 vs CONTROL", t106_vals, c_vals),
            (f"{bm}: TH-116 vs CONTROL", t116_vals, c_vals),
            (f"{bm}: TH-106 vs TH-116", t106_vals, t116_vals),
        ):
            w = welch_and_g(tv, cv)
            u, p, cliff = exact_mwu(tv, cv)
            v = classify(w["ci90"], dmin)
            row = {**w, "label": label, "benchmark": bm, "delta_min": dmin, "mwu_u": u, "mwu_p": p, "cliffs_delta": cliff, "verdict": v}
            comparisons.append(row)
            print(
                f"{label:36s} | d_mean={w['delta_mean']*100:+5.2f}pp d_med={w['delta_med']*100:+5.2f}pp | "
                f"CI90=[{w['ci90'][0]*100:+5.2f}, {w['ci90'][1]*100:+5.2f}]pp | "
                f"g={w['hedges_g']:+5.2f} | MW-U p={p:.4f} | Cliff={cliff:+5.2f} | {v}"
            )

    pooled_meta = {}
    for arm in ("TH-106", "TH-116"):
        studies = [(c["hedges_g"], c["var_g"]) for c in comparisons if c["label"].endswith(f": {arm} vs CONTROL")]
        pooled_meta[arm] = dl_pool(studies)
    print("\n=== Wave 22 DL Random-Effects Pooled Hedges' g (pass_rate) ===")
    for arm, pm in pooled_meta.items():
        print(f"  {arm} vs CONTROL: k={pm['k']} g={pm['g']:+.4f} CI90={pm['ci90']} tau2={pm['tau2']}")

    print("\n=== Theorycraft /rule-advice (Official jeffreys_net_bits Scorer) ===")
    advice = {}
    for tid in ("TH-106", "TH-116"):
        adv = fetch_json(f"/api/v1/theories/{tid}/rule-advice")
        claude_cells = [c for c in adv.get("cells", []) if c.get("model_family") == "claude" and c.get("benchmark_id") in ("scb-file_backup", "frontier-spec-ab")]
        advice[tid] = {
            "current_status": adv.get("current_status"),
            "implied_status": adv.get("implied_status"),
            "pooled": adv.get("pooled"),
            "claude_cells": claude_cells,
            "reasons": adv.get("reasons"),
        }
        print(f"  {tid}: cur={adv.get('current_status')} implied={adv.get('implied_status')} pooled={adv.get('pooled')}")
        for c in claude_cells:
            print(f"    {c['benchmark_id']}/claude: n_t={c['n_treatment']} n_c={c['n_control']} delta={c.get('delta_signed')} ci90={c.get('ci90')} dmin={c.get('delta_min')} g={c.get('hedges_g')} p={c.get('mann_whitney_p')} verdict={c.get('verdict')} sat={c.get('saturated')}")

    out_path = exp_dir / "analysis_w22_summary.json"
    out_path.write_text(json.dumps({
        "archived_ok": archived_ok,
        "total_runs": len(all_runs),
        "cell_stats": cell_stats,
        "comparisons": comparisons,
        "pooled_meta_pass_rate": pooled_meta,
        "rule_advice_bits": advice,
    }, indent=2) + "\n")
    print(f"\nWrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
