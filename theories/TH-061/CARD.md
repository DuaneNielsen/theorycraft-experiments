# TH-061: Harper Reed Upfront prompt_plan.md Workflow

- **Theory ID:** `TH-061`
- **Status:** `inconclusive`
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

Harper Reed Upfront prompt_plan.md Workflow (build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `build`
- **Catalog Slug:** `th061-prompt-plan`
- **Separate Fix Pass:** `False`

**Summary:** Converts the specification into a granular step-by-step prompt_plan.md first, then executes each step sequentially.

### Build Prefix

```text
[UPFRONT PROMPT_PLAN.MD WORKFLOW]
Follow this strict two-phase workflow:
1. PLANNING PHASE: Before writing any implementation code, convert the full task specification into a granular, step-by-step implementation plan written to `/tmp/emcp_th061_prompt_plan.md`. Break the work into ordered, discrete steps with concrete deliverables and verification checks for each step.
2. EXECUTION PHASE: Execute the steps in `/tmp/emcp_th061_prompt_plan.md` sequentially from Step 1 to the final step, checking off each deliverable as you go.
Remove `/tmp/emcp_th061_prompt_plan.md` after all steps are complete and verified.
```
