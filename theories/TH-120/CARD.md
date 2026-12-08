# TH-120: Best-of-3 Independent + Public argmax (Compute-Matched Control)

- **Theory ID:** `TH-120`
- **Status:** `testing`
- **Reference Citation:** Compute-matched Best-of-3 baseline for Q2 `TH-097` distillation vs compute attribution
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers`, `algotune-vanderpol` (Wave 17A, `gemini-4-hydrogen-medium`)

## Empirical Results (Wave 17A, `gemini-4-hydrogen-medium`)

| Benchmark | `CONTROL` Med | `TH-116` (`BoN-2`) Med | `TH-120` (`BoN-3`) Med | `TH-097` (Distill+CS) Med | `TH-097` vs `TH-120` |
| --- | ---: | ---: | ---: | ---: | --- |
| `algotune-burgers` | `276.7×` (`n=5`) | `353.7×` (`n=5`, `2.67×` tok) | `274.7×` (`n=4` ok / 5, `2.91×` tok, `NOISE`) | **`371.2×`** (`n=5`, `3.40×` tok) | **`δ=+1.00`**, `p=0.0159` |
| `algotune-vanderpol` | `2,071×` (`n=5`) | `3,510×` (`n=5`, `2.08×` tok) | `2,821×` (`n=5`, `2.90×` tok, `NOISE`) | **`4,454×`** (`n=5`, `2.72×` tok) | **`δ=+0.68`**, `p=0.0952` (`0.94×` tok) |

**Finding:** Scaling unguided independent sampling from `BoN-2` to `BoN-3` (`~2.9×` tokens) produces `NOISE` vs `CONTROL` on both benchmarks due to public-seed winner's curse (e.g., `vanderpol-s3` picked `R1` at `13,558×` public → `2,097×` held-out). `TH-097` distillation outperforms compute-matched `TH-120` (`BoN-3`) on both benchmarks, confirming genuine algorithmic distillation lift beyond `~3×` compute scaling.

## Hypothesis

Running 3 independent single-agent builds from scratch in isolated directories (`round1/`, `round2/`, `round3/`) and selecting the fastest valid program strictly on public checks (~3.0× `CONTROL` tokens) isolates pure 3× compute/sampling gain from distilled clean-slate restart (`TH-097`, which spent `2.70×–3.38×` `CONTROL` tokens on AlgoTune in Waves 14 and 16E).

## Protocol / Prompt

1. Execute 3 independent single-agent builds (`round1/`, `round2/`, `round3/`) from scratch with the exact AlgoTune `CONTROL` prompt (zero shared context across rounds).
2. Preserve all 3 candidate directories permanently on disk.
3. Evaluate each round strictly on the public harness (seeds `[11, 12, 13, 14, 15]`, warmup `777`, `n=10`, 30s timeout) and select `winner = argmax(public_speedup)` among rounds passing `5/5` public validity.
4. Run the official held-out evaluator (`eval_at.py`, seeds `[101..105]`, warmup `999`) **only** on the selected winner.
5. Report total tokens and wall time as `round1 + round2 + round3`.


## Q1W5 (frontier-spec-ab, Neon `gemini-4-neon-medium`): BoN-3 is NOISE vs CONTROL, public selection degenerate

- BoN-3 hidden s_test mean 0.8014 vs CONTROL N=12 0.8113: **-1.0 pp, CI90 [-4.2, +2.3], NOISE** at 3.1x tokens. BoN-2 identical.
- Public `s_val` is 1.0 in every run, so argmax-public never discriminates and the tie-break picks round 1: BoN is one CONTROL draw paid for 3x. TH-120 cannot be tested for real on this benchmark until its public test is informative (see `benchmarks/frontier-spec-ab/README.md`, Known properties).
- Oracle best-of-3 of CONTROL is 0.8235 (all four triples), well below TH-122 v2's 0.9706, so v2's gain is not explained by compute. Details: [`experiments/2026-12-08-q1w5-frontier-spec-ab-bon3/RESULTS.md`](../experiments/2026-12-08-q1w5-frontier-spec-ab-bon3/RESULTS.md).
- Status stays `testing`. "Benchmarks Tested (Theorycraft)" still lists only the AlgoTune cells; this Neon cell is recorded here and in a Theorycraft log.
