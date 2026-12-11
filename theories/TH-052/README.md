# TH-052: Parallel-Distill-Refine (PDR)

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q2
- **Paper:** Kim et al. (CMU/Meta/Princeton), "Scaling Test-Time Compute for Agentic Coding" (arXiv:2604.16529) <https://arxiv.org/abs/2604.16529>
- **Benchmarks it ran on:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `frontier-spec-ab`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Parallel-Distill-Refine (PDR) (Wave 9 optimization & conformance screening).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/fcs-207/experiments/2026-12-06-wave12-fcs207/`](../../benchmarks/fcs-207/experiments/2026-12-06-wave12-fcs207/)
- [`benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/`](../../benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/)
- [`benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/`](../../benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/)
- [`lib/experiments/2026-12-09-q2w24-elimination-sweep/`](../../lib/experiments/2026-12-09-q2w24-elimination-sweep/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
