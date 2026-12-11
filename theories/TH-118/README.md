# TH-118: Deep research: an orchestrator with parallel research subagents beats a single Sonnet agent

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q4
- **Benchmarks it ran on:** `autoresearch-bench-s42`, `theory-yield-q2`, `theory-yield-q4`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Sonnet 5.5 as an orchestrator that fans out parallel research subagents (same model, same tools) finds more of the right papers than a single Sonnet 5.5 agent on autoresearch-bench-s42 (paired 10-task subset, N=3). Arm SONNET-DR vs CONTROL SONNET. Same model on both sides, so any gain is the workflow, not model power. Split from TH-117 on Duane's call (2026-12-07).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` this folder (no code of its own is published).
