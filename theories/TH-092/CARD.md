# TH-092: Gherkin BDD Spec

- **Theory ID:** `TH-092`
- **Status:** `testing`
- **Relevant Benchmarks:** `frontier-spec-ab`, `minimail-spec-ab`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab`, `minimail-spec-ab`

## Hypothesis

Express requirements as structured Given-When-Then Gherkin scenarios covering normal flows and edge cases instead of narrative prose. Hypothesis: explicit scenario structure eliminates ambiguity and reduces variance on hidden composition tests.

## Status 2026-12-08: testing (no powered cell)

Brought into line with README item 5 by a Theorycraft theory log (25 run ids).

- **frontier-spec-ab / gemini:** +25.9 bits, CI90 [24.1, 27.7], N 3 vs 6. ACCEPT, but N = 3 is below the item 5 minimum, so the cell does not count.
- **minimail-spec-ab / gemini:** N 1 vs 1, needs runs.
- **What it needs:** a powered frontier-spec-ab cell with an interleaved control, and a second model family.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
