# TH-062: LDB: Step-by-Step Runtime Trace Debugging

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** Zhong et al., "Debug like a Human: A Large Language Model Debugger via Verifying Runtime Execution Step by Step (LDB)" (ACL 2024, arXiv:2402.16906) <https://arxiv.org/abs/2402.16906>
- **Benchmarks it ran on:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `promql`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** LDB: Step-by-Step Runtime Trace Debugging (Wave 9 optimization & conformance screening).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` this folder (no code of its own is published).
