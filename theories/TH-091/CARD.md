# TH-091: Targeted Test Impact Analysis (TDAD)

- **Theory ID:** `TH-091`
- **Status:** `inconclusive`
- **Reference Citation:** Alonso, Yovine & Braberman, "TDAD: Test-Driven Agentic Development" (arXiv:2603.17973)
- **Reference URL:** https://arxiv.org/abs/2603.17973
- **Relevant Benchmarks:** `tdad-tia`
- **Benchmarks Tested (Theorycraft):** `tdad-tia`

## Hypothesis

Build an AST code-to-test impact graph so the agent runs only tests impacted by its edits during iteration, reducing Pass->Fail regressions while cutting wasted test latency.

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th091-test-impact-analysis`
- **Separate Fix Pass:** `False`

**Summary:** Map edited source files/functions to impacted tests via static AST dependency graph or built-in related-test runners (vitest related, jest --findRelatedTests, pytest-testmon), run only impacted tests, and fix regressions before finishing.

### Verify Prompt

```text
[TH-091 TARGETED TEST IMPACT ANALYSIS (TIA / TDAD)]
Before finishing, identify every source file and symbol you modified and run ONLY the tests impacted by those changes using deterministic Test Impact Analysis (not guesswork):
1. Use the ecosystem's built-in related-test runner or static AST/import dependency map (`vitest related <files>`, `jest --findRelatedTests <files>`, `pytest --testmon`, or a lightweight AST import/call graph over the test suite) to list every test file/case that directly or transitively exercises the modified code.
2. Execute the impacted test set (never silently skip indirect callers in other modules).
3. Fix every regression surfaced by the impacted tests and re-run until 100% of impacted tests pass cleanly.
```
