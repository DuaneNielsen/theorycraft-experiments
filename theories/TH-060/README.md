# TH-060: AlphaCodium Flow Engineering

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q2
- **Paper:** Ridnik et al., "Code Generation with AlphaCodium: From Prompt Engineering to Flow Engineering" (arXiv:2401.08500) <https://arxiv.org/abs/2401.08500>
- **Benchmarks it ran on:** `fb-fastapi`, `fb-pytest`, `fcs-207`, `frontier-spec-ab`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** AlphaCodium Flow Engineering (post_build theory evaluated in Wave 8).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`lib/experiments/2026-12-09-q2w24-elimination-sweep/`](../../lib/experiments/2026-12-09-q2w24-elimination-sweep/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
