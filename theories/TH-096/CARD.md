# TH-096: Ambig-SWE ask_oracle

- **Theory ID:** `TH-096`
- **Status:** `accepted`
- **Relevant Benchmarks:** `frontier-spec-ab`, `minimail-spec-ab`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab`, `minimail-spec-ab`

## Hypothesis

Give the agent narrative prose PLUS an interactive ask_oracle tool that answers clarifying questions about edge cases before coding. Hypothesis: targeted disambiguation closes the gap between prose and formal specs.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._

## Q1W3 (frontier-spec-ab, Sonnet 5.5, N=6, sandboxed, `agy` oracle)

Full analysis: [`experiments/2026-12-07-q1w3-frontier-spec-ab-recovery/RESULTS.md`](../experiments/2026-12-07-q1w3-frontier-spec-ab-recovery/RESULTS.md).

- Hidden `s_test` .9706 .8529 .8824 .8824 .9412 .9118 (median 0.8971 [0.8824, 0.9339], mean 0.9069) vs CONTROL mean 0.7206: **+18.6 pp, CI90 [+14.5, +22.8], MW-U p 0.0022, Cliff +1.00, SIGNIFICANT_GAIN**. Recovers 82.6% of the 22.55 pp headroom to TH-093 (0.946); residual 3.9 pp vs TH-093 (NOISE, CI [+0.0, +7.8]).
- Cost: 0.95x tokens, 1.84x wall (median 237.0 s vs 128.8 s, about 11 s of oracle latency per question). Questions asked: median 9.5 (range 6 to 11) of the 12 cap; 1.96 pp per question.
- Gap tests (hid_03, 08, 12, 14, 24, 28, 31): 28 of 42 fixed; hid_14 fixed in 6/6, hid_24 only 2/6.
- Audit D4: logged question count equals the transcript-derived count in 6/6 runs, no `--reset`, no log edit, no cap overrun; no leak flags.
- **Caveat on the earlier numbers (flag):** the pre-Q1W3 TH-096 result on this benchmark (Gemini Hydrogen, `48, 48, 48 / 50`, s_test 0.941, +20.6 pp, 115.2k tok, Q1 doc finding 1) may have used oracle answers from the **local-facts fallback**: the `agy` argument order bug (agy 1.5.25 rejected `--print <prompt>`, so every answer fell back to local facts) was fixed in `dabcf5a` (2026-12-07 14:49). Treat pre-`dabcf5a` TH-096 runs as local-facts-oracle results, not agy-oracle results. Q1W3 is the first TH-096 evidence with real `agy` answers (116 of 117 Q1W3 answers across arms; the one fallback answer is in a TH-103 run).
- Related: TH-122 (Completeness Pass) matches TH-096 on score (+0.5 pp, NOISE) with about 2 fewer questions.
