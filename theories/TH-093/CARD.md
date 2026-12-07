# TH-093: Typed Schema + Invariants TOML

- **Theory ID:** `TH-093`
- **Status:** `accepted`
- **Relevant Benchmarks:** `frontier-spec-ab`, `minimail-spec-ab`, `bitemp-policy`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab`, `minimail-spec-ab`, `bitemp-policy`

## Hypothesis

Replace narrative prose requirements with a machine-readable typed TOML contract declaring exact data schemas, error codes, ordering rules, and formal invariants. Hypothesis: unambiguous typed contracts eliminate hidden corner-case failures.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._

## Q1W1 2x2 on bitemp-policy (2026-12-07, Sonnet 5.5, N=4/arm, hidden `s_test`, `delta_min = 0.05`)

- `TH-093` TOML vs prose at **matched degraded information**: -3.9 pp, CI90 [-11.4, +3.6], MW-U p 0.657, Cliff -0.38, `NOISE` (TOML-degraded .925 .925 .980 .825 vs prose-degraded .925 .925 .980 .980). Pooled with the 3 smoke prose-degraded runs: -3.5 pp, `NOISE`. Tokens 0.76x, wall 0.66x vs prose-degraded.
- At **full information**: -0.5 pp (every TOML run lost `T1-028`), sub-delta `NOISE`, ceiling as expected. Theorycraft's `SIGNIFICANT_HARM` for this pair is a degenerate zero-variance CI that ignores `delta_min`.
- Interaction (format x information): -3.4 pp, `NOISE` (permutation p 0.63).
- **Not a refutation.** Headroom under degraded prose is only ~5-7.5 pp, so `NOISE` here is not evidence of no format effect (see Q1 doc). DL random-effects across `frontier-spec-ab` (+22.1 pp) and `bitemp-policy` degraded (-3.9 pp): +9.2 pp, CI90 [-12.1, +30.6], I2 97%, k=2, so no pooled claim.
- The `frontier-spec-ab` information confound stays open: whether the +22 pp lift is format or information is not separated by this wave.
- Failure modes: the TOML spec fixed the error-envelope decision (4/4) that prose-degraded got wrong in 2/4, but failed proof/diff payload shapes in 3/4. It fails a different test set than degraded prose (5 shared of 48 in the union; the 4 shared are the `T1-019/027/028/029` validation floor).
- Runs (Theorycraft ledger): TOML-degraded `run-000931..000934`, TOML-full `run-000891`, `run-000928..000930`; prose-degraded `run-000921..000924` (+ smoke `run-000900`, `000903`, `000904`); prose-full `run-000890`, `run-000925..000927`.
- Analysis: `experiments/2026-12-07-q1w1-bitemp-transfer/q1w1_2x2_analysis.txt`.
