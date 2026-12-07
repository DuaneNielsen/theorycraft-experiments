# TH-095: Black-Box Simulator

- **Theory ID:** `TH-095`
- **Status:** `inconclusive`
- **Relevant Benchmarks:** `frontier-spec-ab`, `minimail-spec-ab`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab`, `minimail-spec-ab`

## Hypothesis

Provide an interactive black-box reference simulator the agent can probe with arbitrary inputs instead of reading a written specification. Hypothesis: active black-box probing matches or beats written specs.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
