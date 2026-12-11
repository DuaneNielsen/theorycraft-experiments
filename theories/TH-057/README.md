# TH-057: Meta ACH / MutGen Mutation-Guided Hardening

- **Status (Theorycraft ledger):** `rejected`
- **Question:** Q3
- **Paper:** Harman et al. (Meta), "Mutation-Guided LLM-based Test Generation at Meta (ACH)" (FSE 2025) <https://arxiv.org/abs/2501.12862>
- **Benchmarks it ran on:** `fb-fastapi`, `fb-pytest`, `frontier-spec-ab`, `ircv3`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Meta ACH / MutGen Mutation-Guided Hardening (post_build theory evaluated in Wave 8).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/scb-file_backup/experiments/2026-12-07-wave16c-scb-file-backup/`](../../benchmarks/scb-file_backup/experiments/2026-12-07-wave16c-scb-file-backup/)
- [`benchmarks/ircv3/experiments/2026-12-07-wave16b-ircv3/`](../../benchmarks/ircv3/experiments/2026-12-07-wave16b-ircv3/)
- [`benchmarks/ircv3/experiments/2026-12-09-wave25-q3-elimination-sweep/`](../../benchmarks/ircv3/experiments/2026-12-09-wave25-q3-elimination-sweep/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
