# TH-090: Clean-Slate Distilled Restart

- **Status (Theorycraft ledger):** `retired`
- **Question:** Q2
- **Paper:** Laban et al. (Microsoft/Salesforce), "LLMs Get Lost in Multi-Turn Conversation" (arXiv:2505.06120) <https://arxiv.org/abs/2505.06120>
- **Benchmarks it ran on:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** After an initial implementation pass, distill all hard-won algorithmic insights, failure modes, and invariants into a compact BRIEF.md, wipe the working code, and rebuild clean-slate from BRIEF.md. Hypothesis: escaping sunk-cost code structure unlocks 10x+ algorithmic leaps.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` this folder (no code of its own is published).
