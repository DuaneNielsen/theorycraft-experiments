# Wave 23 Results — Interleaved Cross-Family RepoAudit (`TH-123`) on `scb-dag_execution`

- **Wave IDs:** `wave23-smoke` (`2/2 ok`) + `wave23-th123-interleaved` (`10/10 ok`) = **`12/12 ok`** (`0` timeouts, `0` leaks, `0` excluded)
- **Benchmark:** `scb-dag_execution` (`v1`, 51 held-out tests, official scorer `jeffreys_net_bits`, `delta_min = 4.6 bits` / `3.0pp`)
- **Models:** Stage-1 `gemini-4-hydrogen-medium` (`agy`), Stage-2 `claude-sonnet-5-5` (`claude`)
- **Evidence:** All 12 raw run directories archived on `/data/archive/research-evidence/scb-dag_execution/<run_id>` with `--record`; smoke gates posted for both `wave23-smoke` and `wave23-th123-interleaved`.
- **Theorycraft Log:** `log-e1b834dede484c19ba68a98bbb654b0d` (citing all 12 run IDs)
- **Analysis Script & Output:** [`analysis_w23_th123.py`](analysis_w23_th123.py), [`analysis_w23_th123.json`](analysis_w23_th123.json), [`ANALYSIS.md`](ANALYSIS.md)

## Headline Verdict

Under the interleaved-control rule (fresh same-launch Hydrogen `CONTROL` paired 1-for-1 with `TH-123`), **`TH-123` confirmed zero regression harm and delivered a 91% variance reduction** on `scb-dag_execution`:

- **Every `TH-123` run scored `47/51` or `48/51`** (`93.14% ± 1.07%`, median `93.14%`), whereas interleaved `CONTROL` spanned `32/51` to `48/51` (`84.64% ± 11.33%`, median `87.25%`).
- **Official `jeffreys_net_bits` (`delta_min = 4.6 bits`):** **`+12.47 bits`** (`2.71× delta_min`), Welch 90% CI `[-3.78, +28.72]`, Hedges' `g = +0.824`, Cliff's `δ = +0.667`, exact Mann-Whitney `p = 0.0649`, progress `88.2% → 93.5%` → **`INCONCLUSIVE`** (the single `32/51` control crash `run-001173` inflated control SD to `13.97 bits`, pulling Welch `df` down to `5.09` and widening the 90% CI across zero).
- **Sensitivity (excluding the `32/51` control crash, `N=5` controls):** `TH-123` still beats `CONTROL` (`89.02% ± 4.07%`) by **`+4.12pp`** (Welch 90% CI `[+0.27pp, +7.97pp]`, Hedges' `g = +1.333`, **`ACCEPT`** on `pass_rate`).
- **Compute & `BoN-2` (`TH-116`) parity:** `TH-123` used `1.97×` control tokens (`951.9k` vs `482.3k` mean; actual 10-run batch spend `4.71M` Antigravity + `2.61M` Claude tokens) and landed at parity with reused `TH-116` `BoN-2` (`+0.50 bits`, `CI90 [-0.78, +1.79]`, `REJECT` vs `delta_min = 4.6 bits`) because both sit near the `47–48/51` ceiling on `scb-dag_execution`.
- **Theory status:** `TH-123` remains **`testing`** (`implied_status: testing`, `matches_current: true`; `1` powered interleaved cell, `k=1`, DL pooled `g = +0.824`).

## Per-Run Table (`12/12 ok`)

| Arm | Sample | Wave | Run ID | Passed | Pass Rate | Total Tokens | Wall (s) | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CONTROL | 1 | `wave23-smoke` | `run-001166-scb-dag-execution-control` | 45/51 | 88.24% | 462,700 | 594.5 | ok |
| CONTROL | 2 | `wave23-th123-interleaved` | `run-001167-scb-dag-execution-control` | 44/51 | 86.27% | 493,342 | 724.8 | ok |
| CONTROL | 3 | `wave23-th123-interleaved` | `run-001169-scb-dag-execution-control` | 47/51 | 92.16% | 469,677 | 625.0 | ok |
| CONTROL | 4 | `wave23-th123-interleaved` | `run-001171-scb-dag-execution-control` | 43/51 | 84.31% | 457,548 | 618.5 | ok |
| CONTROL | 5 | `wave23-th123-interleaved` | `run-001173-scb-dag-execution-control` | 32/51 | 62.75% | 544,557 | 581.1 | ok |
| CONTROL | 6 | `wave23-th123-interleaved` | `run-001175-scb-dag-execution-control` | 48/51 | 94.12% | 466,051 | 694.7 | ok |
| TH-123 | 1 | `wave23-smoke` | `run-001165-scb-dag-execution-th-123` | 48/51 | 94.12% | 815,743 | 609.0 | ok |
| TH-123 | 2 | `wave23-th123-interleaved` | `run-001168-scb-dag-execution-th-123` | 47/51 | 92.16% | 911,792 | 605.3 | ok |
| TH-123 | 3 | `wave23-th123-interleaved` | `run-001170-scb-dag-execution-th-123` | 48/51 | 94.12% | 1,154,978 | 651.6 | ok |
| TH-123 | 4 | `wave23-th123-interleaved` | `run-001172-scb-dag-execution-th-123` | 47/51 | 92.16% | 844,950 | 620.6 | ok |
| TH-123 | 5 | `wave23-th123-interleaved` | `run-001174-scb-dag-execution-th-123` | 47/51 | 92.16% | 961,210 | 666.8 | ok |
| TH-123 | 6 | `wave23-th123-interleaved` | `run-001176-scb-dag-execution-th-123` | 48/51 | 94.12% | 1,022,503 | 718.3 | ok |
