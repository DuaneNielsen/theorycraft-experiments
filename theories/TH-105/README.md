# TH-105: BitsAI-CR: Two-Stage RuleChecker + Precision ReviewFilter

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** Sun et al. (ByteDance), "BitsAI-CR: Automated Code Review via LLM in Practice" (FSE 2025, arXiv:2501.15134) <https://arxiv.org/abs/2501.15134>
- **Benchmarks it ran on:** `fb-fastapi`, `ircv3`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Two-stage automated code review: Stage 1 scans code hunks against a compact taxonomy of atomic defect rules (correctness, edge cases, contract invariants); Stage 2 runs a separate conclusion-first ReviewFilter that suppresses any finding without a concrete failure path, eliminating reviewer overcorrection.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/`](../../benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/)
- [`benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/`](../../benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/)
- [`benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/`](../../benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/)

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
