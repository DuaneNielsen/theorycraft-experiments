# TH-111: 2-Hop Citation Snowballing (GoR)

- **Theory ID:** `TH-111`
- **Status:** `testing`
- **Reference Citation:** Sahu, Charlin, Pal, "Rethinking Literature Search Evaluation" (arXiv:2605.29234): bibliography-expansion Deep Research pipeline
- **Reference URL:** https://arxiv.org/abs/2605.29234
- **Relevant Benchmarks:** `autoresearch-bench-s42`, `frontier-ai-lit-2026`
- **Benchmarks Tested (Theorycraft):** `autoresearch-bench-s42`, `frontier-ai-lit-2026`

## Hypothesis

Seeding with semantic/keyword search and expanding 2-hop forward (citing) and backward (referenced) citation neighborhoods over OpenAlex/arXiv lifts literature recall dramatically over flat search.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
