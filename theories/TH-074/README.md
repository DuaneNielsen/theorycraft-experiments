# TH-074: ContractEval / PACT: Precondition & Negative-Input Contract Enforcement

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** Lim et al., "ContractEval: A Benchmark for Evaluating Contract-Satisfying Assertions in Code Generation" (2026) 
- **Benchmarks it ran on:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** ContractEval / PACT: Precondition & Negative-Input Contract Enforcement (Wave 9 optimization & conformance screening).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` this folder (no code of its own is published).
