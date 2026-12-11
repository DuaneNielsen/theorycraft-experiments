# TH-065: MapCoder 4-Stage Pipeline

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q2
- **Paper:** Islam et al., "MapCoder: Multi-Agent Code Generation for Competitive Problem Solving" (ACL 2024, arXiv:2405.11403) <https://arxiv.org/abs/2405.11403>
- **Benchmarks it ran on:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `frontier-spec-ab`, `ircv3`, `lossy-dna`, `scb-dag_execution`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** MapCoder 4-Stage Pipeline (Wave 9 optimization & conformance screening).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/fcs-207/experiments/2026-12-06-wave12-fcs207/`](../../benchmarks/fcs-207/experiments/2026-12-06-wave12-fcs207/)
- [`benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/`](../../benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/)
- [`benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/`](../../benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/)
- [`benchmarks/scb-dag_execution/experiments/2026-12-07-wave16a-scb-dag-execution/`](../../benchmarks/scb-dag_execution/experiments/2026-12-07-wave16a-scb-dag-execution/)
- [`benchmarks/ircv3/experiments/2026-12-07-wave16b-ircv3/`](../../benchmarks/ircv3/experiments/2026-12-07-wave16b-ircv3/)
- [`benchmarks/algotune-vertex-cover/experiments/2026-12-07-wave16e-algotune-vc/`](../../benchmarks/algotune-vertex-cover/experiments/2026-12-07-wave16e-algotune-vc/)
- [`benchmarks/lossy-dna/experiments/2026-12-07-wave16d-lossy-dna/`](../../benchmarks/lossy-dna/experiments/2026-12-07-wave16d-lossy-dna/)
- [`benchmarks/fcs-189/experiments/2026-12-07-wave16f-fcs189/`](../../benchmarks/fcs-189/experiments/2026-12-07-wave16f-fcs189/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).
- Withheld wave directories: `2026-12-07-wave16g-frontier-spec-ab`.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
