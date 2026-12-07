# TH-108: Counterfactual Proof-of-Bug Review Filter

- **Theory ID:** `TH-108`
- **Status:** `inconclusive`
- **Reference Citation:** Fix-Guided Counterfactual Verification Pattern (2025–2026)
- **Relevant Benchmarks:** `frontier-spec-ab`, `ircv3`, `promql`
- **Benchmarks Tested (Theorycraft):** `ircv3`

## Hypothesis

Require every code review finding to attach an executable minimal reproducer test. Run the reproducer against the current implementation: if it fails to reproduce the bug (or breaks existing passing tests), silently drop the review comment so only execution-proven defects trigger code edits.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
