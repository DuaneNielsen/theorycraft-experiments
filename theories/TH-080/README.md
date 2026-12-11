# TH-080: PSM: Model-Based Protocol/Behavioral State-Machine Testing

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** PSMBench (NeurIPS) & IETF ANRW "LLM-Driven Automated Network Protocol Testing" (2025–2026) 
- **Benchmarks it ran on:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** PSM: Model-Based Protocol/Behavioral State-Machine Testing (Wave 9 optimization & conformance screening).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` this folder (no code of its own is published).
