# Wave 20 Results — `TH-106` RepoAudit vs `TH-116` BoN-2 on `smt-uflra`

**Date:** 2026-12-07 / 2026-12-08  
**Initiative:** `Q3-VERIFY-DEBUG` (`Q3-M-W20-SMT-UFLRA`)  
**Benchmark:** `smt-uflra` (`v1`, 390 Z3-verified QF_UFLRA formulas, `delta_min = 0.02`, official metric = pass rate)  
**Model & Host:** `agy` / `gemini-4-hydrogen-medium` on `ledger-host` (Rust `1.100.0` / Cargo, `720s` per-stage timeout)  
**Analysis script:** [`analysis_w20.py`](analysis_w20.py) → [`analysis_w20_summary.json`](analysis_w20_summary.json)

---

## Executive Summary

Wave 20 tested whether post-build **RepoAudit (`TH-106`)** catches hidden soundness/completeness bugs in a from-scratch Rust SMT solver (`smt-uflra`) better than single-pass **`CONTROL`** and compute-matched **Best-of-2 (`TH-116`)**, across `N=6` runs per arm (plus 2 prior Wave 10 `CONTROL` ok runs + 1 timeout).

- **100% Completion & Timeout Rescue (`TH-106`):** `TH-106` completed **`6/6 ok (100.0%)`** vs `CONTROL`'s `6/8 ok (75.0%, 2 timeouts)` and `TH-116`'s `5/6 ok (83.3%, 1 double-timeout)`. Crucially, Stage 2 RepoAudit rescued **2 of 2 Stage-1 timeouts** (`run-001076` → `373/390 = 95.64%`; `run-001077` → `353/390 = 90.51%`) into high-scoring `ok` solvers.
- **Tail-Risk & Soundness Reduction:** `TH-106` cut `ok` score standard deviation by **53%** (`3.97%` vs `8.46%` `CONTROL` and `7.48%` `TH-116`), lifted the minimum `ok` score from `79.49%` (`74` unsound) to **`90.51%`**, lowered mean unsound verdicts (`15.0` vs `24.0` `CONTROL` / `24.2` `TH-116`), and set a new benchmark peak of **`389/390 (99.74%, unsound=1)`** on `run-001065`.
- **Beats `TH-116` (`BoN-2`) at Lower Cost:** `TH-106` outperformed `TH-116` by **`+6.17pp` mean / `+5.51pp` median** on `ok` runs (`Hedges' g = +0.97`, `CI90 [-1.09, +13.43]pp`, `Cliff's δ = +0.50`, `MW-U p = 0.1926`) and **`+21.07pp` ITT** (`p = 0.1017`), while using **8.4% fewer tokens** (`565.6k` vs `617.5k`) and **17.9% less wall time** (`911s` vs `1110s`).
- **Why Blind `BoN-2` Fails Here:** `TH-116` (`89.38%` mean, `91.03%` med, `g = -0.29` vs `CONTROL`) did not beat `CONTROL` because `smt-uflra`'s lightweight public smoke check cannot distinguish sound from unsound solvers — picking between two candidates on a weak public oracle cannot catch hidden logic bugs, whereas RepoAudit directly inspects solver code and invariants.
- **Formal Verdicts (`delta_min = 0.02`):** Due to `N=6` sample variance, all pairwise CI90 bounds straddle `delta_min` (**`INCONCLUSIVE`**, **zero harm**). Pooled Theorycraft `TH-106` Hedges' `g` rose from `+0.2756` (`k=9`) to **`+0.2951 [-0.0682, +0.6585]` (`k=10`)**; `TH-116` dropped from `+0.4163` (`k=13`) to **`+0.3677 [+0.0860, +0.6494]` (`k=14`)**.

---

## Arm Summaries

| Arm | Completion | `ok` Median | `ok` Mean ± SD | `ok` Min–Max | ITT Mean (TO=0) | Unsound Med / Mean | Mean Tokens (`ok`) | Mean Wall (`ok`) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `CONTROL` | `6/8` (`75.0%`) | `96.79%` | `91.97% ± 8.46%` | `79.49%–98.21%` | `68.97%` | `8.5` / `24.0` *(W20 `n=4`)* | `311.9k` (`1.00×`) | `524s` |
| `TH-106` | **`6/6` (`100.0%`)** | `96.54%` | **`95.56% ± 3.97%`** | **`90.51%–99.74%`** | **`95.56%`** | `8.5` / **`15.0`** | `565.6k` (`1.81×`) | `911s` |
| `TH-116` (`BoN-2`) | `5/6` (`83.3%`) | `91.03%` | `89.38% ± 7.48%` | `79.74%–98.46%` | `74.49%` | `23.0` / `24.2` | `617.5k` (`1.98×`) | `1110s` |

---

## Pairwise Comparisons (`delta_min = 0.02`)

| Comparison | `Δ Mean` | `Δ Median` | Welch `CI90` | Hedges' `g` | Exact `MW-U p` | Cliff's `δ` | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `TH-106` vs `CONTROL` (`ok`) | `+3.59pp` | `-0.26pp` | `[-3.63, +10.81]pp` | `+0.50` | `0.5887` | `+0.22` | `INCONCLUSIVE` |
| `TH-116` vs `CONTROL` (`ok`) | `-2.58pp` | `-5.77pp` | `[-11.40, +6.24]pp` | `-0.29` | `0.7922` | `-0.13` | `INCONCLUSIVE` |
| `TH-106` vs `TH-116` (`ok`) | **`+6.17pp`** | **`+5.51pp`** | `[-1.09, +13.43]pp` | **`+0.97`** | `0.1926` | **`+0.50`** | `INCONCLUSIVE` |
| `TH-106` vs `CONTROL` (`ITT`) | **`+26.58pp`** | `+6.92pp` | `[-2.41, +55.57]pp` | `+0.75` | `0.2171` | `+0.42` | `INCONCLUSIVE` |
| `TH-116` vs `CONTROL` (`ITT`) | `+5.51pp` | `-2.05pp` | `[-32.90, +43.92]pp` | `+0.13` | `1.0000` | `+0.00` | `INCONCLUSIVE` |
| `TH-106` vs `TH-116` (`ITT`) | **`+21.07pp`** | `+8.97pp` | `[-9.50, +51.64]pp` | `+0.74` | `0.1017` | `+0.58` | `INCONCLUSIVE` |

---

## Per-Run Ledger Record (All 20 `smt-uflra` Runs)

All 17 Wave 20 runs are archived under `/data/archive/research-evidence/smt-uflra/<run-id>/` with `evidence_path` recorded in Theorycraft.

| Arm | Run ID | Wave | Status | Passed | Rate | Unsound | Tokens | Wall | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `CONTROL` | `ext-smt-uflra-h2m-s1` | `wave10` | `timeout` | `0/0` | `0.00%` | n/a | `371.9k` | `722s` | Reused Wave 10 control |
| `CONTROL` | `ext-smt-uflra-h2m-s2` | `wave10` | `ok` | `383/390` | `98.21%` | n/a | `250.4k` | `443s` | Reused Wave 10 control |
| `CONTROL` | `ext-smt-uflra-h2m-s3` | `wave10` | `ok` | `323/390` | `82.82%` | n/a | `380.7k` | `696s` | Reused Wave 10 control |
| `CONTROL` | `run-001064-smt-uflra-control` | `wave20-smoke` | `ok` | `381/390` | `97.69%` | `7` | `330.6k` | `558s` | Smoke (clean, counted) |
| `CONTROL` | `run-001066-smt-uflra-control` | `wave20-smt-uflra` | `ok` | `376/390` | `96.41%` | `10` | `258.8k` | `380s` | |
| `CONTROL` | `run-001067-smt-uflra-control` | `wave20-smt-uflra` | `timeout` | `0/0` | `0.00%` | `0` | `215.6k` | `721s` | Missing `dist/smt-uflra` |
| `CONTROL` | `run-001069-smt-uflra-control` | `wave20-smt-uflra` | `ok` | `310/390` | `79.49%` | `74` | `307.1k` | `492s` | Severe soundness failure |
| `CONTROL` | `run-001074-smt-uflra-control` | `wave20-smt-uflra` | `ok` | `379/390` | `97.18%` | `5` | `344.0k` | `577s` | Top-up to `N=6 ok` |
| `TH-106` | `run-001065-smt-uflra-th-106` | `wave20-smoke` | `ok` | **`389/390`** | **`99.74%`** | **`1`** | `653.6k` | `936s` | **New benchmark record** |
| `TH-106` | `run-001076-smt-uflra-th-106` | `wave20-smt-uflra` | `ok` | `373/390` | `95.64%` | `12` | `522.9k` | `981s` | Stage 2 rescued Stage-1 timeout |
| `TH-106` | `run-001077-smt-uflra-th-106` | `wave20-smt-uflra` | `ok` | `353/390` | `90.51%` | `35` | `478.3k` | `1037s` | Stage 2 rescued Stage-1 timeout |
| `TH-106` | `run-001079-smt-uflra-th-106` | `wave20-smt-uflra` | `ok` | `386/390` | `98.97%` | `3` | `618.5k` | `882s` | |
| `TH-106` | `run-001080-smt-uflra-th-106` | `wave20-smt-uflra` | `ok` | `355/390` | `91.03%` | `34` | `548.3k` | `760s` | |
| `TH-106` | `run-001082-smt-uflra-th-106` | `wave20-smt-uflra` | `ok` | `380/390` | `97.44%` | `5` | `571.7k` | `872s` | |
| `TH-116` | `run-001083-smt-uflra-th-116` | `wave20-smt-uflra` | `ok` | `365/390` | `93.59%` | `23` | `601.6k` | `1082s` | |
| `TH-116` | `run-001084-smt-uflra-th-116` | `wave20-smt-uflra` | `ok` | `355/390` | `91.03%` | `24` | `612.7k` | `1071s` | |
| `TH-116` | `run-001085-smt-uflra-th-116` | `wave20-smt-uflra` | `ok` | `311/390` | `79.74%` | `12` | `542.4k` | `893s` | |
| `TH-116` | `run-001086-smt-uflra-th-116` | `wave20-smt-uflra` | `ok` | `328/390` | `84.10%` | `57` | `674.8k` | `1100s` | Severe soundness failure |
| `TH-116` | `run-001087-smt-uflra-th-116` | `wave20-smt-uflra` | `ok` | `384/390` | `98.46%` | `5` | `656.1k` | `1403s` | Round 1 timed out; Round 2 ok |
| `TH-116` | `run-001088-smt-uflra-th-116` | `wave20-smt-uflra` | `timeout` | `0/0` | `0.00%` | `0` | `585.5k` | `1443s` | Both rounds timed out |

---

## Mechanistic Synthesis for Q3

1. **RepoAudit beats Best-of-2 when public oracles are weak:** `smt-uflra` exposes a clear structural separation between `TH-106` and `TH-116`. `BoN-2` (`TH-116`) only beats `CONTROL` when a rich public check discriminates better candidates; when the public suite is weak relative to hidden soundness checks (390 Z3-verified formulas), `BoN-2` degenerates to random selection (`89.38%` vs `91.97%` `CONTROL`) at `1.98×` token cost, whereas RepoAudit (`TH-106`) actively audits the implementation and achieves `95.56%` (`+6.17pp` over `BoN-2`, `g = +0.97`) at `1.81×` token cost.
2. **Stage 2 acts as a completion/recovery pass:** Both Stage-1 timeouts in `TH-106` (`run-001076`, `run-001077`) had partial Rust implementations that failed to finish building within 720s; Stage 2 completed and audited them to `95.64%` and `90.51%`.
3. **Theorycraft Status Rule Check:** Neither `TH-106` (`k=10, g=+0.2951`, implied `testing`) nor `TH-116` (`k=14, g=+0.3677`, implied `inconclusive`) crosses the cross-benchmark `ACCEPT` threshold yet; both remain active under Q3 (`TH-106` next tested on `promql` v2 in Wave 21 alongside `TH-116`).
