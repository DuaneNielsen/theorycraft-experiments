# TH-080: PSM: Model-Based Protocol/Behavioral State-Machine Testing

- **Theory ID:** `TH-080`
- **Status:** `inconclusive`
- **Reference Citation:** PSMBench (NeurIPS) & IETF ANRW "LLM-Driven Automated Network Protocol Testing" (2025–2026)
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`

## Hypothesis

PSM: Model-Based Protocol/Behavioral State-Machine Testing (Wave 9 optimization & conformance screening).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th080-psm-mbt`
- **Separate Fix Pass:** `False`

**Summary:** Extracts an explicit state machine (states, valid/forbidden transitions, invariants) from the spec, drives multi-step sequences, and fixes mismatches.

### Verify Prompt

```text
[TH-080 PSM — MODEL-BASED STATE-MACHINE VERIFICATION & REPAIR]
Perform model-based state-machine testing against the task specification:
1. Extract an explicit **Behavioral / Protocol State Machine** from the task specification: list all logical states, valid transitions, forbidden transitions, and cross-step invariants.
2. Write and run an executable state-machine driver (`/tmp/emcp_th080_psm.py`) that drives multi-step sequences covering both valid transition paths and forbidden/out-of-order transition attempts against the current implementation.
3. Fix every transition, state-persistence, or invariant mismatch uncovered.
4. Re-run `/tmp/emcp_th080_psm.py` and existing tests until all pass, then delete `/tmp/emcp_th080_psm.py`.
```
