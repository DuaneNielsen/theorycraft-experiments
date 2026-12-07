# TH-067: Minimal Human-Written AGENTS.md

- **Theory ID:** `TH-067`
- **Status:** `inconclusive`
- **Reference Citation:** Gloaguen et al. (ETH Zurich), "Evaluating AGENTS.md" (arXiv:2602.11988)
- **Reference URL:** https://arxiv.org/abs/2602.11988
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

Test whether a minimal, curated human-written AGENTS.md improves quality and reduces tokens (positive half of ETH Zurich study).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `build`
- **Catalog Slug:** `th067-human-agents-md`
- **Separate Fix Pass:** `False`

**Summary:** Injects a terse ~15-line minimal human-written AGENTS.md with only essential workflow commands and 3 high-signal gotchas.

### Build Prefix

```text
[MINIMAL AGENTS.md]
- Inspect existing repository structure and run existing tests before editing so you know the exact environment and test runner.
- Gotcha 1 (Exact Contracts): Match exact public names, signatures, return types, status codes, and exception/error behavior specified in the prompt — never silently relax or approximate them.
- Gotcha 2 (Boundary & Negative Inputs): Explicitly test empty, missing, duplicate, malformed, and boundary inputs, not just the happy path.
- Gotcha 3 (Clean Diff): Run your targeted verification checks after your final edit and remove any temporary scratch files so only intended changes remain.
```
