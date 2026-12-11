# TH-091: Targeted Test Impact Analysis (TDAD)

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** Alonso, Yovine & Braberman, "TDAD: Test-Driven Agentic Development" (arXiv:2603.17973) <https://arxiv.org/abs/2603.17973>
- **Benchmarks it ran on:** `tdad-tia`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Build an AST code-to-test impact graph so the agent runs only tests impacted by its edits during iteration, reducing Pass->Fail regressions while cutting wasted test latency.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` this folder (no code of its own is published).
