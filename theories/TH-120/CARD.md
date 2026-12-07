# TH-120: Best-of-3 Independent + Public argmax (Compute-Matched Control)

- **Theory ID:** `TH-120`
- **Status:** `testing`
- **Reference Citation:** Compute-matched Best-of-3 baseline for Q2 `TH-097` distillation vs compute attribution
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`
- **Benchmarks Tested (Theorycraft):** _(Wave 17A pending)_

## Hypothesis

Running 3 independent single-agent builds from scratch in isolated directories (`round1/`, `round2/`, `round3/`) and selecting the fastest valid program strictly on public checks (~3.0× `CONTROL` tokens) isolates pure 3× compute/sampling gain from distilled clean-slate restart (`TH-097`, which spent `2.70×–3.38×` `CONTROL` tokens on AlgoTune in Waves 14 and 16E).

## Protocol / Prompt

1. Execute 3 independent single-agent builds (`round1/`, `round2/`, `round3/`) from scratch with the exact AlgoTune `CONTROL` prompt (zero shared context across rounds).
2. Preserve all 3 candidate directories permanently on disk.
3. Evaluate each round strictly on the public harness (seeds `[11, 12, 13, 14, 15]`, warmup `777`, `n=10`, 30s timeout) and select `winner = argmax(public_speedup)` among rounds passing `5/5` public validity.
4. Run the official held-out evaluator (`eval_at.py`, seeds `[101..105]`, warmup `999`) **only** on the selected winner.
5. Report total tokens and wall time as `round1 + round2 + round3`.
