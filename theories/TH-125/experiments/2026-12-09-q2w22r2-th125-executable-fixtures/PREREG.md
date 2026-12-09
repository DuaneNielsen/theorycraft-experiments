# Wave 22R2 Pre-Registration (`Q2W22R2`): `TH-125` Monotonic Compiled Spec + Executable Prior-Checkpoint Prose Fixtures + Cross-Family Stage-2 Auditor

- **Wave ID:** `Q2W22R2` (`monorepo/Q2W22R2-WAVE`, initiative `Q2-AGENT-WORKFLOW`)
- **Date:** `2026-12-09`
- **Experiment Dir:** `experiments/2026-12-09-q2w22r2-th125-executable-fixtures`
- **Execution Host:** `ledger-host` (inside `research.slice`, reverse SSH tunnel to `devhost:4190`, rsync back to `devhost` before `lib/archive_run.py --record`, `EMCP_QUESTION=Q2`)
- **Budget Pools:** Stage 1 `gemini-4-hydrogen-medium` (`agy`); Stage 2 `claude-sonnet-5-5` (`claude`). Batch waits for Duane's approval on `Q2W22R2-APPROVE` after smoke gate passes.

## 1. Research Question & Motivation

Does **`TH-125`** (append-only frozen `SPEC_cp{1..k}.toml` **plus** frozen executable prior-checkpoint prose CLI fixtures `legacy_fixtures_cp{1..k}.py` with mandatory post-build & Stage-2 replay, paired with `claude-sonnet-5-5` Stage-2 RepoAudit) eliminate `TH-124` v1's 29-test CP3 regression failure and beat **`CONTROL`**, **`TH-116` (`BoN-2`)**, and **`TH-123`** on **`scb-file_backup`** and **`scb-dag_execution`** in **`jeffreys_net_bits`**?

**Why `TH-125` revises `TH-124` (`SMOKE_DIAGNOSIS.md`, `b23aad3`):**
In `Q2W22` v1 smoke, `TH-124` dropped from `62/89` (`CONTROL`) to `36/89` on `scb-file_backup`. Forensic transcript & binary reproduction proved all `29/29` lost regression tests failed on one CP3 defect: `SPEC_cp1/cp2.toml` dropped the concrete prose example `destination: ignored://sink` (without `--backup`), `SPEC_cp3.toml` encoded `format = "backup://[relative_path]"` without stating when validation applies, CP3 build validated `destination` eagerly in `load_schedule()`, and Stage-2 Sonnet 5.5 had no executable legacy fixture to catch it. `TH-125` directly fixes all three links:
1. Compile each checkpoint's concrete prose examples into frozen executable CLI fixtures (`legacy_fixtures_cp{k}.py`, `chmod 0444` after checkpoint `k`).
2. Whenever a later checkpoint narrows an accepted field, require `SPEC_cp{k}.toml` to explicitly state when the new validation applies (compatibility rule preserving prior-checkpoint invocations).
3. Replay ALL frozen prior-checkpoint fixtures (`legacy_fixtures_cp1..cp{k-1}.py`) plus `legacy_fixtures_cp{k}.py` after every checkpoint build AND during Stage-2 Sonnet 5.5 audit + gate.

## 2. Design & Arms

- **Benchmarks:**
  - `scb-file_backup` (`v1`, 4 checkpoints, `checkpoint_4`, 89 held-out binary tests; official scorer `jeffreys_net_bits`, `delta_min = 11.4 bits`)
  - `scb-dag_execution` (`v1`, 3 checkpoints, `checkpoint_3`, 51 held-out binary tests; official scorer `jeffreys_net_bits`, `delta_min = 4.6 bits`)
- **Primary Model (recorded in Theorycraft):** `gemini-4-hydrogen-medium` (`agy`) for Stage 1 build + monotonic spec/fixture compilation; `claude-sonnet-5-5` (`claude`) for Stage 2 cross-family RepoAudit (recorded as `stage2_model` in `run_summary.json` and `manifest.json`, matching `TH-123`/`TH-124`).
- **Newly Run Arms (`N = 6` interleaved per benchmark across `CONTROL` and `TH-125` = 24 runs total, sample IDs `s1..s6`, per README 2026-12-08 interleaved-control rule):**
  - `CONTROL` (interleaved in the same launch: `scb-file_backup` `s1..s6`; `scb-dag_execution` `s1..s6`)
  - `TH-125` (`scb-file_backup` `s1..s6`; `scb-dag_execution` `s1..s6`)
- **Reused Arms (existing Theorycraft runs on Hydrogen, used in `ANALYSE` as compute-matched / ablation baselines and ignored by `SMOKE-GATE`):**
  - `TH-116` (`BoN-2`, compute-matched baseline): `N=4` on `scb-file_backup`, `N=4` on `scb-dag_execution`.
  - `TH-123` (Cross-Family RepoAudit without monotonic specs/fixtures, Q3 Wave 19): `N=6` on `scb-file_backup`, `N=6` on `scb-dag_execution`.
  - `TH-124` (v1 pilot smoke without executable prior-checkpoint fixtures: `run-001105-scb-file-backup-th-124`, `run-001109-scb-dag-execution-th-124`) for before/after ablation comparison.
  - Historical `CONTROL` (`N=21` / `N=11`) reported for reference; status-advancing cell verdicts use interleaved `CONTROL` runs from this wave.
- **Compute-Matched Baselines:** `TH-116` (`BoN-2`) AND `TH-123` (isolating the marginal lift of monotonic compiled specs + executable prior-checkpoint prose fixtures on top of the identical Stage-2 cross-family auditor).

## 3. Metric, `delta_min`, and Classification Rule

- **Primary Official Metric:** `jeffreys_net_bits` (`direction: higher`, official Theorycraft scorer on both binary batteries).
- **Pre-Registered `delta_min`:**
  - `scb-file_backup`: **`11.4 bits`** (matches Theorycraft's live `delta_min = 11.4 bits`)
  - `scb-dag_execution`: **`4.6 bits`** (matches Theorycraft's live `delta_min = 4.6 bits`)
- **Secondary Diagnostic Metrics:** `overall_pass_rate` (`[0, 1]`, used for per-checkpoint `cp1..cp4` Core/Func/Regr regression breakdown and smoke floor/ceiling bounds), `log_gap_score` (bits-grounded progress), summed Stage-1 + Stage-2 token ratio vs `CONTROL` and `TH-123`.
- **Classification Rule (README Measurement Standard):**
  - Report medians, means, exact Hodges–Lehmann CI90 + exact Mann–Whitney U two-sided `p` + Cliff's `δ` (non-parametric primary for multimodal runs), cluster bootstrap CI90 on mean bits, Welch CI90 (for Theorycraft parity), and Theorycraft `rule-advice` verdict.
  - Zero oracle leakage: Stage 1, Stage 2, fixture replay, and `cross_family_monotonic_gate` never touch held-out `slop-code` tests; official held-out eval runs strictly once on the gate winner.
  - Never reject on `NOISE`; harm = CI90 entirely below `-delta_min`.

## 4. Declared Theory Scope (`TH-125`)

- Multi-checkpoint discrete conformance benchmarks (`scb-file_backup`, `scb-dag_execution`) where evolving requirements across checkpoints risk breaking prior-checkpoint invariants. Explicitly excludes continuous optimization benchmarks (`algotune-*`, `lossy-dna`, `fcs-*`).

## 5. Smoke Rules & Smoke Gate

- **Smoke Design:** `N=1` per newly run arm per benchmark (`s1` for `CONTROL` and `TH-125` on `scb-file_backup` and `scb-dag_execution` = 4 runs interleaved) on `ledger-host` inside `research.slice`, archived to archive-disk via `lib/archive_run.py --record`.
- **Gate Parameters:** `metric: overall_pass_rate` (so floor/ceiling bounds are strictly `[0, 1]`), `direction: higher`, `floor: 0`, `ceiling: 1`, `cells: none` (4 cells: 2 benchmarks × 2 arms), `allow-budget-timeout: false`. Smoke report also prints `jeffreys_net_bits` and per-checkpoint `cp1..cp4` regression breakdown for immediate diagnostic check.
- **Smoke Gate Failure Conditions:** Any fatal or budget-capped timeout, harness/runtime error, missing score or fallback, score at `floor` (`<= 0`) or `ceiling` (`>= 1`), any oracle leak (`leak: true`), or missing cell fails the gate.
- **N-Counting Rule:** A clean smoke run counts toward `N=6`, so `BATCH` runs the remaining `N-1 = 5` samples per arm per benchmark (`s2..s6` = 20 runs interleaved). If the smoke gate fails or the protocol changes, the smoke is archived as a pilot and `BATCH` runs full `N=6`.
- **Budget Policy:** No spend asks and no token gates; single plan-approval checkpoint on `Q2W22R2-APPROVE` after smoke gate passes.
