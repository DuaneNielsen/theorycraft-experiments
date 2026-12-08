# Bake-off: reranker slot (Q4-T22-BAKEOFF-RERANK)

Each task's first-stage top 100 (cosine of Nemotron-3.5-Embed-8B, the slot B winner, cached embeddings) is re-ranked by each candidate against question vs title+abstract; papers below rank 100 keep first-stage order. LLM pointwise candidates score the top 30 0-10 (the PaperQA2 RCS prompt as slot A, thinking off) and reorder only those; ranks 31+ keep the order they came in with, and score ties keep that incoming order. Dataset: bakeoff-v1 (Q4-T19). Metrics as slot B. Bootstrap over tasks, 10000 resamples, seed 20261207, CI90; diffs are paired against the OpenScholar reranker (CI excluding 0 is marked **real**). Gold read only by the scorer. Not recorded in Theorycraft.

- Deep: 18 tasks (arb-deep-005, arb-deep-010 are is_none, excluded). Wide: 20 tasks.

## First-stage ceiling (what a reranker of this pool can reach)

| cutoff | Deep: tasks with gold inside | Wide: recall |
| --- | --- | --- |
| top 30 | 0.389 [0.222, 0.556] | 0.354 [0.291, 0.422] |
| top 100 | 0.667 [0.500, 0.833] | 0.614 [0.534, 0.697] |

## Deep

| candidate | mrr | recall@1 | recall@10 |
| --- | --- | --- | --- |
| First stage: Nemotron-3.5-Embed-8B (no rerank) | 0.205 [0.081, 0.357] | 0.167 [0.056, 0.333] | 0.333 [0.167, 0.500] |
| OpenScholar reranker (current) | 0.036 [0.013, 0.063] | 0.000 [0.000, 0.000] | 0.111 [0.000, 0.222] |
| Qwen3-Reranker-4B | 0.111 [0.043, 0.214] | 0.056 [0.000, 0.167] | 0.389 [0.222, 0.556] |
| Nemotron-3.5-Rerank-8B | 0.067 [0.039, 0.101] | 0.000 [0.000, 0.000] | 0.222 [0.056, 0.389] |
| Alibaba core-reranker-8b | 0.090 [0.047, 0.139] | 0.000 [0.000, 0.000] | 0.278 [0.111, 0.444] |
| Gemma 4 26B-A4B pointwise (top 30 of first stage) | 0.209 [0.081, 0.358] | 0.167 [0.056, 0.333] | 0.278 [0.111, 0.444] |
| Gemma 4 26B-A4B pointwise (top 30 of OpenScholar rerank) | 0.073 [0.013, 0.180] | 0.056 [0.000, 0.167] | 0.111 [0.000, 0.222] |
| Claude Haiku 5.5 pointwise (top 30 of first stage) | 0.215 [0.096, 0.349] | 0.111 [0.000, 0.222] | 0.333 [0.167, 0.500] |
| Claude Haiku 5.5 pointwise (top 30 of OpenScholar rerank) | 0.119 [0.035, 0.229] | 0.056 [0.000, 0.167] | 0.167 [0.056, 0.333] |

Paired difference vs OpenScholar reranker (deep):

| candidate | mrr | recall@1 | recall@10 |
| --- | --- | --- | --- |
| First stage: Nemotron-3.5-Embed-8B (no rerank) | +0.169 [+0.038, +0.325] **real** | +0.167 [+0.056, +0.333] **real** | +0.222 [+0.000, +0.444] |
| Qwen3-Reranker-4B | +0.076 [+0.026, +0.154] **real** | +0.056 [+0.000, +0.167] | +0.278 [+0.111, +0.444] **real** |
| Nemotron-3.5-Rerank-8B | +0.031 [+0.001, +0.066] **real** | +0.000 [+0.000, +0.000] | +0.111 [-0.056, +0.278] |
| Alibaba core-reranker-8b | +0.054 [+0.030, +0.082] **real** | +0.000 [+0.000, +0.000] | +0.167 [+0.056, +0.333] **real** |
| Gemma 4 26B-A4B pointwise (top 30 of first stage) | +0.173 [+0.039, +0.328] **real** | +0.167 [+0.056, +0.333] **real** | +0.167 [-0.056, +0.389] |
| Gemma 4 26B-A4B pointwise (top 30 of OpenScholar rerank) | +0.038 [-0.026, +0.139] | +0.056 [+0.000, +0.167] | +0.000 [-0.111, +0.111] |
| Claude Haiku 5.5 pointwise (top 30 of first stage) | +0.179 [+0.068, +0.301] **real** | +0.111 [+0.000, +0.222] | +0.222 [+0.000, +0.444] |
| Claude Haiku 5.5 pointwise (top 30 of OpenScholar rerank) | +0.083 [+0.019, +0.166] **real** | +0.056 [+0.000, +0.167] | +0.056 [+0.000, +0.167] |

## Wide

| candidate | recall@10 | recall@50 | ndcg@50 |
| --- | --- | --- | --- |
| First stage: Nemotron-3.5-Embed-8B (no rerank) | 0.219 [0.156, 0.286] | 0.476 [0.397, 0.561] | 0.351 [0.292, 0.412] |
| OpenScholar reranker (current) | 0.138 [0.079, 0.205] | 0.432 [0.364, 0.508] | 0.276 [0.220, 0.336] |
| Qwen3-Reranker-4B | 0.114 [0.072, 0.161] | 0.376 [0.276, 0.483] | 0.236 [0.181, 0.294] |
| Nemotron-3.5-Rerank-8B | 0.185 [0.122, 0.255] | 0.474 [0.396, 0.554] | 0.330 [0.272, 0.392] |
| Alibaba core-reranker-8b | 0.183 [0.125, 0.245] | 0.409 [0.321, 0.500] | 0.282 [0.222, 0.346] |
| Gemma 4 26B-A4B pointwise (top 30 of first stage) | 0.188 [0.129, 0.251] | 0.476 [0.397, 0.561] | 0.337 [0.284, 0.392] |
| Gemma 4 26B-A4B pointwise (top 30 of OpenScholar rerank) | 0.142 [0.101, 0.186] | 0.432 [0.364, 0.508] | 0.278 [0.231, 0.328] |
| Claude Haiku 5.5 pointwise (top 30 of first stage) | 0.233 [0.183, 0.284] | 0.476 [0.397, 0.561] | 0.338 [0.288, 0.388] |
| Claude Haiku 5.5 pointwise (top 30 of OpenScholar rerank) | 0.177 [0.137, 0.220] | 0.432 [0.364, 0.508] | 0.300 [0.247, 0.354] |

Paired difference vs OpenScholar reranker (wide):

| candidate | recall@10 | recall@50 | ndcg@50 |
| --- | --- | --- | --- |
| First stage: Nemotron-3.5-Embed-8B (no rerank) | +0.080 [+0.016, +0.147] **real** | +0.044 [-0.023, +0.119] | +0.075 [+0.027, +0.127] **real** |
| Qwen3-Reranker-4B | -0.024 [-0.085, +0.039] | -0.056 [-0.151, +0.041] | -0.040 [-0.104, +0.025] |
| Nemotron-3.5-Rerank-8B | +0.047 [-0.019, +0.116] | +0.043 [-0.028, +0.116] | +0.054 [-0.007, +0.116] |
| Alibaba core-reranker-8b | +0.045 [-0.035, +0.127] | -0.022 [-0.115, +0.072] | +0.006 [-0.072, +0.086] |
| Gemma 4 26B-A4B pointwise (top 30 of first stage) | +0.050 [-0.047, +0.146] | +0.044 [-0.023, +0.119] | +0.061 [+0.008, +0.117] **real** |
| Gemma 4 26B-A4B pointwise (top 30 of OpenScholar rerank) | +0.004 [-0.037, +0.043] | +0.000 [+0.000, +0.000] | +0.002 [-0.031, +0.034] |
| Claude Haiku 5.5 pointwise (top 30 of first stage) | +0.094 [+0.020, +0.170] **real** | +0.044 [-0.023, +0.119] | +0.062 [-0.002, +0.128] |
| Claude Haiku 5.5 pointwise (top 30 of OpenScholar rerank) | +0.039 [-0.008, +0.082] | +0.000 [+0.000, +0.000] | +0.024 [-0.011, +0.059] |

## Wall and cost

| candidate | load s | s/task | USD/task | USD total |
| --- | --- | --- | --- | --- |
| First stage: Nemotron-3.5-Embed-8B (no rerank) | - | 0.0 | 0.0000 | 0.000 |
| OpenScholar reranker (current) | 10.7 | 0.3 | 0.0000 | 0.000 |
| Qwen3-Reranker-4B | 17.6 | 2.7 | 0.0000 | 0.000 |
| Nemotron-3.5-Rerank-8B | 25.6 | 4.0 | 0.0000 | 0.000 |
| Alibaba core-reranker-8b | 18.5 | 4.8 | 0.0000 | 0.000 |
| Gemma 4 26B-A4B pointwise (top 30 of first stage) | - | 18.4 | 0.0000 | 0.000 |
| Gemma 4 26B-A4B pointwise (top 30 of OpenScholar rerank) | - | 17.4 | 0.0000 | 0.000 |
| Claude Haiku 5.5 pointwise (top 30 of first stage) | - | 72.3 | 0.0197 | 0.787 |
| Claude Haiku 5.5 pointwise (top 30 of OpenScholar rerank) | - | 71.6 | 0.0193 | 0.771 |

Paid total for this task: Haiku USD 1.195 for 1848 calls (hard stop 3; slot A spent separately, well inside the shared 6 USD stop). The two Haiku rows share calls where the two top-30 sets overlap, so their USD totals do not add up to this figure. Gemma and the cross-encoders cost nothing.

s/task is scoring the task's top-100 pool (cross-encoders; the first stage is free here, its embedding time is in the slot B report) or, for LLM rows, the sum of call walls divided by the parallelism. GPU is shared with another tenant, so wall is indicative.

## Figure of merit (mean of Deep MRR and Wide nDCG@50)

| candidate | merit |
| --- | --- |
| First stage: Nemotron-3.5-Embed-8B (no rerank) | 0.278 |
| OpenScholar reranker (current) | 0.156 |
| Qwen3-Reranker-4B | 0.174 |
| Nemotron-3.5-Rerank-8B | 0.198 |
| Alibaba core-reranker-8b | 0.186 |
| Gemma 4 26B-A4B pointwise (top 30 of first stage) | 0.273 |
| Gemma 4 26B-A4B pointwise (top 30 of OpenScholar rerank) | 0.176 |
| Claude Haiku 5.5 pointwise (top 30 of first stage) | 0.276 |
| Claude Haiku 5.5 pointwise (top 30 of OpenScholar rerank) | 0.209 |

## Pick

Rule fixed before results were read: figure of merit = mean of Deep MRR and Wide nDCG@50; best wins, anything within 0.02 is a contender, and the cheaper (USD/task) then faster (s/task) contender wins. Only candidates that cover every gold task are eligible.

**Gemma 4 26B-A4B pointwise (top 30 of first stage)**; contenders: Gemma 4 26B-A4B pointwise (top 30 of first stage), Claude Haiku 5.5 pointwise (top 30 of first stage).

Against the no-rerank first stage (merit 0.278): no candidate scores a higher merit, so none of these rerankers improves on the Nemotron-3.5-Embed-8B order on this dataset. The pick is the best of the rerank-stage candidates only.

## Not run

- GPT-6-Luna: codex usage limit until Dec 30 2026 (slot A smoke failed the same way); no call made, paid spend 0.

## Scoring notes

- OpenScholar: sentence-transformers CrossEncoder, fp16, 512 tokens, 'title. abstract' (mechanisms/rerank.py as shipped).
- Qwen3-Reranker-4B: sentence-transformers CrossEncoder with the model's own chat template and yes/no LogitScore, default instruction, bf16, 1024 tokens.
- Nemotron-3.5-Rerank-8B: sentence-transformers CrossEncoder (transformers 5.x shadow install on PYTHONPATH outside the repo), bf16, 1024 tokens.
- core-reranker-8b: its card documents only the embedding sibling, so scoring follows its parent Qwen3-VL-Reranker: yes/no logit difference at the last token of the Qwen3-Reranker system/Instruct/Query/Document template, instruction 'Retrieve text relevant to the user's query.', text only, bf16, 1536 tokens. No think block is appended.
- Gemma 4 26B-A4B UD-Q4_K_M via llama-server (llama.cpp 5c28615b), --cache-ram 0, thinking off per request.
