# Wave 25 Pre-Registration: Q3 Elimination Sweep (`TH-057`, `TH-107`, `TH-108`, `TH-110`)

- **Wave ID:** `Q3W25` (`wave25-smoke` + `wave25-q3-elim`)
- **Initiative:** `Q3-VERIFY-DEBUG`
- **Host:** `ledger-host` (inside `research.slice`, reverse SSH tunnel to `devhost:4190`, results rsynced back to `devhost` before `lib/archive_run.py --record`)
- **Date:** 2026-12-09

## 1. Research Question

Across our two highest-sensitivity, lowest-variance, zero-crash-tail Q3 binary conformance benchmarks (`frontier-spec-ab` and `ircv3`), do any of the four Q3 `inconclusive` post-build verification/review theories (`TH-057` MutGen, `TH-107` SWE-Review, `TH-108` Counterfactual Proof-of-Bug Review Filter, `TH-110` Agentic Symbolic Execution Review) clear `delta_min` over freshly interleaved `gemini-4-hydrogen-medium` `CONTROL`, or should they be eliminated (`rejected`) under `README.md` Measurement Standard item 5?

## 2. Experimental Design (Fixed Before Any Run)

- **Benchmarks (2 non-saturated, zero-crash-tail `binary_battery` suites):**
  1. `frontier-spec-ab` (`v1`, 34 hidden + 16 visible tests, `official_scorer = jeffreys_net_bits`, `delta_min = 8.4 bits` / `0.05` `s_test`; control `SD = 2.70 bits`, `n_req = 2`, `headroom = 38.7 bits`).
  2. `ircv3` (`v1`, 206 pinned `irctest` tests, `official_scorer = jeffreys_net_bits`, `delta_min = 2.9 bits` / `0.005` `pass_rate`; control `SD = 4.16 bits`, `headroom = 31.3 bits`).
- **Model (single pool, Antigravity only, zero Claude tokens):** `gemini-4-hydrogen-medium` (`agy`).
- **Newly Run Arms (interleaved 1-for-1 per sample in the same launch):**
  - `CONTROL` (single-stage build baseline)
  - `TH-057` (Meta ACH / MutGen Mutation-Guided Hardening — Stage 1 build + Stage 2 mutation-guided hardening)
  - `TH-107` (SWE-Review: Closed-Loop Repo-Exploring PR Review — Stage 1 build + Stage 2A repo-exploring review + Stage 2B revise & verify)
  - `TH-108` (Counterfactual Proof-of-Bug Review Filter — Stage 1 build + Stage 2A proof-of-bug reviewer + Stage 2B fix execution-proven bugs only)
  - `TH-110` (Agentic Symbolic Execution Review — Stage 1 build + Stage 2 path-condition/symbolic review & fix)
- **Sample Size (`N` per arm per benchmark):** `N = 6` per arm per benchmark (`60` runs total = `10` clean smoke runs as sample 1 + `50` batch runs as samples `2..6`), giving each of the 4 theories **2 powered interleaved cells (`k = 2`)** in a single wave.
- **Reused Compute-Matched Baseline Arm (analysis only, not re-run):** `TH-116` (`BoN-2`, ~2× control tokens) on `gemini-4-hydrogen-medium`:
  - `frontier-spec-ab`: `fs-w16g-th116-s1`, `fs-w16g-th116-s2`, `fs-w16g-th116-s3`, `fs-w16g-th116-s4`
  - `ircv3`: `ircv3-w16b-th-116-h2m-s1`, `ircv3-w16b-th-116-h2m-s2`, `ircv3-w16b-th-116-h2m-s3`, `ircv3-w16b-th-116-h2m-s4`
- **Declared Scope (all 4 theories under test):** Post-build verification/review hardening on discrete conformance benchmarks (`frontier-spec-ab`, `ircv3`) under `gemini` family (`gemini-4-hydrogen-medium`).

## 3. Statistical Analysis & Classification Rule

Per `README.md` Measurement Standard item 5:
- **Per-cell contrast (each theory vs interleaved `CONTROL` and vs reused `TH-116` `BoN-2`):** Two-sided 90% Welch t-interval (`CI90`), Hedges' `g`, exact Mann-Whitney U `p`, and Cliff's `δ` on official `jeffreys_net_bits` (`delta_min = 8.4 bits` on `frontier-spec-ab`, `2.9 bits` on `ircv3`) and secondary `pass_rate` (`delta_min = 0.05` on `frontier-spec-ab`, `0.005` on `ircv3`).
- **Per-cell verdict:**
  - `ACCEPT`: `CI90_low > 0` and `CI90_high >= delta_min` (non-saturated, gated).
  - `REJECT`: `CI90_high < delta_min` (only counted toward theory rejection if the cell is not saturated).
  - `INCONCLUSIVE`: otherwise (never reject on noise).
- **Cross-cell meta-analysis & elimination:** DerSimonian-Laird random-effects pooled Hedges' `g` across `k = 2` powered interleaved cells per theory. A theory with `2` powered `REJECT` cells (or `significant_harm`, or pooled `REJECT` across `k = 2` powered cells) is moved to **`rejected`** in Theorycraft via a status-change log citing all ok run IDs matching `GET /api/v1/theories/<id>/rule-advice`.

## 4. Smoke & Gate Rules

- **Smoke design:** `N = 1` per newly run arm per benchmark (`10` runs total: `5` on `frontier-spec-ab` + `5` on `ircv3`), launched interleaved on `ledger-host` with `question=Q3` and `stage=scored`, archived to `/data/archive/research-evidence/<benchmark>/<run_id>` with `--record`. Every smoke row carries `tokens_by_pool: {"Antigravity": <tokens>}`.
- **Metric & bounds:** `pass_rate` (`s_test` for `frontier-spec-ab`, `passed/206` for `ircv3`), `direction = higher`, `floor = 0` (`auto`), `ceiling = 1` (`auto`). `per-benchmark = none`, `cells = none` (full `2 × 1 × 5` grid).
- **Timeout rule:** `allow_budget_timeout = false`. Any timeout, error, missing score, fallback, leak, cell at floor (`0.0`) or ceiling (`1.0`), or missing newly run cell fails `Q3W25-SMOKE-GATE`.
- **N counting rule:** Clean smoke runs passing `Q3W25-SMOKE-GATE` count toward `N` (`BATCH` runs `N - 1 = 5` more per arm per benchmark, samples `2..6`, 50 runs total, target `<= 15M` Antigravity tokens). If the smoke gate fails or the protocol changes after smoke, failed smoke runs are archived as `pilot` and `BATCH` runs the full `N = 6`.
- **Plan approval:** After `Q3W25-SMOKE-GATE` passes, `node plans/scripts/raise-approve.mjs research/Q3W25-` raises one plan-approval decision ask (`research/Q3W25-APPROVE-ASK`) to agent MGR with per-pool token estimates (`tokens_by_pool`). No separate spend asks or token gates.
