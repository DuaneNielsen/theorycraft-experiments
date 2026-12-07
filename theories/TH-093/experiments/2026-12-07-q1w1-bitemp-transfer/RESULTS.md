# Q1W1 results: 2x2 on bitemp-policy (Sonnet 5.5, N=4/arm)

Computed by `analyze_q1w1.py` (stdlib only, run under `testq --lane research`), output `analysis.json`. Source: per-run
results JSON in `/tmp/emcp-q1w1-bitemp/results/`; run ids in `manifest.json`. Metric: hidden `s_test` (200 hidden tests).
Pre-registered `delta_min = 0.05`. Classification: Welch CI90 on the mean difference; SIGNIFICANT_GAIN/HARM needs the CI to
exclude 0 on one side AND |delta| >= delta_min; anything else is NOISE. NOISE never rejects a theory.

## Cells

| Cell | s_test vector | Median | IQR | Mean | Hidden passed |
|---|---|---|---|---|---|
| prose-full (CONTROL) | 1.000 x4 | 1.000 | 0 | 1.000 | 200,200,200,200 |
| TOML-full (TH-093) | 0.995 x4 | 0.995 | 0 | 0.995 | 199 x4 |
| prose-degraded (primary, wave s1-s4) | 0.925, 0.925, 0.980, 0.980 | 0.9525 | 0.055 | 0.9525 | 185,185,196,196 |
| TOML-degraded (TH-093-DEGRADED) | 0.925, 0.925, 0.980, 0.825 | 0.925 | 0.039 | 0.914 | 185,185,196,165 |
| TH-101-degraded | 0.915, 0.925, 0.835, 0.835 | 0.875 | 0.083 | 0.878 | 183,185,167,167 |
| prose-degraded SMOKE (robustness, N=3) | 0.925, 0.925, 0.980 | 0.925 | 0.028 | 0.943 | 185,185,196 |

IQR is the inclusive-quartile method (N=4 is coarse). Full-prose arms use the smoke s1 plus wave s2-s4 (same harness).

## Token and wall ratios (treatment / comparator)

| Ratio | Tokens (median / mean) | Wall (median / mean) |
|---|---|---|
| TOML-degraded / prose-degraded | 0.76 / 0.82 | 0.66 / 0.65 |
| prose-full / prose-degraded | 0.95 / 0.99 | 0.72 / 0.77 |
| TOML-full / prose-full | 0.90 / 0.98 | 1.00 / 1.01 |
| TH-101-degraded / prose-degraded | 1.12 / 1.31 | 0.94 / 0.97 |

Medians: prose-full 403k tok / 158 s; TOML-full 365k / 158 s; prose-degraded 423k / 220 s; TOML-degraded 320k / 145 s;
TH-101-degraded 474k / 207 s.

## Contrasts (treatment minus comparator; CI90 Welch; exact two-sided MW-U; Cliff delta)

| # | Contrast | Delta | CI90 | Verdict | MW-U (p) | Cliff |
|---|---|---|---|---|---|---|
| 1 | TOML-degraded vs prose-degraded (format at degraded info) | -0.039 | [-0.114, +0.036] | NOISE | 5 (0.657) | -0.38 |
| 2 | prose-full vs prose-degraded (information) | +0.0475 | [+0.010, +0.085] | NOISE (CI>0, point 0.0025 under delta_min) | 16 (0.029) | +1.00 |
| 3 | TOML-full vs prose-full (format at full info) | -0.005 | [-0.005, -0.005] (zero variance) | NOISE (below delta_min, ceiling) | 0 (0.029) | -1.00 |
| 4 | TH-101-degraded vs prose-degraded | -0.075 | [-0.134, -0.016] | SIGNIFICANT_HARM | 1 (0.086) | -0.88 |
| 5 | Interaction: (1) minus (3) | -0.034 | [-0.109, +0.041] | NOISE | n/a | n/a |

Reading:

- **Information effect is real but borderline against delta_min.** Contrast 2 has all 16 pairs favouring full prose
  (Cliff +1.00, exact p = 0.029). The point estimate (+0.0475) is just under delta_min, so the pre-registered rule
  calls it NOISE. Against the pooled N=7 degraded prose (smoke included) it is +0.051, CI90 [+0.030, +0.073],
  SIGNIFICANT_GAIN (p = 0.006). It is the whole headroom, by construction.
- **Format at equal information (1): NOISE, not evidence of no effect.** See power below.
- **Format at full info (3):** ceiling. TOML-full loses exactly one hidden test (T1-028) in 4/4 runs; prose-full
  loses none. Zero variance makes the Welch CI degenerate, and the MW-U p of 0.029 is the minimum attainable at 4 vs 4 (a
  consistent 1-test loss, not a 0.5-point effect). The Theorycraft ledger labels this TH-093 vs CONTROL result
  SIGNIFICANT_HARM (CI [-0.005, -0.005]); under the pre-registered delta_min that is below threshold, so we treat it as NOISE.
- **TH-101-degraded (4):** Welch says HARM, MW-U does not reach 0.05 (p = 0.086), and the vector is bimodal (two runs
  at 0.915/0.925, two at 0.835). Against pooled N=7 prose-degraded the verdict holds (-0.071, CI90 [-0.128, -0.015],
  p = 0.030, Cliff -0.86). Treat it as probable harm with N=4 caveats.
- **Interaction (5):** NOISE; the format effect is not distinguishable between information levels.

Robustness (3 smoke prose-degraded runs; pooled N=7):

| Contrast | Delta | CI90 | Verdict | MW-U (p) |
|---|---|---|---|---|
| TOML-degraded vs smoke prose-degraded (N=3) | -0.030 | [-0.106, +0.047] | NOISE | 4.5 (0.77) |
| TOML-degraded vs pooled prose-degraded (N=7) | -0.035 | [-0.109, +0.040] | NOISE | 9.5 (0.38) |
| TH-101-degraded vs pooled prose-degraded (N=7) | -0.071 | [-0.128, -0.015] | SIGNIFICANT_HARM | 2 (0.030) |
| prose-full vs pooled prose-degraded (N=7) | +0.051 | [+0.030, +0.073] | SIGNIFICANT_GAIN | 28 (0.006) |
| prose-degraded wave vs smoke | +0.009 | [-0.041, +0.059] | NOISE | 7 (1.0) |

Wave and smoke degraded prose are the same population (identical failure sets, below).

## Low power (stated explicitly, MGR requirement a)

Degraded prose leaves about 0.0475 of headroom (mean 0.9525; 5-7.5 points depending on sample). The CI90 half-width of
the format contrast at N=4 is about +/-0.070 (pooled SD 0.051), which is larger than the whole headroom. So:

- No TOML gain could ever reach a CI above delta_min with this design: the best case (TOML = 1.000) is a +0.0475 delta.
- Monte Carlo (normal approximation, pooled SD): probability of a SIGNIFICANT_GAIN verdict is about 12% for a true gain
  of 0.025, 30% for 0.05, 55% for 0.075.
- A NOISE result on contrast 1 is therefore **not** evidence that TOML has no effect. The CI cannot exclude a harm of
  about 0.11; its upper end (+0.036) sits under delta_min, but that is mostly the ceiling talking.

## Which hidden tests fail (MGR requirement c)

Scores cluster because failures are discrete modes: whole families of tests fail together. Hidden failures by mode:

| Mode | Fails | Tests | Runs |
|---|---|---|---|
| A: error-object shape + stratification | 11 | T1-020/022-026/030, T2-016, T3-009/010/011 | prose-degraded s1,s2 (+smoke s1,s2); TH-101 s1-s4 |
| B: floor (shared by all degraded arms) | 4 | T1-019, T1-027, T1-028, T1-029 | every degraded run |
| C: EXPLAIN proof node schema (negated_fact / base_fact) | 8-18 | T5-013..016, 024..040 families | TOML-degraded s1,s2 (11); TH-101 s3,s4 (18, superset of the 11); TOML-degraded s4 (8) |
| D: DIFF/changes output shape | ~22 | T5-001..010, T5-035/038, T6-006..031 | TOML-degraded s4 only (plus T1-025 from mode A) |
| E: single test | 1 | T1-028 | TOML-full, all 4 runs |

Counts: prose-degraded s1/s2 fail 15 = mode A (11) + B (4); s3/s4 fail only B (4). TH-101 s1 = A+B+T4-006+T5-013 (17); s2 = A+B (15); s3/s4 = A+B+C (33). TOML-degraded s1/s2 = B+C (15); s3 = B (4); s4 = B+T1-025+D+8 of C (35).

- **Prose-degraded runs fail A+B (15) or B only (4).** Wave and smoke have identical failure unions (Jaccard 1.0).
- **TOML-degraded does not fail the same tests as degraded prose.** For the 15-failure runs the sets intersect in only the 4
  floor tests (union Jaccard 0.10). TOML fixes mode A in 3 of 4 runs (the error-object / stratification tests that prose
  misses; s4 still fails T1-025) but adds mode C in s1,s2 and a much larger mode D (plus part of C) in s4. Same count at s1/s2 (15 vs 15), different tests.
  This is consistent with TOML forcing explicit error and shape slots (a format effect on exactly the tests the degraded
  prose leaves vague), traded against slots the degraded TOML does not carry (EXPLAIN proof nodes, DIFF output shape).
  The s4 outlier (35 failures, 0.825) is what pulls the TOML-degraded mean below prose.
- **TH-101-degraded fails every prose-degraded failure** (the prose-degraded failure union is a subset of TH-101's): self-compiling a spec from
  prose cannot add information the prose lacks, so it inherits mode A+B, and in 2 of 4 runs adds mode C (T5 EXPLAIN proof
  nodes, the same family as TOML-degraded s1/s2) plus visible-test failures.
- **Floor:** T1-019, T1-027, T1-028, T1-029 fail in every degraded arm and T1-028 also in TOML-full. T1-019/027 fail on the error-object shape, T1-028/029 expect INVALID_REQUEST where the build returned ok. They look like
  spec-resident gaps that no format here fixed; the degraded specs plausibly do not state them (not audited per test).

## Interpretation against frontier-spec-ab

- On frontier-spec-ab every arm was degraded from the program by one model's judgement, with no coverage audit; the TOML
  was not derived from the prose (recipe provenance in `DEGRADED_CONTROL_RECIPE.md`). Measured coverage there: prose
  weighted ~74%, TOML ~98%. TH-093's +0.22 (Sonnet N=4: 0.713 -> 0.934) is therefore confounded: format and information
  moved together. The info-equivalence of TH-093 to CONTROL there is unproven.
- Here the degraded TOML was derived from the same requirement-atom list as the degraded prose. At that information level
  TOML did not beat prose (-0.039, NOISE), and at full information it is at ceiling. The data do not show a pure format
  lift on bitemp-policy; they also cannot rule out a small one (power above).
- **Benchmark difficulty sets the headroom (MGR requirement b).** The same coverage profile that scored 0.735 hidden on
  frontier-spec-ab scored ~0.925-0.95 on bitemp-policy (Sonnet). Coverage did not determine the score; the benchmark did.
  Format-effect experiments need a benchmark that is hard for the model at the chosen coverage, not just a degraded spec.
- **DerSimonian-Laird random-effects across both benchmarks** (TOML-from-matched-info vs prose; frontier-spec-ab vectors
  reconstructed from Theorycraft means and medians, not raw runs): bitemp -0.039 (SE 0.036), frontier +0.221 (SE 0.010);
  pooled +0.093, CI90 [-0.120, +0.306], tau^2 = 0.033, I^2 = 98%, Q = 47.9. With the N=7 bitemp control: +0.095,
  [-0.115, +0.305], I^2 = 98%. The pooled effect is unresolved: the two benchmarks disagree far more than sampling
  error allows, which is what an information (or headroom) moderator would produce, and k = 2 cannot separate them.
  The bitemp full-info contrast has SE = 0 and is excluded from the pool (it would take infinite weight).

## Verdict per arm

| Arm | Versus | Verdict |
|---|---|---|
| TH-093 (TOML-degraded) | prose-degraded | NOISE; underpowered (headroom 0.0475 < CI half-width 0.07) |
| TH-093 (TOML-full) | prose-full | NOISE at ceiling (-0.005; ledger label SIGNIFICANT_HARM is a zero-variance artefact below delta_min) |
| TH-101 (self-compiled, degraded) | prose-degraded | SIGNIFICANT_HARM (Welch; MW-U p 0.086 at N=4, p 0.030 at N=7) |
| Information (prose-full) | prose-degraded | +0.0475, borderline under delta_min at N=4 (NOISE); +0.051 SIGNIFICANT_GAIN at N=7 |

## TH-101 across benchmarks (MGR note from Q2)

On scb-file_backup (Q2, N=5) TH-101 was SIGNIFICANT_HARM: 41.6% vs CONTROL 71.9% median, Cliff d -0.80, p 0.003, at 1.62x
tokens. The per-checkpoint self-written SPEC.toml over-normalised later schemas and broke backward compatibility: 90%
of new functionality passed, but 50 of 68 regression tests failed. The TH-101-degraded result here points the same way
(median 0.875 vs 0.9525, 1.12x median tokens): a self-written spec inherits the prose's gaps and adds its own
normalisations (mode C's EXPLAIN proof schema drift is the bitemp analogue of the schema drift that broke regressions
there). Two benchmarks, same sign. Self-compilation cannot supply missing information and can hurt when it rewrites
contracts that the tests pin.
