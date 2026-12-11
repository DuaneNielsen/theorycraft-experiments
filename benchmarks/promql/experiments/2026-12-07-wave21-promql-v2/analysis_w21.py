#!/usr/bin/env python3
"""Wave 21 (promql v2) statistical analysis and 24-query ceiling diagnosis."""
from __future__ import annotations

import itertools
import json
import math
import statistics
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

import os

# The live ledger moved to ledger-host; devhost :4190 is retired (MGR, 2026-12-11). Reads need no token.
LEDGER_URL = os.environ.get("EMCP_LEDGER_URL", "https://theorycraft.gigamind.io").rstrip("/")
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from emcp_ledger_client import LedgerClient, run_field  # noqa: E402

DELTA_MIN = 0.01

T90_CRIT = {
    1: 6.3138, 2: 2.9200, 3: 2.3534, 4: 2.1318, 5: 2.0150,
    6: 1.9432, 7: 1.8946, 8: 1.8595, 9: 1.8331, 10: 1.8125,
    11: 1.7959, 12: 1.7823, 13: 1.7709, 14: 1.7613, 15: 1.7531,
    16: 1.7459, 17: 1.7396, 18: 1.7341, 19: 1.7291, 20: 1.7247,
}


def t90_crit(df: float) -> float:
    if df <= 1.0:
        return T90_CRIT[1]
    if df >= 20.0:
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
    if nx == 0 or ny == 0:
        return 0.0, 1.0, 0.0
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


def welch_ci90_and_g(treat: list[float], ctrl: list[float]) -> dict[str, Any]:
    nt, nc = len(treat), len(ctrl)
    mt, mc = statistics.mean(treat), statistics.mean(ctrl)
    vt = statistics.variance(treat) if nt > 1 else 0.0
    vc = statistics.variance(ctrl) if nc > 1 else 0.0
    diff = mt - mc
    se = math.sqrt(vt / nt + vc / nc) if (nt > 0 and nc > 0) else 0.0
    if se > 0 and vt + vc > 0:
        num = (vt / nt + vc / nc) ** 2
        den = ((vt / nt) ** 2 / max(nt - 1, 1)) + ((vc / nc) ** 2 / max(nc - 1, 1))
        df = num / den
        tcrit = t90_crit(df)
        ci90 = [diff - tcrit * se, diff + tcrit * se]
    else:
        df = float(nt + nc - 2)
        ci90 = [diff, diff]

    sp = math.sqrt(((nt - 1) * vt + (nc - 1) * vc) / max(nt + nc - 2, 1))
    j = 1.0 - 3.0 / (4.0 * (nt + nc - 2) - 1.0) if (nt + nc) > 2 else 1.0
    g = (diff / sp) * j if sp > 0 else 0.0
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
    }


def compare(name: str, treat: list[float], ctrl: list[float]) -> dict[str, Any]:
    w = welch_ci90_and_g(treat, ctrl)
    u, p, cliff = exact_mwu(treat, ctrl)
    verdict = "INCONCLUSIVE"
    if w["ci90"][0] >= DELTA_MIN:
        verdict = "ACCEPT"
    elif w["ci90"][1] < 0.0:
        verdict = "SIGNIFICANT_HARM"
    elif w["ci90"][1] < DELTA_MIN:
        verdict = "REJECT"
    return {**w, "name": name, "mwu_u": u, "mwu_p": p, "cliffs_delta": cliff, "verdict": verdict}


def main() -> int:
    # Every page with every field (Theorycraft #11307); a field the ledger leaves out fails loudly.
    runs = LedgerClient(LEDGER_URL).list_runs(benchmark_id="promql")
    rows = []
    fail_counts: Counter[tuple[str, str]] = Counter()
    w21_run_count = 0

    for run in sorted(runs, key=lambda x: (run_field(x, "arm") or "", x["run_id"])):
        if run_field(run, "benchmark_rev") != "v2":
            continue
        arm = run_field(run, "arm")
        if arm not in ("CONTROL", "TH-106", "TH-077", "TH-116"):
            continue
        rid = run["run_id"]
        od = fetch_json(f"/api/v1/runs/{rid}/outcomes")
        outs = od.get("outcomes", od) if isinstance(od, dict) else od
        total = len(outs)
        passed = sum(1 for o in outs if o.get("status") == "passed")
        rate = (passed / total) if total > 0 else 0.0
        is_w21 = str(run_field(run, "wave") or "").startswith("wave21")
        if is_w21:
            w21_run_count += 1
            for o in outs:
                if o.get("status") != "passed":
                    fail_counts[(o.get("category") or "Other", o.get("item_id") or "")] += 1
        ev = run_field(run, "evidence_path")
        rows.append({
            "run_id": rid,
            "arm": arm,
            "status": run_field(run, "status"),
            "wave": run_field(run, "wave"),
            "is_w21": is_w21,
            "passed": passed,
            "total": total,
            "rate": rate,
            "tokens": run_field(run, "tokens") or 0,
            "wall_s": run_field(run, "agent_time_s") or 0.0,
            "evidence_path": ev,
            "evidence_exists": bool(ev and Path(ev).exists()),
        })

    print("=== Wave 21 promql v2 Per-Run Table ===")
    for r in rows:
        print(
            f"{r['arm']:8s} | {r['run_id']:30s} | {str(r['wave']):16s} | "
            f"{r['passed']:3d}/{r['total']:3d} ({r['rate']*100:6.2f}%) | "
            f"tok={r['tokens']:7d} | wall={r['wall_s']:6.1f}s | ev={r['evidence_exists']}"
        )

    print("\n=== Arm Summaries ===")
    ctrl_w21 = [r["rate"] for r in rows if r["arm"] == "CONTROL" and r["is_w21"]]
    ctrl_all = [r["rate"] for r in rows if r["arm"] == "CONTROL"]
    arm_scores = {
        "CONTROL (W21 interleaved)": ctrl_w21,
        "CONTROL (W12+W21 pooled)": ctrl_all,
        "TH-106": [r["rate"] for r in rows if r["arm"] == "TH-106"],
        "TH-077": [r["rate"] for r in rows if r["arm"] == "TH-077"],
        "TH-116": [r["rate"] for r in rows if r["arm"] == "TH-116"],
    }
    arm_tok = {
        "CONTROL (W21 interleaved)": [r["tokens"] for r in rows if r["arm"] == "CONTROL" and r["is_w21"]],
        "CONTROL (W12+W21 pooled)": [r["tokens"] for r in rows if r["arm"] == "CONTROL"],
        "TH-106": [r["tokens"] for r in rows if r["arm"] == "TH-106"],
        "TH-077": [r["tokens"] for r in rows if r["arm"] == "TH-077"],
        "TH-116": [r["tokens"] for r in rows if r["arm"] == "TH-116"],
    }
    arm_wall = {
        "CONTROL (W21 interleaved)": [r["wall_s"] for r in rows if r["arm"] == "CONTROL" and r["is_w21"]],
        "CONTROL (W12+W21 pooled)": [r["wall_s"] for r in rows if r["arm"] == "CONTROL"],
        "TH-106": [r["wall_s"] for r in rows if r["arm"] == "TH-106"],
        "TH-077": [r["wall_s"] for r in rows if r["arm"] == "TH-077"],
        "TH-116": [r["wall_s"] for r in rows if r["arm"] == "TH-116"],
    }
    for k, vals in arm_scores.items():
        sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
        print(
            f"{k:26s} | n={len(vals)} | med={statistics.median(vals)*100:6.2f}% "
            f"mean={statistics.mean(vals)*100:6.2f}% sd={sd*100:4.2f}% | "
            f"tok={statistics.mean(arm_tok[k])/1e3:6.1f}k wall={statistics.mean(arm_wall[k]):5.0f}s"
        )

    comps = [
        compare("TH-106 vs CTRL (W21)", arm_scores["TH-106"], ctrl_w21),
        compare("TH-077 vs CTRL (W21)", arm_scores["TH-077"], ctrl_w21),
        compare("TH-116 vs CTRL (W21)", arm_scores["TH-116"], ctrl_w21),
        compare("TH-106 vs TH-116", arm_scores["TH-106"], arm_scores["TH-116"]),
        compare("TH-077 vs TH-116", arm_scores["TH-077"], arm_scores["TH-116"]),
        compare("TH-106 vs CTRL (pooled)", arm_scores["TH-106"], ctrl_all),
        compare("TH-077 vs CTRL (pooled)", arm_scores["TH-077"], ctrl_all),
        compare("TH-116 vs CTRL (pooled)", arm_scores["TH-116"], ctrl_all),
    ]
    print("\n=== Pairwise Comparisons (delta_min = 1.00pp) ===")
    for c in comps:
        print(
            f"{c['name']:24s} | d_mean={c['delta_mean']*100:+5.2f}pp d_med={c['delta_med']*100:+5.2f}pp | "
            f"CI90=[{c['ci90'][0]*100:+5.2f}, {c['ci90'][1]*100:+5.2f}]pp | "
            f"g={c['hedges_g']:+5.2f} | MW-U p={c['mwu_p']:.4f} | Cliff={c['cliffs_delta']:+5.2f} | {c['verdict']}"
        )

    universal = [(cat, item, cnt) for (cat, item), cnt in fail_counts.most_common() if cnt == w21_run_count]
    print(f"\n=== Universal Failures ({len(universal)} queries failed in ALL {w21_run_count}/{w21_run_count} Wave 21 runs) ===")
    cat_counts = Counter(cat for cat, _, _ in universal)
    for cat, n in cat_counts.most_common():
        print(f"  {cat}: {n}")

    advice = {}
    print("\n=== Theorycraft /rule-advice ===")
    for tid in ("TH-077", "TH-106", "TH-116"):
        adv = fetch_json(f"/api/v1/theories/{tid}/rule-advice")
        p = adv.get("pooled") or {}
        pcell = [c for c in adv.get("cells", []) if c.get("benchmark_id") == "promql"]
        advice[tid] = {"current": adv.get("current_status"), "implied": adv.get("implied_status"), "pooled": p, "promql_cell": pcell}
        print(f"  {tid}: cur={adv.get('current_status')} implied={adv.get('implied_status')} k={p.get('k')} g={p.get('g')} promql={pcell}")

    out_path = Path(__file__).parent / "analysis_w21_summary.json"
    out_path.write_text(json.dumps({
        "runs": rows,
        "comparisons": comps,
        "universal_failures_count": len(universal),
        "universal_failures_by_category": dict(cat_counts),
        "universal_failures": [{"category": c, "item_id": i} for c, i, _ in universal],
        "rule_advice": advice,
    }, indent=2) + "\n")
    print(f"\nWrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
