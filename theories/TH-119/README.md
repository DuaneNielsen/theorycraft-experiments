# TH-119: Stacked Champions: MapCoder Build + RepoAudit Review

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q2
- **Paper:** Composition of MapCoder (ACL 2024, arXiv:2405.11403) + RepoAudit (arXiv:2501.18160) <https://arxiv.org/abs/2501.18160>
- **Benchmarks it ran on:** `fcs-207`, `frontier-spec-ab`, `ircv3`, `lossy-dna`, `scb-dag_execution`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Combining our #1 Q2 workflow builder (TH-065 MapCoder, 0.84x tokens) with our #1 Q3 code-review verifier (TH-106 RepoAudit, 2/2 SIGNIFICANT_GAIN) outperforms either alone and beats compute-matched BoN-2 (TH-116).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/scb-file_backup/experiments/2026-12-07-wave16c-scb-file-backup/`](../../benchmarks/scb-file_backup/experiments/2026-12-07-wave16c-scb-file-backup/)
- [`benchmarks/scb-dag_execution/experiments/2026-12-07-wave16a-scb-dag-execution/`](../../benchmarks/scb-dag_execution/experiments/2026-12-07-wave16a-scb-dag-execution/)
- [`benchmarks/ircv3/experiments/2026-12-07-wave16b-ircv3/`](../../benchmarks/ircv3/experiments/2026-12-07-wave16b-ircv3/)
- [`benchmarks/lossy-dna/experiments/2026-12-07-wave16d-lossy-dna/`](../../benchmarks/lossy-dna/experiments/2026-12-07-wave16d-lossy-dna/)
- [`lib/experiments/2026-12-09-q2w24-elimination-sweep/`](../../lib/experiments/2026-12-09-q2w24-elimination-sweep/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).
- Withheld wave directories: `2026-12-07-wave16g-frontier-spec-ab`.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
