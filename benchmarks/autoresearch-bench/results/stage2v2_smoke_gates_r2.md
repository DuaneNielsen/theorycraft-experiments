# Stage 2 v2 smoke gates, re-checked after Q4SR3-01..03 (code fix only, no new sessions)

Overall: **ALL GATES PASS**. Total measured + estimated cost $2.71.

## Gates

| gate | limit | verdict |
| --- | --- | --- |
| backgrounded | 0 backgrounded calls | **PASS** |
| tool_output | >= 90% of tool-arm sessions | **PASS** |
| fulltext_not_judged | <= 25% not judged | **PASS** |
| foreign_tool | 0 sessions calling another arm's tool | **PASS** |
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
- foreign_tool / SONNET: pass (0 session(s) called another arm's tool)
- foreign_tool / SONNET+TH-111: pass (0 session(s) called another arm's tool)
- foreign_tool / SONNET+TH-112: pass (0 session(s) called another arm's tool)
- foreign_tool / SONNET+TH-114: pass (0 session(s) called another arm's tool)
- foreign_tool / SONNET+TH-115: pass (0 session(s) called another arm's tool)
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

fulltext-rag no supporting excerpt in the part read (SONNET+TH-114): 11 paper(s), 0 of them a gold paper (reported, no gate; the line says the read was partial)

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

- Re-check of the Q4-T28 smoke sessions (/tmp/emcp-th117-v2smoke, same 10 sessions as results/stage2v2_smoke_gates.md) with the gate checker
  after the Q4SR3-01..03 fixes (Q4-SMOKE-REVIEW-REVIEW-FIX-1). No new session ran and nothing was spent. New rows: `foreign_tool` (0 sessions in
  any arm called another arm's tool) and the fulltext-rag no_support count (11 papers in the TH-114 sessions, none of them gold). The smoke
  sessions ran the old code, so their workspaces still held all five mechanisms; this re-check shows only that the new gates read the real
  transcripts.
