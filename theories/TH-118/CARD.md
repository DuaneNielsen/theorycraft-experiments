# TH-118: Deep research: an orchestrator with parallel research subagents beats a single Sonnet agent

- **Theory ID:** `TH-118`
- **Status:** `inconclusive`
- **Relevant Benchmarks:** `autoresearch-bench-s42`
- **Benchmarks Tested (Theorycraft):** `autoresearch-bench-s42`

## Hypothesis

Sonnet 5.5 as an orchestrator that fans out parallel research subagents (same model, same tools) finds more of the right papers than a single Sonnet 5.5 agent on autoresearch-bench-s42 (paired 10-task subset, N=3). Arm SONNET-DR vs CONTROL SONNET. Same model on both sides, so any gain is the workflow, not model power. Split from TH-117 on Duane's call (2026-12-07).

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
