# TH-075: Self-Debugging: Static Line-by-Line Code Walkthrough

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** Chen et al., "Teaching Large Language Models to Self-Debug" (ICLR 2024, arXiv:2304.05128) <https://arxiv.org/abs/2304.05128>
- **Benchmarks it ran on:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Self-Debugging: Static Line-by-Line Code Walkthrough (post_build theory evaluated in Wave 8).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` this folder (no code of its own is published).
