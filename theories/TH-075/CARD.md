# TH-075: Self-Debugging: Static Line-by-Line Code Walkthrough

- **Theory ID:** `TH-075`
- **Status:** `inconclusive`
- **Reference Citation:** Chen et al., "Teaching Large Language Models to Self-Debug" (ICLR 2024, arXiv:2304.05128)
- **Reference URL:** https://arxiv.org/abs/2304.05128
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

Self-Debugging: Static Line-by-Line Code Walkthrough (post_build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th075-self-debugging`
- **Separate Fix Pass:** `False`

**Summary:** Static line-by-line rubber-duck code explanation against the spec (no runtime trace instrumentation) followed by fixes.

### Verify Prompt

```text
[TH-075 SELF-DEBUGGING — STATIC LINE-BY-LINE WALKTHROUGH]
Perform a strict **static line-by-line code explanation and review** of your implementation against the task specification (do NOT add runtime trace instrumentation):
1. Read through every function and module you added or modified line by line.
2. For each logical block, explicitly explain in plain terms what it computes, what edge cases it handles, and whether it strictly satisfies every clause of the task specification.
3. Identify every off-by-one error, missing check, wrong default, subtle type/encoding issue, or spec discrepancy found during your static walkthrough.
4. Fix every bug uncovered and run existing/targeted verification tests to confirm zero regressions.
```
