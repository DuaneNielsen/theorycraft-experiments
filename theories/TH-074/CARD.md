# TH-074: ContractEval / PACT: Precondition & Negative-Input Contract Enforcement

- **Theory ID:** `TH-074`
- **Status:** `inconclusive`
- **Reference Citation:** Lim et al., "ContractEval: A Benchmark for Evaluating Contract-Satisfying Assertions in Code Generation" (2026)
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`

## Hypothesis

ContractEval / PACT: Precondition & Negative-Input Contract Enforcement (Wave 9 optimization & conformance screening).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th074-contracteval`
- **Separate Fix Pass:** `False`

**Summary:** Dedicated post-build pass focused exclusively on preconditions, negative/malformed/boundary inputs, and exact error contracts.

### Verify Prompt

```text
[TH-074 CONTRACTEVAL / PACT — NEGATIVE & BOUNDARY CONTRACT PASS]
Perform a dedicated verification and repair pass focused EXCLUSIVELY on preconditions, negative/malformed inputs, boundary conditions, and exact error contracts specified by the task:
1. Extract every precondition, validation rule, boundary limit, forbidden operation, and required error/exception type or exit code from the task specification.
2. Write and run a negative-contract probe script (`/tmp/emcp_th074_contracts.py`) systematically testing malformed inputs, empty/null/extreme values, type mismatches, duplicate/missing entities, invalid flags/arguments, and forbidden state transitions.
3. Fix every contract violation where the implementation crashes unexpectedly, silently accepts invalid input, or emits the wrong error type/status/format.
4. Re-run `/tmp/emcp_th074_contracts.py` and existing tests until all pass, then delete `/tmp/emcp_th074_contracts.py`.
```
