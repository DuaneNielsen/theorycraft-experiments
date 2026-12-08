# Wave 21 Results — `TH-106` & `TH-077` vs `TH-116` BoN-2 on `promql` v2

**Date:** 2026-12-08  
**Initiative:** `Q3-VERIFY-DEBUG` (`Q3-M-W21-PROMQL-V2`)  
**Benchmark:** `promql` (`v2`, 739 Prometheus `v3.13.5`-verified conformance cases, `delta_min = 0.01`, official metric = pass rate)  
**Model & Host:** `agy` / `gemini-4-hydrogen-medium` on `ledger-host` (`rustc 1.100.0`, `720s` Stage-1 / `600s` Stage-2/3 timeout)  
**Analysis script:** [`analysis_w21.py`](analysis_w21.py) → [`analysis_w21_summary.json`](analysis_w21_summary.json)

---

## Executive Summary

Wave 21 evaluated **RepoAudit (`TH-106`)**, **TraceCoder (`TH-077`)**, and compute-matched **Best-of-2 (`TH-116`)** alongside **interleaved `CONTROL`** runs on `promql` v2 (`21/21 ok`, 100% completion, all 21 archived to `/data/archive/research-evidence/promql/` with `evidence_path` recorded).

- **Primary Discovery — `promql` v2 is Structurally Saturated at `715/739` (`96.75%`):**
  - Across **all 24 runs** (`3` Wave 11 + `3` Wave 21 interleaved `CONTROL`, `6` `TH-106`, `6` `TH-077`, `6` `TH-116`), **zero runs exceeded `715/739 (96.75%)`**.
  - The **exact same 24 queries** failed in **`21/21` (`100%`) Wave 21 runs** (`11` Over-Time `[1h]` aggregations, `4` Rate/Counter `[1h]` functions, `4` Binary/Unary ops, `3` Vector Selectors & Staleness, `1` Subquery, `1` Histogram `NaN`).
  - Both Wave 11 `CONTROL` (`713, 714, 715/739`, mean `96.62%`) and Wave 21 interleaved `CONTROL` (`713, 714, 715/739`, mean `96.62%`) sit just **`0.13pp` (`1.0` query)** below this `715/739` ceiling — making the pre-registered `delta_min = 1.00pp` (`7.4` queries) mathematically unreachable on `promql` v2 without fixing the 24-query wall.
- **Arm Verdicts (`delta_min = 1.00pp`, zero harm):**
  - **`TH-077` (TraceCoder):** Highest consistency — **`5/6` runs hit the exact `715/739` ceiling** (`med 96.75%`, `mean 96.73% ± 0.06%`, `+0.11pp` vs `CONTROL`, pooled `CI90 [+0.01, +0.22]pp`, `g = +1.11`, `MW-U p = 0.1515`), `2.75×` tokens → **`REJECT`** vs `delta_min = 1.00pp` (ceiling-constrained).
  - **`TH-106` (RepoAudit):** `705, 712, 714, 715, 715, 715/739` (`med 96.68%`, `mean 96.44% ± 0.53%`, `-0.18pp`, `CI90 [-0.62, +0.26]pp`, `g = -0.43`, `1.57×` tokens) → **`REJECT`** vs `delta_min = 1.00pp`.
  - **`TH-116` (`BoN-2`):** `712, 714, 714, 715, 715, 715/739` (`med 96.68%`, `mean 96.64% ± 0.16%`, `+0.02pp`, `CI90 [-0.13, +0.17]pp`, `g = +0.15`, `4.23×` tokens) → **`REJECT`** vs `delta_min = 1.00pp`.
- **Benchmark Curation Recommendation:** Mark `promql` `v2` as **`saturated`** in Theorycraft (like `scim2`), and do not run additional verification theories on `promql` `v2` until a `v3` resolves the 24-query `spec.md`/harness ceiling.

---

## Arm Summaries

| Arm | N (`ok`) | Median | Mean ± SD | Min–Max | Mean Tokens | Mean Wall |
| --- | --- | --- | --- | --- | --- | --- |
| `CONTROL` (W21 interleaved) | `3/3` | `96.62%` | `96.62% ± 0.14%` | `713–715/739` | `215.3k` | `312s` |
| `CONTROL` (W11 + W21 pooled) | `6/6` | `96.62%` | `96.62% ± 0.12%` | `713–715/739` | `206.1k` (`1.00×`) | `383s` |
| `TH-077` (TraceCoder) | `6/6` | **`96.75%`** | **`96.73% ± 0.06%`** | **`714–715/739`** | `567.7k` (`2.75×`) | `724s` |
| `TH-106` (RepoAudit) | `6/6` | `96.68%` | `96.44% ± 0.53%` | `705–715/739` | `323.5k` (`1.57×`) | `453s` |
| `TH-116` (`BoN-2`) | `6/6` | `96.68%` | `96.64% ± 0.16%` | `712–715/739` | `872.6k` (`4.23×`) | `879s` |

---

## Pairwise Comparisons (`delta_min = 1.00pp`)

| Comparison | `Δ Mean` | `Δ Median` | Welch `CI90` | Hedges' `g` | Exact `MW-U p` | Cliff's `δ` | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `TH-077` vs `CONTROL` (W21) | `+0.11pp` | `+0.14pp` | `[-0.11, +0.33]pp` | `+1.16` | `0.1548` | `+0.56` | `REJECT` *(saturated)* |
| `TH-077` vs `CONTROL` (pooled) | `+0.11pp` | `+0.14pp` | `[+0.01, +0.22]pp` | `+1.11` | `0.1515` | `+0.56` | `REJECT` *(saturated)* |
| `TH-106` vs `CONTROL` (W21) | `-0.18pp` | `+0.07pp` | `[-0.63, +0.27]pp` | `-0.35` | `1.0000` | `+0.00` | `REJECT` *(saturated)* |
| `TH-116` vs `CONTROL` (W21) | `+0.02pp` | `+0.07pp` | `[-0.18, +0.23]pp` | `+0.13` | `0.7857` | `+0.17` | `REJECT` *(saturated)* |
| `TH-077` vs `TH-116` | `+0.09pp` | `+0.07pp` | `[-0.04, +0.22]pp` | `+0.70` | `0.4242` | `+0.36` | `REJECT` *(saturated)* |
| `TH-106` vs `TH-116` | `-0.20pp` | `+0.00pp` | `[-0.65, +0.24]pp` | `-0.48` | `0.8701` | `-0.11` | `REJECT` *(saturated)* |

---

## Universal 24-Query Failure Wall (`21/21` Wave 21 Runs)

Every single Wave 21 run across all 4 arms failed the exact same 24 queries (see `analysis_w21_summary.json` for full item IDs):

| Category | Universal Failures | Dominant Pattern |
| --- | --- | --- |
| `Over-Time Aggregations` | `11` | `[1h]` range aggregations on `demo_memory_usage_bytes` (`quantile_over_time`, `stddev_over_time`, `stdvar_over_time`, `sum_over_time`, etc.) |
| `Rate, Counter & Linear Functions` | `4` | `[1h]` `rate`, `increase`, `delta`, `changes` |
| `Binary & Unary Operators` | `4` | `demo_memory_usage_bytes >= / <= / == on(instance, job, type)` + `demo_intermittent_metric or on(...)` |
| `Vector Selectors & Staleness` | `3` | Staleness marker / lookback edge cases |
| `Subqueries` | `1` | `absent_over_time(demo_intermittent_metric[5m:1m])` |
| `Histograms` | `1` | `histogram_quantile(0.5, rate(..._bucket[1m]) * NaN)` |

All 21 Wave 21 runs (`run-001092` through `run-001116`) are archived under `/data/archive/research-evidence/promql/<run-id>/` with `evidence_path` recorded in Theorycraft.
