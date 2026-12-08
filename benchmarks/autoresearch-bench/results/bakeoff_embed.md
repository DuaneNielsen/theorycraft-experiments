# Bake-off: embedder slot (Q4-T21-BAKEOFF-EMBED)

Each task pool ranked by cosine(question, title+abstract). Dataset: bakeoff-v1 (Q4-T19). Bootstrap over tasks, 10000 resamples, seed 20261207, CI90. Diff columns are paired against nomic (CI excluding 0 is marked **real**). Gold read only by the scorer.

- Deep: 18 tasks; arb-deep-005, arb-deep-010 are is_none (no gold), excluded from Deep metrics.
- Wide: 20 tasks. Gold matched to pool papers by arXiv id or normalised title.
- Papers with no abstract are embedded on title alone, for every model.

## Deep

| model | mrr | recall@1 | recall@10 |
| --- | --- | --- | --- |
| nomic | 0.029 [0.007, 0.053] | 0.000 [0.000, 0.000] | 0.111 [0.000, 0.222] |
| qwen3-8b | 0.136 [0.050, 0.242] | 0.056 [0.000, 0.167] | 0.278 [0.111, 0.444] |
| nemotron-8b | 0.205 [0.081, 0.357] | 0.167 [0.056, 0.333] | 0.333 [0.167, 0.500] |
| diver-4b | 0.176 [0.061, 0.339] | 0.167 [0.056, 0.333] | 0.167 [0.056, 0.333] |

Paired difference vs nomic (deep):

| model | mrr | recall@1 | recall@10 |
| --- | --- | --- | --- |
| qwen3-8b | +0.107 [+0.025, +0.211] **real** | +0.056 [+0.000, +0.167] | +0.167 [+0.000, +0.389] |
| nemotron-8b | +0.177 [+0.066, +0.319] **real** | +0.167 [+0.056, +0.333] **real** | +0.222 [+0.056, +0.389] **real** |
| diver-4b | +0.147 [+0.032, +0.298] **real** | +0.167 [+0.056, +0.333] **real** | +0.056 [-0.111, +0.222] |

## Wide

| model | recall@10 | recall@50 | ndcg@50 |
| --- | --- | --- | --- |
| nomic | 0.123 [0.072, 0.183] | 0.371 [0.277, 0.477] | 0.210 [0.158, 0.271] |
| qwen3-8b | 0.156 [0.093, 0.226] | 0.411 [0.334, 0.488] | 0.276 [0.206, 0.352] |
| nemotron-8b | 0.219 [0.156, 0.286] | 0.476 [0.397, 0.561] | 0.351 [0.292, 0.412] |
| diver-4b | 0.151 [0.094, 0.213] | 0.360 [0.271, 0.451] | 0.249 [0.184, 0.317] |

Paired difference vs nomic (wide):

| model | recall@10 | recall@50 | ndcg@50 |
| --- | --- | --- | --- |
| qwen3-8b | +0.033 [-0.009, +0.076] | +0.040 [-0.046, +0.124] | +0.066 [+0.025, +0.111] **real** |
| nemotron-8b | +0.096 [+0.043, +0.152] **real** | +0.105 [+0.021, +0.183] **real** | +0.140 [+0.082, +0.199] **real** |
| diver-4b | +0.028 [-0.034, +0.094] | -0.011 [-0.099, +0.077] | +0.039 [-0.006, +0.086] |

## Wall time

| model | load s | embed s (40 pools) |
| --- | --- | --- |
| nomic | 5.0 | 51.8 |
| qwen3-8b | 32.9 | 1041.1 |
| nemotron-8b | 21.6 | 1044.5 |
| diver-4b | 18.5 | 628.2 |

Wall-time caveats: embed s is the sum of per-pool times across runs. qwen3-8b hit a CUDA OOM at batch 16 beside the other tenant and was resumed at batch 4 (pools already cached kept); nemotron-8b needs transformers 5.x (ministral3), run with a shadow install on PYTHONPATH outside the repo. Max sequence length is 1024 tokens for every model. nomic ran fp16, the others bf16.

## Prompts

- nomic (nomic-ai/nomic-embed-text-v1.5): query `'search_query: '`, document `'search_document: '`
- qwen3-8b (Qwen/Qwen3-Embedding-8B): query `'Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:'`, document `''`
- nemotron-8b (nvidia/Nemotron-3.5-Embed-8B-BF16): query `'query: '`, document `'passage: '`
- diver-4b (AQ-MedAI/Diver-Retriever-4B-1020): query `'Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:'`, document `''`
