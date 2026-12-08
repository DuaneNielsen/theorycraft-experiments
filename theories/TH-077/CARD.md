# TH-077: TraceCoder: 2-Round Trace-Driven Causal Analysis + Lesson Log

- **Theory ID:** `TH-077`
- **Status:** `confirmed`
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `promql`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `promql`, `scb-file_backup`

## Hypothesis

TraceCoder: 2-Round Trace-Driven Causal Analysis + Lesson Log (two_round_post_build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `two_round_post_build`
- **Catalog Slug:** `th077-tracecoder`
- **Separate Fix Pass:** `True`

**Summary:** 2 iterative runtime-trace debugging rounds maintaining a persistent causal root-cause & lesson log so Round 2 fixes never regress Round 1.

### Verify Prompt

```text
[TH-077 TRACECODER — ROUND 1: RUNTIME TRACE + CAUSAL ANALYSIS + LESSON LOG]
Execute Round 1 of TraceCoder debugging:
1. Instrument key execution paths in your implementation with temporary runtime trace logging (gated by `EMCP_TRACE=1`) capturing inputs, intermediate states, branch choices, and outputs.
2. Run core and edge-case scenarios with `EMCP_TRACE=1` and compare observed runtime traces step-by-step against the task specification.
3. Perform causal root-cause analysis on every mismatch found and write a structured lesson log to `/tmp/emcp_th077_lessons.md` (recording each bug's causal root cause and the invariant rule that must never be violated).
4. Apply Round 1 fixes and re-run traced checks to verify all Round 1 bugs are resolved (keep `EMCP_TRACE=1` instrumentation and `/tmp/emcp_th077_lessons.md` intact for Round 2).
```

### Fix Prompt

```text
[TH-077 TRACECODER — ROUND 2: DEEP TRACE PASS + CUMULATIVE LESSONS + CLEANUP]
Execute Round 2 of TraceCoder debugging:
1. Read `/tmp/emcp_th077_lessons.md` first so every Round 2 change preserves all Round 1 lessons and invariants.
2. Run a deeper set of boundary, interaction, and error-path scenarios with `EMCP_TRACE=1`, inspecting intermediate runtime traces for any remaining causal defects.
3. Append any newly discovered causal root causes and lessons to `/tmp/emcp_th077_lessons.md`, fix all remaining bugs, and verify zero regressions against both Round 1 and Round 2 scenarios.
4. Remove all temporary `EMCP_TRACE` instrumentation, scratch test scripts, and `/tmp/emcp_th077_lessons.md`, then run a final clean verification check.
```
