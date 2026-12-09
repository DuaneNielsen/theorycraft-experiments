# TH-057: Meta ACH / MutGen Mutation-Guided Hardening

- **Theory ID:** `TH-057`
- **Status:** `rejected` (eliminated in Wave 25; matches Theorycraft `rule-advice`)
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

## Wave 25 Elimination Verdict (`rejected`)

- **Wave 25 (`frontier-spec-ab`, `N=6/6` interleaved):** `-0.08 bits` (`CI90 [-5.60, +5.45]`, `g = -0.014`, `2.09×` control tokens) → **`REJECT`**.
- **Wave 25 (`ircv3`, `N=10/16`):** `+0.62 bits` (`CI90 [-2.35, +3.59]`, `g = +0.134`, plus 1 Stage-2 timeout `run-001260` at 615s) → **`INCONCLUSIVE`**.
- **Pooled DL Meta (`k=3` powered cells: `frontier-spec-ab`, `ircv3`, `scb-file_backup`):** `g = +0.110` (`CI90 [-0.339, +0.558]`, **`pooled.verdict = REJECT`**), `0` `ACCEPT` vs `TH-116` `BoN-2`. Moved to **`rejected`** in Theorycraft matching `rule-advice`.
