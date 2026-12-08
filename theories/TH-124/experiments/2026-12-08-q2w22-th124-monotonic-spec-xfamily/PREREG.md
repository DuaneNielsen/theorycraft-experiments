# Wave 22 Pre-Registration (`Q2W22`): `TH-124` Monotonic Compiled Spec (`TH-101 v2`) + Cross-Family Stage-2 Auditor (`TH-123`)

- **Wave ID:** `Q2W22` (`monorepo/Q2W22-WAVE`, initiative `Q2-AGENT-WORKFLOW`, coordinated with Q3 `w1:pJN`)
- **Date:** `2026-12-08`
- **Experiment Dir:** `experiments/2026-12-08-q2w22-th124-monotonic-spec-xfamily`
- **Execution Host:** `ledger-host` (reverse SSH tunnel to `devhost:4190`, rsync back to `devhost` before `lib/archive_run.py --record`)
- **Budget Pools:** Stage 1 `gemini-4-hydrogen-medium` (`agy`); Stage 2 `claude-sonnet-5-5` (`claude`). Holds until after `Q2W23` and Duane's approval.

## 1. Research Question

Does **`TH-124`** (append-only monotonic compiled `SPEC_cp{k}.toml` in Stage 1 paired with Q3's `TH-123` cross-family Claude Sonnet 5.5 Stage-2 auditor and `cross_family_monotonic_gate`) eliminate `TH-101` v1's regression harm on multi-checkpoint SlopCodeBench (`41.6%` vs `71.9%` CONTROL in Wave 17B) and beat **`CONTROL`**, **`TH-116` (`BoN-2`)**, and standalone **`TH-123`** on **`scb-file_backup`** (`~27pp` headroom above `TH-123`'s `73.03%` med) while maintaining zero regression harm on near-ceiling **`scb-dag_execution`** (`TH-123` `95.10%` med)?

## 2. Design & Arms

- **Benchmarks:**
  - `scb-file_backup` (`v1`, 4 checkpoints, `checkpoint_4`, 89 held-out tests; `delta_min = 0.03`)
  - `scb-dag_execution` (`v1`, 3 checkpoints, `checkpoint_3`, 51 held-out tests; `delta_min = 0.03`)
- **Primary Model (recorded in Theorycraft):** `gemini-4-hydrogen-medium` (`agy`) for Stage 1 build + monotonic `SPEC_cp{k}.toml` compilation; `claude-sonnet-5-5` (`claude`) for Stage 2 cross-family RepoAudit (recorded as `stage2_model` in `run_summary.json` and `manifest.json`, matching `TH-123`).
- **Newly Run Arms (`N = 6` interleaved per benchmark across `CONTROL` and `TH-124` = 24 runs total, sample IDs `s1..s6`, per README 2026-12-08 interleaved-control rule):**
  - `CONTROL` (interleaved in the same launch: `scb-file_backup` `s1..s6`; `scb-dag_execution` `s1..s6`)
  - `TH-124` (`scb-file_backup` `s1..s6`; `scb-dag_execution` `s1..s6`)
- **Reused Arms (existing Theorycraft runs on Hydrogen, used in `ANALYSE` as compute-matched / ablation baselines and ignored by `SMOKE-GATE`):**
  - `TH-116` (`BoN-2`, compute-matched baseline): `N=4` on `scb-file_backup` (med `69.66%`), `N=4` on `scb-dag_execution` (med `92.65%`).
  - `TH-123` (Cross-Family RepoAudit without monotonic compiled specs, Q3 Wave 19): `N=6` on `scb-file_backup` (med `73.03%`, mean `69.48%`), `N=6` on `scb-dag_execution` (med/mean `95.10%`).
  - Historical `CONTROL` (`N=20` / `N=10`) reported for reference only; status-advancing cell verdicts use the interleaved `CONTROL` runs from this wave.
- **Compute-Matched Baseline:** `TH-116` (`BoN-2`) AND `TH-123` (direct ablation baseline isolating the marginal effect of Stage-1 monotonic `SPEC_cp{k}.toml` compilation on top of the identical Stage-2 cross-family auditor).

## 3. Metric, `delta_min`, and Classification Rule

- **Primary Metric:** `overall_pass_rate` (`[0, 1]`, `direction: higher`)
- **Pre-Registered `delta_min`:** **`0.03` (`+3.0pp`)** on both `scb-file_backup` and `scb-dag_execution` (matches Theorycraft's pre-registered `delta_min = 0.03`).
- **Classification Rule (README Measurement Standard):**
  - Report medians, means, Welch 90% CI (`CI90`), exact Mann-Whitney U two-sided `p`, Cliff's `δ`, Hedges' `g`, summed `Stage 1 + Stage 2` token ratio vs `CONTROL` and `TH-123`, and per-checkpoint breakdown (`cp1..cp4` regression check).
  - Zero oracle leakage: Stage 1, Stage 2, and `cross_family_monotonic_gate` never touch held-out `slop-code` tests; official held-out eval runs strictly once on the gate winner.
  - Never reject on `NOISE`; harm = `CI90` entirely below `-0.03`.

## 4. Declared Theory Scope (`TH-124`)

- Multi-checkpoint discrete conformance benchmarks (`scb-file_backup`, `scb-dag_execution`) where evolving requirements across checkpoints risk breaking prior-checkpoint invariants. Explicitly excludes continuous optimization benchmarks (`algotune-*`, `lossy-dna`, `fcs-*`).

## 5. Smoke Rules & Smoke Gate

- **Smoke Design:** `N=1` per newly run arm per benchmark (`s1` for `CONTROL` and `TH-124` on `scb-file_backup` and `scb-dag_execution` = 4 runs interleaved) on `ledger-host`, archived to archive-disk via `lib/archive_run.py --record`.
- **Gate Parameters:** `metric: overall_pass_rate`, `direction: higher`, `floor: 0`, `ceiling: 1`, `cells: none` (4 cells: 2 benchmarks × 2 arms), `allow-budget-timeout: false`.
- **Smoke Gate Failure Conditions:** Any fatal or budget-capped timeout, harness/runtime error, missing score or fallback, score at `floor` (`<= 0`) or `ceiling` (`>= 1`), any oracle leak (`leak: true`), or missing cell fails the gate.
- **N-Counting Rule:** A clean smoke run counts toward `N=6`, so `BATCH` runs the remaining `N-1 = 5` samples per arm per benchmark (`s2..s6` = 20 runs interleaved). If the smoke gate fails or the protocol changes, the smoke is archived as a pilot and `BATCH` runs full `N=6`.
- **Budget Policy:** No spend asks and no token gates; single plan-approval checkpoint on `Q2W22-APPROVE` after smoke gate passes.
