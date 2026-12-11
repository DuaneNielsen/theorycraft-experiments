# TH-066: MetaGPT / Role-Based SOP Handoff

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q2
- **Paper:** Hong et al., "MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework" (arXiv:2308.00352) <https://arxiv.org/abs/2308.00352>
- **Benchmarks it ran on:** `fb-fastapi`, `fb-pytest`, `fcs-207`, `frontier-spec-ab`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Structured multi-agent role handoffs (architect -> engineer -> QA) vs single-agent baseline.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/scb-file_backup/experiments/2026-12-07-wave17c-scb-screeners/`](../../benchmarks/scb-file_backup/experiments/2026-12-07-wave17c-scb-screeners/)
- [`lib/experiments/2026-12-09-q2w24-elimination-sweep/`](../../lib/experiments/2026-12-09-q2w24-elimination-sweep/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
