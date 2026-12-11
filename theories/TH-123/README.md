# TH-123: Cross-Family RepoAudit (Claude Sonnet 5.5 Auditing Hydrogen Stage 1)

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** Cross-family extension of Guo et al. (Purdue), RepoAudit (arXiv:2501.18160) <https://arxiv.org/abs/2501.18160>
- **Benchmarks it ran on:** `scb-dag_execution`, `scb-file_backup`
- **Kind:** has its own code (below)

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`theories/TH-123/experiments/2026-12-07-wave19-xfamily-auditor/`](../../theories/TH-123/experiments/2026-12-07-wave19-xfamily-auditor/) (wave run for this theory)
- [`theories/TH-123/experiments/2026-12-08-wave23-th123-interleaved/`](../../theories/TH-123/experiments/2026-12-08-wave23-th123-interleaved/) (wave run for this theory)
- [`theories/TH-123/experiments/2026-12-09-wave24-th123-file-backup/`](../../theories/TH-123/experiments/2026-12-09-wave24-th123-file-backup/) (wave run for this theory)

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
