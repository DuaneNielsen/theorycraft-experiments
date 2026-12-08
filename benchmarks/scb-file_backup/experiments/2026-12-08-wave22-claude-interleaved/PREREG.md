# Pre-Registration — Wave 22 (`Q3W22`): Interleaved-Control Claude Sonnet 5.5 Re-Test of `TH-106` & `TH-116`

**Date:** 2026-12-08  
**Initiative:** `Q3-VERIFY-DEBUG` (`research/Q3W22-WAVE`)  
**Resolves Backlog Nodes:** `Q3-BACKLOG-W17-CLAUDE-TH106`, `Q3-BACKLOG-W17-CLAUDE-TH116` (per research `README.md` item 5 interleaved-control rule, commit `2110800`)  
**Host:** `ledger-host` (over SSH with reverse tunnel to Theorycraft `:4190`, rsynced back to `devhost` for `lib/archive_run.py --record` to `/data/archive/research-evidence/`)

---

## Research Question
Does `TH-106` (RepoAudit) beat **interleaved `CONTROL`** and compute-matched **`TH-116` (`BoN-2`)** on **Claude Sonnet 5.5** (`claude-sonnet-5-5`) across `scb-file_backup` and `frontier-spec-ab` when controls run in the same launch?

## Experimental Design
- **Model Under Test (Pinned):** `claude-sonnet-5-5` (via `claude -p --model claude-sonnet-5-5`, Claude budget pool).
- **Benchmarks & `delta_min`:**
  - `scb-file_backup` (`v1`, 89 held-out tests, `delta_min = 0.03`, metric `pass_rate`, direction `higher`, floor `0`, ceiling `1`).
  - `frontier-spec-ab` (`v1`, 34 held-out prose conformance tests, `delta_min = 0.05` in Theorycraft / wave default `0.03`, metric `pass_rate`, direction `higher`, floor `0`, ceiling `1`).
- **Newly Run Arms (6 cells total = 2 benchmarks × 1 model × 3 arms):**
  - `CONTROL`: Single-pass `claude-sonnet-5-5` build (interleaved in the same launch as `TH-106` and `TH-116`).
  - `TH-106` (RepoAudit): Stage 1 `claude-sonnet-5-5` build + Stage 2 demand-driven call-graph/dataflow audit & repair (`claude-sonnet-5-5`).
  - `TH-116` (`BoN-2`, compute-matched baseline ~2× tokens): Two independent `claude-sonnet-5-5` Stage-1 builds; winner selected strictly on local public checks (16-case Wave 15 public suite on `scb-file_backup`; public check on `frontier-spec-ab`).
- **Reused Arms:** `none` (zero reused controls; all 3 arms run interleaved in this wave so the Claude cells for `TH-106` and `TH-116` are no longer flagged `reused-control`).
- **Sample Size (`N`):** `N = 6` runs per cell (`36` runs total across the 6 cells).
- **Compute-Matched Baseline:** `TH-116` (`BoN-2`, matched to `TH-106`'s ~1.8–2.3× token budget).

## Declared Theory Scopes
- **`TH-106` (RepoAudit):** Claims positive conformance lift (`>= delta_min`) over `CONTROL` without exceeding `TH-116` token cost on multi-file conformance benchmarks (`scb-file_backup`, `frontier-spec-ab`) under `claude-sonnet-5-5` (and across Gemini/Claude families).
- **`TH-116` (`BoN-2`):** Compute-matched 2× sampling control claiming positive lift over `CONTROL` on `scb-file_backup` and `frontier-spec-ab` under `claude-sonnet-5-5`.

## Smoke & Gate Rules
- **Smoke Design:** `N = 1` per newly run cell (`6` smoke runs: `{scb-file_backup, frontier-spec-ab} × {CONTROL, TH-106, TH-116}`) on `ledger-host`, archived to `/data/archive/research-evidence/` via `lib/archive_run.py --record`.
- **Metric & Bounds:** `metric = pass_rate`, `direction = higher`, `floor = 0`, `ceiling = 1`, `allow_budget_timeout = false`.
- **N Rule:** Clean smoke runs that pass `SMOKE-GATE` count toward `N = 6` (so `BATCH` runs `N - 1 = 5` more per cell, continuing sample indices `2..6`). If `SMOKE-GATE` fails or the protocol changes, failed smoke runs are archived as pilots and `BATCH` runs the full `N = 6`.
- **Smoke Gate Failure Conditions:** Any fatal timeout (no valid score), budget-capped timeout (`allow_budget_timeout = false`), error, missing score or fallback, cell at floor (`0`) or ceiling (`1`), data/oracle leak, or missing newly run cell fails `SMOKE-GATE` and blocks `APPROVE` and `BATCH`.
- **No spend asks and no token gates:** Tokens are reported in the smoke gate summary for information only; `APPROVE` is the single plan-approval checkpoint (answered by MGR under Duane's delegation).

## Statistical & Classification Plan (README Measurement Standard)
- Primary metric: `pass_rate` (`passed / total`).
- For each cell (`TH-106` vs `CONTROL`, `TH-116` vs `CONTROL`, `TH-106` vs `TH-116`):
  - Compute median, mean ± SD, Welch's 90% CI (`CI90`), Hedges' `g`, exact two-sided Mann-Whitney U `p`, Cliff's `δ`, token ratio, and DerSimonian-Laird random-effects pooled meta-analysis across the wave's cells.
  - Classification per cell against `delta_min` (`0.03` on `scb-file_backup`, `0.05` on `frontier-spec-ab`):
    - **`ACCEPT`**: `CI90_low >= delta_min` (and beats compute-matched `TH-116` where token ratio >= 1.5×).
    - **`SIGNIFICANT_HARM`**: `CI90_high < 0`.
    - **`REJECT`**: `CI90_high < delta_min` (and `>= 0`).
    - **`INCONCLUSIVE`**: `CI90` straddles `delta_min`.
- Reconcile with Theorycraft `/api/v1/theories/{id}/rule-advice` in `ANALYSE` and attach a Theorycraft theory log citing all Wave 22 run IDs in `WRITEUP`.
