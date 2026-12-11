# TH-056: CoverUp Coverage-Guided Iterative Hardening

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** Altmayer Pizzorno & Berger, "CoverUp: Effective High Coverage Test Generation" (arXiv:2403.16218) <https://arxiv.org/abs/2403.16218>
- **Benchmarks it ran on:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** CoverUp Coverage-Guided Iterative Hardening (post_build theory evaluated in Wave 8).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/scb-file_backup/experiments/2026-12-07-wave16c-scb-file-backup/`](../../benchmarks/scb-file_backup/experiments/2026-12-07-wave16c-scb-file-backup/)

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
