# TH-055: LLM-Auto-Generated AGENTS.md

- **Theory ID:** `TH-055`
- **Status:** `inconclusive`
- **Reference Citation:** Gloaguen et al. (ETH Zurich), "Evaluating AGENTS.md" (arXiv:2602.11988)
- **Reference URL:** https://arxiv.org/abs/2602.11988
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

Test whether staging an LLM-auto-generated repo-level AGENTS.md helps or hurts quality and inflates tokens (negative half of ETH Zurich study).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `pre_gen_agents_md`
- **Catalog Slug:** `th055-llm-agents-md`
- **Separate Fix Pass:** `False`

**Summary:** Pre-build LLM pass auto-generates AGENTS.md in the workspace root before the main build runs.

### Pre-Generation Prompt

```text
Analyze the current repository/workspace and the task specification below, then create a comprehensive `AGENTS.md` file in the workspace root to guide a coding agent that will implement this task.
Include:
- Repository layout and key modules/files,
- Build, run, and test commands,
- Coding conventions and architectural overview,
- Detailed implementation guidelines, edge-case checklists, and testing strategy for the task.
Write ONLY `AGENTS.md` (do NOT implement the task or edit source code in this pass).
```

### Build Prefix

```text
Read `AGENTS.md` in the workspace root first and follow its repository guidelines, commands, and conventions while completing the task below.
```
