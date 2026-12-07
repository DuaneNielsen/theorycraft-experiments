# TH-057: Meta ACH / MutGen Mutation-Guided Hardening

- **Theory ID:** `TH-057`
- **Status:** `inconclusive`
- **Reference Citation:** Harman et al. (Meta), "Mutation-Guided LLM-based Test Generation at Meta (ACH)" (FSE 2025)
- **Reference URL:** https://arxiv.org/abs/2501.12862
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `ircv3`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `ircv3`, `scb-file_backup`

## Hypothesis

Meta ACH / MutGen Mutation-Guided Hardening (post_build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th057-mutgen`
- **Separate Fix Pass:** `False`

**Summary:** Injects >= 10 targeted semantic mutants, kills surviving mutants by strengthening tests and fixing real spec defects, then restores clean code.

### Verify Prompt

```text
[TH-057 MUTGEN MUTATION-GUIDED HARDENING PASS]
Perform a mutation-guided test and code hardening pass on your current implementation:
1. Write a fast verification test script (`/tmp/emcp_th057_mut_tests.py`) covering the specification.
2. Design at least 10 targeted semantic mutants in your implementation (e.g., flipping boundary comparisons `<` vs `<=`, disabling validation/error checks, altering default/fallback values, skipping state updates, changing edge-case branches).
3. Test each mutant (restoring the original line immediately after testing it) to see which mutants survive `/tmp/emcp_th057_mut_tests.py`.
4. For every surviving mutant, strengthen your test checks AND inspect whether the underlying code actually has a specification gap or weak invariant; fix any real defects discovered.
5. Verify that 100% of injected mutants have been reverted (clean source code, zero leftover mutations), re-run all checks to confirm green, and delete `/tmp/emcp_th057_mut_tests.py`.
```
