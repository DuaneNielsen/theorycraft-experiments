# Bake-off summary and what the tools run (Q4-T23-BAKEOFF-PICK)

## What was decided, in order

1. **Bake-off picks** (pre-registered rule: best Deep MRR / AUROC; within 0.02 take the cheaper and faster; a gain whose CI90 includes 0 does not replace the current model):

| slot | rule's pick | numbers |
| --- | --- | --- |
| A judge (T20) | Gemma 4 26B-A4B | AUROC 0.917; Haiku 5.5 0.896; Qwen3.8-27B 0.896; current Qwen3.5-9B 0.674; Luna not run (usage limit) |
| B embedder (T21) | Nemotron-3.5-Embed-8B | Deep MRR 0.205 vs nomic 0.029, paired +0.177 real |
| C rerank (T22) | Gemma 4 pointwise top-30 | merit 0.273 (Haiku 0.276 tied); no rerank beats the Nemotron first stage (0.278) |

2. **Duane's rulings overrode the open-model picks.** First, Q4-ASK-GPU-FIT-R2 = haiku-llm (GPU holds only the embedder). Then the open models were **dropped entirely for speed**: no llama-server, no embedding service, no GPU in any tool. Finally **GPT-6-Luna runs every model step** (via the second codex account, `codex-vix`). The nomic embedder, the Qwen3.5-9B judge and the OpenScholar reranker stay behind `Q4_MECH_MODELS=v1`.

Caveat, stated plainly: Luna was never measured in the bake-off (it was blocked by the usage limit on the main account), so the v2 tools use a model whose judge, embedder-substitute and reranker quality is unmeasured. The bake-off numbers above support Nemotron and Gemma/Haiku, not Luna listwise.

## What changed in each tool (`Q4_MECH_MODELS=v2`, the default; `v1` = old local models)

- **snowball (TH-111):** hop-1 frontier and pool ranking by Luna listwise score instead of nomic cosine.
- **cocite-ppr (TH-112):** the question-similarity component is the Luna listwise score / 10.
- **lineage (TH-113):** tree ranking by Luna listwise score.
- **fulltext-rag (TH-114):** chunk retrieval = lexical prefilter (top 60 chunks) + one Luna listwise call, top 10 kept; RCS judge = Luna with the unchanged PaperQA2 RCS prompt (was Qwen3.5-9B).
- **rerank (TH-115):** Luna listwise over all candidates (title + 300 chars of abstract), replacing the OpenScholar cross-encoder. No separate pointwise stage.
- **Listwise:** one call scores up to 60 candidates 0-10 and replies with JSON `{index: score}`; pools above 300 use bigger batches so a pool takes at most 5 calls. Ties keep incoming order. Unparseable reply: retried once, then the tool errors. A call failing twice errors too; no other model is ever substituted.
- **Cost accounting:** codex reports tokens, not dollars. Each tool's trace has `result.llm` (calls, seconds, tokens) and `result.cost_usd`, an **estimate** at the bake-off list prices (input 2.5, cached 0.25, output 15.0 USD per 1M tokens). `th117.py` adds the trace costs to each session's `cost_usd` (`mechanism_cost_usd`), so the spend stop counts them; the session record also carries `mechanism_cost_usd`.
- CLIs, output formats and the structural checks are unchanged (rerank's accepted model id now also lists the Luna one).

All five Stage 2 arms (TH-111 to TH-115) change models: every one of them now makes Luna calls.

## Smoke (one call per tool, task arb-deep-004, via researchq)

| tool | Luna calls | secs | tokens in / cached / out | est. USD |
| --- | --- | --- | --- | --- |
| snowball | 9 | 144.1 | 246173 / 107136 / 3896 | 0.433 |
| cocite-ppr | 5 | 98.46 | 111317 / 51712 / 2237 | 0.195 |
| lineage | 5 | 74 | 90947 / 36224 / 1113 | 0.163 |
| fulltext-rag | 11 | 125.17 | 195472 / 141312 / 1753 | 0.197 |
| rerank | 1 | 33.66 | 94626 / 71680 / 423 | 0.082 |

Total estimated 1.07 USD (token estimate, not an invoice; the $1 paid cap was written for Haiku dollars). Each codex call carries about 20k tokens of fixed overhead, so a listwise batch costs far more than its candidates alone. snowball made 9 calls (the target was 5): it ranks per hop plus the pinned set, three similarity passes. fulltext-rag's 11 calls are 1 listwise plus 10 per-chunk RCS calls (the RCS judge is per chunk by design). The rerank smoke pool held only 20 candidates, so its structural check (needs 30) reports a gap; that is the pool, not the tool.

## Running a v2 arm

No service to start. Needs `codex-vix` on PATH (second codex account, managed telemetry block untouched), the benchmark `.venv`, and for th117 `export OPENALEX_API_KEY="$(secret get example.openalex-api-key)"`. `Q4_MECH_MODELS=v1` restores the old models (needs the llama-server on :8095 and a GPU for nomic and the reranker). The abandoned Nemotron embedding service was removed; nothing is left running on the GPU.

## Tests (testq)

test_mech_v2.py (new, 10), test_th117.py, test_mechanisms.py, the five test_mech_* files, test_stage1_cocite_ppr.py, test_lit_search.py, test_run_bench_q5.py, test_bakeoff_*.py: 184 passed, 1 failed, 0 skipped, 0 xfailed. The failure, `test_run_bench_q5.py::FidelityTests::test_real_stub_check_is_not_executed`, is pre-existing: it expects the old "not implemented" text from a rerank stub that HEAD's `structural_check` never emitted. A `conftest.py` pins v1 for existing tests so they never call Luna.
