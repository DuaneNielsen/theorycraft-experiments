# TH-048: Kernel-First Vertical-Slice Staged Milestones

- **Theory ID:** `TH-048`
- **Status:** `inconclusive`
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

Kernel-First Vertical-Slice Staged Milestones (build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `build`
- **Catalog Slug:** `th048-staged-slices`
- **Separate Fix Pass:** `False`

**Summary:** Structures implementation into 3 sequential vertical slices (core kernel -> primary features -> edge cases), live-testing each slice before starting the next.

### Build Prefix

```text
[KERNEL-FIRST VERTICAL-SLICE WORKFLOW]
Do NOT implement the entire specification in one flat pass. Break your work into 3 sequential vertical slices and verify each slice with real execution before moving to the next:
- Slice 1 (Shared Core Kernel): Implement the foundational data model, parsing/validation primitives, shared helpers, and core error handling. Run concrete executable checks proving Slice 1 works before editing code for Slice 2.
- Slice 2 (Primary Operations): Implement the main end-to-end workflows and state transitions on top of the verified kernel. Run concrete executable checks proving Slice 2 works before moving to Slice 3.
- Slice 3 (Edge Cases & Full Integration): Implement remaining secondary features, boundary behaviors, and error contracts, then run a full end-to-end verification pass.
Remove any temporary verification scripts before finishing.
```
