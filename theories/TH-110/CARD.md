# TH-110: Agentic Symbolic Execution Review

- **Theory ID:** `TH-110`
- **Status:** `inconclusive`
- **Reference Citation:** Bug Finding with Agentic Symbolic Execution (Nov 2026)
- **Relevant Benchmarks:** `fb-fastapi`, `frontier-spec-ab`, `ircv3`, `promql`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `ircv3`, `scb-file_backup`

## Hypothesis

Equip the reviewer agent with a symbolic/property checker (e.g. CrossHair / Z3 / Hypothesis) to mathematically synthesize concrete counterexample inputs on boundary conditions rather than relying on prose code inspection.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
