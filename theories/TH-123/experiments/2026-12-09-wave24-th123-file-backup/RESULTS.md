# Wave 24 Results — Interleaved Cross-Family RepoAudit (`TH-123`) on `scb-file_backup`

- **Wave IDs:** `wave24-smoke` (`2/2 ok`) + `wave24-th123-interleaved` (`10/10 ok`) = **`12/12 ok`** (`0` timeouts, `0` leaks, `0` excluded)
- **Benchmark:** `scb-file_backup` (`v1`, 89 held-out tests, 4 checkpoints, official scorer `jeffreys_net_bits`, `delta_min = 11.4 bits` / `3.0pp`)
- **Models:** Stage-1 `gemini-4-hydrogen-medium` (`agy`), Stage-2 `claude-sonnet-5-5` (`claude`)
- **Evidence:** All 12 raw run directories archived on `/data/archive/research-evidence/scb-file_backup/<run_id>` with `--record`; smoke gates posted for both `wave24-smoke` and `wave24-th123-interleaved`.
- **Theorycraft Status-Change Log:** `log-dd6c75b54d224cd291e4c26d6c228ebb` (`testing → inconclusive`, citing all 24 Wave 23 + Wave 24 interleaved runs)
- **Analysis Script & Output:** [`analysis_w24_th123.py`](analysis_w24_th123.py), [`analysis_w24_th123.json`](analysis_w24_th123.json), [`ANALYSIS.md`](ANALYSIS.md)

## Headline Verdict & 2-Cell Pooled `TH-123` Synthesis

Wave 24 completes `TH-123`'s **second powered interleaved cell** (`scb-file_backup`, `N=6/6`, paired with Wave 23's `scb-dag_execution`, `N=6/6`):

- **Wave 24 (`scb-file_backup`, `N=6/6` interleaved):**
  - **Official `jeffreys_net_bits` (`delta_min = 11.4 bits`):** **`+18.57 bits`** (`1.63× delta_min`), Welch 90% CI `[-8.49, +45.64]`, Hedges' `g = +0.693`, Cliff's `δ = +0.583`, verdict **`INCONCLUSIVE`**.
  - **Pass Rate & Crash-Tail Reduction:** `TH-123` averaged **`68.54% ± 7.31%`** (median `71.91%`, `4/6` runs at `64–65/89`, zero low-40s crashes) vs interleaved `CONTROL` **`60.11% ± 13.66%`** (median `67.42%`, `2/6` runs crashed to `37/89` and `39/89`) — **`+8.43pp` mean / `+4.49pp` median lift** and **46% SD reduction**.
  - **vs Reused `TH-116` (`BoN-2`, `N=4`):** **`+24.31 bits`** (`CI90 [-46.73, +95.35]`, `INCONCLUSIVE`).
  - **Actual 10-run batch spend:** `2.73M` Antigravity/Gemini tokens + `1.68M` Claude tokens (30m wall time on `ledger-host`).
- **2-Cell Pooled DerSimonian-Laird Meta-Analysis (`k = 2`, `24` interleaved runs across `scb-dag_execution` + `scb-file_backup`):**
  - **Pooled Hedges' `g = +0.755` (`CI90 [+0.060, +1.450]`, `τ² = 0.000`)** — a strictly positive 90% confidence interval with **zero cross-benchmark heterogeneity** and **zero regression harm** on either benchmark.
  - **Excess over `delta_min`:** `+0.392 SD` (`CI90 [-0.303, +1.087]`) → `pooled.verdict = INCONCLUSIVE`.
  - **Theory Status:** Updated `TH-123` from `testing` → **`inconclusive`** via Theorycraft status-change log `log-dd6c75b54d224cd291e4c26d6c228ebb` (matching `rule-advice`: 2 powered `INCONCLUSIVE` cells, no `ACCEPT` vs `TH-116` `BoN-2` yet).

## Per-Run Table (`12/12 ok`)

| Arm | Sample | Wave | Run ID | Passed | Pass Rate | Total Tokens | Wall (s) | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CONTROL | 1 | `wave24-smoke` | `run-001177-scb-file-backup-control` | 37/89 | 41.57% | 266,328 | 301.1 | ok |
| CONTROL | 2 | `wave24-th123-interleaved` | `run-001184-scb-file-backup-control` | 61/89 | 68.54% | 294,460 | 333.7 | ok |
| CONTROL | 3 | `wave24-th123-interleaved` | `run-001190-scb-file-backup-control` | 64/89 | 71.91% | 256,131 | 304.0 | ok |
| CONTROL | 4 | `wave24-th123-interleaved` | `run-001194-scb-file-backup-control` | 39/89 | 43.82% | 278,305 | 324.7 | ok |
| CONTROL | 5 | `wave24-th123-interleaved` | `run-001197-scb-file-backup-control` | 61/89 | 68.54% | 245,353 | 300.2 | ok |
| CONTROL | 6 | `wave24-th123-interleaved` | `run-001201-scb-file-backup-control` | 59/89 | 66.29% | 260,474 | 351.8 | ok |
| TH-123 | 1 | `wave24-smoke` | `run-001178-scb-file-backup-th-123` | 64/89 | 71.91% | 626,986 | 354.2 | ok |
| TH-123 | 2 | `wave24-th123-interleaved` | `run-001185-scb-file-backup-th-123` | 65/89 | 73.03% | 684,577 | 336.2 | ok |
| TH-123 | 3 | `wave24-th123-interleaved` | `run-001191-scb-file-backup-th-123` | 61/89 | 68.54% | 513,669 | 337.7 | ok |
| TH-123 | 4 | `wave24-th123-interleaved` | `run-001195-scb-file-backup-th-123` | 64/89 | 71.91% | 590,042 | 354.1 | ok |
| TH-123 | 5 | `wave24-th123-interleaved` | `run-001198-scb-file-backup-th-123` | 48/89 | 53.93% | 567,160 | 332.4 | ok |
| TH-123 | 6 | `wave24-th123-interleaved` | `run-001203-scb-file-backup-th-123` | 64/89 | 71.91% | 723,086 | 365.3 | ok |
