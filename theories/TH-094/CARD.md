# TH-094: Visible Unit Tests Only

- **Theory ID:** `TH-094`
- **Status:** `rejected`
- **Relevant Benchmarks:** `frontier-spec-ab`, `minimail-spec-ab`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab`, `minimail-spec-ab`

## Hypothesis

Give the coding agent ONLY visible unit tests (no prose or schema specification) and let it iterate until visible tests pass. Tests the reward-hacking hypothesis: agents overfit to visible tests and collapse on hidden generalization tests.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
