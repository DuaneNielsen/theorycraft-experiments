# TH-120: Best-of-3 Independent + Public argmax (Compute-Matched Control)

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q2
- **Paper:** Compute-matched Best-of-3 baseline for Q2 TH-097 distillation vs compute attribution 
- **Benchmarks it ran on:** `algotune-burgers`, `algotune-vanderpol`
- **Kind:** has its own code (below)

**Hypothesis:** Running 3 independent single-agent builds from scratch in isolated directories (round1/, round2/, round3/) and selecting the fastest valid program strictly on public checks (~3.0x CONTROL tokens) isolates pure 3x compute/sampling gain from distilled clean-slate restart (TH-097, which spent 2.70x-3.38x CONTROL tokens on AlgoTune).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`theories/TH-120/experiments/2026-12-07-wave17a-algotune-bon3/`](../../theories/TH-120/experiments/2026-12-07-wave17a-algotune-bon3/) (wave run for this theory)

## Shared wave runners that ran this theory

- [`lib/experiments/2026-12-07-wave19-neon-algotune/`](../../lib/experiments/2026-12-07-wave19-neon-algotune/)
- [`lib/experiments/2026-12-07-wave20-neon-1800s/`](../../lib/experiments/2026-12-07-wave20-neon-1800s/)
- [`benchmarks/algotune-vanderpol/experiments/2026-12-08-q2w23-neon-vanderpol-powerup/`](../../benchmarks/algotune-vanderpol/experiments/2026-12-08-q2w23-neon-vanderpol-powerup/)

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
