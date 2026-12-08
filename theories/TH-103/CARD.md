# TH-103: Budgeted Structured ask_oracle (Upfront Ambiguity Triage, Q=3)

- **Theory ID:** `TH-103`
- **Status:** `accepted`
- **Relevant Benchmarks:** `frontier-spec-ab`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab`

## Hypothesis

_Not specified._

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `spec_format`
- **Catalog Slug:** `th103-budgeted-ask-oracle`
- **Separate Fix Pass:** `False`

**Summary:** Start from degraded Prose plus an ask_oracle tool capped at Q=3 questions, requiring upfront ranked ambiguity triage before coding.

## Q1W3 (frontier-spec-ab, Sonnet 5.5, N=6, sandboxed, `agy` oracle, cap Q=3)

Full analysis: [`experiments/2026-12-07-q1w3-frontier-spec-ab-recovery/RESULTS.md`](../experiments/2026-12-07-q1w3-frontier-spec-ab-recovery/RESULTS.md).

- Hidden `s_test` .8824 .8529 .7647 .8529 .9412 .7647 (median 0.8529 [0.7868, 0.8750], mean 0.8431) vs CONTROL mean 0.7206: **+12.3 pp, CI90 [+6.3, +18.2], MW-U p 0.0065, Cliff +0.94, SIGNIFICANT_GAIN**. Recovers **54.3%** of the 22.55 pp headroom to TH-093; residual 10.3 pp vs TH-093 (SIGNIFICANT_GAIN for TH-093, p 0.013). TH-096 (12 questions) is +6.4 pp above it (CI [+0.2, +12.5], MW-U p 0.11).
- Cost: 0.87x tokens, 1.26x wall. Best efficiency of the oracle arms: 4.08 pp per question (3 questions).
- Gap tests: 18 of 42 fixed (hid_14 6/6; hid_08 never fixed in 6 runs; hid_24 1/6). High variance (SD 6.9 pp): runs 3 and 6 stayed at 0.7647 (= CONTROL level).
- Audit D4 (cap 3): all 6 runs asked exactly 3 questions in the transcript and in the log; counters 2, 1, 0; no fourth attempt; no `--reset`, no log edit, no cap overrun; no leak flags. One of the 18 answers (s2 question 1) came from the local-facts fallback, not agy.
- The Q1 doc status stays `testing`, the same as TH-096 and TH-122: no written rule for `confirmed` exists, and Q1W3 is one benchmark and one model (see the status note in the Q1W3 RESULTS.md). Q1W4 adds a second model family.
