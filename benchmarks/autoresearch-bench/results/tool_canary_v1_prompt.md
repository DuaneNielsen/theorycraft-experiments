# Tool canary (Q4-T26): does each tool show the gold paper when it is there?

Deep non-none tasks: 18 (all of them). Candidate set per task: gold + 11 distractors (seed 26); rerank pool = those 12 + up to 100 more T19 pool papers. Tools run through lit_search.py in a real workspace, v2 (Luna) models. Luna spend (estimate): 1.9608 USD.

## Verdict: gates FAILED: rerank_gold_shown

| gate | result | need | pass |
| --- | --- | --- | --- |
| rerank_gold_shown | 4/18 = 22% | >= 90% | NO |
| fulltext_gold_judged | 1/1 = 100% | >= 100% | not evaluated |
| fulltext_gold_ge_best | 1/1 = 100% | >= 60% | not evaluated |
| no_call_over_bash_timeout | 0 | 0 | yes |

## Per tool

| tool | calls | gold shown | mean s | max s | over 120 s | USD |
| --- | --- | --- | --- | --- | --- | --- |
| rerank | 18 | 4 | 12.6 | 21.1 | 0 | 1.052 |
| fulltext-rag | 1 | 1 | 96.6 | 96.6 | 0 | 0.527 |
| snowball | 1 | 0 | 40.6 | 40.6 | 0 | 0.2117 |
| cocite-ppr | 1 | 0 | 33.8 | 33.8 | 0 | 0.17 |

## Per task

| task | rerank rank | rerank gold score | ft status | ft gold / best other | snowball rank | cocite rank |
| --- | --- | --- | --- | --- | --- | --- |
| arb-deep-001 | not shown (full 41) | 0.0 (of 0 above 0) | - | None / None | not shown | not shown |
| arb-deep-002 | not shown (full 99) | 0.0 (of 6 above 0) | - | None / None | not shown | not shown |
| arb-deep-003 | 12 (full 12) | 0.0 (of 0 above 0) | - | None / None | not shown | not shown |
| arb-deep-004 | 40 (full 40) | 0.0 (of 0 above 0) | - | None / None | not shown | not shown |
| arb-deep-006 | not shown (full 95) | 0.0 (of 1 above 0) | - | None / None | not shown | not shown |
| arb-deep-007 | not shown (full 53) | 0.0 (of 0 above 0) | no_support | 2.0 / 0.0 | not shown | not shown |
| arb-deep-008 | not shown (full 79) | 0.0 (of 0 above 0) | - | None / None | not shown | not shown |
| arb-deep-009 | not shown (full 112) | 0.0 (of 0 above 0) | - | None / None | not shown | not shown |
| arb-deep-011 | not shown (full 55) | 0.0 (of 0 above 0) | - | None / None | not shown | not shown |
| arb-deep-012 | 13 (full 13) | 0.0 (of 1 above 0) | - | None / None | not shown | not shown |
| arb-deep-013 | not shown (full 60) | 0.0 (of 0 above 0) | - | None / None | not shown | not shown |
| arb-deep-014 | not shown (full 77) | 0.0 (of 0 above 0) | - | None / None | not shown | not shown |
| arb-deep-015 | not shown (full 67) | 0.0 (of 2 above 0) | - | None / None | not shown | not shown |
| arb-deep-016 | not shown (full 106) | 0.0 (of 8 above 0) | - | None / None | not shown | not shown |
| arb-deep-017 | not shown (full 71) | 0.0 (of 1 above 0) | - | None / None | not shown | not shown |
| arb-deep-018 | 2 (full 2) | 6.0 (of 16 above 0) | - | None / None | not shown | not shown |
| arb-deep-019 | not shown (full 96) | 0.0 (of 0 above 0) | - | None / None | not shown | not shown |
| arb-deep-020 | not shown (full 71) | 0.0 (of 0 above 0) | - | None / None | not shown | not shown |

## Why rerank fails

- Luna scored the gold paper 0/10 in 17 of 18 calls, and scored the WHOLE pool 0 in 11 of them.
- Equal scores keep pool order, so the printed top 40 is then an arbitrary 40 of the pool: gold shown is chance (about 40/112), not retrieval.
- The scorer sees the title and 300 characters of abstract; these Deep questions describe a paper by details deep inside its full text and by hops through other papers, so no abstract matches them. This is a limit of the method on this task type, not a crash or a parse failure (all calls returned valid JSON; no call failed).
- Per instructions the prompt and thresholds were not tuned on these tasks. Run stopped after the rerank gate failed: fulltext-rag, snowball and cocite-ppr ran on arb-deep-007 only (the smoke; 0.96 USD for one task, so all four tools on 18 tasks would cost about 17 USD against the 4 USD cap).

Gold is read by this checker only; no workspace or tool saw it as gold (TASK.json is the public question). A fulltext-rag distractor with no judged score counts as no competitor. Seeds for snowball / cocite-ppr: 2 OpenAlex citers of the gold + 1 reference, seeded.
