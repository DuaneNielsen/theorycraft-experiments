# Wave 24 Pre-Registration: Interleaved Cross-Family RepoAudit (`TH-123`) on `scb-file_backup`

- **Wave ID:** `Q3W24` (`wave24-smoke` + `wave24-th123-interleaved`)
- **Initiative:** `Q3-VERIFY-DEBUG`
- **Host:** `ledger-host` (inside `research.slice`, reverse SSH tunnel to `devhost:4190`, results rsynced back to `devhost` before `lib/archive_run.py --record`)
- **Date:** 2026-12-09

## 1. Research Question

Does cross-family RepoAudit (`TH-123`: `claude-sonnet-5-5` auditing `gemini-4-hydrogen-medium` Stage-1 snapshots with the monotonic public + unmodified Stage-1 self-test gate) improve held-out accuracy and eliminate crash-tail variance versus freshly interleaved `gemini-4-hydrogen-medium` `CONTROL` on `scb-file_backup` (89 held-out tests, 4 checkpoints), completing the second powered interleaved cell for `TH-123` (paired with Wave 23's `scb-dag_execution` cell)?

## 2. Experimental Design (Fixed Before Any Run)

- **Benchmark:** `scb-file_backup` (`v1`, 89 held-out tests across 4 checkpoints; `measurement_class = binary_battery`).
- **Models:**
  - Stage 1 (builder, both arms): `gemini-4-hydrogen-medium` (`agy`)
  - Stage 2 (cross-family auditor, `TH-123` only): `claude-sonnet-5-5` (`claude`)
- **Newly Run Arms (interleaved 1-for-1 in the same launch):** `CONTROL`, `TH-123`
- **Sample Size (`N` per arm):** `N = 6` per arm (`12` total runs: `2` clean smoke runs as sample 1 + `10` batch runs as samples 2..6).
- **Reused Compute-Matched Baseline Arm (analysis only, not re-run):** `TH-116` (`BoN-2`, ~2× control tokens) on `scb-file_backup` / `gemini-4-hydrogen-medium`, specifically the 4 existing Theorycraft runs:
  - `w15-th-116-scb-file_backup-s1`
  - `w15-th-116-scb-file_backup-s2`
  - `w15-th-116-scb-file_backup-s3`
  - `w15-th-116-scb-file_backup-s4`
- **Primary & Secondary Metrics:**
  - **Theorycraft official scorer:** `jeffreys_net_bits`, `delta_min = 11.4 bits` (re-denominated from `0.03` pass-rate delta × 89 items × mean bits per flip).
  - **Smoke gate & secondary pass-rate metric:** `pass_rate` (`passed / 89`), `direction = higher`, `delta_min = 0.03` (`3.0pp`).
- **Declared Scope (`TH-123`):** Post-build cross-family auditing of multi-checkpoint discrete conformance implementations (`scb-dag_execution`, `scb-file_backup`) on `gemini` family builders (`gemini-4-hydrogen-medium`) audited by `claude-sonnet-5-5`.

## 3. Statistical Analysis & Classification Rule

Per `README.md` Measurement Standard item 5:
- **Per-cell contrast (`TH-123` vs interleaved `CONTROL` and vs reused `TH-116` `BoN-2`):** Two-sided 90% Welch t-interval (`CI90`), Hedges' `g`, exact Mann-Whitney U `p`, and Cliff's `δ` on both `jeffreys_net_bits` (official, `delta_min = 11.4 bits`) and `pass_rate` (`delta_min = 0.03`).
- **Per-cell verdict:**
  - `ACCEPT`: `CI90_low > 0` and `CI90_high >= delta_min` (with no saturation/gate violation).
  - `REJECT`: `CI90_high < delta_min` (only counted toward theory rejection if the cell is not saturated).
  - `INCONCLUSIVE`: otherwise (never reject on noise).
- **Cross-cell meta-analysis:** DerSimonian-Laird random-effects pooled Hedges' `g` combining Wave 23 (`scb-dag_execution`, `N=6/6`) and Wave 24 (`scb-file_backup`, `N=6/6`).
- **Theory status rule:** Status changes only via a Theorycraft theory log citing ok run IDs, matching `GET /api/v1/theories/TH-123/rule-advice`.

## 4. Smoke & Gate Rules

- **Smoke design:** `N = 1` per newly run arm (`CONTROL` sample 1 + `TH-123` sample 1) launched interleaved on `ledger-host` with `stage=smoke` and `question=Q3`, archived with `lib/archive_run.py --record`.
- **Metric & bounds:** `pass_rate` (`direction = higher`), `floor = 0` (`auto`), `ceiling = 1` (`auto`). `per-benchmark = none`, `cells = none` (full 1 × 1 × 2 grid).
- **Timeout rule:** `allow_budget_timeout = false`. Any timeout (fatal or budget-capped), error, missing score, fallback, leak, cell at floor (`0.0`) or ceiling (`1.0`), or missing newly run cell fails `Q3W24-SMOKE-GATE`.
- **N counting rule:** A clean smoke run passing `Q3W24-SMOKE-GATE` counts toward `N` (`BATCH` runs `N - 1 = 5` more per arm, samples `2..6`). If the smoke gate fails or the protocol changes after smoke, the smoke runs are archived as `pilot` and `BATCH` runs the full `N = 6`.
- **Plan approval:** After `Q3W24-SMOKE-GATE` passes, `node plans/scripts/raise-approve.mjs research/Q3W24-` raises one plan-approval decision ask (`research/Q3W24-APPROVE-ASK`) to agent MGR with per-pool token estimates. No separate spend asks or token gates.
