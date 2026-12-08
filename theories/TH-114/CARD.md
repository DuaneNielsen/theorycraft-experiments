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
