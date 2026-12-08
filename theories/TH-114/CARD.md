# TH-114: Multi-Phase Full-Text RAG + Query Refinement (PaperQA2)

- **Theory ID:** `TH-114`
- **Status:** `testing`
- **Reference Citation:** PaperQA2: Language Agents Achieve Superhuman Synthesis of Scientific Knowledge (FutureHouse, arXiv:2409.13740)
- **Reference URL:** https://arxiv.org/abs/2409.13740
- **Relevant Benchmarks:** `autoresearch-bench-s42`, `frontier-ai-lit-2026`
- **Benchmarks Tested (Theorycraft):** `autoresearch-bench-s42`, `frontier-ai-lit-2026`

## Hypothesis

Iterative query reformulation combined with full-text section inspection and contradiction/negative-result hunting improves lineage coverage and contrasting-paper recall.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._

## Stage 2 v2 evidence

Adding full-text verification to SONNET moved the composite from 0.2007 to 0.2038 on the 20-task subset. The task-paired difference was +0.0030 (CI90 [−0.0471, +0.0551], NOISE). The interval allows both a loss and the preregistered +0.05 gain (INCONCLUSIVE). The wave-only Theorycraft Welch verdict was NOISE. The live pooled SIGNIFICANT_GAIN used seven additional control runs from other waves. [Q4-T27 analysis](../benchmarks/autoresearch-bench/results/q4_stage2v2.md)

Full-text solved 10/30 Deep sessions against SONNET’s 9/30, while Wide IoU fell from 0.1015 to 0.0743. The pre-launch canary stopped for spend at 11/18 tasks. Gold ranked at least as high as the best distractor on 6/11, leaving its gate unevaluated. [Amended preregistration](../benchmarks/autoresearch-bench/results/stage2v2_prereg.md)

The earlier Stage 2 wave is invalid evidence for TH-114. [Stage 2 failure analysis](../benchmarks/autoresearch-bench/results/stage2_failure_analysis.md)
