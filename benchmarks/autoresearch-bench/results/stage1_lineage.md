# Stage 1: TH-113 lineage (author / co-author / institution tree) on Sonnet CONTROL answers

Seeds: Sonnet 5.5 CONTROL answers control-s2..s4 (model label `stage1-sonnet-seeds-v1`). Rule: Deep top-1 (none stays none); Wide top-k, k = length of original answer.
Commit: `de400b0e980cf149979c0993fa3d4d34112ac0b7`. OpenAlex calls: 1535 (cache hits 1075), GPU 362.74 s, wall 1374.6 s. No Claude session.

## Paired difference vs the same seed_run's original answer (task score, lineage minus CONTROL)

| split | n tasks | mean diff | CI90 | verdict |
|---|---|---|---|---|
| all | 40 | -0.1828 | [-0.2710, -0.1029] | SIGNIFICANT_HARM |
| deep | 20 | -0.3333 | [-0.4833, -0.1833] | SIGNIFICANT_HARM |
| wide | 20 | -0.0322 | [-0.0484, -0.0179] | SIGNIFICANT_HARM |

CI90: paired bootstrap over tasks (10000 resamples), the 3 seed_runs pooled per task. SIGNIFICANT_GAIN only if the lower bound is above 0, SIGNIFICANT_HARM only if the upper bound is below 0.

## Per seed_run

| seed_run | CONTROL composite | lineage composite | diff all | diff deep | diff wide |
|---|---|---|---|---|---|
| control-s2 | 0.2263 | 0.0315 | -0.1948 | -0.3500 | -0.0397 |
| control-s3 | 0.1961 | 0.0295 | -0.1666 | -0.3000 | -0.0332 |
| control-s4 | 0.2282 | 0.0414 | -0.1869 | -0.3500 | -0.0237 |

## Wide recall@k of the full ranked list (gold used only in scoring)

| seed_run | recall@10 | recall@25 | recall@50 | CONTROL wide recall |
|---|---|---|---|---|
| control-s2 | 0.1123 | 0.1371 | 0.1577 | 0.169821 |
| control-s3 | 0.1104 | 0.1524 | 0.1786 | 0.166001 |
| control-s4 | 0.1454 | 0.1754 | 0.1938 | 0.168546 |

## Per task

| seed_run | task | split | CONTROL | lineage | diff |
|---|---|---|---|---|---|
| control-s2 | arb-deep-001 | deep | 1.000 | 0.000 | -1.000 |
| control-s2 | arb-deep-002 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-deep-003 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-deep-004 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-deep-005 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-deep-006 | deep | 1.000 | 0.000 | -1.000 |
| control-s2 | arb-deep-007 | deep | 1.000 | 0.000 | -1.000 |
| control-s2 | arb-deep-008 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-deep-009 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-deep-010 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-deep-011 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-deep-012 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-deep-013 | deep | 1.000 | 0.000 | -1.000 |
| control-s2 | arb-deep-014 | deep | 1.000 | 0.000 | -1.000 |
| control-s2 | arb-deep-015 | deep | 1.000 | 0.000 | -1.000 |
| control-s2 | arb-deep-016 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-deep-017 | deep | 1.000 | 0.000 | -1.000 |
| control-s2 | arb-deep-018 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-deep-019 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-deep-020 | deep | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-wide-001 | wide | 0.111 | 0.111 | +0.000 |
| control-s2 | arb-wide-002 | wide | 0.182 | 0.130 | -0.051 |
| control-s2 | arb-wide-003 | wide | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-wide-004 | wide | 0.200 | 0.091 | -0.109 |
| control-s2 | arb-wide-005 | wide | 0.030 | 0.030 | +0.000 |
| control-s2 | arb-wide-006 | wide | 0.250 | 0.111 | -0.139 |
| control-s2 | arb-wide-007 | wide | 0.029 | 0.000 | -0.029 |
| control-s2 | arb-wide-008 | wide | 0.286 | 0.125 | -0.161 |
| control-s2 | arb-wide-009 | wide | 0.143 | 0.150 | +0.007 |
| control-s2 | arb-wide-010 | wide | 0.077 | 0.037 | -0.040 |
| control-s2 | arb-wide-011 | wide | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-wide-012 | wide | 0.067 | 0.067 | +0.000 |
| control-s2 | arb-wide-013 | wide | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-wide-014 | wide | 0.071 | 0.071 | +0.000 |
| control-s2 | arb-wide-015 | wide | 0.143 | 0.000 | -0.143 |
| control-s2 | arb-wide-016 | wide | 0.000 | 0.000 | +0.000 |
| control-s2 | arb-wide-017 | wide | 0.143 | 0.091 | -0.052 |
| control-s2 | arb-wide-018 | wide | 0.091 | 0.000 | -0.091 |
| control-s2 | arb-wide-019 | wide | 0.080 | 0.083 | +0.003 |
| control-s2 | arb-wide-020 | wide | 0.152 | 0.161 | +0.010 |
| control-s3 | arb-deep-001 | deep | 1.000 | 0.000 | -1.000 |
| control-s3 | arb-deep-002 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-003 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-004 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-005 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-006 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-007 | deep | 1.000 | 0.000 | -1.000 |
| control-s3 | arb-deep-008 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-009 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-010 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-011 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-012 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-013 | deep | 1.000 | 0.000 | -1.000 |
| control-s3 | arb-deep-014 | deep | 1.000 | 0.000 | -1.000 |
| control-s3 | arb-deep-015 | deep | 1.000 | 0.000 | -1.000 |
| control-s3 | arb-deep-016 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-017 | deep | 1.000 | 0.000 | -1.000 |
| control-s3 | arb-deep-018 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-019 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-deep-020 | deep | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-wide-001 | wide | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-wide-002 | wide | 0.067 | 0.032 | -0.034 |
| control-s3 | arb-wide-003 | wide | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-wide-004 | wide | 0.167 | 0.077 | -0.090 |
| control-s3 | arb-wide-005 | wide | 0.047 | 0.047 | +0.000 |
| control-s3 | arb-wide-006 | wide | 0.222 | 0.111 | -0.111 |
| control-s3 | arb-wide-007 | wide | 0.031 | 0.000 | -0.031 |
| control-s3 | arb-wide-008 | wide | 0.222 | 0.100 | -0.122 |
| control-s3 | arb-wide-009 | wide | 0.200 | 0.200 | +0.000 |
| control-s3 | arb-wide-010 | wide | 0.080 | 0.038 | -0.042 |
| control-s3 | arb-wide-011 | wide | 0.200 | 0.200 | +0.000 |
| control-s3 | arb-wide-012 | wide | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-wide-013 | wide | 0.071 | 0.071 | +0.000 |
| control-s3 | arb-wide-014 | wide | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-wide-015 | wide | 0.111 | 0.000 | -0.111 |
| control-s3 | arb-wide-016 | wide | 0.032 | 0.000 | -0.032 |
| control-s3 | arb-wide-017 | wide | 0.062 | 0.062 | +0.000 |
| control-s3 | arb-wide-018 | wide | 0.000 | 0.000 | +0.000 |
| control-s3 | arb-wide-019 | wide | 0.160 | 0.120 | -0.040 |
| control-s3 | arb-wide-020 | wide | 0.171 | 0.121 | -0.050 |
| control-s4 | arb-deep-001 | deep | 1.000 | 0.000 | -1.000 |
| control-s4 | arb-deep-002 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-deep-003 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-deep-004 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-deep-005 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-deep-006 | deep | 1.000 | 0.000 | -1.000 |
| control-s4 | arb-deep-007 | deep | 1.000 | 0.000 | -1.000 |
| control-s4 | arb-deep-008 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-deep-009 | deep | 1.000 | 0.000 | -1.000 |
| control-s4 | arb-deep-010 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-deep-011 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-deep-012 | deep | 1.000 | 0.000 | -1.000 |
| control-s4 | arb-deep-013 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-deep-014 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-deep-015 | deep | 1.000 | 0.000 | -1.000 |
| control-s4 | arb-deep-016 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-deep-017 | deep | 1.000 | 0.000 | -1.000 |
| control-s4 | arb-deep-018 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-deep-019 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-deep-020 | deep | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-wide-001 | wide | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-wide-002 | wide | 0.087 | 0.042 | -0.045 |
| control-s4 | arb-wide-003 | wide | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-wide-004 | wide | 0.100 | 0.100 | +0.000 |
| control-s4 | arb-wide-005 | wide | 0.167 | 0.120 | -0.047 |
| control-s4 | arb-wide-006 | wide | 0.273 | 0.300 | +0.027 |
| control-s4 | arb-wide-007 | wide | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-wide-008 | wide | 0.286 | 0.125 | -0.161 |
| control-s4 | arb-wide-009 | wide | 0.222 | 0.222 | +0.000 |
| control-s4 | arb-wide-010 | wide | 0.071 | 0.034 | -0.037 |
| control-s4 | arb-wide-011 | wide | 0.200 | 0.200 | +0.000 |
| control-s4 | arb-wide-012 | wide | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-wide-013 | wide | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-wide-014 | wide | 0.111 | 0.111 | +0.000 |
| control-s4 | arb-wide-015 | wide | 0.143 | 0.000 | -0.143 |
| control-s4 | arb-wide-016 | wide | 0.065 | 0.031 | -0.033 |
| control-s4 | arb-wide-017 | wide | 0.200 | 0.161 | -0.039 |
| control-s4 | arb-wide-018 | wide | 0.000 | 0.000 | +0.000 |
| control-s4 | arb-wide-019 | wide | 0.130 | 0.130 | +0.000 |
| control-s4 | arb-wide-020 | wide | 0.074 | 0.077 | +0.003 |
