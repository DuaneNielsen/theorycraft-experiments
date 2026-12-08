# Wave 20 Pre-Registration: Harder Conformance Benchmark (`smt-uflra`)

- **Initiative:** `Q3-VERIFY-DEBUG` (`Q3-M-W20-SMT-UFLRA`, approved by Duane via `Q3-ASK-W20-APPROVAL`, confirmed by MGR)
- **Question:** Does `TH-106` RepoAudit outperform `CONTROL` and compute-matched `TH-116` (`BoN-2`) on the harder Z3-verified Rust SMT solver conformance benchmark (`smt-uflra`, 390 problems across `QF_UFLRA`/`QF_UFLIA`/`QF_AUFLIA`)?
- **Benchmark:** `smt-uflra` (`oracle_pass_rate`, 390 Z3-verified problems, `delta_min = 0.02` set in Theorycraft)
- **Model:** `gemini-4-hydrogen-medium` (`agy`) on `ledger-host`
- **Arms & Sample Size (`N=6` per arm, clean smoke counts toward `N`):**
  - `CONTROL`: 4 additional runs (topping up existing `N=2` ok Hydrogen controls to `N=6`)
  - `TH-106` (RepoAudit): `N=6`
  - `TH-116` (`BoN-2`, 2-program save + 8-check spec-derived public `argmax`): `N=6`
- **Smoke Gate:** 2 runs (`1` `CONTROL` + `1` `TH-106`, est `~0.95M` H2M tokens, ±30% gate `<= 1.24M`), archived with `--record`.
- **Budget & Quota Guardrail:** Pre-approved `~7.0M` H2M tokens while `gemini-agy` weekly pool stays `>45%` (currently `55%`).
