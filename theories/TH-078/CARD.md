# TH-078: CodeX-Verify: 4 Orthogonal Specialist Verification Lenses

- **Theory ID:** `TH-078`
- **Status:** `inconclusive`
- **Reference Citation:** Rajan, "CodeX-Verify: Multi-Agent Code Verification via Information Theory" (arXiv:2511.16708)
- **Reference URL:** https://arxiv.org/abs/2511.16708
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`

## Hypothesis

CodeX-Verify: 4 Orthogonal Specialist Verification Lenses (Wave 9 optimization & conformance screening).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th078-codex-verify`
- **Separate Fix Pass:** `True`

**Summary:** Runs 4 strictly non-overlapping specialist verification lenses (Interface, Core State, Edge/Composition, Errors/Safety), merges findings, then fixes.

### Verify Prompt

```text
[TH-078 CODEX-VERIFY — 4 ORTHOGONAL SPECIALIST VERIFICATION LENSES]
Verify the current implementation against the task specification through **4 strictly non-overlapping specialist lenses**, running concrete executable checks for each lens:
- Lens 1 (Public Interface & Output Contracts): Signatures, CLI flags/options, return types, serialization/formatting, and schema compliance.
- Lens 2 (Core Logic & State Mutations): Primary workflows, state transitions, persistence/side effects, and data-structure invariants.
- Lens 3 (Edge Cases, Boundaries & Interactions): Empty/extreme values, ordering, filtering, composition, and multi-step interactions.
- Lens 4 (Preconditions, Errors & Safety): Malformed/invalid inputs, exact exception/error contracts, and cleanup/idempotency safety.
Merge all confirmed defects from all 4 lenses (with exact repros and observed vs. expected behavior) into `/tmp/emcp_th078_report.md`. Clean up any temporary probe scripts and do NOT edit implementation source files in this pass.
```

### Fix Prompt

```text
[TH-078 CODEX-VERIFY — UNIFIED REPAIR PASS]
Read `/tmp/emcp_th078_report.md` covering findings from all 4 verification lenses.
1. Reproduce and fix every confirmed specification defect across all 4 lenses.
2. Re-run verification checks to confirm all fixes pass with zero regressions.
3. Delete `/tmp/emcp_th078_report.md` before finishing.
```
