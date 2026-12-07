# TH-059: Chain-of-Verification (CoVe) for Code

- **Theory ID:** `TH-059`
- **Status:** `inconclusive`
- **Reference Citation:** Dhuliawala et al., "Chain-of-Verification Reduces Hallucination in Large Language Models" (arXiv:2309.11495)
- **Reference URL:** https://arxiv.org/abs/2309.11495
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

Chain-of-Verification (CoVe) for Code (post_build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th059-cove`
- **Separate Fix Pass:** `False`

**Summary:** Generates >= 20 independent yes/no spec verification questions, tests each empirically against the implementation, and fixes every NO.

### Verify Prompt

```text
[TH-059 CHAIN-OF-VERIFICATION (CoVe) PASS]
Perform a rigorous Chain-of-Verification pass against the task specification:
1. Re-read the task specification from top to bottom and formulate at least 20 independent, concrete YES/NO verification questions covering every requirement, edge case, boundary condition, and error contract.
2. Answer EVERY question empirically by running real code/probes against the current implementation (never answer from memory or by skimming code alone).
3. For every question whose empirical answer is NO, diagnose the root cause, fix the implementation, and re-test that question until the answer is YES.
4. Re-verify all previously passing checks to ensure zero regressions, and remove any temporary probe scripts.
```
