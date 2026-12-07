# TH-066: MetaGPT / Role-Based SOP Handoff

- **Theory ID:** `TH-066`
- **Status:** `inconclusive`
- **Reference Citation:** Hong et al., "MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework" (arXiv:2308.00352)
- **Reference URL:** https://arxiv.org/abs/2308.00352
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

Structured multi-agent role handoffs (architect -> engineer -> QA) vs single-agent baseline.

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th066-metagpt-sop`
- **Separate Fix Pass:** `True`

**Summary:** Structured 3-role SOP: Architect design + Engineer build, followed by independent QA verification report and Engineer final fix.

### Build Prefix

```text
[TH-066 METAGPT SOP — ROLE 1 (ARCHITECT) & ROLE 2 (ENGINEER)]
Follow a strict two-role build SOP:
1. ARCHITECT: First outline the clean module layout, core data structures, public interfaces, and invariant boundaries required by the specification.
2. ENGINEER: Implement the complete solution faithfully following that architecture.
```

### Verify Prompt

```text
[TH-066 METAGPT SOP — ROLE 3 (INDEPENDENT QA ENGINEER)]
You are the independent QA Engineer in a 3-role MetaGPT SOP reviewing the Engineer's implementation strictly against the task specification.
1. Design and run executable end-to-end, boundary, and error-handling checks (`/tmp/emcp_th066_qa.py`) against the current implementation.
2. Write a structured QA report to `/tmp/emcp_th066_qa_report.md` detailing every failing requirement, exact reproduction case, observed vs. expected output, and priority.
3. Delete `/tmp/emcp_th066_qa.py`. Do NOT modify implementation source files in this QA pass.
```

### Fix Prompt

```text
[TH-066 METAGPT SOP — ROLE 2 (ENGINEER FINAL FIX)]
Read the QA Engineer's report at `/tmp/emcp_th066_qa_report.md`.
1. Reproduce and fix every confirmed specification defect listed in the report.
2. Re-run verification checks to confirm all QA findings are resolved with zero regressions.
3. Delete `/tmp/emcp_th066_qa_report.md` before finishing.
```
