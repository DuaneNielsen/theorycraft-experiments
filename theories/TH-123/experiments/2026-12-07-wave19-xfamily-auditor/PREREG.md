# Wave 19 Pre-Registration: Cross-Family Stage-2 Auditor (`TH-123`)

- **Initiative:** `Q3-VERIFY-DEBUG` (`Q3-M-W19-XFAMILY`, approved by Duane via `Q3-ASK-W19-APPROVAL`)
- **Question:** Does breaking same-model spec-misinterpretation bias via a cross-family Stage-2 auditor (`claude-sonnet-5-5` auditing `gemini-4-hydrogen-medium` Stage 1) eliminate near-ceiling harm on `scb-dag_execution` while preserving `TH-106`'s lift on `scb-file_backup`?
- **Theory:** `TH-123` (Cross-Family RepoAudit)
- **Benchmarks:** `scb-dag_execution` (`pass_rate`, 51 held-out tests, 11 public checks), `scb-file_backup` (`pass_rate`, 89 held-out tests, 16 public checks)
- **Models:** Stage 1 `gemini-4-hydrogen-medium` (`agy`), Stage 2 `claude-sonnet-5-5` (`claude`)
- **Reused Baselines (Theorycraft, zero new runs needed):**
  - `scb-dag_execution`: Hydrogen `CONTROL` (`N=10`, med `94.12%`, mean `92.75%`), `TH-106` (`N=4`), `TH-121` (`N=11`)
  - `scb-file_backup`: Hydrogen `CONTROL` (`N=20`, med `71.91%`, mean `66.24%`), `TH-106` (`N=4`, med `73.03%`), `TH-116` `BoN-2` (`N=4`)
- **Sample Size:** `N=6` per benchmark (`12` total runs, including the 2 clean smoke runs)
- **Metric & $\delta_{\min}$:** `pass_rate` (higher is better, floor `0.0`, ceiling `1.0`), $\delta_{\min} = 0.03$ (`+3.0pp`)
- **Host:** `ledger-host` (reverse SSH tunnel to `devhost:4190`, `rsync` back + `lib/archive_run.py --record`)
- **Smoke Gate:** 2 runs (`1` `scb-dag_execution` + `1` `scb-file_backup`, est `~1.25M` tokens, ±30% gate `<= 1.63M`; clean smoke counts toward `N=6`).
- **Pre-Approved Budget:** `~7.5M` tokens (`~3.0M` Hydrogen + `~4.5M` Sonnet 5.5 cache-inclusive), while `gemini-agy` weekly pool stays `>45%`.
