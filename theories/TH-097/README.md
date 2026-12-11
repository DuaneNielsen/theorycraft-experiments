# TH-097: Hardened Clean-Slate + Public argmin

- **Status (Theorycraft ledger):** `accepted`
- **Question:** Q2
- **Paper:** Extends TH-090 / Laban et al. (arXiv:2505.06120) with public-only argmin fallback gate <https://arxiv.org/abs/2505.06120>
- **Benchmarks it ran on:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fcs-189`, `fcs-207`, `lossy-dna`, `scb-file_backup`
- **Kind:** has its own code (below)

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`theories/TH-097/experiments/2026-12-07-wave18a-fcs207-th097/`](../../theories/TH-097/experiments/2026-12-07-wave18a-fcs207-th097/) (wave run for this theory)

## Shared wave runners that ran this theory

- [`lib/experiments/2026-12-06-wave14-algotune/`](../../lib/experiments/2026-12-06-wave14-algotune/)
- [`benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/`](../../benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/)
- [`benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/`](../../benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/)
- [`benchmarks/algotune-vertex-cover/experiments/2026-12-07-wave16e-algotune-vc/`](../../benchmarks/algotune-vertex-cover/experiments/2026-12-07-wave16e-algotune-vc/)
- [`benchmarks/fcs-189/experiments/2026-12-07-wave16f-fcs189/`](../../benchmarks/fcs-189/experiments/2026-12-07-wave16f-fcs189/)
- [`lib/experiments/2026-12-07-wave19-neon-algotune/`](../../lib/experiments/2026-12-07-wave19-neon-algotune/)
- [`benchmarks/algotune-vertex-cover/experiments/2026-12-07-wave21-vc-powerup/`](../../benchmarks/algotune-vertex-cover/experiments/2026-12-07-wave21-vc-powerup/)
- [`lib/experiments/2026-12-07-wave20-neon-1800s/`](../../lib/experiments/2026-12-07-wave20-neon-1800s/)
- [`benchmarks/algotune-vanderpol/experiments/2026-12-08-q2w23-neon-vanderpol-powerup/`](../../benchmarks/algotune-vanderpol/experiments/2026-12-08-q2w23-neon-vanderpol-powerup/)

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
