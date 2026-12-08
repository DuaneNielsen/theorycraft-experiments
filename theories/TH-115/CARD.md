# TH-115: Retrieve-Rerank + Zero-Assumption API Audit (OpenScholar + CiteCheck)

- **Theory ID:** `TH-115`
- **Status:** `testing`
- **Reference Citation:** OpenScholar: Synthesizing Scientific Literature with Retrieval-Augmented LMs (AI2/UW, arXiv:2411.14199)
- **Reference URL:** https://arxiv.org/abs/2411.14199
- **Relevant Benchmarks:** `autoresearch-bench`, `autoresearch-bench-s42`, `frontier-ai-lit-2026`
- **Benchmarks Tested (Theorycraft):** `autoresearch-bench`, `autoresearch-bench-s42`, `frontier-ai-lit-2026`

## Hypothesis

Pairing LLM relevance reranking with mandatory live OpenAlex/arXiv ID verification eliminates citation hallucination while boosting precision and calibrated abstention.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._

## Stage 2 v2 evidence

Adding reranking to SONNET reduced the composite from 0.2007 to 0.1670 on the 20-task subset. The task-paired difference was −0.0337 (CI90 [−0.0760, +0.0024], NOISE). Its upper bound allows a small gain and rules out the preregistered +0.05 gain (REJECT). The wave-only Theorycraft Welch verdict was NOISE. [Q4-T27 analysis](../benchmarks/autoresearch-bench/results/q4_stage2v2.md)

Wide recall rose from 0.1891 to 0.2133, while Wide IoU moved from 0.1015 to 0.1007 and Deep solves fell from 9/30 to 7/30. The rerank canary showed gold on 13/18 tasks (72%), below its 90% gate. [Q4-T27 analysis](../benchmarks/autoresearch-bench/results/q4_stage2v2.md)

The earlier Stage 2 wave is invalid evidence for TH-115. [Stage 2 failure analysis](../benchmarks/autoresearch-bench/results/stage2_failure_analysis.md)
