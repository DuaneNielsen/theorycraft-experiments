#!/usr/bin/env python3
"""Wave 19 Statistical Analysis for TH-123 (Cross-Family RepoAudit: Sonnet 5.5 auditing Hydrogen Stage 1)."""
from __future__ import annotations

import itertools
import json
import math
import statistics
import urllib.request

import os

# The live ledger moved to ledger-host; devhost :4190 is retired (MGR, 2026-12-11). Reads need no token.
LEDGER = os.environ.get("EMCP_LEDGER_URL", "https://theorycraft.gigamind.io").rstrip("/")
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from emcp_ledger_client import LedgerClient, run_field  # noqa: E402

# Each arm's runs as of the write-up (RESULTS.md, 2026-12-07). The script is pinned to this cohort so later waves that run
# the same arms (CONTROL and TH-123 again in waves 22-24) cannot change its numbers (MGR, 2026-12-11).
COHORT = {
    "CONTROL": lambda wave: wave == "wave8",
    "TH-123": lambda wave: wave.startswith("wave19"),
    "TH-106": lambda wave: wave in ("wave15", "wave16"),
    "TH-121": lambda wave: wave.startswith("wave18-"),
}


def _betacf(a: float, b: float, x: float) -> float:
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1)
    d = 1.0 / d
    h = d
    for m in range(1, 300):
        aa = m * (b - m) * x / ((a - 1 + 2 * m) * (a + 2 * m))
        d = 1.0 / (1.0 + aa * d)
        c = 1.0 + aa / c
        h *= d * c
        aa = -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 1 + 2 * m))
        d = 1.0 / (1.0 + aa * d)
        c = 1.0 + aa / c
        h *= d * c
        if abs(d * c - 1.0) < 1e-15:
            break
    return h


def _ibeta(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1) / (a + b + 2):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def t_crit(df: float) -> float:
    """The exact one-sided 95% Student t quantile at a fractional Welch df (two-sided CI90), by bisection on the CDF.
    It replaces a table rounded to whole df that had no entries for df 21-24 and stopped at 25."""
    lo, hi = 0.0, 100.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if 1.0 - 0.5 * _ibeta(df / 2, 0.5, df / (df + mid * mid)) < 0.95:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def cliffs_delta(x: list[float], y: list[float]) -> float:
    gt = sum(1 for a in x for b in y if a > b)
    lt = sum(1 for a in x for b in y if a < b)
    return (gt - lt) / (len(x) * len(y))


def mwu_exact_p(x: list[float], y: list[float]) -> tuple[float, float]:
    nx, ny = len(x), len(y)
    u = sum(1.0 if a > b else (0.5 if a == b else 0.0) for a in x for b in y)
    if math.comb(nx + ny, nx) <= 60000:
        pooled = sorted(x + y)
        n = nx + ny
        val_to_r: dict[float, float] = {}
        ranks: list[float] = []
        i = 0
        while i < n:
            j = i
            while j < n and pooled[j] == pooled[i]:
                j += 1
            mid = (i + 1 + j) / 2.0
            val_to_r[pooled[i]] = mid
            ranks.extend([mid] * (j - i))
            i = j
        obs_r = sum(val_to_r[a] for a in x)
        mean_r = nx * (n + 1) / 2.0
        obs_dev = abs(obs_r - mean_r) - 1e-12
        total = ge = 0
        for comb in itertools.combinations(ranks, nx):
            total += 1
            if abs(sum(comb) - mean_r) >= obs_dev:
                ge += 1
        return u, ge / total
    mu = nx * ny / 2.0
    sd = math.sqrt(nx * ny * (nx + ny + 1) / 12.0)
    z = (abs(u - mu) - 0.5) / sd if sd > 0 else 0.0
    return u, math.erfc(z / math.sqrt(2.0))


def welch_ci90(x: list[float], y: list[float]) -> tuple[float, tuple[float, float]]:
    mx, my = statistics.mean(x), statistics.mean(y)
    vx, vy = statistics.variance(x), statistics.variance(y)
    nx, ny = len(x), len(y)
    diff = mx - my
    se = math.sqrt(vx / nx + vy / ny)
    if se == 0:
        return diff, (diff, diff)
    df = (vx / nx + vy / ny) ** 2 / ((vx / nx) ** 2 / (nx - 1) + (vy / ny) ** 2 / (ny - 1))
    tc = t_crit(df)
    return diff, (diff - tc * se, diff + tc * se)


def get_runs(bm: str, arm: str) -> list[dict]:
    # Every page with every field (Theorycraft #11307 pages GET /api/v1/runs and drops tokens and evidence_path by default).
    runs = LedgerClient(LEDGER).list_runs(benchmark_id=bm)
    out = []
    for r in runs:
        if run_field(r, "status") != "ok":
            continue
        if run_field(r, "model") != "gemini-4-hydrogen-medium":
            continue
        if run_field(r, "arm") != arm:
            continue
        if not COHORT[arm](str(run_field(r, "wave") or "")):
            continue
        rid = r["run_id"]
        od = json.loads(urllib.request.urlopen(f"{LEDGER}/api/v1/runs/{rid}/outcomes").read())
        outs = od.get("outcomes", od) if isinstance(od, dict) else od
        val = sum(1 for o in outs if o["status"] == "passed") / len(outs)
        out.append({"run_id": rid, "score": val, "tokens": int(run_field(r, "tokens") or 0), "evidence_path": run_field(r, "evidence_path")})
    return out


def main() -> None:
    for bm in ("scb-dag_execution", "scb-file_backup"):
        ctrl = get_runs(bm, "CONTROL")
        th123 = get_runs(bm, "TH-123")
        th106 = get_runs(bm, "TH-106")
        th121_v2 = get_runs(bm, "TH-121")
        xc = [r["score"] for r in ctrl]
        xt = [r["score"] for r in th123]
        diff, (lo, hi) = welch_ci90(xt, xc)
        _, p = mwu_exact_p(xt, xc)
        cd = cliffs_delta(xt, xc)
        archived = sum(1 for r in th123 if r.get("evidence_path"))
        print(f"=== {bm} ===")
        print(f"  CONTROL (N={len(xc)}): med={statistics.median(xc):.4f} mean={statistics.mean(xc):.4f}")
        print(f"  TH-123 (N={len(xt)}, archived={archived}/{len(xt)}): vals={[round(v,4) for v in sorted(xt)]}")
        print(f"    vs CONTROL: med={statistics.median(xt):.4f} mean={statistics.mean(xt):.4f} delta={diff:+.4f} CI90=[{lo:+.4f}, {hi:+.4f}] MW-U p={p:.4f} Cliff d={cd:+.3f}")
        if th106:
            x106 = [r["score"] for r in th106]
            d106, (l106, h106) = welch_ci90(xt, x106)
            _, p106 = mwu_exact_p(xt, x106)
            print(f"    vs TH-106 (N={len(x106)}, mean={statistics.mean(x106):.4f}): delta={d106:+.4f} CI90=[{l106:+.4f}, {h106:+.4f}] MW-U p={p106:.4f} Cliff d={cliffs_delta(xt, x106):+.3f}")
        if th121_v2:
            xv2 = [r["score"] for r in th121_v2]
            dv2, (lv2, hv2) = welch_ci90(xt, xv2)
            _, pv2 = mwu_exact_p(xt, xv2)
            print(f"    vs TH-121 v2 (N={len(xv2)}, mean={statistics.mean(xv2):.4f}): delta={dv2:+.4f} CI90=[{lv2:+.4f}, {hv2:+.4f}] MW-U p={pv2:.4f} Cliff d={cliffs_delta(xt, xv2):+.3f}")

    advice = json.loads(urllib.request.urlopen(f"{LEDGER}/api/v1/theories/TH-123/rule-advice").read())
    print("\n=== Theorycraft rule-advice (TH-123) ===")
    print(json.dumps(advice, indent=2))


if __name__ == "__main__":
    main()
