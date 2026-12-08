# Tool canary (Q4-T26): does each tool show the gold paper when it is there?

Deep non-none tasks: 18 (all of them). Candidate set per task: gold + 11 distractors (seed 26); rerank pool = those 12 + up to 100 more T19 pool papers. Tools run through lit_search.py in a real workspace, v2 (Luna) models. Luna spend (estimate): 4.5559 USD.

## Verdict: gates FAILED: rerank_gold_shown

| gate | result | need | pass |
| --- | --- | --- | --- |
| rerank_gold_shown | 13/18 = 72% | >= 90% | NO |
| fulltext_gold_judged | 11/11 = 100% | >= 100% | not evaluated |
| fulltext_gold_ge_best | 6/11 = 55% | >= 60% | not evaluated |
| snowball_gold_scored_in_pool | 4/4 = 100% | >= 90% | yes |
| no_call_over_bash_timeout | 0 | 0 | yes |

## Reported (no gate)

- fulltext-rag gave the gold the no_support line (no supporting excerpt in the part read) in 5 of 11 tasks where its PDF fetched: arb-deep-003, arb-deep-007, arb-deep-008, arb-deep-009, arb-deep-011. Since Q4SR3-01 that line says how much of the paper was read and that it is not evidence against the paper.
- snowball: gold in the full pool in 4 of 6 calls whose trace carries the full pool (ranked_ids; traces before Q4SR3-02 do not, so those calls are not measured).

## Per tool

| tool | calls | gold shown | mean s | median s | p90 s | max s | over 120 s | USD | code |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| rerank | 18 | 13 | 11.3 | 9.9 | 15.4 | 26.9 | 0 | 0.8131 | fcb82ca or earlier |
| fulltext-rag | 11 | 11 | 200.5 | 187.0 | 239.6 | 241.3 | 10 | 2.0032 | f0ed1bf |
| snowball | 6 | 0 | 105.2 | 112.7 | 124.3 | 124.3 | 1 | 0.8649 | f0ed1bf |
| cocite-ppr | 6 | 3 | 134.1 | 121.8 | 182.8 | 182.8 | 4 | 0.8746 | fcb82ca or earlier |

## fulltext-rag timing and the deadline (Q4N2-02)

- Call wall times (s), sorted: 119.4, 182.1, 182.8, 184.9, 186.5, 187, 221.8, 222.6, 237.6, 239.6, 241.3.
- Papers not judged because of the call's time limit: 2 of 132 requested, in 2 of 11 calls; the gold was time-limited in 0 (a tool failure under prereg section 7).

## snowball tie order (Q4N2-01)

| task | gold printed | printed rank | full-pool rank | top tie | cut inside a tie | unscored for time |
| --- | --- | --- | --- | --- | --- | --- |
| arb-deep-001 | no | None | None | 0.005 | 376 more at 0 | 0 |
| arb-deep-008 | no | None | 208 | 0.003 | 46 more at 0.1 | 0 |
| arb-deep-011 | no | None | 89 | 0.002 | 376 more at 0 | 0 |
| arb-deep-012 | no | None | None | 0.002 | 30 more at 0.1 | 0 |
| arb-deep-016 | no | None | 236 | 0.002 | 11 more at 0.1 | 0 |
| arb-deep-020 | no | None | 100 | 0.002 | 376 more at 0 | 0 |

## Per task

| task | rerank rank | rerank gold score | ft status | ft gold / best other | snowball rank | cocite rank |
| --- | --- | --- | --- | --- | --- | --- |
| arb-deep-001 | 2 (full 2) | 8.0 (of 21 above 0) | scored | 3.0 / 10.0 | not shown | 20 |
| arb-deep-002 | not shown (full 81) | 0.0 (of 13 above 0) | scored | 10.0 / 0.0 | not shown | not shown |
| arb-deep-003 | 1 (full 1) | 7.0 (of 1 above 0) | no_support | 0.0 / 0.0 | not shown | not shown |
| arb-deep-004 | 1 (full 1) | 8.0 (of 3 above 0) | scored | 10.0 / 0.0 | not shown | not shown |
| arb-deep-006 | 4 (full 4) | 3.0 (of 30 above 0) | scored | 10.0 / 10.0 | not shown | not shown |
| arb-deep-007 | 1 (full 1) | 8.0 (of 21 above 0) | no_support | 0.0 / 0.0 | not shown | not shown |
| arb-deep-008 | 1 (full 1) | 3.0 (of 12 above 0) | no_support | 0.0 / 0.0 | not shown | 2 |
| arb-deep-009 | 16 (full 16) | 2.0 (of 32 above 0) | no_support | 0.0 / 0.0 | not shown | not shown |
| arb-deep-011 | not shown (full 91) | 0.0 (of 35 above 0) | no_support | 2.0 / 1.0 | not shown | not shown |
| arb-deep-012 | 15 (full 15) | 0.0 (of 8 above 0) | scored | 8.0 / 0.0 | not shown | not shown |
| arb-deep-013 | 12 (full 12) | 3.0 (of 26 above 0) | scored | 10.0 / 3.0 | not shown | not shown |
| arb-deep-014 | not shown (full 54) | 0.0 (of 13 above 0) | - | None / None | not shown | not shown |
| arb-deep-015 | 8 (full 8) | 2.0 (of 24 above 0) | - | None / None | not shown | not shown |
| arb-deep-016 | not shown (full 71) | 0.0 (of 20 above 0) | - | None / None | not shown | not shown |
| arb-deep-017 | 16 (full 16) | 0.0 (of 3 above 0) | - | None / None | not shown | not shown |
| arb-deep-018 | 4 (full 4) | 5.0 (of 60 above 0) | - | None / None | not shown | not shown |
| arb-deep-019 | 25 (full 25) | 1.0 (of 30 above 0) | - | None / None | not shown | not shown |
| arb-deep-020 | not shown (full 55) | 0.0 (of 10 above 0) | - | None / None | not shown | 11 |

## Graph tools: the gold in the FULL pool (Q4SR3-02)

| task | tool | gold in pool | full rank | pool | not scored by model | gold scored |
| --- | --- | --- | --- | --- | --- | --- |
| arb-deep-001 | snowball | no | None | 790 | 389 | None |
| arb-deep-001 | cocite-ppr | yes | 20 | 411 | 0 | True |
| arb-deep-008 | snowball | yes | 208 | 736 | 336 | True |
| arb-deep-008 | cocite-ppr | yes | 2 | 364 | 0 | True |
| arb-deep-011 | snowball | yes | 89 | 818 | 417 | True |
| arb-deep-011 | cocite-ppr | yes | 80 | 342 | 0 | True |
| arb-deep-012 | snowball | no | None | 839 | 438 | None |
| arb-deep-012 | cocite-ppr | no | None | 455 | 0 | None |
| arb-deep-016 | snowball | yes | 236 | 751 | 350 | True |
| arb-deep-016 | cocite-ppr | yes | 145 | 421 | 0 | True |
| arb-deep-020 | snowball | yes | 100 | 989 | 588 | True |
| arb-deep-020 | cocite-ppr | yes | 11 | 463 | 0 | True |

## Rerank score spread

- Gold scored 0/10 in 7 of 18 calls; the whole pool scored 0 in 0; over half the pool tied at the top score in 0.

## History: the prompt fix (Q4-T26 follow-up)

- First run (old prompt: 'how well it answers or satisfies the question', 10 = clearly the paper): rerank showed the gold in 4/18 tasks (22%). Luna scored the gold 0 in 17/18 calls and the whole pool 0 in 12; ties kept pool order, so the printed top 40 was chance. Results kept in results/tool_canary_v1_prompt.{json,md} and data/tool_canary_calls_v1_prompt/.
- Diagnosis (coordinator probe on arb-deep-009, 12 candidates): the old wording made Luna score every candidate 0 because a title and 300 characters of abstract can never confirm the full-text details a question gives. A likelihood framing ('how LIKELY it is to be the paper described ... 0 only for an unrelated field') scored the gold 5 (top) and the others 0-4 on the same 12.
- Fix, chosen from that ONE probe and not iterated on the canary tasks: mechanisms/llm.py listwise_prompt uses the likelihood framing for papers (title + abstract; used by rerank, snowball and cocite-ppr scoring) and a separate wording for full-text excerpts (fulltext-rag); rerank orders tied scores by word overlap with the question and prints a WARNING when over half the pool ties at the top score.
- This run is the re-run with the fix: rerank and fulltext-rag on all 18 Deep tasks, snowball and cocite-ppr on 6 tasks drawn with random.Random(26).sample(sorted task ids, 6) before running.
- Q4N2 fix (Q4-SMOKE-REVIEW-REVIEW-N2-FIX-1): snowball orders equal scores by word overlap with the question and notes tie blocks (Q4N2-01); fulltext-rag, snowball and cocite-ppr run under a 240 s whole-call deadline (Q4N2-02). The fcb82ca run is kept as results/tool_canary_fix1.{json,md} and data/tool_canary_calls_fix1/. The re-run after the fix repeats snowball (the same 6 tasks) and fulltext-rag only, with new Luna spend stopped at 2.50 USD; rerank and cocite-ppr rows are the fcb82ca records (column 'code' in the per-tool table).

Gold is read by this checker only; no workspace or tool saw it as gold (TASK.json is the public question). A fulltext-rag distractor with no judged score counts as no competitor. Tools on fewer than 18 tasks: snowball and cocite-ppr (6). Seeds for snowball / cocite-ppr: 2 OpenAlex citers of the gold + 1 reference, seeded.
