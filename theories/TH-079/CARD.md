# TH-079: TRAILS: Spec-Only Category-Partitioning Conformance Testing

- **Theory ID:** `TH-079`
- **Status:** `inconclusive`
- **Reference Citation:** Tambon & Papadakis, "TRAILS: Inferring Code Correctness from Specification" (May 2026)
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `promql`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `promql`, `scb-file_backup`

## Hypothesis

TRAILS: Spec-Only Category-Partitioning Conformance Testing (Wave 9 optimization & conformance screening).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th079-trails`
- **Separate Fix Pass:** `True`

**Summary:** Isolated spec-only tester derives equivalence classes & boundary/invalid partitions from the spec alone, executes the matrix, and hands mismatches to Programmer.

### Verify Prompt

```text
[TH-079 TRAILS — ISOLATED SPEC-ONLY CATEGORY-PARTITIONING TESTER]
You are an isolated **Category-Partitioning Tester**. Design your entire test matrix **strictly from the task specification ONLY — do NOT read, inspect, or rely on the implementation's internal source code**.
1. For every function, command, operation, and parameter in the task specification, apply systematic **category partitioning**:
   - Identify every input parameter and environmental/state dimension,
   - Partition each dimension into distinct equivalence classes (typical valid, boundary/extreme, empty/missing, special characters/formats, invalid/error),
   - Combine partitions into a systematic executable black-box test matrix (`/tmp/emcp_th079_matrix.py`).
2. Execute `/tmp/emcp_th079_matrix.py` against the current implementation and judge every input -> output pair strictly against the task specification.
3. Write all specification mismatches (partition label, exact input, observed output, spec-expected output) to `/tmp/emcp_th079_trails.md`.
4. Delete `/tmp/emcp_th079_matrix.py` and do NOT modify any implementation source files.
```

### Fix Prompt

```text
[TH-079 TRAILS — PROGRAMMER REPAIR PASS]
An isolated spec-only category-partitioning tester evaluated your implementation and recorded all mismatches in `/tmp/emcp_th079_trails.md`.
1. Read `/tmp/emcp_th079_trails.md` completely.
2. Reproduce each reported partition mismatch, verify it against the task specification, and fix the root cause in the implementation.
3. Re-run checks covering every fixed partition and existing tests to confirm zero regressions.
4. Delete `/tmp/emcp_th079_trails.md` before finishing.
```
