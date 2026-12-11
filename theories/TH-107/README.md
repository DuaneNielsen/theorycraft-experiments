# TH-107: SWE-Review: Closed-Loop Repo-Exploring PR Review

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** Wang et al., "SWE-Review: Closing the Loop on Issue Resolution with Agentic Code Review" (arXiv:2607.06065) <https://arxiv.org/abs/2607.06065>
- **Benchmarks it ran on:** `frontier-spec-ab`, `ircv3`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Replace static diff review with an active repo-exploring reviewer agent in a generate -> review -> revise loop that inspects callers, callees, and spec invariants across files before issuing structured revision tickets.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/`](../../benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/)
- [`benchmarks/ircv3/experiments/2026-12-09-wave25-q3-elimination-sweep/`](../../benchmarks/ircv3/experiments/2026-12-09-wave25-q3-elimination-sweep/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
