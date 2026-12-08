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

## Version v2 (Q1W4)

- **Rule added to the triage step (Step 1), nothing else changed:** "A requirement that names an error or diagnostic code (for example one of the linter's type-check rules) without stating the exact condition that triggers it is VAGUE, even if the code is listed."
- **Motivation:** in Q1W3 the one systematic blind spot was the dataflow type-check rule (hid_24): it was flagged in only 1 of 6 `REQUIREMENTS.md` files, because runs marked the whole block of the linter's type-check rules CLEAR when the codes were named, though the spec never states what triggers the dataflow rule. The v2 rule targets exactly that: naming a code is not the same as specifying its trigger.
- **Arm:** `completeness_pass_v2` in `benchmarks/frontier-spec-ab/run_ab.py` (`COMPLETENESS_V2_STEPS`; ledger arm `COMPLETENESS-PASS-V2`, theory TH-122 version `v2`). Opt-in; `completeness_pass` (v1) is untouched. A test asserts the two prompts differ only by this sentence (`experiments/2026-12-08-q1w4-frontier-spec-ab-neon/test_q1w4.py`).
- **Version tracking:** the ledger has no theory-version field, so the version is recorded in each run's `q1w4_meta.json` (`theory_id`, `theory_version`, also the run's evidence file) and as a log on TH-122. It is a version of this theory, not a new theory.
- **Question for Q1W4:** on Neon (gemini-4-neon-medium via agy, sandboxed, oracle fixed at gemini-4-hydrogen-medium), does v2 raise REQUIREMENTS.md recall on the dataflow type-check gap and close the hid_24 blind spot? Answered below; the status stays `testing`.

## Q1W4 result (frontier-spec-ab, Neon, v2, N=4, samples s5 to s8; s1 420 s pilot excluded)

Full analysis: [`experiments/2026-12-08-q1w4-frontier-spec-ab-neon/RESULTS.md`](../experiments/2026-12-08-q1w4-frontier-spec-ab-neon/RESULTS.md).

- Hidden `s_test` 1.0000 .9412 .9412 1.0000 (mean 0.9706) vs CONTROL 0.8088: **+16.2 pp, CI90 [+11.8, +20.6], MW-U p 0.029, Cliff +1.00, SIGNIFICANT_GAIN**, 100% of the 16.2 pp headroom, at **2.36x CONTROL ledger tokens (2.29x with thinking), 1.53x wall, median 10 oracle questions** (9, 10, 10, 12), about 34k tokens per pp.
- vs TH-093: **+0.0 pp, CI90 [-4.0, +4.0], NOISE, at 2.63x ledger tokens (2.52x with thinking) and 1.70x wall.** Equal score at higher cost: **v2 is dominated by TH-093 on this benchmark** unless its value is that it needs no upfront complete spec (it starts from the same vague prose as CONTROL).
- **Not compute-matched.** Any v2-vs-CONTROL claim needs a compute-matched best-of-N baseline (TH-120 BoN-3, about 3x tokens) before it counts; planned as a backlog wave, not run.
- Blind spot on the dataflow type-check rule: v2 REQUIREMENTS.md flags that rule in 4/4 runs (v1 on Sonnet 1/6; the literal rule code 0/6) and hid_24 passes 4/4 (v1 2/6); recall of the 39 V+N atoms 0.891 (0.846 to 0.923) vs v1 0.769; gap-atom recall 0.900 vs 0.789; flag precision 0.530 vs 0.582; 7/7 gap tests covered in 4/4 runs vs 1/6. **Model and rule changed together (Sonnet v1 vs Neon v2), so this comparison is confounded**, and hid_24 is not a gap test on Neon (CONTROL, TH-093 and TOML-FROM-PROSE pass it 3/4), so 4/4 is not evidence the rule closed it. No Neon-v1 cell exists.
- 24 of 28 gap-test cells fixed (85.7%; TH-093 27/28); the four misses are hid_03 and hid_31 in s6 and s7. v2 passes hid_18 4/4 (TH-093 1/4).
- Audit: oracle questions from transcripts equal the log in 4/4 runs, cap 12 held, all 41 answers from `agy`, no reset or log edit, no leak. agy ledger tokens exclude thinking tokens; thinking is 21.9k to 23.9k per v2 run, reported separately.
- Status stays `testing` (one benchmark, one model, N=4, confounded and not compute-matched; no written promotion rule).

## Q1W5 result (compute-matched BoN-3, frontier-spec-ab, Neon; CONTROL s5-s16, v2 s5-s8)

Full analysis: [`RESULTS.md`](../experiments/2026-12-08-q1w5-frontier-spec-ab-bon3/RESULTS.md).

- **v2 vs compute-matched BoN-3: +16.9 pp, CI90 [+12.6, +21.2], MW-U p 0.029, Cliff +1.00, SIGNIFICANT_GAIN** (ACCEPT per PREREG). v2 vs oracle best-of-3 (0.8235): +14.7 pp. v2's lift is not explained by compute in this cell.
- Public `s_val` is 1.0 in every run, so BoN selection is degenerate; the informative number is the oracle bound, which stays well below 0.97.
- v2 uses 0.78x BoN-3 ledger tokens (median) and about 36k tokens per pp over CONTROL N=12. Still dominated by TH-093 on cost (equal score).
- Status stays `testing` (one benchmark and model, v2 N=4, README item 5 needs a second cell).

## Q1W7 result (author-side completion vs per-build asking, frontier-spec-ab, Sonnet 5.5, N=6/arm)

Full analysis: [`RESULTS.md`](../experiments/2026-12-08-q1w7-frontier-spec-ab-author-vs-agent/RESULTS.md). New Sonnet cell for v2 (AGENT-SIDE, `fs-completeness_pass_v2-s1..s6-claude-sonnet-5-5`) and a new protocol, AUTHOR-SIDE: run the completeness pass once, write the answers into the prose, dispatch builders with no oracle. **Author-side numbers are conditional on one completion draw C1** (sha256 `ab0e824f...695c`).

- v2 on Sonnet: hidden `s_test` 0.9020 mean (31 30 29 33 31 30 of 34), vs CONTROL +18.1 pp, ACCEPT, recovers 80% of the 22.55 pp headroom, 294,006 mean tokens per build (1.05x CONTROL mean, 1.12x median), 5 to 10 oracle questions per build (50 per 6 builds). Residual hid_24 (the dataflow type-check rule) fails 5 of 6: the v2 rule does not close it on Sonnet.
- AUTHOR-SIDE (C1): 0.8676 mean (28 29 29 31 28 32), vs CONTROL +14.7 pp, ACCEPT, 65% recovered. **Primary contrast vs v2: -3.4 pp, CI90 [-8.1, +1.2], INCONCLUSIVE** (not a tie).
- Cost: completion C = 223,549 tokens / 179.7 s, 9 oracle questions, once. Amortised 241,727 per build, ratio vs v2 0.837 with CI90 [0.680, 1.029]: **not cheaper by the pre-registered CI** (upper 1.029), though the 6-build all-in point estimate is -17.8% and the break-even is 2.5 builds. Oracle questions 9 once vs about 50.
- Failure profiles differ: AUTHOR never fixes hid_03 / hid_31 (6 of 6 fail); C1 contains a sentence that contradicts the reference (A037, R before H reported under the wrong linter rule), the dropped-information finding. v2 fixes hid_03 / hid_31 in 4 of 6 but misses hid_24.
- X1 (completions C2, C3 with 6 builds each) is triggered by the INCONCLUSIVE primary and was not run; it needs approval.
- Status stays `testing`: one benchmark, one model, N=6, one completion draw; no promotion rule met.

## Status

`testing`: one benchmark, one model, N=6. Next: a second benchmark with an information-gap control, and a detector variant that first checks every named FR/code block (the observed blind spot) before asking.
