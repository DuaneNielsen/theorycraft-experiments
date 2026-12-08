# Stage 1: TH-111 snowball on Sonnet CONTROL answers

Model label `stage1-sonnet-seeds-v1`, benchmark `autoresearch-bench-s42`. Rule: Deep top-1 (none stays none); Wide top-k, k = len(original answer); revised list = original papers + snowball pool ranked by nomic similarity to the question.

## Paired difference vs CONTROL (same seed_run's original answer)

| metric | mean diff | CI90 | verdict |
|---|---|---|---|
| composite | -0.1965 | [-0.2756, -0.1216] | SIGNIFICANT_HARM |
| deep | -0.3333 | [-0.4833, -0.1833] | SIGNIFICANT_HARM |
| wide | -0.0596 | [-0.0843, -0.0375] | SIGNIFICANT_HARM |

Bootstrap: 10000 resamples, seed 42, unit = task (diff averaged over the 3 seed_runs), stratified Deep/Wide, composite = 0.5 deep + 0.5 wide.

## Per seed_run

| seed_run | composite | deep | wide | CONTROL composite | treated composite |
|---|---|---|---|---|---|
| control-s2 | -0.2036 | -0.3500 | -0.0572 | 0.2263 | 0.0227 |
| control-s3 | -0.1739 | -0.3000 | -0.0477 | 0.1961 | 0.0222 |
| control-s4 | -0.2120 | -0.3500 | -0.0740 | 0.2282 | 0.0162 |

## Wide recall@k of the full ranked list (mean over Wide tasks x seed_runs)

| k | treated (revised list) | CONTROL (original answer, top-k) | n |
|---|---|---|---|
| 10 | 0.0886 | 0.1536 | 60 |
| 25 | 0.1591 | 0.1681 | 60 |
| 50 | 0.2086 | 0.1681 | 60 |

## Cost

- task-runs: 120; mechanism applied on 93 (the rest had no resolvable original paper or an empty answer)
- OpenAlex calls: 1711 (cache hits 1318)
- GPU seconds (embedding): 407.5; mechanism wall seconds: 1778.8
- Claude tokens: 0 (no Claude session)

## Per task (mean over the 3 seed_runs)

| task | type | control | treated | diff |
|---|---|---|---|---|
| arb-deep-001 | deep | 1.000 | 0.000 | -1.000 |
| arb-deep-002 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-003 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-004 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-005 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-006 | deep | 0.667 | 0.000 | -0.667 |
| arb-deep-007 | deep | 1.000 | 0.000 | -1.000 |
| arb-deep-008 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-009 | deep | 0.333 | 0.000 | -0.333 |
| arb-deep-010 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-011 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-012 | deep | 0.333 | 0.000 | -0.333 |
| arb-deep-013 | deep | 0.667 | 0.000 | -0.667 |
| arb-deep-014 | deep | 0.667 | 0.000 | -0.667 |
| arb-deep-015 | deep | 1.000 | 0.000 | -1.000 |
| arb-deep-016 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-017 | deep | 1.000 | 0.000 | -1.000 |
| arb-deep-018 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-019 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-020 | deep | 0.000 | 0.000 | +0.000 |
| arb-wide-001 | wide | 0.037 | 0.037 | +0.000 |
| arb-wide-002 | wide | 0.112 | 0.024 | -0.088 |
| arb-wide-003 | wide | 0.000 | 0.000 | +0.000 |
| arb-wide-004 | wide | 0.156 | 0.056 | -0.100 |
| arb-wide-005 | wide | 0.081 | 0.028 | -0.053 |
| arb-wide-006 | wide | 0.248 | 0.096 | -0.152 |
| arb-wide-007 | wide | 0.020 | 0.000 | -0.020 |
| arb-wide-008 | wide | 0.265 | 0.000 | -0.265 |
| arb-wide-009 | wide | 0.188 | 0.150 | -0.038 |
| arb-wide-010 | wide | 0.076 | 0.024 | -0.052 |
| arb-wide-011 | wide | 0.133 | 0.133 | +0.000 |
| arb-wide-012 | wide | 0.022 | 0.000 | -0.022 |
| arb-wide-013 | wide | 0.024 | 0.049 | +0.026 |
| arb-wide-014 | wide | 0.061 | 0.000 | -0.061 |
| arb-wide-015 | wide | 0.132 | 0.000 | -0.132 |
| arb-wide-016 | wide | 0.032 | 0.011 | -0.021 |
| arb-wide-017 | wide | 0.135 | 0.044 | -0.091 |
| arb-wide-018 | wide | 0.030 | 0.000 | -0.030 |
| arb-wide-019 | wide | 0.123 | 0.093 | -0.030 |
| arb-wide-020 | wide | 0.132 | 0.070 | -0.062 |
