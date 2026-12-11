# TH-121: Regression-Gated RepoAudit (Stage-1 Snapshot + Public-Check Gate)

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q3
- **Paper:** Regression-gated extension of RepoAudit (arXiv:2501.18160) <https://arxiv.org/abs/2501.18160>
- **Benchmarks it ran on:** `frontier-spec-ab`, `lossy-dna`, `scb-dag_execution`, `scb-file_backup`
- **Kind:** has its own code (below)

**Hypothesis:** Preserving the verified Stage-1 implementation in an isolated snapshot, running TH-106 RepoAudit in Stage-2 requiring proof-of-bug for edits, and accepting Stage-2 only if public/visible checks pass without regression eliminates TH-106's over-editing harm on near-ceiling tasks (scb-dag_execution) while preserving its 4-benchmark wins (lossy-dna, scb-file_backup, frontier-spec-ab, ircv3).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`theories/TH-121/experiments/2026-12-07-wave18-adaptive-gate/`](../../theories/TH-121/experiments/2026-12-07-wave18-adaptive-gate/) (wave run for this theory)

## Shared wave runners that ran this theory

- [`lib/experiments/2026-12-07-wave17-gated-repoaudit/`](../../lib/experiments/2026-12-07-wave17-gated-repoaudit/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
