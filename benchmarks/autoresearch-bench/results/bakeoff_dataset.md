# Bake-off dataset (Q4-T19-BAKEOFF, autoresearch-bench-s42)

Built by `build_bakeoff_data.py` (stages: pools, chunks, manifest); files in `data/bakeoff/`, manifest in `data/bakeoff/manifest.json`.

| item | value |
| --- | --- |
| tasks | 40 (20 Deep, 20 Wide) |
| pool papers (all tasks) | 39250 |
| papers with no abstract in OpenAlex | 6741 |
| tasks with gold injected | 29 |
| gold rows injected | 139 (17 unresolvable, title only) |
| Deep judge sets | 18 (2 is_none tasks have no gold) |

Hard-negative tiers: keyword_rank 35, sonnet_submitted 5, arxiv_query_search 10, embedder_rank 22.

- pools.json and judge_chunks.json carry no gold marker; gold and hard-negative ids are in labels.json and pool_sources.json (scoring harness only).
- The benchmark's answer and arxiv_id lists are not always index-aligned, so both identities of a gold are injected.
- Not recorded in Theorycraft (tool selection, not a test of TH-111..115). No LLM, no llama-server, no paid API; only the nomic embedder ran on the GPU.
