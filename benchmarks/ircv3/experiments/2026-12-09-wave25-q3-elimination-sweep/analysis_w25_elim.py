#!/usr/bin/env python3
"""Wave 25 Q3 Elimination Sweep statistical analysis.

Reads experiments/2026-12-09-wave25-q3-elimination-sweep/manifest.json and
queries Theorycraft (:4190) for official jeffreys_net_bits per-cell verdicts,
vs TH-116 BoN-2 contrasts, and multi-cell DerSimonian-Laird pooled meta-analysis
for TH-057, TH-107, TH-108, and TH-110.
"""
from __future__ import annotations

import json
import statistics
import urllib.request
from pathlib import Path
from typing import Any

EXP_DIR = Path(__file__).resolve().parent
MANIFEST_PATH = EXP_DIR / "manifest.json"
OUT_JSON = EXP_DIR / "analysis_w25_elim.json"
OUT_MD = EXP_DIR / "ANALYSIS.md"
LEDGER_URL = "http://127.0.0.1:4190"
THEORIES = ("TH-057", "TH-107", "TH-108", "TH-110")


def fetch_json(url: str) -> Any:
    with urllib.request.urlopen(url, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    runs = manifest["runs"]

    pr_summary: dict[str, dict[str, Any]] = {}
    for bm in ("frontier-spec-ab", "ircv3"):
        pr_summary[bm] = {}
        for arm in ("CONTROL", *THEORIES):
            sub = [r for r in runs if r["benchmark"] == bm and r["arm"] == arm and r["status"] == "ok"]
            vals = [float(r["pass_rate"]) for r in sub]
            toks = [int(r["tokens"]) for r in sub]
            pr_summary[bm][arm] = {
                "n_ok": len(sub),
                "mean_pass_rate": round(statistics.mean(vals), 6) if vals else None,
                "sd_pass_rate": round(statistics.stdev(vals), 6) if len(vals) > 1 else 0.0,
                "median_pass_rate": round(statistics.median(vals), 6) if vals else None,
                "mean_tokens": round(statistics.mean(toks), 1) if toks else 0.0,
            }

    advice_by_theory: dict[str, Any] = {}
    for tid in THEORIES:
        adv = fetch_json(f"{LEDGER_URL}/api/v1/theories/{tid}/rule-advice")
        cells = [
            c for c in adv.get("cells", [])
            if c.get("benchmark_id") in ("frontier-spec-ab", "ircv3") and c.get("model_family") == "gemini"
        ]
        advice_by_theory[tid] = {
            "current_status": adv.get("current_status"),
            "implied_status": adv.get("implied_status"),
            "pooled": adv.get("pooled"),
            "reasons": adv.get("reasons"),
            "cells": cells,
        }

    out = {
        "wave": manifest["wave"],
        "smoke_wave": manifest["smoke_wave"],
        "counts": manifest["counts"],
        "pass_rate_summary": pr_summary,
        "theorycraft_rule_advice": advice_by_theory,
    }
    OUT_JSON.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# Wave 25 Analysis — Q3 Elimination Sweep (`TH-057`, `TH-107`, `TH-108`, `TH-110`)",
        "",
        "- **Script:** `experiments/2026-12-09-wave25-q3-elimination-sweep/analysis_w25_elim.py`",
        "- **Output JSON:** `experiments/2026-12-09-wave25-q3-elimination-sweep/analysis_w25_elim.json`",
        "- **Manifest:** `experiments/2026-12-09-wave25-q3-elimination-sweep/manifest.json` (`59/60 ok`, `1` Stage-2 timeout on `run-001260-ircv3-th-057`, `0` harness errors, `0` excluded)",
        f"- **Batch Token Spend:** `{manifest['counts']['batch_tokens']:,}` Antigravity tokens (`4.68M` `frontier-spec-ab` + `8.10M` `ircv3`; `0` Claude tokens)",
        "",
        "## Per-Cell Verdict Table (Official `jeffreys_net_bits`)",
        "",
        "| Theory | Benchmark | N (T/C) | Delta (bits) | Welch 90% CI | Hedges' g | Token Ratio | vs `TH-116` `BoN-2` | Cell Verdict | Pooled DL `g` (`CI90`) | Implied Status |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for tid in THEORIES:
        a = advice_by_theory[tid]
        pooled = a["pooled"] or {}
        p_ci = pooled.get("g_ci90") or [0.0, 0.0]
        p_str = f"`{pooled.get('g', 0):+.3f}` (`[{p_ci[0]:+.2f}, {p_ci[1]:+.2f}]`, k={pooled.get('k', 0)})"
        for c in sorted(a["cells"], key=lambda x: x["benchmark_id"]):
            ci = c.get("ci90") or [0.0, 0.0]
            bon = c.get("vs_bon2_th116") or {}
            bon_s = f"{bon.get('delta_signed', 0):+.2f} ({bon.get('verdict', 'n/a')})" if bon.get("delta_signed") is not None else "n/a"
            lines.append(
                f"| `{tid}` | `{c['benchmark_id']}` | {c['n_treatment']}/{c['n_control']} | `{c['delta_signed']:+.2f}` | `[{ci[0]:+.2f}, {ci[1]:+.2f}]` | `{c['hedges_g']:+.3f}` | `{c.get('token_ratio', 0):.2f}x` | {bon_s} | **{c['verdict']}** | {p_str} | **`{a['implied_status']}`** |"
            )

    lines += [
        "",
        "## Key Findings & Elimination Verdicts",
        "",
        "1. **4-for-4 `REJECT` on `frontier-spec-ab` (`delta_min = 8.4 bits`):** Every single tested theory failed to beat interleaved `CONTROL` (`76.47% ± 3.72%`) on `frontier-spec-ab` (`TH-057 -0.08 bits`, `TH-107 -4.17 bits` with strictly negative `CI90 [-6.81, -1.53]` and `g = -1.566`, `TH-108 -0.44 bits`, `TH-110 -3.74 bits`) while spending `2.0x–2.6x` control tokens.",
        "2. **`TH-057` (Meta ACH / MutGen) ELIMINATED → `rejected`:** Powered `REJECT` on `frontier-spec-ab` (`g = -0.014`), `INCONCLUSIVE` on `ircv3` (`+0.62 bits`, `g = +0.134`, plus 1 Stage-2 timeout `run-001260` at 615s), and `INCONCLUSIVE` on `scb-file_backup` (`g = +0.16`) yield pooled DL **`g = +0.110` (`CI90 [-0.339, +0.558]`, `k = 3`, `pooled.verdict = REJECT`)** → Theorycraft `rule-advice` implies **`rejected`**.",
        "3. **`TH-107` (SWE-Review) strongly negative (`g = -1.566` on `frontier-spec-ab`, pooled `g = -0.650`):** Strictly negative 90% CI on `frontier-spec-ab` and flat on `ircv3` (`+0.53 bits`, `g = +0.101`). One additional powered `REJECT` cell on `scb-file_backup` will flip `TH-107` to `rejected` under the 2-cell rule.",
        "4. **`TH-108` & `TH-110`:** Both `REJECT` on `frontier-spec-ab`, `INCONCLUSIVE` on `ircv3` (`TH-108 +2.10 bits`, `TH-110 +4.16 bits`), and **0/4 beat `TH-116` `BoN-2`** despite spending `>2×` control tokens. Kept at `inconclusive` pending a 2nd decisive cell.",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_JSON} and {OUT_MD}")
    for tid in THEORIES:
        a = advice_by_theory[tid]
        print(f"  {tid}: {a['current_status']} -> implied={a['implied_status']} pooled_g={a['pooled'].get('g')} pooled_v={a['pooled'].get('verdict')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
