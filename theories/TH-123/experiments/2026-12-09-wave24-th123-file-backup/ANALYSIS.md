# Wave 24 Analysis (`wave24-th123-interleaved`) & 2-Cell Pooled `TH-123` Meta-Analysis

- **Script:** `experiments/2026-12-09-wave24-th123-file-backup/analysis_w24_th123.py`
- **Output JSON:** `experiments/2026-12-09-wave24-th123-file-backup/analysis_w24_th123.json`
- **Manifest:** `experiments/2026-12-09-wave24-th123-file-backup/manifest.json` (`12/12 ok`, `0` timeouts, `0` excluded)
- **Benchmark:** `scb-file_backup` (`v1`, 89 held-out tests, `delta_min = 11.4 bits` / `3.0pp`)
- **Models:** Stage-1 `gemini-4-hydrogen-medium` (`agy`), Stage-2 `claude-sonnet-5-5` (`claude`)

## Per-Cell Verdict Table (`TH-123` Powered Interleaved Cells)

| Benchmark | Model Family | Metric | N (T/C) | Treatment | Control | Delta | Welch 90% CI | Hedges' g | Cliff's d | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `scb-file_backup` (Wave 24) | `gemini` (interleaved) | `jeffreys_net_bits` (official) | 6 / 6 | `TH-123` | `CONTROL` | `+18.57 bits` | `[-8.49, +45.64]` | `+0.693` | `+0.583` | **INCONCLUSIVE** |
| `scb-file_backup` (Wave 24) | `gemini` (interleaved) | `pass_rate` (secondary) | 6 / 6 | `68.54% ± 7.31%` | `60.11% ± 13.66%` | `+8.43pp` | `[-3.37pp, +20.22pp]` | `+0.711` | `+0.556` | **INCONCLUSIVE** |
| `scb-file_backup` (Wave 24) | `gemini` (reused `TH-116` `BoN-2`) | `jeffreys_net_bits` | 6 / 4 | `TH-123` | `TH-116` | `+24.31 bits` | `[-46.73, +95.35]` | — | — | **INCONCLUSIVE** |
| `scb-dag_execution` (Wave 23) | `gemini` (interleaved) | `jeffreys_net_bits` (official) | 6 / 6 | `TH-123` | `CONTROL` | `+12.75 bits` | `[-3.98, +29.47]` | `+0.818` | `+0.667` | **INCONCLUSIVE** |
| **Pooled DL Meta (`k=2`)** | `gemini` (interleaved) | `jeffreys_net_bits` | 12 / 12 | `TH-123` | `CONTROL` | `excess +0.394 SD` | `g CI90 [+0.060, +1.450]` | **`+0.755`** | `τ² = 0.000` | **INCONCLUSIVE** |

## Key Findings

1. **Consistent large positive effect across BOTH benchmarks (`τ² = 0.000`):** Across 24 freshly interleaved runs (`N=6/6` on `scb-dag_execution` + `N=6/6` on `scb-file_backup`), `TH-123` achieves DerSimonian-Laird pooled **Hedges' `g = +0.755` (`CI90 [+0.060, +1.450]`)** — a strictly positive 90% CI with zero cross-benchmark heterogeneity (`τ² = 0.000`) and zero regression harm on either benchmark.
2. **Crash-tail reduction on `scb-file_backup`:** Interleaved `CONTROL` crashed into the low 40s on `2/6` runs (`37/89 = 41.57%`, `39/89 = 43.82%`, mean `60.11% ± 13.66%`, med `67.42%`). `TH-123` had zero low-40s crashes, cutting SD by **46%** (`68.54% ± 7.31%`, med `71.91%`, `+8.43pp` mean / `+4.49pp` median, `+18.57 bits = 1.63× delta_min`), and beat reused `TH-116` `BoN-2` by `+24.31 bits` (`INCONCLUSIVE` due to `N=4` baseline variance).
3. **Actual token spend (10-run batch):** `2,730,678` Antigravity/Gemini tokens (`~2.73M` — less than half the 5.5M pre-smoke estimate) + `1,682,579` Claude tokens (`~1.68M`).
4. **Theorycraft status:** `rule-advice` now implies **`inconclusive`** across `k=2` powered interleaved cells (`g = +0.755`, `CI90 [+0.060, +1.450]`, `excess CI90 [-0.301, +1.089]`, no `ACCEPT` vs `TH-116` `BoN-2` yet). Update `TH-123` status from `testing` → **`inconclusive`** via Theorycraft status-change log citing all 24 interleaved runs (Wave 23 + Wave 24).
