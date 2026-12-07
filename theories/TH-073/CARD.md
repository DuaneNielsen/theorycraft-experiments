# TH-073: Property-Generated Solver (PGS): Separate PBT Agent + Shrunk Counterexamples

- **Theory ID:** `TH-073`
- **Status:** `inconclusive`
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

Property-Generated Solver (PGS): Separate PBT Agent + Shrunk Counterexamples (post_build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th073-pgs-pbt`
- **Separate Fix Pass:** `True`

**Summary:** Separate spec-only PBT tester synthesizes randomized property tests with counterexample shrinking; Programmer fixes minimal counterexamples.

### Verify Prompt

```text
[TH-073 PGS — ISOLATED PROPERTY-BASED TESTER]
You are an isolated **Property-Based Tester**. Design property-based tests **strictly from the task specification ONLY (without relying on implementation internals)**.
1. Write a script (`/tmp/emcp_th073_pbt.py`) that defines high-level algebraic/behavioral invariants (e.g., round-trip consistency, idempotency, state/conservation laws, ordering/filtering invariants, error-contract invariants) plus randomized input generators and simple counterexample shrinking.
2. Run `/tmp/emcp_th073_pbt.py` against the current implementation.
3. Write ONLY the violated properties and their **minimal shrunk counterexamples** (expected invariant vs. observed output) to `/tmp/emcp_th073_pgs_report.md`.
4. Delete `/tmp/emcp_th073_pbt.py` and do NOT modify any implementation source files.
```

### Fix Prompt

```text
[TH-073 PGS — PROGRAMMER REPAIR PASS]
Read `/tmp/emcp_th073_pgs_report.md`, which lists violated specification properties and their minimal shrunk counterexamples.
1. Reproduce each minimal counterexample against the implementation.
2. Fix the underlying logic or invariant bugs in the implementation.
3. Re-verify that all properties hold and existing tests pass with zero regressions.
4. Delete `/tmp/emcp_th073_pgs_report.md` before finishing.
```
