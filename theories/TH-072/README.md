# TH-072: AgentCoder: Blind Spec-Only Test Designer + Programmer Fix

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q2
- **Paper:** Huang et al., "AgentCoder: Multi-Agent-based Code Generation with Iterative Testing and Optimisation" (arXiv:2312.13010) <https://arxiv.org/abs/2312.13010>
- **Benchmarks it ran on:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `frontier-spec-ab`, `promql`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** AgentCoder: Blind Spec-Only Test Designer + Programmer Fix (Wave 9 optimization & conformance screening).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/scb-file_backup/experiments/2026-12-07-wave17c-scb-screeners/`](../../benchmarks/scb-file_backup/experiments/2026-12-07-wave17c-scb-screeners/)
- [`lib/experiments/2026-12-09-q2w24-elimination-sweep/`](../../lib/experiments/2026-12-09-q2w24-elimination-sweep/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
