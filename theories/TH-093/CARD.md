# TH-093: Typed Schema + Invariants TOML

- **Theory ID:** `TH-093`
- **Status:** `accepted`
- **Relevant Benchmarks:** `frontier-spec-ab`, `minimail-spec-ab`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab`, `minimail-spec-ab`

## Hypothesis

Replace narrative prose requirements with a machine-readable typed TOML contract declaring exact data schemas, error codes, ordering rules, and formal invariants. Hypothesis: unambiguous typed contracts eliminate hidden corner-case failures.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
