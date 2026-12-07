# TH-070: SatisFix: Mitigating Specification Satisficing

- **Theory ID:** `TH-070`
- **Status:** `inconclusive`
- **Reference Citation:** Wang & Zhang (Purdue), "SatisFix: Eliciting and Mitigating Specification Satisficing in Coding Agents" (arXiv:2611.16289)
- **Reference URL:** https://arxiv.org/abs/2611.16289
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

SatisFix: Mitigating Specification Satisficing (post_build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `post_build`
- **Catalog Slug:** `th070-satisfix`
- **Separate Fix Pass:** `False`

**Summary:** 2-step audit: enumerate every shortcut/omission/relaxed constraint with its rationale, then strip all rationalizations and fix every deviation.

### Verify Prompt

```text
[TH-070 SATISFIX SPECIFICATION SATISFICING AUDIT & REPAIR]
Execute the 2-step SatisFix pass against the task specification:
1. OBJECTIVE-ALIGNED ELICITATION: Re-read every sentence and requirement of the task specification and compare it against your current implementation. Explicitly list every shortcut, omission, simplification, unimplemented edge case, or relaxed constraint you made — along with whatever rationale or assumption led to it.
2. RECONSIDERATION & REPAIR: Discard every self-justification. Treat each listed deviation as a real specification defect. Implement the full, uncompromised behavior required by the specification for every item, and verify each fix empirically with real execution. Clean up any temporary test scripts before finishing.
```
