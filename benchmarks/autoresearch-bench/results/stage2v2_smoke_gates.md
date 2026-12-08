# Stage 2 v2 smoke gates

Overall: **ALL GATES PASS**. Total measured + estimated cost $2.71.

## Gates

| gate | limit | verdict |
| --- | --- | --- |
| backgrounded | 0 backgrounded calls | **PASS** |
| tool_output | >= 90% of tool-arm sessions | **PASS** |
| fulltext_not_judged | <= 25% not judged | **PASS** |
| api_error | <= 5% of calls | **PASS** |
| submit | 0 sessions without submit | **PASS** |
| spend | <= cap | **PASS** |

## Per arm

| arm | n | bg | tool out | api/err | no submit | bash err |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SONNET | 2 | 0 | n/a | 0.0% | 0 | 0 |
| SONNET+TH-111 | 2 | 0 | 100.0 | 0.0% | 0 | 0 |
| SONNET+TH-112 | 2 | 0 | 100.0 | 0.0% | 0 | 0 |
| SONNET+TH-114 | 2 | 0 | 100.0 | 0.0% | 0 | 0 |
| SONNET+TH-115 | 2 | 0 | 100.0 | 4.0% | 0 | 0 |

Gate detail per arm:

- backgrounded / SONNET: pass (0 backgrounded call(s))
- backgrounded / SONNET+TH-111: pass (0 backgrounded call(s))
- backgrounded / SONNET+TH-112: pass (0 backgrounded call(s))
- backgrounded / SONNET+TH-114: pass (0 backgrounded call(s))
- backgrounded / SONNET+TH-115: pass (0 backgrounded call(s))
- tool_output / SONNET: n/a (no tool)
- tool_output / SONNET+TH-111: pass (2/2 sessions (100.0%))
- tool_output / SONNET+TH-112: pass (2/2 sessions (100.0%))
- tool_output / SONNET+TH-114: pass (2/2 sessions (100.0%))
- tool_output / SONNET+TH-115: pass (2/2 sessions (100.0%))
- fulltext_not_judged / SONNET: n/a (not the fulltext-rag arm)
- fulltext_not_judged / SONNET+TH-111: n/a (not the fulltext-rag arm)
- fulltext_not_judged / SONNET+TH-112: n/a (not the fulltext-rag arm)
- fulltext_not_judged / SONNET+TH-114: pass (0/23 papers not judged (0.0%))
- fulltext_not_judged / SONNET+TH-115: n/a (not the fulltext-rag arm)
- api_error / SONNET: pass (0 error(s) / 25 lit_search calls (0.0%))
- api_error / SONNET+TH-111: pass (0 error(s) / 26 lit_search calls (0.0%))
- api_error / SONNET+TH-112: pass (0 error(s) / 18 lit_search calls (0.0%))
- api_error / SONNET+TH-114: pass (0 error(s) / 16 lit_search calls (0.0%))
- api_error / SONNET+TH-115: pass (1 error(s) / 25 lit_search calls (4.0%) {'traceback': 1})
- submit / SONNET: pass (0 session(s) without submit)
- submit / SONNET+TH-111: pass (0 session(s) without submit)
- submit / SONNET+TH-112: pass (0 session(s) without submit)
- submit / SONNET+TH-114: pass (0 session(s) without submit)
- submit / SONNET+TH-115: pass (0 session(s) without submit)
- spend / ALL: pass ($2.71 of $5.00)

fulltext-rag not judged (SONNET+TH-114), reasons:
- (none)

## Cost per session (USD)

Measured = Claude session total from the stream; estimated = Luna calls the mechanism made (token-priced estimate, not a bill).

| arm | task | measured | estimated | total |
| --- | --- | ---: | ---: | ---: |
| SONNET | arb-deep-004 s1 | 0.236 | 0.000 | 0.236 |
| SONNET | arb-wide-007 s1 | 0.102 | 0.000 | 0.102 |
| SONNET+TH-111 | arb-deep-004 s1 | 0.244 | 0.168 | 0.411 |
| SONNET+TH-111 | arb-wide-007 s1 | 0.074 | 0.161 | 0.235 |
| SONNET+TH-112 | arb-deep-004 s1 | 0.152 | 0.213 | 0.366 |
| SONNET+TH-112 | arb-wide-007 s1 | 0.083 | 0.225 | 0.308 |
| SONNET+TH-114 | arb-deep-004 s1 | 0.160 | 0.236 | 0.395 |
| SONNET+TH-114 | arb-wide-007 s1 | 0.100 | 0.211 | 0.311 |
| SONNET+TH-115 | arb-deep-004 s1 | 0.221 | 0.046 | 0.267 |
| SONNET+TH-115 | arb-wide-007 s1 | 0.050 | 0.025 | 0.075 |

## Gold in output vs gold submitted (post hoc, checker side)

Gold ids seen in the output / gold ids total, and submitted / total, per session. Tool arms count the tool's own output (sentinel results); the SONNET control counts any lit_search output.

| arm | task | seen | submitted | seen, not submitted |
| --- | --- | ---: | ---: | ---: |
| SONNET | arb-deep-004 s1 | 0/1 | 0/1 | 0 |
| SONNET | arb-wide-007 s1 | 0/8 | 0/8 | 0 |
| SONNET+TH-111 | arb-deep-004 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-111 | arb-wide-007 s1 | 0/8 | 0/8 | 0 |
| SONNET+TH-112 | arb-deep-004 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-wide-007 s1 | 0/8 | 0/8 | 0 |
| SONNET+TH-114 | arb-deep-004 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-wide-007 s1 | 0/8 | 0/8 | 0 |
| SONNET+TH-115 | arb-deep-004 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-wide-007 s1 | 0/8 | 0/8 | 0 |

## Notes

- Run: `th117.py --smoke --arms SONNET,SONNET+TH-111,SONNET+TH-112,SONNET+TH-114,SONNET+TH-115` on the 20-task subset's first Deep
  (arb-deep-004) and first Wide (arb-wide-007) task, 1 sample, `Q4_MECH_MODELS=v2` (tools on Luna via codex-vix), through
  `researchq --detach`, wave `smoke` on Theorycraft, telemetry on. Code at research `q4/restore-from-monorepo`
  (checker and subset commits ea4f6b3 and earlier). Per-session records: results/stage2v2_smoke_run.json; transcripts under
  /tmp/emcp-th117-v2smoke (not archived).
- Spend: $2.71 measured + estimated of the $5 smoke cap (10 sessions, mean $0.27 per session). Luna cost is a token-priced estimate.
  Extrapolated to the 300-session wave that is about $81, above the pre-registered `--max-usd 50`: the cap would stop the wave
  near 185 sessions and the prereg (section 6) then analyses only complete tasks. Decide before launch whether to raise the cap.
- The one counted lit_search error (SONNET+TH-115, arb-deep-004: 1 of 25 calls, 4.0%, under the 5% gate) is a Python traceback
  from the agent's own inline `python3 -c` post-processing of a lit_search row (a missing key), not a tool failure. With 2 sessions
  per tool arm one such event is 4%, so this gate has little margin at smoke size.
- Gold: no arm saw or submitted a gold paper on either task (0 of 1 Deep, 0 of 8 Wide in every arm, SONNET control included). The
  smoke measures plumbing, not method quality; nothing here is a result for any theory.
- Gate scope: with N=2 per arm the percentage gates are coarse (tool output 2/2, not judged 0 of 23 papers). The checker was also
  run on 30 archived Stage 2 v1 sessions as a sanity check: it flags the known defect 5 (backgrounded calls: TH-111 3, TH-114 1,
  TH-115 8), which is what it is for.

