# TH-096: Ambig-SWE ask_oracle

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q1
- **Benchmarks it ran on:** `frontier-spec-ab`, `minimail-spec-ab`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Give the agent narrative prose PLUS an interactive ask_oracle tool that answers clarifying questions about edge cases before coding. Hypothesis: targeted disambiguation closes the gap between prose and formal specs.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Not included

- Code for its runs on `frontier-spec-ab`, `minimail-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).
- Withheld wave directories: `2026-12-07-q1w3-frontier-spec-ab-recovery`.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` this folder (no code of its own is published).
