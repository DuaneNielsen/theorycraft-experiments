# TH-072: AgentCoder: Blind Spec-Only Test Designer + Programmer Fix

- **Theory ID:** `TH-072`
- **Status:** `inconclusive`
- **Reference Citation:** Huang et al., "AgentCoder: Multi-Agent-based Code Generation with Iterative Testing and Optimisation" (arXiv:2312.13010)
- **Reference URL:** https://arxiv.org/abs/2312.13010
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `promql`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `promql`, `scb-file_backup`

## Hypothesis

AgentCoder: Blind Spec-Only Test Designer + Programmer Fix (Wave 9 optimization & conformance screening).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th072-agentcoder`
- **Separate Fix Pass:** `True`

**Summary:** Isolated spec-only Test Designer writes black-box tests without relying on implementation internals; Programmer fixes all failures.

### Verify Prompt

```text
[TH-072 AGENTCODER — ISOLATED SPEC-ONLY TEST DESIGNER]
You are an isolated **Test Designer**. Your job is to design an executable black-box test suite **strictly from the task specification ONLY — do NOT read, inspect, or rely on the implementation's internal source code**.
1. Derive a thorough executable test script (`/tmp/emcp_th072_blind_tests.py`) solely from the task specification, covering normal usage, tricky edge cases, boundary inputs, and error conditions through the public interface/CLI.
2. Execute `/tmp/emcp_th072_blind_tests.py` against the current implementation.
3. Write ONLY the failing test cases, exact inputs, and observed vs. specification-expected outputs to `/tmp/emcp_th072_failures.md`.
4. Do NOT modify any implementation source files.
```

### Fix Prompt

```text
[TH-072 AGENTCODER — PROGRAMMER REPAIR PASS]
An isolated spec-only Test Designer generated black-box tests (`/tmp/emcp_th072_blind_tests.py`) and recorded the failures in `/tmp/emcp_th072_failures.md`.
1. Read `/tmp/emcp_th072_failures.md` (and inspect `/tmp/emcp_th072_blind_tests.py` where needed).
2. Fix the root cause of every genuine specification defect in the implementation.
3. Re-run `/tmp/emcp_th072_blind_tests.py` (and existing repo tests) until all valid specification checks pass with zero regressions.
4. Delete `/tmp/emcp_th072_blind_tests.py` and `/tmp/emcp_th072_failures.md` before finishing.
```
