# TH-053: Fresh Context Resets per Vertical Slice

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q2
- **Paper:** Anthropic, "Effective Harnesses for Long-Running Agents" (2025) <https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents>
- **Benchmarks it ran on:** `fcs-207`, `frontier-spec-ab`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Reset agent context between vertical slices with a compact handoff artifact to avoid multi-turn context rot.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`lib/experiments/2026-12-09-q2w24-elimination-sweep/`](../../lib/experiments/2026-12-09-q2w24-elimination-sweep/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
