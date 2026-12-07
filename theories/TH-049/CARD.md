# TH-049: Cross-Model Source-Blind Verifier

- **Theory ID:** `TH-049`
- **Status:** `inconclusive`
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`

## Hypothesis

Cross-Model Source-Blind Verifier (Wave 9 optimization & conformance screening).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `cross_model_verifier`
- **Catalog Slug:** `th049-cross-model-verifier`
- **Separate Fix Pass:** `True`

**Summary:** A different model family verifies the built solution black-box against the spec and writes a defect report for the builder to fix.

### Verify Prompt

```text
[TH-049 CROSS-MODEL INDEPENDENT VERIFIER]
You are an independent QA verifier from a different model family reviewing an existing implementation strictly against the task specification.
1. Read the task specification carefully and systematically enumerate its functional requirements, edge cases, and error contracts.
2. Write and run a thorough black-box verification script (`/tmp/emcp_th049_probe.py`) against the current implementation — do NOT trust the implementation's internal assumptions; judge every observed result strictly against the specification.
3. Write a concise, actionable defect report to `/tmp/emcp_th049_report.md` listing each confirmed defect with:
   - Defect ID (`DEF-01`, `DEF-02`, ...),
   - Exact minimal reproduction input/command,
   - Observed behavior vs. specification-required behavior.
4. Remove `/tmp/emcp_th049_probe.py` when done. Do NOT modify any implementation source files in this pass.
```

### Fix Prompt

```text
[TH-049 BUILDER REPAIR PASS]
An independent cross-model verifier tested your implementation against the task specification and wrote its findings to `/tmp/emcp_th049_report.md`.
1. Read `/tmp/emcp_th049_report.md` completely.
2. For each reported defect, verify it against the task specification, reproduce it, and fix the root cause in the implementation.
3. Re-run verification checks covering all fixed defects and existing functionality to confirm zero regressions.
4. Delete `/tmp/emcp_th049_report.md` before finishing.
```
