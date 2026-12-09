# TH-124: Monotonic Compiled Spec (`TH-101 v2`) + Cross-Family Stage-2 Auditor (`TH-123`)

- **Theory ID:** `TH-124`
- **Status:** `testing`
- **Reference Citation:** Extends `TH-101` (Self-Compiled Typed TOML) + `TH-123` (Cross-Family RepoAudit, Claude Sonnet 5.5 auditing Hydrogen Stage 1)
- **Relevant Benchmarks:** `scb-file_backup`, `scb-dag_execution`
- **Declared Scope:** Multi-checkpoint discrete conformance systems (`scb-file_backup`, `scb-dag_execution`) where evolving requirements risk breaking prior-checkpoint invariants.

## Hypothesis

In Wave 17B, `TH-101` v1 (per-checkpoint `SPEC.toml` compilation) caused `SIGNIFICANT_HARM` on `scb-file_backup` (`41.6%` vs `71.9%` CONTROL, `p=0.0032`): all 5 runs passed `90%` (`18/20`) of Checkpoint 4 new features, but failed `74%` (`50/68`) of prior-checkpoint regression tests (`cp1`: `4/32`, `cp2`: `1/18`) because rewriting `SPEC.toml` per checkpoint over-normalized earlier schemas and dropped backward-compatibility invariants.

Meanwhile, Q3's Wave 19 (`TH-123`) showed that replacing same-model Stage-2 RepoAudit with a cross-family Stage-2 auditor (`claude-sonnet-5-5` auditing Hydrogen's frozen `stage1/` snapshot, gated on public checks + unmodified Stage-1 self-test overlay) eliminated near-ceiling regression harm on `scb-dag_execution` (`95.10%` med/mean vs `92.75%` CONTROL, `p=0.0238` vs `TH-106`, `+2.45pp` vs `BoN-2`) and hit `73.03%` med on `scb-file_backup` (still leaving `~27pp` headroom).

`TH-124` combines both insights cleanly:
1. **Stage 1 (Append-Only Monotonic Compiled Spec, `gemini-4-hydrogen-medium`):** At each checkpoint `k`, freeze all prior `SPEC_cp1.toml .. SPEC_cp{k-1}.toml` files as read-only immutable invariants (`chmod 0444`), compile ONLY the delta for checkpoint `k` into `SPEC_cp{k}.toml` (explicitly preserving every prior CLI flag, exit code, schema field, and behavior), and implement checkpoint `k` against the prose + cumulative `SPEC_cp1..cp{k}.toml` while preserving prior-checkpoint self-tests.
2. **Stage 2 (Cross-Family Stage-2 Auditor, `claude-sonnet-5-5`, reusing `TH-123`):** Copy frozen `stage1/` → `stage2/`. Run `claude-sonnet-5-5` `TH-106` RepoAudit against the prose + cumulative `SPEC_cp1..cp{k}.toml`, gated by Q3's `cross_family_monotonic_gate` (valid, zero regressions on public checks, zero regressions on unmodified Stage-1 self-tests, non-decreasing public score; `SPEC_cp*.toml` excluded from `find_modified_code_files()`).
3. **Attribution:** Compare `TH-124` against reused Theorycraft baselines `CONTROL`, `TH-116` (`BoN-2`), AND `TH-123` (same cross-family auditor without monotonic compiled specs) to measure whether monotonic compiled specs add lift on top of `TH-123` while preserving zero regression harm on `scb-dag_execution`.

## Q2W22 Pilot Smoke Diagnosis (2026-12-08)

- **Smoke runs (preserved intact & archived on archive-disk):** `run-001105-scb-file-backup-th-124` (`36/89`, `40.45%` vs interleaved `CONTROL` `run-001104` `62/89`, `69.66%`) and `run-001109-scb-dag-execution-th-124` (`43/51`, `84.31%` vs interleaved `CONTROL` `run-001108` `44/51`, `86.27%`).
- **Root cause (`experiments/2026-12-08-q2w22-th124-monotonic-spec-xfamily/SMOKE_DIAGNOSIS.md`, `b23aad3`, Theorycraft log `log-f6e036b54e59493cbc53985a8c28b016`):** All `29/29` lost regression tests on `scb-file_backup` failed on identical CP3 eager `destination` validation when `--backup` was omitted, because CP1/CP2 prose examples (`destination: ignored://sink`) were dropped during prose→TOML compilation and never replayed as executable fixtures.
- **Ruling:** Duane ruled `revise` on `monorepo/Q2W22-APPROVE-DIAGNOSED` (2026-12-09). Revised mechanism (adding frozen executable prior-checkpoint prose fixtures + mandatory replay across checkpoints and Stage-2 audit) registered cleanly as **`TH-125`** for wave `Q2W22R2`.
