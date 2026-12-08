# TH-111: 2-Hop Citation Snowballing (GoR)

- **Theory ID:** `TH-111`
- **Status:** `retired`
- **Reference Citation:** Sahu, Charlin, Pal, "Rethinking Literature Search Evaluation" (arXiv:2605.29234): bibliography-expansion Deep Research pipeline
- **Reference URL:** https://arxiv.org/abs/2605.29234
- **Relevant Benchmarks:** `autoresearch-bench-s42`, `frontier-ai-lit-2026`
- **Benchmarks Tested (Theorycraft):** `autoresearch-bench-s42`, `frontier-ai-lit-2026`

## Hypothesis

Seeding with semantic/keyword search and expanding 2-hop forward (citing) and backward (referenced) citation neighborhoods over OpenAlex/arXiv lifts literature recall dramatically over flat search.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._

## Stage 2 v2 evidence

The final snowball canary printed the gold paper on 0/6 calls, including four calls where it was present in the full candidate pool. Amendment 3 retired TH-111 before the wave. The 12 v2 runs cover SONNET and three other tools, so there is no snowball effect estimate or verdict. Theorycraft records `retired` and its advisory rule implies `testing`. [Pre-launch ruling](../benchmarks/autoresearch-bench/results/stage2v2_prereg.md) · [Q4-T27 analysis](../benchmarks/autoresearch-bench/results/q4_stage2v2.md)

The earlier Stage 2 wave is invalid evidence for TH-111. [Stage 2 failure analysis](../benchmarks/autoresearch-bench/results/stage2_failure_analysis.md)
