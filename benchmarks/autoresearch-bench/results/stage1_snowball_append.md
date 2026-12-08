# Stage 1: TH-111 snowball, variant append (vs replace)

Append keeps Sonnet's answer and only adds new candidates. Paired vs the same seed_run's CONTROL; CI90 = paired bootstrap over tasks.

| variant | metric | mean diff | CI90 | verdict |
|---|---|---|---|---|
| replace | composite | -0.1965 | [-0.2756, -0.1216] | SIGNIFICANT_HARM |
| replace | deep | -0.3333 | [-0.4833, -0.1833] | SIGNIFICANT_HARM |
| replace | wide | -0.0596 | [-0.0843, -0.0375] | SIGNIFICANT_HARM |
| append_m5 | composite | -0.0112 | [-0.0173, -0.0056] | SIGNIFICANT_HARM |
| append_m5 | deep | +0.0000 | [+0.0000, +0.0000] | NOISE |
| append_m5 | wide | -0.0224 | [-0.0346, -0.0112] | SIGNIFICANT_HARM |
| append_m10 | composite | -0.0149 | [-0.0238, -0.0065] | SIGNIFICANT_HARM |
| append_m10 | deep | +0.0000 | [+0.0000, +0.0000] | NOISE |
| append_m10 | wide | -0.0298 | [-0.0477, -0.0131] | SIGNIFICANT_HARM |

## Rescue: gold papers in the top-N NEW candidates that Sonnet's answer did not hold

| split | N | gold missed | gold rescued | task-runs with rescue | of those where Sonnet missed gold |
|---|---|---|---|---|---|
| deep | 25 | 34 | 0 | 0.000 of 54 | 0.000 of 34 |
| deep | 50 | 34 | 0 | 0.000 of 54 | 0.000 of 34 |
| deep | 100 | 34 | 0 | 0.000 of 54 | 0.000 of 34 |
| wide | 25 | 493 | 57 | 0.383 of 60 | 0.383 of 60 |
| wide | 50 | 493 | 99 | 0.500 of 60 | 0.500 of 60 |
| wide | 100 | 493 | 143 | 0.617 of 60 | 0.617 of 60 |

## Per seed_run diff (append_m5)

| seed_run | composite | deep | wide |
|---|---|---|---|
| control-s2 | -0.0109 | +0.0000 | -0.0218 |
| control-s3 | -0.0094 | +0.0000 | -0.0187 |
| control-s4 | -0.0133 | +0.0000 | -0.0267 |

## Per seed_run diff (append_m10)

| seed_run | composite | deep | wide |
|---|---|---|---|
| control-s2 | -0.0156 | +0.0000 | -0.0312 |
| control-s3 | -0.0124 | +0.0000 | -0.0248 |
| control-s4 | -0.0167 | +0.0000 | -0.0334 |

## Per task, append m=10 (mean over the 3 seed_runs)

| task | type | control | treated | diff |
|---|---|---|---|---|
| arb-deep-001 | deep | 1.000 | 1.000 | +0.000 |
| arb-deep-002 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-003 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-004 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-005 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-006 | deep | 0.667 | 0.667 | +0.000 |
| arb-deep-007 | deep | 1.000 | 1.000 | +0.000 |
| arb-deep-008 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-009 | deep | 0.333 | 0.333 | +0.000 |
| arb-deep-010 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-011 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-012 | deep | 0.333 | 0.333 | +0.000 |
| arb-deep-013 | deep | 0.667 | 0.667 | +0.000 |
| arb-deep-014 | deep | 0.667 | 0.667 | +0.000 |
| arb-deep-015 | deep | 1.000 | 1.000 | +0.000 |
| arb-deep-016 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-017 | deep | 1.000 | 1.000 | +0.000 |
| arb-deep-018 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-019 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-020 | deep | 0.000 | 0.000 | +0.000 |
| arb-wide-001 | wide | 0.037 | 0.018 | -0.019 |
| arb-wide-002 | wide | 0.112 | 0.079 | -0.033 |
| arb-wide-003 | wide | 0.000 | 0.000 | +0.000 |
| arb-wide-004 | wide | 0.156 | 0.080 | -0.075 |
| arb-wide-005 | wide | 0.081 | 0.077 | -0.004 |
| arb-wide-006 | wide | 0.248 | 0.120 | -0.129 |
| arb-wide-007 | wide | 0.020 | 0.016 | -0.004 |
| arb-wide-008 | wide | 0.265 | 0.114 | -0.151 |
| arb-wide-009 | wide | 0.188 | 0.215 | +0.027 |
| arb-wide-010 | wide | 0.076 | 0.055 | -0.021 |
| arb-wide-011 | wide | 0.133 | 0.044 | -0.089 |
| arb-wide-012 | wide | 0.022 | 0.013 | -0.009 |
| arb-wide-013 | wide | 0.024 | 0.043 | +0.020 |
| arb-wide-014 | wide | 0.061 | 0.031 | -0.029 |
| arb-wide-015 | wide | 0.132 | 0.079 | -0.053 |
| arb-wide-016 | wide | 0.032 | 0.050 | +0.018 |
| arb-wide-017 | wide | 0.135 | 0.098 | -0.037 |
| arb-wide-018 | wide | 0.030 | 0.016 | -0.014 |
| arb-wide-019 | wide | 0.123 | 0.103 | -0.021 |
| arb-wide-020 | wide | 0.132 | 0.161 | +0.029 |
