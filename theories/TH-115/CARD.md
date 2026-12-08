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
