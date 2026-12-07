# TH-062: LDB: Step-by-Step Runtime Trace Debugging

- **Theory ID:** `TH-062`
- **Status:** `inconclusive`
- **Reference Citation:** Zhong et al., "Debug like a Human: A Large Language Model Debugger via Verifying Runtime Execution Step by Step (LDB)" (ACL 2024, arXiv:2402.16906)
- **Reference URL:** https://arxiv.org/abs/2402.16906
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `promql`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `promql`, `scb-file_backup`

## Hypothesis

LDB: Step-by-Step Runtime Trace Debugging (Wave 9 optimization & conformance screening).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th062-ldb`
- **Separate Fix Pass:** `False`

**Summary:** Instruments step-by-step runtime traces of intermediate values/state, inspects traces block-by-block against the spec, fixes bugs, and cleans up.

### Verify Prompt

```text
[TH-062 LDB STEP-BY-STEP RUNTIME TRACE DEBUGGING PASS]
Perform LDB (Large Language Model Debugger) step-by-step runtime trace verification on your current implementation:
1. Add temporary runtime trace logging (gated behind an env var such as `EMCP_TRACE=1`) across the key execution blocks of your implementation: inputs received -> parsed/normalized intermediate representations -> state mutations/decisions -> final returned/serialized outputs.
2. Run a representative set of normal, boundary, and tricky scenarios with `EMCP_TRACE=1` and inspect the actual intermediate runtime values block-by-block against the task specification.
3. Whenever an intermediate value, branch decision, state transition, or output diverges from what the specification requires, fix the root cause in the code and re-run with `EMCP_TRACE=1` to confirm the intermediate trace is exact.
4. Remove all temporary `EMCP_TRACE` instrumentation and scratch scripts, then run a final verification pass to confirm everything passes cleanly.
```
