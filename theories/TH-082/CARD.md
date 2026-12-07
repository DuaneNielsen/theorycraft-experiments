# TH-082: Stacked Champions: ContractEval + LDB Runtime Trace Debugging

- **Theory ID:** `TH-082`
- **Status:** `inconclusive`
- **Reference Citation:** Stacked Champions: ContractEval (Lim et al.) + LDB (Zhong et al., ACL 2024, arXiv:2402.16906)
- **Reference URL:** https://arxiv.org/abs/2402.16906
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`

## Hypothesis

Stacked Champions: ContractEval + LDB Runtime Trace Debugging (Wave 9 optimization & conformance screening).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `two_round_post_build`
- **Catalog Slug:** `th082-contract-ldb`
- **Separate Fix Pass:** `True`

**Summary:** 2-round stacked pipeline: Round 1 enforces negative/boundary contracts (ContractEval); Round 2 runs step-by-step runtime trace debugging (LDB).

### Verify Prompt

```text
[TH-082 STACKED ROUND 1 — CONTRACTEVAL / PACT NEGATIVE & BOUNDARY CONTRACTS]
Execute Round 1 (ContractEval / PACT):
1. Extract every precondition, validation rule, boundary limit, forbidden operation, and exact error/exception contract from the task specification.
2. Write and run a negative-contract probe script (`/tmp/emcp_th082_contracts.py`) systematically testing malformed, empty, boundary, out-of-range, and forbidden inputs.
3. Fix every contract violation discovered, re-verify until `/tmp/emcp_th082_contracts.py` passes cleanly, and delete `/tmp/emcp_th082_contracts.py`.
```

### Fix Prompt

```text
[TH-082 STACKED ROUND 2 — LDB STEP-BY-STEP RUNTIME TRACE DEBUGGING]
Execute Round 2 (LDB Step-by-Step Runtime Trace Debugging):
1. Add temporary runtime trace logging (gated by `EMCP_TRACE=1`) across key execution blocks capturing inputs -> parsed/normalized intermediate values -> state transitions -> final outputs.
2. Run representative and tricky scenarios with `EMCP_TRACE=1`, inspect intermediate runtime values block-by-block against the task specification, and fix every remaining logic or state bug without regressing Round 1's contract fixes.
3. Remove all temporary `EMCP_TRACE` instrumentation and scratch scripts, then run a final clean verification pass.
```
