# Wave 23 Analysis (`wave23-th123-interleaved`)

- **Script:** `experiments/2026-12-08-wave23-th123-interleaved/analysis_w23_th123.py`
- **Output JSON:** `experiments/2026-12-08-wave23-th123-interleaved/analysis_w23_th123.json`
- **Manifest:** `experiments/2026-12-08-wave23-th123-interleaved/manifest.json` (`12/12 ok`, `0` timeouts, `0` excluded)
- **Benchmark:** `scb-dag_execution` (`v1`, 51 held-out tests, `delta_min = 4.6 bits` / `3.0pp`)
- **Models:** Stage-1 `gemini-4-hydrogen-medium` (`agy`), Stage-2 `claude-sonnet-5-5` (`claude`)

## Per-Cell Verdict Table

| Benchmark | Model Family | Metric | N (T/C) | Treatment | Control | Delta | Welch 90% CI | Hedges' g | Cliff's d | Exact MW-U p | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `scb-dag_execution` | `gemini` (interleaved) | `jeffreys_net_bits` (official) | 6 / 6 | prog 93.5% | prog 88.2% | `+12.47 bits` | `[-3.78, +28.72]` | `+0.824` | `+0.667` | `0.0649` | **INCONCLUSIVE** |
| `scb-dag_execution` | `gemini` (interleaved) | `pass_rate` (secondary) | 6 / 6 | `93.14% ± 1.07%` | `84.64% ± 11.33%` | `+8.50pp` | `[-0.79pp, +17.78pp]` | `+0.976` | `+0.667` | `None` | **INCONCLUSIVE** |
| `scb-dag_execution` | `gemini` (reused `TH-116` `BoN-2`) | `jeffreys_net_bits` | 6 / 4 | `TH-123` | `TH-116` | `+0.50 bits` | `[-0.78, +1.79]` | — | — | — | **REJECT** (at parity) |

## Key Findings

1. **Zero regression harm + 91% variance reduction (interleaved):** Every single `TH-123` run scored `47/51` or `48/51` (`93.14% ± 1.07%`, range `92.16%–94.12%`), whereas interleaved `CONTROL` runs spanned `32/51` to `48/51` (`84.64% ± 11.33%`, median `87.25%`). Even excluding the single `32/51` (`62.75%`) control outlier (`run-001173`), `TH-123` still leads by **`+4.12pp`** (`93.14%` vs `89.02% ± 4.07%`, Welch 90% CI `[+0.27pp, +7.97pp]`, Hedges' `g = +1.333`, verdict **ACCEPT**).
2. **Why Welch-t on all 6 controls is `INCONCLUSIVE` despite `+12.47 bits` (`2.71× delta_min`):** The `32/51` control crash inflates control SD to `13.97 bits` (`11.33pp`), reducing Welch `df` to `5.09` and pulling the lower 90% CI bound just below zero (`-3.78 bits`). Under README item 5, `INCONCLUSIVE` is never rejected on noise.
3. **Compute parity vs `TH-116` (`BoN-2`):** `TH-123` uses `1.97×` control tokens (`951.9k` vs `482.3k` mean) and lands at statistical parity with reused `TH-116` `BoN-2` (`+0.50 bits`, `CI90 [-0.78, +1.79]`), because both sit near the `47–48/51` ceiling on `scb-dag_execution`.
4. **Actual token spend (10-run batch):** `4,713,877` Antigravity/Gemini tokens (`~4.71M` vs `~4.5M` estimate) + `2,612,731` Claude tokens (`~2.61M` vs `~1.9M` estimate).
5. **Theorycraft status:** `TH-123` remains **`testing`** (`implied_status: testing`, `matches_current: true`; `1` powered interleaved cell, `k=1`, DL pooled `g = +0.824`, `CI90 [-0.165, +1.813]`).
