#!/usr/bin/env python3
"""Wave 20 (smt-uflra) statistical analysis: CONTROL vs TH-106 vs TH-116 BoN-2.

Pulls all smt-uflra runs and outcomes from Theorycraft (:4190), reads unsound
verdict counts from archived score.json files where present, and computes:
  - Per-arm summary (ok-only and intent-to-treat including timeouts as 0.0)
  - Exact two-sided Mann-Whitney U p-value, Cliff's delta
  - Welch's t-test 90% CI and Hedges' g
  - Unsound verdict comparison and Stage-1 timeout rescue rate
  - Theorycraft /rule-advice snapshot for TH-106 and TH-116
"""
from __future__ import annotations

import itertools
import json
import math
import statistics
import urllib.request
from pathlib import Path
from typing import Any

import os

# The live ledger moved to ledger-host; devhost :4190 is retired (MGR, 2026-12-11). Reads need no token.
LEDGER_URL = os.environ.get("EMCP_LEDGER_URL", "https://theorycraft.gigamind.io").rstrip("/")
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from emcp_ledger_client import LedgerClient, run_field  # noqa: E402

DELTA_MIN = 0.02

# Two-sided t_{0.95, df} critical values (90% CI)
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
    lo = int(math.floor(df))
    hi = int(math.ceil(df))
    if lo == hi:
        return T90_CRIT[lo]
    frac = df - lo
    return T90_CRIT[lo] * (1.0 - frac) + T90_CRIT[hi] * frac


def fetch_json(path: str) -> Any:
    with urllib.request.urlopen(f"{LEDGER_URL}{path}") as r:
        return json.loads(r.read())


def exact_mwu(x: list[float], y: list[float]) -> tuple[float, float, float]:
    """Exact two-sided Mann-Whitney U p-value (handles ties via average ranks) + Cliff's delta."""
    nx, ny = len(x), len(y)
    if nx == 0 or ny == 0:
        return 0.0, 1.0, 0.0
    # Cliff's delta & U
    gt = sum(1 for a in x for b in y if a > b)
    lt = sum(1 for a in x for b in y if a < b)
    eq = sum(1 for a in x for b in y if a == b)
    u_obs = gt + 0.5 * eq
    cliff = (gt - lt) / (nx * ny)

    # Exact permutation on average ranks (fine for nx + ny <= 16)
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
        "df": df,
        "hedges_g": g,
    }


def load_runs() -> list[dict[str, Any]]:
    # Every page with every field (Theorycraft #11307); a field the ledger leaves out fails loudly.
    runs = LedgerClient(LEDGER_URL).list_runs(benchmark_id="smt-uflra")
    rows = []
    for run in sorted(runs, key=lambda x: (run_field(x, "arm") or "", x["run_id"])):
        rid = run["run_id"]
        od = fetch_json(f"/api/v1/runs/{rid}/outcomes")
        outs = od.get("outcomes", od) if isinstance(od, dict) else od
        total = len(outs)
        passed = sum(1 for o in outs if o.get("status") == "passed")
        rate = (passed / total) if total > 0 else 0.0

        unsound = None
        ev = run_field(run, "evidence_path")
        if ev:
            for fname in ("run_summary.json", "official_score.json"):
                sp = Path(ev) / fname
                if sp.exists():
                    try:
                        sc = json.loads(sp.read_text())
                        val = sc.get("unsound")
                        if val is None and isinstance(sc.get("heldout"), dict):
                            val = sc["heldout"].get("unsound")
                        if val is not None:
                            unsound = int(val)
                            break
                    except Exception:
                        pass
        rows.append({
            "run_id": rid,
            "arm": run_field(run, "arm"),
            "status": run_field(run, "status"),
            "wave": run_field(run, "wave"),
            "model": run_field(run, "model"),
            "passed": passed,
            "total": total,
            "rate": rate,
            "unsound": unsound,
            "tokens": run_field(run, "tokens") or 0,
            "wall_s": run_field(run, "agent_time_s") or 0.0,
            "evidence_path": ev,
            "evidence_exists": bool(ev and Path(ev).exists()),
        })
    return rows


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
    rows = load_runs()
    arms = ["CONTROL", "TH-106", "TH-116"]
    print("=== Wave 20 smt-uflra Per-Run Table ===")
    for r in rows:
        u_str = f"{r['unsound']:2d}" if r["unsound"] is not None else "n/a"
        print(
            f"{r['arm']:8s} | {r['run_id']:30s} | {r['status']:7s} | "
            f"{r['passed']:3d}/{r['total']:3d} ({r['rate']*100:6.2f}%) | "
            f"unsound={u_str} | tok={r['tokens']:7d} | wall={r['wall_s']:7.1f}s | ev={r['evidence_exists']}"
        )

    print("\n=== Arm Summaries ===")
    summary: dict[str, Any] = {}
    for arm in arms:
        all_r = [r for r in rows if r["arm"] == arm]
        ok_r = [r for r in all_r if r["status"] == "ok"]
        ok_scores = [r["rate"] for r in ok_r]
        itt_scores = [r["rate"] if r["status"] == "ok" else 0.0 for r in all_r]
        unsounds = [r["unsound"] for r in ok_r if r["unsound"] is not None]
        toks = [r["tokens"] for r in ok_r]
        walls = [r["wall_s"] for r in ok_r]
        summary[arm] = {
            "n_total": len(all_r),
            "n_ok": len(ok_r),
            "n_timeout": len(all_r) - len(ok_r),
            "completion_rate": len(ok_r) / len(all_r) if all_r else 0.0,
            "ok_scores": sorted(ok_scores),
            "ok_median": statistics.median(ok_scores),
            "ok_mean": statistics.mean(ok_scores),
            "ok_sd": statistics.stdev(ok_scores) if len(ok_scores) > 1 else 0.0,
            "itt_median": statistics.median(itt_scores),
            "itt_mean": statistics.mean(itt_scores),
            "unsound_values": sorted(unsounds),
            "unsound_median": statistics.median(unsounds) if unsounds else None,
            "unsound_mean": statistics.mean(unsounds) if unsounds else None,
            "mean_tokens_ok": statistics.mean(toks),
            "mean_wall_ok": statistics.mean(walls),
        }
        s = summary[arm]
        print(
            f"{arm:8s}: {s['n_ok']}/{s['n_total']} ok ({s['completion_rate']*100:.1f}%) | "
            f"ok med={s['ok_median']*100:.2f}% mean={s['ok_mean']*100:.2f}% sd={s['ok_sd']*100:.2f}% | "
            f"ITT mean={s['itt_mean']*100:.2f}% | unsound med={s['unsound_median']} mean={s['unsound_mean']} | "
            f"tok={s['mean_tokens_ok']/1e3:.1f}k wall={s['mean_wall_ok']:.0f}s"
        )

    ctrl_ok = [r["rate"] for r in rows if r["arm"] == "CONTROL" and r["status"] == "ok"]
    t106_ok = [r["rate"] for r in rows if r["arm"] == "TH-106" and r["status"] == "ok"]
    t116_ok = [r["rate"] for r in rows if r["arm"] == "TH-116" and r["status"] == "ok"]

    ctrl_itt = [r["rate"] if r["status"] == "ok" else 0.0 for r in rows if r["arm"] == "CONTROL"]
    t106_itt = [r["rate"] if r["status"] == "ok" else 0.0 for r in rows if r["arm"] == "TH-106"]
    t116_itt = [r["rate"] if r["status"] == "ok" else 0.0 for r in rows if r["arm"] == "TH-116"]

    comps = [
        compare("TH-106 vs CONTROL (ok)", t106_ok, ctrl_ok),
        compare("TH-116 vs CONTROL (ok)", t116_ok, ctrl_ok),
        compare("TH-106 vs TH-116 (ok)", t106_ok, t116_ok),
        compare("TH-106 vs CONTROL (ITT)", t106_itt, ctrl_itt),
        compare("TH-116 vs CONTROL (ITT)", t116_itt, ctrl_itt),
        compare("TH-106 vs TH-116 (ITT)", t106_itt, t116_itt),
    ]
    print("\n=== Pairwise Comparisons ===")
    for c in comps:
        print(
            f"{c['name']:26s} | d_mean={c['delta_mean']*100:+6.2f}pp d_med={c['delta_med']*100:+6.2f}pp | "
            f"CI90=[{c['ci90'][0]*100:+6.2f}, {c['ci90'][1]*100:+6.2f}]pp | "
            f"g={c['hedges_g']:+5.2f} | MW-U p={c['mwu_p']:.4f} | Cliff={c['cliffs_delta']:+5.2f} | {c['verdict']}"
        )

    out_path = Path(__file__).parent / "analysis_w20_summary.json"
    out_path.write_text(json.dumps({
        "runs": rows,
        "arms": summary,
        "comparisons": comps,
    }, indent=2) + "\n")
    print(f"\nWrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
