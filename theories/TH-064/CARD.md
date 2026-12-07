# TH-064: TDD-Agent Dual-Track Co-Evolution

- **Theory ID:** `TH-064`
- **Status:** `inconclusive`
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

TDD-Agent Dual-Track Co-Evolution (build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `build`
- **Catalog Slug:** `th064-tdd-coevolve`
- **Separate Fix Pass:** `False`

**Summary:** Writes executable spec tests first, then co-evolves both implementation and tests in an iterative loop until all tests pass.

### Build Prefix

```text
[TDD-AGENT DUAL-TRACK CO-EVOLUTION WORKFLOW]
Follow strict dual-track Test-Driven Development:
1. TESTS FIRST: Before writing implementation code, write an executable specification test script (`/tmp/emcp_th064_tdd.py`) covering the specification's core behaviors, edge cases, and error conditions.
2. DUAL-TRACK CO-EVOLUTION: Implement the solution and run `/tmp/emcp_th064_tdd.py`. Whenever a test fails or reveals ambiguity, re-check the exact specification and co-evolve BOTH the implementation AND the test suite (adding newly discovered edge cases and tightening assertions) until every test passes cleanly.
3. CLEANUP: Remove `/tmp/emcp_th064_tdd.py` after final green verification.
```
