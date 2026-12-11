# TH-108: Counterfactual Proof-of-Bug Review Filter

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** Fix-Guided Counterfactual Verification Pattern (2025–2026) 
- **Benchmarks it ran on:** `frontier-spec-ab`, `ircv3`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Require every code review finding to attach an executable minimal reproducer test. Run the reproducer against the current implementation: if it fails to reproduce the bug (or breaks existing passing tests), silently drop the review comment so only execution-proven defects trigger code edits.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/`](../../benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/)
- [`benchmarks/ircv3/experiments/2026-12-09-wave25-q3-elimination-sweep/`](../../benchmarks/ircv3/experiments/2026-12-09-wave25-q3-elimination-sweep/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
