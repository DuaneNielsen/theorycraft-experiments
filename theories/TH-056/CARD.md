# TH-056: CoverUp Coverage-Guided Iterative Hardening

- **Theory ID:** `TH-056`
- **Status:** `inconclusive`
- **Reference Citation:** Altmayer Pizzorno & Berger, "CoverUp: Effective High Coverage Test Generation" (arXiv:2403.16218)
- **Reference URL:** https://arxiv.org/abs/2403.16218
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

CoverUp Coverage-Guided Iterative Hardening (post_build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th056-coverup`
- **Separate Fix Pass:** `False`

**Summary:** Measures line/branch coverage on the implemented code, exercises uncovered paths, and fixes bugs exposed on untested branches.

### Verify Prompt

```text
[TH-056 COVERUP COVERAGE-GUIDED HARDENING PASS]
Perform an objective coverage-guided hardening pass on your current implementation:
1. Measure line and branch coverage of the modified/implemented code (using `pytest --cov`, `coverage run`, or Python's `trace` module) while running a comprehensive test script (`/tmp/emcp_th056_cov_tests.py`).
2. Inspect every uncovered line, branch, and error-handling path in the implementation.
3. Add targeted test cases to exercise uncovered branches and check whether any uncovered or dead branch actually represents missing or buggy specification behavior.
4. Fix every specification bug or edge-case defect uncovered during coverage analysis, re-run coverage and tests to verify all pass, and delete `/tmp/emcp_th056_cov_tests.py` and any `.coverage` artifacts.
```
