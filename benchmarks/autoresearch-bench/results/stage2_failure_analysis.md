# Why the Stage 2 tool runs failed (Q4, 2026-12-08)

Source: the 150 session transcripts and tool traces of the stage2 wave and the A/A control under /tmp/emcp-th117
(SONNET = the A/A control run; the morning control's workspaces were overwritten by it). Analysis scripts:
transcript parse of every tool call and result, gold-paper search in tool results (analyst side only; agents never saw gold).

## Verdict: the earlier TH-111..115 results do not measure the theories

Two of the four tools were broken in ways that told the agent the right paper was wrong, a harness setting hid slow
tool output, and the benchmark subset is too small to separate arms. The numbers in th11x_stage2_run.md stand as
a record of what ran, not as evidence about the methods.

## Defects found

| # | defect | arms hit | evidence |
|---|---|---|---|
| 1 | full-text tool judged only the global top 10 chunks | TH-114 | 124 of 273 requested papers never judged |
| 2 | unjudged papers printed as "no scored evidence" | TH-114 | gold paper shown that way; agent answered none |
| 3 | judge scored nearly every chunk 1 of 10 | TH-114 | 341 of 410 scores were 1; one parse gave 202 |
| 4 | reranker pushed the gold paper below the printed top 25 | TH-115 | gold ranked 32/94 and 47/168 |
| 5 | Bash 120 s default timeout moved slow tools to background | TH-114/115 | 12 calls over 120 s; agents could not read output |
| 6 | 10-task subset: 3 of 5 Deep tasks never solved by any arm | all | each Deep solve moves composite by 0.1 |

Details:

1. **fulltext-rag (TH-114)** runs PaperQA2 with evidence_k = 10 over the pooled chunks of every paper the agent
   passes in, so with 6-12 papers most papers get no judged chunk at all (45% of requests). Session
   SONNET+TH-114-s3 / arb-deep-007: the agent passed the gold paper (2307.11335, Tri-MipRF) in its first call; it got
   no chunk judged and the tool printed "2307.11335: no scored evidence". The agent treated that as a non-match and
   submitted none. TH-114 answered none on 8 of 15 Deep sessions vs the control's 5.
2. The same output line is used for "not judged" and "judged, no match", so the agent cannot tell them apart.
3. The Qwen3.5-9B judge gave score 1 to 341 of 410 chunks (score 10: 15), so even judged papers were not separated.
4. **rerank (TH-115)**: in the two Deep sessions where the gold paper was in the rerank pool, the cross-encoder ranked
   it 32nd of 94 and 47th of 168; the tool prints the top 25, so the agent never saw it in the tool's output and
   answered none. The bake-off measured this reranker at Deep MRR 0.036 (worse than no rerank, 0.205).
5. **Harness**: Claude Code moves a Bash command past 120 s to the background. 6 TH-114 and 6 TH-115 calls ran
   longer; the agent's sleep-then-read was blocked and Monitor is disabled in sessions, so output was lost or read
   late. The new Luna tools take 74-144 s per call, so this would hit every tool arm on the re-run.
6. **Power**: Deep tasks arb-deep-004, -014 and -019 were never solved by any Sonnet arm (and gold appeared in a
   result in only 3 of 75 Deep sessions on them), so the Deep half of the composite rests on 2 tasks.

## What the tools did right

- The tools surfaced the gold paper more often than the control: the gold appeared in a tool result in 2/15 control
  Deep sessions vs 4/15 (TH-112), 3/15 (TH-111, TH-115) and 2/15 (TH-114). Treatment arms then failed to pick it in
  9 of 12 such sessions; the control picked it in 2 of 2. Retrieval helped, verification failed, and for TH-114 and
  TH-115 the failure was the tool's own output.
- Snowball and co-citation ran cleanly (28-30 of 30 sessions got output, no call over 120 s).

## Not defects

- No gold leak, no missing submissions (150 of 150 submitted), no session timeouts.
- The earlier tool-misuse count was an undercount artifact of command parsing; every arm called its tool in 28-30 of
  30 sessions.

## Carried into the Luna tools (Q4-T23, dd3198c9e)

fulltext-rag v2 still keeps EVIDENCE_K = 10 globally and the same output line; rerank still prints 25; Luna calls take
74-144 s. All of defects 1, 2, 4 and 5 must be fixed before Q4-T24 runs.
