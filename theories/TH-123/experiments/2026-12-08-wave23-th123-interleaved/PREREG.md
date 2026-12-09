# Pre-Registration — Wave 23 (`Q3W23`): Interleaved-Control Cross-Family Auditor (`TH-123`) on `scb-dag_execution`

**Date:** 2026-12-09  
**Initiative:** `Q3-VERIFY-DEBUG` (`research/Q3W23-WAVE`)  
**Resolves Backlog Node:** `Q3-BACKLOG-W19-XFAMILY-TH123` (interleaved-control rule, README item 5)  
**Host:** `ledger-host` (over SSH with reverse tunnel to Theorycraft `:4190`, rsynced back to `devhost` for `lib/archive_run.py --record` to `/data/archive/research-evidence/`)

---

## Research Question
Does **`TH-123` (Cross-Family RepoAudit: `claude-sonnet-5-5` auditing `gemini-4-hydrogen-medium` Stage 1)** beat freshly interleaved **`CONTROL`** (`gemini-4-hydrogen-medium`) on **`scb-dag_execution`** with zero regression harm when controls run in the same launch?

## Scope & Pool-Aware Sizing
- **Why `scb-dag_execution` only (tight pool sizing):**
  - `scb-dag_execution` (`51` held-out tests, `delta_min = 0.03` / `4.6 bits` in Theorycraft `jeffreys_net_bits`) is **not saturated** and is where `TH-123` showed its headline Wave 19 result (`95.10%` med/mean vs `92.75%` prior control, `p=0.0238` vs same-model `TH-106`, `p=0.0065` vs `TH-121` v2, zero harm).
  - `scb-file_backup` is already flagged `saturated=True` in Theorycraft `jeffreys_net_bits` and costs ~`2×` more tokens per run; omitting it keeps Wave 23 compact so it fits comfortably above the weekly pool stop lines (`agy` 35% left, Claude 45% left).
- **Estimated Batch Compute (remaining `N-1 = 5` per arm = `10` batch runs after `2`-run smoke):**
  - `agy` (`gemini-4-hydrogen-medium`): ~`2.3M` tokens (`10` Stage-1 builds × ~`230k` tok).
  - `claude` (`claude-sonnet-5-5`): ~`1.5M` tokens (`5` Stage-2 audits × ~`300k` cache-inclusive tok).

## Experimental Design
- **Model Under Test (Pinned):** Stage 1 `gemini-4-hydrogen-medium` (`agy`); `TH-123` Stage 2 `claude-sonnet-5-5` (`claude`).
- **Benchmark:** `scb-dag_execution` (`v1`, 51 held-out tests, `delta_min = 0.03` pass rate / `4.6 bits` official `jeffreys_net_bits`, `metric = pass_rate`, `direction = higher`, `floor = 0`, `ceiling = 1`).
- **Newly Run Arms (2 cells, interleaved in the same launch):**
  - `CONTROL`: Single-pass `gemini-4-hydrogen-medium` build (`N = 6`).
  - `TH-123`: Stage 1 `gemini-4-hydrogen-medium` build + Stage 2 `claude-sonnet-5-5` cross-family RepoAudit with `cross_family_monotonic_gate` (`N = 6`).
- **Reused Arms (analysis-only baseline, not smoked):** `TH-116` (`BoN-2`, existing Theorycraft Gemini `scb-dag_execution` runs).
- **Sample Size (`N`):** `N = 6` runs per newly run arm (`12` runs total: `2` clean smoke + `10` batch).
- **Compute-Matched Baseline:** `TH-116` (`BoN-2`).

## Declared Theory Scope
- **`TH-123` (Cross-Family RepoAudit):** Claims non-regression (`significant_harm = false`) and positive conformance lift (`>= delta_min`) over interleaved `CONTROL` and same-model `TH-106`/`TH-121` on near-ceiling multi-checkpoint conformance (`scb-dag_execution`, Gemini builder + Claude auditor).

## Smoke & Gate Rules
- **Smoke Design:** `N = 1` per newly run arm (`2` runs: `CONTROL` + `TH-123` on `scb-dag_execution`) on `ledger-host`, archived with `lib/archive_run.py --record`, tagged `question = "Q3"`.
- **Metric & Bounds:** `metric = pass_rate`, `direction = higher`, `floor = 0`, `ceiling = 1`, `allow_budget_timeout = false`.
- **N Rule:** Clean smoke runs that pass `SMOKE-GATE` count toward `N = 6` (`BATCH` runs `N - 1 = 5` per arm, samples `2..6`). Failed smoke runs are archived as pilots and `BATCH` runs full `N = 6`.
- **Smoke Gate:** Fails on any fatal timeout, budget-capped timeout (`allow_budget_timeout = false`), error, missing score/fallback, cell at floor (`0`) or ceiling (`1`), leak, or missing newly run cell. Posts validity gate to Theorycraft (`/api/v1/gates`).

## Statistical & Classification Plan (README Measurement Standard)
- Primary metrics: `pass_rate` (`passed / 51`) and official Theorycraft `jeffreys_net_bits` (`delta_min = 4.6 bits`).
- Compute median, mean ± SD, Welch `CI90`, Hedges' `g`, exact permutation two-sided `MW-U p`, Cliff's `δ`, token/wall ratios vs interleaved `CONTROL` and vs reused `TH-116` `BoN-2`, plus comparison against Wave 16A `TH-106` and Wave 18 `TH-121` v2.
- Classify against `delta_min` (`ACCEPT`, `SIGNIFICANT_HARM`, `REJECT`, `INCONCLUSIVE`) and reconcile with Theorycraft `/rule-advice` + attach theory log citing all 12 run IDs.
