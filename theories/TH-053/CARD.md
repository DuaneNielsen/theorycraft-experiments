# TH-053: Fresh Context Resets per Vertical Slice

- **Theory ID:** `TH-053`
- **Status:** `inconclusive`
- **Reference Citation:** Anthropic, "Effective Harnesses for Long-Running Agents" (2025)
- **Reference URL:** https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

Reset agent context between vertical slices with a compact handoff artifact to avoid multi-turn context rot.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
