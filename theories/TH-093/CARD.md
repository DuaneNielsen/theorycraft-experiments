# TH-093: Typed Schema + Invariants TOML

- **Theory ID:** `TH-093`
- **Status:** `accepted` (2026-12-08, ledger log by Q1-REQ-REP citing 17 run ids, under README item 5 as amended through 3ceafb7): ACCEPT in 2 powered cells of different families on frontier-spec-ab, Claude (+0.223, CI90 [0.193, 0.254], n 6 vs 7) and Gemini (+0.185, CI90 [0.166, 0.205], n 11 vs 20); pooled Hedges g 5.32, CI90 [4.05, 6.59]; also ACCEPT vs the TH-116 BoN-2 baseline in both. bitemp-policy/Claude REJECT is saturated (headroom 0.0) and does not count. Not replicated on a second benchmark: Q1W6 found none usable (mvcc-ssi and frontier-plan-engine both NO-GO). Pre-2026-12-08 cells are flagged reused-control and legacy-ungated; verdicts stand.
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

## Q1W2 2x2 on frontier-spec-ab (2026-12-07, Sonnet 5.5, N=6/cell, hidden `s_test`, `delta_min = 0.05`): the confound is resolved

- **The flagship lift is information, not format.** Cells: CONTROL (degraded prose) mean 0.721; TH-093 0.946; TOML-FROM-PROSE (TOML format, prose info) 0.755; PROSE-FROM-TOML (prose format, TOML info) 0.946.
- Format at prose info (TOML-FROM-PROSE vs CONTROL): +3.4 pp, CI90 [-0.1, +6.9], MW-U p 0.115, Cliff +0.56, `NOISE`. Format at TOML info (TH-093 vs PROSE-FROM-TOML): +0.0 pp, CI90 [-2.7, +2.7], p 1.0, `NOISE`.
- Information in prose (PROSE-FROM-TOML vs CONTROL): +22.6 pp, CI90 [+19.4, +25.7], p 0.0022, Cliff +1.00, `SIGNIFICANT_GAIN`. Information in TOML (TH-093 vs TOML-FROM-PROSE): +19.1 pp, CI90 [+16.0, +22.2], p 0.0022, Cliff +1.00, `SIGNIFICANT_GAIN`. Interaction -3.4 pp, `NOISE` (perm. p 0.25).
- Failure overlap: the prose-information cells fail the same seven hidden tests in 6/6 runs (hid_03, 08, 12, 14, 24, 28, 31); TOML-information cells nearly never do. Failures group by information; format does not move them.
- DL meta of the format effect across Q1W1 bitemp degraded (-3.9 pp) and the two Q1W2 format contrasts: +0.6 pp, CI90 [-2.2, +3.4], I2 48%, k=3. Pooled format effect about zero.
- Costs: TH-093 vs CONTROL 1.09x tokens, 1.42x wall; format at TOML info 0.94x / 0.95x.
- Consequence: the +22 pp is attributable to what the TOML specifies, not to TOML syntax. Complete prose with the same atoms does the same. TOML still helps as a forcing function for completeness, but the card should not claim a format effect. A few pp of format effect at prose information is not excluded (CI reaches +6.9 pp).
- Runs: `fs-control_prose-s1..s6`, `fs-th093_typed_toml-s1..s6`, `fs-toml_from_prose-s1..s6`, `fs-prose_from_toml-s1..s6` (all `-claude-sonnet-5-5`).
- Analysis: `experiments/2026-12-07-q1w2-frontier-spec-ab-2x2/RESULTS.md`.

## Q1W4 on frontier-spec-ab, Neon (2026-12-08, `gemini-4-neon-medium` via agy, N=4/arm, samples s5 to s8, hidden `s_test`, `delta_min = 0.05`)

- Information-not-format replicates on a second model (no PROSE-FROM-TOML cell, so format at TOML information and the interaction are not tested). CONTROL mean 0.8088; TH-093 0.9706 (zero variance, 4/4 runs fail one test); TOML-FROM-PROSE 0.8162.
- TH-093 vs CONTROL +16.2 pp, CI90 [+12.7, +19.6], MW-U p 0.029 (minimum at 4 vs 4), Cliff +1.00, `SIGNIFICANT_GAIN`, at 0.90x ledger tokens (0.91x with thinking) and 0.90x wall. TOML-FROM-PROSE vs CONTROL +0.7 pp, CI90 [-2.7, +4.2], `NOISE`. TH-093 vs TOML-FROM-PROSE +15.4 pp, `SIGNIFICANT_GAIN` (Sonnet: +19.1 and +3.4).
- TH-093 is the efficient reference: it matches the v2 completeness pass (TH-122) on score at 0.38x its tokens.
- Status unchanged (no written promotion rule; see "Theory status after Q1W3" in the Q1W3 RESULTS.md).
- Runs: `fs-{control_prose,th093_typed_toml,toml_from_prose}-s{5..8}-gemini-4-neon-medium`. s1 pilot (420 s) excluded.
- Analysis: `experiments/2026-12-08-q1w4-frontier-spec-ab-neon/RESULTS.md`.
