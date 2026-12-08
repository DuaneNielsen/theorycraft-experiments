# TH-112: Bibliographic Coupling + Co-Citation PPR

- **Theory ID:** `TH-112`
- **Status:** `testing`
- **Reference Citation:** Mechanism from classical bibliometrics (Kessler coupling, Small co-citation, personalised PageRank); SciNet (arXiv:2601.03260) is a benchmark, not the method
- **Reference URL:** https://arxiv.org/abs/2601.03260
- **Relevant Benchmarks:** `autoresearch-bench`, `autoresearch-bench-s42`, `frontier-ai-lit-2026`
- **Benchmarks Tested (Theorycraft):** `autoresearch-bench`, `autoresearch-bench-s42`, `frontier-ai-lit-2026`

## Hypothesis

Ranking candidate papers via shared-reference bibliographic coupling and forward co-citation Personalized PageRank merged with semantic embeddings bridges terminology silos across subfields.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._

## Stage 2 v2 evidence

Adding co-citation to SONNET reduced the composite from 0.2007 to 0.1571 on the 20-task subset. The task-paired difference was −0.0437 (CI90 [−0.1081, −0.0050], HARM). The upper bound rules out the preregistered +0.05 gain (REJECT). The wave-only Theorycraft Welch comparison across three runs per arm returned NOISE. [Q4-T27 analysis](../benchmarks/autoresearch-bench/results/q4_stage2v2.md)

Deep solves fell from 9/30 to 7/30 and Wide IoU from 0.1015 to 0.0808. In 21 calls a known gold paper ranked below the printed cutoff. [Retrieval audit](../benchmarks/autoresearch-bench/results/q4_stage2v2.md#tool-execution-gold-retrieval-and-selection)

The earlier Stage 2 wave is invalid evidence for TH-112. [Stage 2 failure analysis](../benchmarks/autoresearch-bench/results/stage2_failure_analysis.md)
