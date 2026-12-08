# TH-095: Black-Box Simulator

- **Theory ID:** `TH-095`
- **Status:** `testing` (2026-12-08, ledger log by Q1-REQ-REP under README item 5, 2d0935a: no cell is powered, so it can neither be rejected nor judged inconclusive; cells frontier-spec-ab/gemini n 3 vs 6 INCONCLUSIVE and minimail n 1 vs 1. The earlier status predates the adopted rule. Needs N >= 6 per arm in at least 2 cells for a verdict.)
- **Relevant Benchmarks:** `frontier-spec-ab`, `minimail-spec-ab`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab`, `minimail-spec-ab`

## Hypothesis

Provide an interactive black-box reference simulator the agent can probe with arbitrary inputs instead of reading a written specification. Hypothesis: active black-box probing matches or beats written specs.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
