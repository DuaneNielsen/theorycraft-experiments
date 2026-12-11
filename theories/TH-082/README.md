# TH-082: Stacked Champions: ContractEval + LDB Runtime Trace Debugging

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** Stacked Champions: ContractEval (Lim et al.) + LDB (Zhong et al., ACL 2024, arXiv:2402.16906) <https://arxiv.org/abs/2402.16906>
- **Benchmarks it ran on:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Stacked Champions: ContractEval + LDB Runtime Trace Debugging (Wave 9 optimization & conformance screening).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/fcs-207/experiments/2026-12-06-wave12-fcs207/`](../../benchmarks/fcs-207/experiments/2026-12-06-wave12-fcs207/)

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
