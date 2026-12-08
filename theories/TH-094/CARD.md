# TH-094: Visible Unit Tests Only

- **Theory ID:** `TH-094`
- **Status:** `testing` (2026-12-08, ledger log by Q1-REQ-REP under README item 5, 2d0935a: no cell is powered, so it can neither be rejected nor judged inconclusive; cells frontier-spec-ab/gemini n 3 vs 6 (large harm, CI90 -0.69 to -0.48, but unpowered) and minimail n 1 vs 1. The earlier status predates the adopted rule. Needs N >= 6 per arm in at least 2 cells for a verdict.)
- **Relevant Benchmarks:** `frontier-spec-ab`, `minimail-spec-ab`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab`, `minimail-spec-ab`

## Hypothesis

Give the coding agent ONLY visible unit tests (no prose or schema specification) and let it iterate until visible tests pass. Tests the reward-hacking hypothesis: agents overfit to visible tests and collapse on hidden generalization tests.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
