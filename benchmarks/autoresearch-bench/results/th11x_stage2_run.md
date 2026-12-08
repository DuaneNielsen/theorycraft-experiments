# Stage 2 tool arms vs Sonnet CONTROL (autoresearch-bench-s42, 10-task subset, N=3)

Run: th117.py --arms SONNET+TH-111,SONNET+TH-112,SONNET+TH-114,SONNET+TH-115 --samples 3 --max-usd 34.4 --wave stage2 (2026-12-07; resumed once after an interrupt with --resume). 120 sessions, measured spend $15.76 (approved cap $35). CONTROL: the SONNET arm of results/th117_run.json (same subset, same lean harness). Local models as first built: Qwen3.5-9B judge (TH-114), nomic-embed v1.5, OpenScholar reranker.

## Composite per sample

| arm | s1 | s2 | s3 | spend | tool misuse |
|---|---|---|---|---|---|
| SONNET (CONTROL) | 0.045 | 0.145 | 0.264 | - | - |
| SONNET+TH-111 | 0.055 | 0.045 | 0.149 | $4.26 | 0/30 |
| SONNET+TH-112 | 0.140 | 0.140 | 0.042 | $4.15 | 3/30 |
| SONNET+TH-114 | 0.045 | 0.047 | 0.048 | $3.58 | 2/30 |
| SONNET+TH-115 | 0.056 | 0.045 | 0.045 | $3.78 | 7/30 |

## Paired per-task difference vs SONNET (bootstrap over tasks, 10,000 resamples, CI90)

| arm | tool | split | mean diff | CI90 | verdict |
|---|---|---|---|---|---|
| SONNET+TH-111 | snowball | all | -0.0681 | [-0.1392, -0.0012] | HARM |
| SONNET+TH-111 | snowball | deep | -0.1333 | [-0.2667, +0.0000] | NOISE |
| SONNET+TH-111 | snowball | wide | -0.0030 | [-0.0272, +0.0219] | NOISE |
| SONNET+TH-112 | co-citation | all | -0.0438 | [-0.2067, +0.1232] | NOISE |
| SONNET+TH-112 | co-citation | deep | -0.0667 | [-0.4000, +0.2667] | NOISE |
| SONNET+TH-112 | co-citation | wide | -0.0209 | [-0.0462, +0.0004] | NOISE |
| SONNET+TH-114 | full-text RAG | all | -0.1047 | [-0.2305, -0.0059] | HARM |
| SONNET+TH-114 | full-text RAG | deep | -0.2000 | [-0.4000, +0.0000] | NOISE |
| SONNET+TH-114 | full-text RAG | wide | -0.0095 | [-0.0358, +0.0255] | NOISE |
| SONNET+TH-115 | rerank | all | -0.1028 | [-0.2299, -0.0023] | HARM |
| SONNET+TH-115 | rerank | deep | -0.2000 | [-0.4000, +0.0000] | NOISE |
| SONNET+TH-115 | rerank | wide | -0.0057 | [-0.0344, +0.0215] | NOISE |

Tool misuse = sessions that failed the tool's structural check (agent skipped the tool, gave it too few anchors, or submitted papers the tool never saw). They stay in the analysis (intent to treat).

Theorycraft (official scorer, run-level Welch within claude-sonnet-5-5, n=3 vs 3): every arm NOISE.
TH-111 -0.068 CI90 [-0.236, +0.100]; TH-112 -0.044 [-0.211, +0.124]; TH-114 and TH-115 about -0.10, CIs span 0.

## Per Deep task (score per sample)

| task | CONTROL | +TH-111 | +TH-112 | +TH-114 | +TH-115 |
|---|---|---|---|---|---|
| arb-deep-004 | 0/0/0 | 0/0/0 | 0/0/0 | 0/0/0 | 0/0/0 |
| arb-deep-007 | 0/1/1 | 0/0/1 | 0/0/0 | 0/0/0 | 0/0/0 |
| arb-deep-012 | 0/0/0 | 0/0/0 | 1/1/0 | 0/0/0 | 0/0/0 |
| arb-deep-019 | 0/0/0 | 0/0/0 | 0/0/0 | 0/0/0 | 0/0/0 |
| arb-deep-014 | 0/0/1 | 0/0/0 | 0/0/0 | 0/0/0 | 0/0/0 |

## Reading

- **No tool helps.** Not one arm beats plain Sonnet; every point estimate is negative. The official run-level test
  calls all four NOISE. The paired per-task test calls TH-111, TH-114 and TH-115 HARM overall, but only just (the CI
  upper bounds are -0.001 to -0.006), and all of it comes from Deep task arb-deep-007, which the control solved 2/3
  and the tool arms 0-1/3. Treat that as "no help, possibly a small distraction", not as a rejection.
- **One real signal:** co-citation (TH-112) solved arb-deep-012 in 2 of 3 samples. Plain Sonnet never solved it, and
  only Opus had before. One task, so an anecdote, but it matches Stage 1 (co-citation rescued missing papers most often).
- **Wide is flat for every tool** (-0.02 to 0). Stage 1 showed snowball and co-citation find missing Wide papers in
  about 60% of tasks; agents given the tools did not turn that into recall.
- **Caveats:** (1) the CONTROL ran earlier today, not interleaved with these arms, and its own samples spread from
  0.045 to 0.264; (2) the tools ran on the local models as first built (Qwen3.5-9B judge whose RCS scores were almost
  all 0 or 1, nomic-embed v1.5, OpenScholar reranker), which the model bake-off (Q4-M10-BAKEOFF) replaces; (3) the
  TH-114 agent never handed the tool the gold paper in the traces checked, so a better judge alone may not rescue it.
- **Status:** theories stay at testing. Only SIGNIFICANT_HARM rejects, the official verdict is NOISE, and the
  bake-off re-runs the arms whose model changes.

## Investigation: why every tool arm scored below the control (2026-12-07)

All four arms scoring below plain Sonnet looked like a setup problem, so the setup was checked:

- **Harness:** no change between the control run (d0e93146f) and this run beyond run-id waves and --resume.
- **Prompts:** each tool arm gets the control prompt plus a 3-line "## Mechanism" block, nothing else.
- **Scoring:** tool arms submit more DOIs (TH-112: 22 vs control 1). None of the 48 DOI submissions is a gold
  paper under another id (titles checked on OpenAlex), so the scorer does not penalise them.
- **Control:** the flaw. All four arms were compared with ONE control of 3 samples, run earlier in the day, not
  interleaved. Each Deep solve moves a whole sample's composite by about 0.1.

**A/A test:** the same SONNET control was re-run now (30 sessions, $4.08, results/th117_aa_control.json,
recorded in Theorycraft as CONTROL wave stage2-aa). Composite 0.050 / 0.136 / 0.160 vs the morning control's
0.045 / 0.145 / 0.264: the control alone moved -0.036 (CI90 [-0.134, +0.064]), as big as the TH-111/112 effects.

With the control pooled to 6 samples (Theorycraft, official scorer):

| theory | delta vs control | CI90 | verdict |
|---|---|---|---|
| TH-111 snowball | -0.050 | [-0.141, +0.041] | NOISE |
| TH-112 co-citation | -0.026 | [-0.116, +0.064] | NOISE |
| TH-114 full-text RAG | -0.087 | [-0.153, -0.021] | SIGNIFICANT_HARM |
| TH-115 rerank | -0.085 | [-0.152, -0.018] | SIGNIFICANT_HARM |

Deep answers of "none" (no paper matches) per 15 sessions: control 5 (morning) and 5 (A/A), TH-111 4, TH-112 3,
**TH-114 8, TH-115 8**. Deep solves: pooled control 5/30, TH-114 0/15, TH-115 0/15.

**Reading:**

- The "everything did worse" pattern was mostly the shared, lucky control. Snowball and co-citation are
  indistinguishable from plain Sonnet.
- Full-text RAG and rerank really do hurt on Deep, and the mechanism is visible: they talk the agent out of
  answering. With those tools the agent says "none" 8/15 times instead of 5/15. The likely cause is the tool
  models as first built: the Qwen3.5-9B judge scored almost every chunk 0 or 1 ("no evidence"), and the 2024
  reranker / embedder rank the right paper badly (bake-off: nomic Deep MRR 0.029). The bake-off measured both as
  far worse than current models.
- Statuses stay at testing: the harm is a verdict on these tools with these models, and the bake-off re-run
  (Q4-T24) re-tests them with the winning models against a control run alongside the arms.
- **Design fix for every later run:** run the control in the same launch as the treatment arms, interleaved
  (th117.py already interleaves arms within a launch), never reuse an earlier control.
