# Q4 Stage 2 v2 · Does adding one literature-discovery tool improve Sonnet?

**Keep the interleaved SONNET search workflow as the default on this benchmark.** Co-citation and reranking both fell short of the preregistered useful gain of 0.05 composite. Full-text verification solved one more Deep session than SONNET (10/30 versus 9/30), but lost Wide IoU and cost more. Its composite interval still allows both a loss and a useful gain. The run-level Theorycraft verdict is **NOISE** for each treatment. The full wave **failed the submit gate**. All 240 sessions count.

## Primary comparison

Each treatment was SONNET plus the named tool. The 20 fixed tasks (10 Deep, 10 Wide) each received three samples per arm on `claude-sonnet-5-5`. Every comparison uses the same three interleaved SONNET samples per task. Composite is ½ Deep Acc@1 + ½ Wide IoU. The estimate averages the treatment-minus-control differences between within-task means. The percentile CI90 resamples those differences over tasks, 10,000 times with replacement, seed 20261207. The separate Deep and Wide intervals each resample 10 tasks. The implementation uses the earlier benchmark bootstrap's sorted task IDs, Python RNG restarted per row, and sorted resample means at indices 500 and 9499 (zero-based). Calculations use the scorer's stored six-decimal per-task outcomes. Display precision is nine decimals here, and all classifications precede display rounding. [Amended preregistration](stage2v2_prereg.md)

| Tool | Arm composite | SONNET composite | Paired Δ | Paired CI90 | Bootstrap | Practical call |
|---|---:|---:|---:|---|---|---|
| TH-112 co-citation | 0.157087800 | 0.200749383 | −0.043661583 | [−0.108058717, −0.005036033] | HARM | REJECT |
| TH-114 full-text | 0.203792883 | 0.200749383 | +0.003043500 | [−0.047062067, +0.055118017] | NOISE | INCONCLUSIVE |
| TH-115 rerank | 0.167021333 | 0.200749383 | −0.033728050 | [−0.075966317, +0.002390300] | NOISE | REJECT |

All verdicts in this and subsequent tables are **unadjusted across three treatment comparisons**. Section 4 calls ACCEPT when the lower bound exceeds zero and the estimate reaches 0.05. REJECT requires an upper bound below 0.05. Otherwise the practical effect is INCONCLUSIVE, “not resolved at this N”. Co-citation's upper bound is below zero. Rerank's upper bound admits a small gain. Both upper bounds rule out the registered useful gain on these tasks.

| Tool | Split | Arm | SONNET | Paired Δ | Paired CI90 | Bootstrap (unadjusted) |
|---|---|---:|---:|---:|---|---|
| TH-112 | Deep Acc@1 | 0.233333333 | 0.300000000 | −0.066666667 | [−0.200000000, 0.000000000] | NOISE |
| TH-112 | Wide IoU | 0.080842267 | 0.101498767 | −0.020656500 | [−0.035854500, −0.005168033] | HARM |
| TH-114 | Deep Acc@1 | 0.333333333 | 0.300000000 | +0.033333333 | [−0.066666667, +0.133333333] | NOISE |
| TH-114 | Wide IoU | 0.074252433 | 0.101498767 | −0.027246333 | [−0.055421200, +0.003685867] | NOISE |
| TH-115 | Deep Acc@1 | 0.233333333 | 0.300000000 | −0.066666667 | [−0.133333333, 0.000000000] | NOISE |
| TH-115 | Wide IoU | 0.100709333 | 0.101498767 | −0.000789433 | [−0.030081267, +0.027915267] | NOISE |

## Theorycraft scoring and rule advice

**Wave-only official-scorer results.** Each row uses the three treatment runs versus the three T24 control runs, 20 equally weighted outcomes per run, `lit_discovery_eval`, benchmark `autoresearch-bench-s42` v1. The sample composites returned for SONNET were 0.2032, 0.1967 and 0.2023. Every `paired_control_run_id` was null, so Theorycraft used Welch on the run composites. The official scorer emits four-decimal run scores. Its intervals use variation among runs, while the bootstrap uses variation among paired tasks. [Ledger requests, run IDs, scores and responses](q4_stage2v2_ledger.json)

| Theory | Treatment s1 / s2 / s3 | Welch Δ | Welch CI90 | Official verdict (unadjusted) | §8 decision |
|---|---|---:|---|---|---|
| TH-112 | 0.1323 / 0.1998 / 0.1392 | −0.0436 | [−0.1065, +0.0193] | NOISE | inconclusive (status unchanged) |
| TH-114 | 0.1885 / 0.1916 / 0.2313 | +0.0031 | [−0.0376, +0.0437] | NOISE | inconclusive (status unchanged) |
| TH-115 | 0.1568 / 0.1434 / 0.2009 | −0.0337 | [−0.0848, +0.0174] | NOISE | inconclusive (status unchanged) |

**Scope of the live endpoint matters.** Three POSTs to `/api/v1/benchmarks/autoresearch-bench-s42/score` on port 4190 specified the scorer, model, revision, wave and run IDs. The live response pooled **10** successful control runs (mean 0.1403), including seven from other waves. To obtain the registered comparison, the analysis retrieved the 12 live T24 records and all 240 outcomes, verified them against the run JSON, and sent them to a temporary local Theorycraft ledger. Its official score endpoint returned the wave-only table above. All 12 individual scores match the live POST exactly. The following live aggregate values document how including those older controls changes the answer. [Reproducible replay](../analysis/stage2v2_ledger.py)

| Theory | Live pooled Δ | Live pooled CI90 | Live pooled verdict (unadjusted) | Live GET rule-advice, current → implied |
|---|---:|---|---|---|
| TH-112 | +0.0168 | [−0.0467, +0.0803] | NOISE | testing → testing |
| TH-114 | +0.0635 | [+0.0102, +0.1168] | SIGNIFICANT_GAIN | testing → testing |
| TH-115 | +0.0267 | [−0.0308, +0.0843] | NOISE | testing → testing |

Each live `GET /api/v1/theories/{id}/rule-advice` marked its response advisory, the Claude s42 cell containing T24 as `ungated` and unpowered, and the current and implied statuses as matching. Across its broader evidence base, advice reported zero powered ACCEPT cells for each theory. Its pooled verdict was REJECT with zero powered contributors for TH-112 and TH-115, and unavailable for TH-114. The apparent TH-114 gain against 10 controls does not qualify under the registered within-wave comparison. TH-112 is the one disagreement in direction classification between the paired bootstrap (HARM) and wave-only Welch (NOISE). No live theory status was changed. [Full rule-advice responses](q4_stage2v2_ledger.json)

## Full-wave gates and exclusions

**Six gates passed and one failed.** The three launch probes completed in 32.6 s (co-citation, limit 120), 17.1 s (full-text, limit 80) and 6.3 s (rerank, limit 120). The smoke gate report passed. In the full wave, backgrounded calls and foreign-mechanism sessions were both zero in every arm. The assigned tool delivered output in 60/60 sessions in each treatment (minimum 90%). Full-text left 16/494 requested papers unjudged (3.2%, maximum 25%). API errors passed the 5% limit in all four arms, as detailed below. Spend passed the $90 cap. Five sessions missed submission against a limit of zero. [Full gate report](stage2v2_gates_full.md) · [Launch record](th11x_stage2v2_run.md)

| Session (arm / task / sample) | Gate | Evidence in run JSON | §6 treatment |
|---|---|---|---|
| SONNET / arb-deep-014 / s3 | submit | timeout_after_1200s, empty | Counted, score 0. Wall limit. |
| SONNET / arb-deep-002 / s3 | submit | timeout_after_1200s, empty | Counted, score 0. Wall limit. |
| SONNET+TH-112 / arb-deep-002 / s3 | submit | timeout_after_1200s, empty | Counted, score 0. Wall limit. |
| SONNET+TH-114 / arb-deep-002 / s3 | submit | timeout_after_1200s, empty | Counted, score 0. Wall limit. |
| SONNET+TH-115 / arb-deep-014 / s3 | submit | timeout_after_1200s, empty | Counted, score 0. Wall limit. |

**No exclusions.** All 12 runs were OK and each of the 20 tasks has all three observations in every arm. The gates showed no qualifying harness failure. There were no outage or leak markers and no spend stop. Section 6 expressly retains wall-limit sessions, so a timeout-deleted analysis would violate the registration. Explicit Deep none submissions below are counted separately from these empty submissions.

## Tool execution, gold retrieval and selection

“Calls” counts occurrences of subcommands in Bash commands, including attempts, chained commands and one occurrence for a loop body. “Traces” counts completed mechanism records in the evidence archive. Every treatment session executed its tool. The named per-protocol sensitivity (tool executed) therefore reproduces **all three primary estimates and CIs exactly**, with 60 treatment and 60 control sessions per comparison. Structural fidelity is a separate, stricter check. [Checker and session tables](stage2v2_gates_full.md)

| Arm | All lit_search calls / session | Mechanism calls / session | Traces | Backgrounded | API errors / calls | Structural OK |
|---|---:|---:|---:|---:|---|---|
| SONNET | 598/60 = 9.9667 | 0 | 0 | 0 | 27/598 (4.5%) | n/a |
| TH-112 | 603/60 = 10.05 | 78/60 = 1.30 | 76 | 0 | 17/603 (2.8%) | 54/60 |
| TH-114 | 490/60 = 8.1667 | 91/60 = 1.5167 | 88 | 0 | 16/490 (3.3%) | 56/60 |
| TH-115 | 569/60 = 9.4833 | 67/60 = 1.1167 | 67 | 0 | 7/569 (1.2%) | 51/60 |

The gate's analyst-side arXiv-ID audit uses sentinel-bearing tool results for the treatments and any lit_search result for SONNET. It measures IDs visible in those result texts, which can include chained commands. Title-only mentions and filtered output without a sentinel can escape that measure. “Selected” means the **same** gold ID was both visible and submitted. “Omitted” means at least one visible gold ID was left out. Wide tasks can contribute to both columns. Each arm had 384 task–sample–gold opportunities.

| Arm | Sessions with gold visible /60 | Submitted any gold /60 | Selected visible gold /60 | Omitted visible gold /60 | IDs visible / submitted / omitted |
|---|---:|---:|---:|---:|---|
| SONNET | 36 | 33 | 32 | 5 | 70 / 69 / 5 |
| TH-112 | 24 | 27 | 21 | 4 | 40 / 60 / 4 |
| TH-114 | 30 | 29 | 27 | 3 | 45 / 45 / 4 |
| TH-115 | 30 | 29 | 28 | 6 | 77 / 76 / 7 |

**Full-text warnings.** Of 494 requested paper occurrences, 224 received “no supporting excerpt in the part read”. Five of those were gold (5/45 gold requests), across five sessions. All five gold lines were also present in the transcripts (223 partial-read lines identifiable there). They occurred on arb-deep-007 s3, arb-deep-014 s1 and s2, and arb-wide-001 s1 and s3. The warning alone is a partial read under amendment 1. **Zero papers and zero gold papers** received “not judged (time limit)”. The 16 other unjudged occurrences comprised six without an arXiv ID, six HTTP 404s, three invalid or oversize PDFs and one parse failure. Co-citation also recorded zero papers skipped for time. Rerank has no whole-call deadline.

**Failure evidence under §7.** The archive gives the following session-level counts. A session can enter both columns, and evidence counts are lower bounds where identities or actions cannot be recovered. Tool-side evidence includes valid work left unjudged and identified gold in the tool's pool omitted from its printed list. Agent-side evidence includes visible gold omitted, a failed structural check, too few anchors on any call, an excess full-text request, or an agent-side parser that discarded a mechanism result. The SONNET baseline has five visible-gold omissions and no assigned mechanism.

| Tool | Sessions with tool-side evidence | Sessions with agent-side evidence | Observations |
|---|---:|---:|---|
| TH-112 | 21 | 18 | 21 calls left a known gold OpenAlex ID below the printed cut. Twelve calls in 11 sessions used fewer than three anchors. Six sessions failed the structural check. Three agent pipelines failed to parse the tool result. |
| TH-114 | 14 | 9 | 14 sessions had an unjudged paper. Four sessions fell short of three parsed PDFs and two attempted an excess call. |
| TH-115 | 2 | 14 | Two calls omitted a pooled gold arXiv ID from the printed display. Nine sessions submitted IDs outside the checked pool without verification. |

## Secondary retrieval outcomes

| Arm | Deep solved /30 | Deep explicit none /30 | Mean Wide recall | Mean Wide IoU |
|---|---:|---:|---:|---:|
| SONNET | 9 | 4 | 0.189098033 | 0.101498767 |
| TH-112 | 7 | 6 | 0.157625633 | 0.080842267 |
| TH-114 | 10 | 8 | 0.124065033 | 0.074252433 |
| TH-115 | 7 | 6 | 0.213264000 | 0.100709333 |

Deep solves by task, each out of three. Five tasks had zero solves across all four arms.

| Deep task | SONNET | TH-112 | TH-114 | TH-115 |
|---|---:|---:|---:|---:|
| arb-deep-004 | 0 | 0 | 0 | 0 |
| arb-deep-007 | 2 | 0 | 1 | 1 |
| arb-deep-012 | 1 | 1 | 2 | 0 |
| arb-deep-019 | 0 | 0 | 0 | 0 |
| arb-deep-014 | 0 | 0 | 1 | 0 |
| arb-deep-015 | 3 | 3 | 3 | 3 |
| arb-deep-018 | 0 | 0 | 0 | 0 |
| arb-deep-001 | 3 | 3 | 3 | 3 |
| arb-deep-006 | 0 | 0 | 0 | 0 |
| arb-deep-002 | 0 | 0 | 0 | 0 |

## Cost per task and per solve

USD includes reported Claude spend plus token-priced Luna estimates. The runner adds mechanism spend to `cost_usd`, so Claude alone is `cost_usd − mechanism_cost_usd`. The Luna column sums the archived trace costs at their recorded precision. A task attempt is one session. A benchmark task at N=3 costs three attempts on average. A solve follows the evaluator's pass flag (Deep correct top-1 or Wide IoU ≥ 0.5). All passes in this wave were Deep. Wall time includes the five timed-out attempts.

| Arm | Claude USD | Luna est. USD | Total USD | USD / attempt | USD / task at N=3 | USD / solve | Mean wall s / attempt |
|---|---:|---:|---:|---:|---:|---:|---:|
| SONNET | 7.147327 | 0 | 7.147327 | 0.119122 | 0.357366 | 0.794147 | 230.049 |
| TH-112 | 7.399366 | 10.817759 | 18.217125 | 0.303619 | 0.910856 | 2.602446 | 181.902 |
| TH-114 | 7.384853 | 6.612937 | 13.997790 | 0.233297 | 0.699890 | 1.399779 | 224.197 |
| TH-115 | 6.498476 | 3.283674 | 9.782150 | 0.163036 | 0.489108 | 1.397450 | 286.705 |

The run JSON alone gives TH-115 Luna $3.209216, total $9.707692, or $0.4853846 per three attempts. The archive adds one $0.074458 rerank trace for arb-deep-014 s3 (two traces versus one at session close). The other arms agree. The five wall-limit streams lack a final Claude cost event and contribute $0 measured Claude each. Actual Claude spend for them is unknown. Across all sessions the table sums to $49.144392. The gate sum is $49.1452 after rounding each session component to four decimals. The launch guard separately recorded $52.026935 including $2.706221 smoke spend and the pre-launch probes. [Run JSON](th11x_stage2v2_run.json) · [Gate accounting](stage2v2_gates_full.md)

### Spend by individual task

Each cell is recorded Claude plus trace-estimated Luna USD, summed over the three samples.

| Task | SONNET | TH-112 | TH-114 | TH-115 |
|---|---:|---:|---:|---:|
| arb-deep-004 | 0.640464 | 1.190170 | 1.023758 | 0.788904 |
| arb-deep-007 | 0.379773 | 0.701733 | 0.610901 | 0.481847 |
| arb-deep-012 | 0.488768 | 1.156640 | 0.690281 | 0.721643 |
| arb-deep-019 | 0.700116 | 1.429605 | 0.793461 | 0.888377 |
| arb-deep-014 | 0.602295 | 1.354406 | 1.285875 | 1.362704 |
| arb-deep-015 | 0.282261 | 0.829194 | 0.470128 | 0.366874 |
| arb-deep-018 | 0.318200 | 0.693579 | 0.371809 | 0.352784 |
| arb-deep-001 | 0.188386 | 0.565211 | 0.326386 | 0.310771 |
| arb-deep-006 | 0.535698 | 1.104183 | 1.036722 | 0.832043 |
| arb-deep-002 | 0.581888 | 1.125563 | 0.739799 | 0.476035 |
| arb-wide-007 | 0.254144 | 0.658208 | 0.845291 | 0.216862 |
| arb-wide-005 | 0.215688 | 0.546570 | 0.689822 | 0.246431 |
| arb-wide-017 | 0.272898 | 0.795646 | 0.751831 | 0.364903 |
| arb-wide-001 | 0.315576 | 0.647207 | 0.721315 | 0.228003 |
| arb-wide-008 | 0.179244 | 1.362978 | 0.669728 | 0.398408 |
| arb-wide-018 | 0.195968 | 1.262012 | 0.668571 | 0.379160 |
| arb-wide-016 | 0.187498 | 0.486020 | 0.563703 | 0.386550 |
| arb-wide-011 | 0.340994 | 0.817475 | 0.608821 | 0.386136 |
| arb-wide-020 | 0.206210 | 0.718808 | 0.602915 | 0.297360 |
| arb-wide-012 | 0.261258 | 0.771917 | 0.526673 | 0.296355 |

## Methodology and instrument limits

For a mixed workload of identifying one paper and finding a set of relevant papers, use plain Sonnet search first. It had the lowest recorded cost per attempt and per solve. Co-citation lost ground on both task types. Rerank surfaced more gold IDs and had the highest Wide recall, but its Wide IoU essentially matched the control and it lost two Deep solves. Retrieving a larger set of relevant papers did not translate into better set overlap here. Full-text verification merits a separate Deep-task test. The observed advantage is one solve, its Deep CI90 spans both signs, and five gold paper occurrences received the partial-read warning. Treat that warning as a reason to check another part of the paper before discarding it.

These conclusions apply to the tested implementations, this Sonnet model and these 20 tasks. The rerank canary showed gold in **13/18 (72%)**, below the **90%** bar. The last full-text canary stopped for spend after **11/18** tasks. It judged the gold on 11/11 and ranked it at least as high as the best distractor under the canary rule on **6/11**. Its gate was unevaluated. TH-111 snowball printed gold on **0/6** canary calls, including four where the gold was in the full pool. It was retired before T24 and has no wave effect estimate. The earlier Stage 2 wave had known output and harness defects and supplies no controls or outcomes here. [Tool canary](tool_canary.md) · [Earlier failure analysis](stage2_failure_analysis.md)

## Exclusion and deviation register

- **Analysis population.** Zero session, task or run exclusions. Zero skipped sessions. No additional sensitivity deletes timeouts, poor searches, explicit none answers or failed structural checks. The preplanned tool-executed sensitivity retains all treatment sessions.
- **Pre-wave changes relative to the original registration.** Amendment 1 raised the cap from $50 to $90 including smoke, isolated one mechanism per arm, added the foreign-tool gate, revised the partial-read message, and disclosed the snowball pool. Amendment 2 changed snowball tie handling, set whole-call deadlines and required launch latency probes. Amendment 3 retired TH-111, reducing five arms / 300 sessions to four arms / 240 sessions, and accepted the failed rerank and partial full-text canaries for launch. TH-113 was outside the original design. These were prospective amendments.
- **Gate exception during execution.** The full-wave submit gate failed on exactly the five rows above. The preregistration prescribed retaining them. No other full-wave gate failed. The smoke recheck used the existing smoke sessions after code fixes. Frontier records that Q4-T29-SMOKE-AUDIT was dropped in favor of the independent Q4-SMOKE-REVIEW process. The replacement review completed and accepted the run, with the final snowball ruling recorded on Q4-T24 before launch. [Smoke recheck](stage2v2_smoke_gates_r2.md)
- **Scoring scope.** Empty pairing fields activate the registered Welch fallback. The live score route also ignored the cohort fields. The wave-only official result therefore required the isolated score replay described above. The live all-wave result and live rule advice are disclosed separately. The practical decisions use only the registered bootstrap rule.
- **Accounting discrepancy.** The TH-115 timeout has one additional archived Luna trace beyond the run JSON snapshot. Both totals are disclosed. The five unreported final Claude costs are left unestimated. Neither issue changes any score.

The primary tables, costs and audits can be recomputed offline with `python3 analysis/stage2v2_analysis.py` from the benchmark directory. The script verifies the saved evaluator outcome and gate row for every session against the archived evidence. To repeat the ledger checks, run `python3 analysis/stage2v2_ledger.py PATH/TO/projects/theorycraft` with the live ledger available. The snapshot includes the replay binary and scorer hashes. Both scripts keep gold and derived labels out of all agent workspaces. [Analysis script](../analysis/stage2v2_analysis.py) · [Unrounded computed tables](q4_stage2v2.json) · [Live and replay ledger evidence](q4_stage2v2_ledger.json)
