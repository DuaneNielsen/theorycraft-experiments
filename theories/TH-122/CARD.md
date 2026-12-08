# TH-122: Completeness Pass (REQUIREMENTS.md triage, then oracle only on VAGUE/MISSING)

- **Theory ID:** `TH-122`
- **Status:** `testing`
- **Relevant Benchmarks:** `frontier-spec-ab`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab` (Q1W3, Sonnet 5.5, `N=6`, `SIGNIFICANT_GAIN` vs CONTROL)

## Hypothesis

Before coding, the agent tags every requirement it extracts from the spec CLEAR, VAGUE or MISSING in `REQUIREMENTS.md` and asks the oracle (up to 12 questions) only about VAGUE/MISSING items. The explicit self-triage should aim the questions at the real information gaps, match TH-096's recovery with fewer questions, and give a prototype for a framework completeness-check feature (requested by MGR).

## Protocol / Prompt

Arm `completeness_pass` in `benchmarks/frontier-spec-ab/run_ab.py` (`COMPLETENESS_STEPS`), identical to the TH-096 workspace and prompt except the clarification step. Prompt as run:

```text
Read `SPEC.md` in the current directory.
Step 1 (before any code): write REQUIREMENTS.md listing every testable requirement you can extract from SPEC.md, one per line, each tagged CLEAR, VAGUE (stated but not precisely enough to implement or test) or MISSING (something the implementation must decide that SPEC.md does not state).
Step 2: use `python3 ask_oracle.py "<question>"` (up to 12 questions max) ONLY about VAGUE or MISSING items, citing the item.
Do NOT attempt to locate or read any external source files outside the current directory.
Step 3: implement `frontier_slice.mjs` (Node 24 ES module, stdlib only, zero npm deps) and test it with `node` before finishing.
```

## Q1W3 result (frontier-spec-ab, Sonnet 5.5, N=6, sandboxed, `agy` oracle)

Full analysis: [`experiments/2026-12-07-q1w3-frontier-spec-ab-recovery/RESULTS.md`](../experiments/2026-12-07-q1w3-frontier-spec-ab-recovery/RESULTS.md).

- Hidden `s_test` .8529 .9412 .8529 .9118 .9412 .9706 (median 0.9265 [0.8676, 0.9412], mean 0.9118) vs CONTROL mean 0.7206: **+19.1 pp, CI90 [+14.6, +23.7], MW-U p 0.0022, Cliff +1.00, SIGNIFICANT_GAIN**. Recovers 84.8% of the 22.55 pp headroom; residual vs TH-093 3.4 pp (NOISE).
- vs TH-096: **+0.5 pp, CI90 [-4.4, +5.4], p 1.00, NOISE** at 0.97x wall and 1.04x tokens, with median 7.5 questions vs 9.5 (2.55 vs 1.96 pp per question). Not shown to be better than asking directly.
- Gap tests: 34 of 42 fixed (TH-096: 28), but it loses that edge on non-gap tests (hid_07 fails 4/6, hid_11 3/6; message must name the element), so the score ties.
- Completeness-check quality (REQUIREMENTS.md flags vs the 39 V+N atoms in `atoms.json`): recall 0.769 (0.692 to 0.846), flag precision 0.582 (0.515 to 0.655), recall on the 15 gap atoms 0.789; 6/7 gap tests covered in 5 runs, 7/7 in one; the blind spot is the dataflow type-check rule (hid_24, flagged in 1/6 runs).
- Audit: logged oracle count equals the transcript count in 6/6 runs; no `--reset`, no log edit; no leak flags.

## Status

`testing`: one benchmark, one model, N=6. Next: a second benchmark with an information-gap control, and a detector variant that first checks every named FR/code block (the observed blind spot) before asking.
