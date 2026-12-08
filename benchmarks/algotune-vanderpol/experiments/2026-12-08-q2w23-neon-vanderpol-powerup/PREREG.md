# Wave 23 Pre-Registration (`Q2W23`): Neon `algotune-vanderpol` (`1800s`) Power-Up

- **Wave ID:** `Q2W23` (`monorepo/Q2W23-WAVE`, initiative `Q2-AGENT-WORKFLOW`)
- **Date:** `2026-12-08`
- **Authorized By:** MGR under Duane's delegation (2026-12-07 21:34 PST)
- **Experiment Dir:** `experiments/2026-12-08-q2w23-neon-vanderpol-powerup`
- **Execution Host:** `ledger-host` (reverse SSH tunnel to `devhost:4190`, rsync back to `devhost` before `lib/archive_run.py --record`)

## 1. Research Question

Does **`TH-097`** (Hardened Clean-Slate Distilled Restart with Public `argmax`) beat compute-matched **`TH-120`** (`BoN-3` Independent + Public `argmax`) and **`CONTROL`** on **`algotune-vanderpol`** under **`gemini-4-neon-medium`** at a **`1800s` per-round timeout** when powered by **`+3` new runs per arm** (bringing total sample size from Wave 20's `N=4` attempted / `n=3v4` ok, where `TH-097` beat `TH-120` with zero overlap at `p=0.0571` and `0.81×` tokens, to **`N=7` attempted / `N=6+` ok per arm**)?

## 2. Design & Arms

- **Benchmark:** `algotune-vanderpol` (`v1`, `ode_stiff_vanderpol`)
- **Model:** `gemini-4-neon-medium` (`agy`)
- **Per-Round Timeout:** `1800s` on every arm (`CONTROL`: 1×1800s; `TH-120`: 3×1800s; `TH-097`: 2×1800s + 300s distillation)
- **Newly Run Arms (`N = 3` new samples per arm, sample IDs `s5, s6, s7` = 9 new runs total):**
  - `CONTROL` (`s5, s6, s7`)
  - `TH-120` (`BoN-3`, compute-matched baseline at `~3×` tokens; `s5, s6, s7`)
  - `TH-097` (Hardened Clean-Slate Distilled Restart; `s5, s6, s7`)
- **Reused Arms (Wave 20 Neon `1800s` runs on `algotune-vanderpol`, pooled identically in `ANALYSE`):**
  - `CONTROL` (`N=4` attempted, `3/4 ok`): `run-001036-algotune-vanderpol-control` (`12,799.8×`), `run-001043-algotune-vanderpol-control` (invalid/timeout `1802s`), `run-001059-algotune-vanderpol-control` (`3,333.1×`), `run-001068-algotune-vanderpol-control` (`5,307.4×`)
  - `TH-120` (`N=4` attempted, `4/4 ok`): `run-001038-algotune-vanderpol-th-120` (`9,411.2×`), `run-001042-algotune-vanderpol-th-120` (`5,706.7×`), `run-001061-algotune-vanderpol-th-120` (`9,122.6×`), `run-001071-algotune-vanderpol-th-120` (`5,927.4×`)
  - `TH-097` (`N=4` attempted, `3/4 ok`): `run-001037-algotune-vanderpol-th-097` (`25,594.3×`), `run-001041-algotune-vanderpol-th-097` (`10,085.9×`), `run-001063-algotune-vanderpol-th-097` (`15,399.9×`), `run-001073-algotune-vanderpol-th-097` (invalid `4/5` held-out)
- **Compute-Matched Baseline:** `TH-120` (`BoN-3`, matched to `~3×` CONTROL tokens; in Wave 20 `TH-097` used `544k` med tok = `0.81×` of `TH-120`'s `670k` med tok).

## 3. Metric, `delta_min`, and Classification Rule

- **Primary Metric:** `speedup_eval` (`heldout_speedup`, unit `x`, `direction: higher`)
- **Pre-Registered `delta_min`:** **`0.10` (relative `+10%` of cell `CONTROL` median)** — matches Theorycraft benchmark setting (`mode: "relative", delta_min: 0.10`).
- **Classification Rule (README Measurement Standard):**
  - Never compare by bare means; report medians, Welch 90% CI (`CI90`), exact Mann-Whitney U two-sided `p`, Cliff's `δ`, token ratio (`med_tok_treat / med_tok_base`), round timeout counts, and `R2` public win rate.
  - Zero oracle leakage: isolated round directories, public-only `argmax` selection, held-out evaluation runs strictly once on the selected winner.
  - Primary attribution test: `TH-097` vs compute-matched `TH-120` (`BoN-3`) AND `TH-097` vs `CONTROL` on the pooled `1800s` Neon `algotune-vanderpol` set (`Wave 20 + Q2W23`, `N=7` attempted per arm). Never reject on `NOISE`; report both `ok`-only and intent-to-treat (failed/invalid count) transparently.

## 4. Declared Theory Scopes

- **`TH-097`:** Continuous numerical / algorithmic optimization benchmarks where substantial algorithmic headroom remains above single-shot `CONTROL` (`algotune-burgers` on Hydrogen, `algotune-vanderpol` on Hydrogen & Neon; explicitly excludes discrete conformance benchmarks and ceiling-saturated cells such as Neon `algotune-burgers`).
- **`TH-120` (`BoN-3`):** Compute-matched independent sampling baseline (`~3×` tokens) on continuous optimization benchmarks with a non-saturating public verifier (`algotune-burgers`, `algotune-vanderpol`).

## 5. Smoke Rules & Smoke Gate

- **Smoke Design:** `N=1` per newly run arm (`s5` for `CONTROL`, `TH-120`, `TH-097` = 3 runs) on `algotune-vanderpol` (`gemini-4-neon-medium`, `1800s` per-round timeout) on `ledger-host`, archived to archive-disk via `lib/archive_run.py --record`.
- **Gate Parameters:** `metric: speedup_eval`, `direction: higher`, `floor: 0`, `ceiling: none`, `cells: none` (full cross product of 1 benchmark × 1 model × 3 arms = 3 cells), `per-benchmark: none`, `allow-budget-timeout: false`.
- **Smoke Gate Failure Conditions:** Any fatal timeout (no valid score), any budget-capped timeout (`allow-budget-timeout: false`, including a multi-round run whose Round 2 timed out), any harness/runtime error, missing score or fallback, any cell at `floor` (`<= 0`), any oracle leak (`leak: true`), or any missing newly run cell fails the gate and blocks `APPROVE` and `BATCH`.
- **N-Counting Rule:** A clean smoke run (`smoke-gate` pass) counts toward `N=3`, so `BATCH` runs the remaining `N-1 = 2` samples per arm (`s6, s7` = 6 runs). If the smoke gate fails or the protocol changes after smoke, the smoke runs are archived as a pilot and `BATCH` runs the full `N=3` (`s5, s6, s7`).
- **Budget Policy:** No spend asks and no token gates (tokens reported in `gate.summary` for information only). Stop and alert MGR only if `gemini-agy` pool drops below 40%.
