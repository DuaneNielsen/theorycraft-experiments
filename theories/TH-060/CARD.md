# TH-060: AlphaCodium Flow Engineering

- **Theory ID:** `TH-060`
- **Status:** `inconclusive`
- **Reference Citation:** Ridnik et al., "Code Generation with AlphaCodium: From Prompt Engineering to Flow Engineering" (arXiv:2401.08500)
- **Reference URL:** https://arxiv.org/abs/2401.08500
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

AlphaCodium Flow Engineering (post_build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th060-alphacodium`
- **Separate Fix Pass:** `False`

**Summary:** Structured post-build reflection on the 10 trickiest edge cases, concrete I/O test table, iterative repair, and 5-case corner enrichment.

### Verify Prompt

```text
[TH-060 ALPHACODIUM FLOW VERIFICATION & REPAIR PASS]
Execute AlphaCodium's 4-step verification and repair flow on your current implementation:
1. PROBLEM REFLECTION: Identify the 10 trickiest edge cases, subtle interactions, or potential misunderstandings in the task specification.
2. CONCRETE TEST TABLE: Construct an executable input -> expected-output test table (`/tmp/emcp_th060_table.py`) covering all 10 tricky cases.
3. ITERATE & REPAIR: Run `/tmp/emcp_th060_table.py` against your implementation and fix every discrepancy until all 10 pass.
4. ENRICH: Add 5 additional adversarial corner cases (empty/extreme/malformed/chained inputs) to `/tmp/emcp_th060_table.py`, run them, fix any remaining failures, and delete `/tmp/emcp_th060_table.py`.
```
