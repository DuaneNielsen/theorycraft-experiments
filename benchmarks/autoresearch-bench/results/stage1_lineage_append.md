# Stage 1: TH-113 lineage, variant append (keep Sonnet's answer, add new candidates)

Model label `stage1-sonnet-seeds-v1`. Rule: Deep: Sonnet's answer unchanged (none stays none: no seeds, no tree); Wide: answer + top-m NEW candidates.

## Paired difference vs CONTROL (same seed_run), both variants

| variant | split | mean diff | CI90 | verdict |
|---|---|---|---|---|
| replace | all | -0.1828 | [-0.2710, -0.1029] | SIGNIFICANT_HARM |
| replace | deep | -0.3333 | [-0.4833, -0.1833] | SIGNIFICANT_HARM |
| replace | wide | -0.0322 | [-0.0484, -0.0179] | SIGNIFICANT_HARM |
| append_m5 | all | -0.0096 | [-0.0160, -0.0042] | SIGNIFICANT_HARM |
| append_m5 | deep | +0.0000 | [+0.0000, +0.0000] | NOISE |
| append_m5 | wide | -0.0193 | [-0.0303, -0.0093] | SIGNIFICANT_HARM |
| append_m10 | all | -0.0169 | [-0.0258, -0.0089] | SIGNIFICANT_HARM |
| append_m10 | deep | +0.0000 | [+0.0000, +0.0000] | NOISE |
| append_m10 | wide | -0.0338 | [-0.0494, -0.0200] | SIGNIFICANT_HARM |

## Composite per seed_run

| seed_run | CONTROL | append m=5 | append m=10 |
|---|---|---|---|
| control-s2 | 0.2263 | 0.2160 | 0.2083 |
| control-s3 | 0.1961 | 0.1880 | 0.1807 |
| control-s4 | 0.2282 | 0.2179 | 0.2110 |

## Rescue: gold papers Sonnet's answer lacked, found in the top-N NEW candidates

| seed_run | split | top-N | gold rescued | tasks with rescue | share | tasks |
|---|---|---|---|---|---|---|
| control-s2 | deep | 25 | 0 | 0 | 0.0 | 18 |
| control-s2 | deep | 50 | 0 | 0 | 0.0 | 18 |
| control-s2 | deep | 100 | 0 | 0 | 0.0 | 18 |
| control-s2 | wide | 25 | 5 | 3 | 0.15 | 20 |
| control-s2 | wide | 50 | 7 | 4 | 0.2 | 20 |
| control-s2 | wide | 100 | 7 | 4 | 0.2 | 20 |
| control-s3 | deep | 25 | 0 | 0 | 0.0 | 18 |
| control-s3 | deep | 50 | 0 | 0 | 0.0 | 18 |
| control-s3 | deep | 100 | 0 | 0 | 0.0 | 18 |
| control-s3 | wide | 25 | 6 | 3 | 0.15 | 20 |
| control-s3 | wide | 50 | 8 | 5 | 0.25 | 20 |
| control-s3 | wide | 100 | 8 | 5 | 0.25 | 20 |
| control-s4 | deep | 25 | 0 | 0 | 0.0 | 18 |
| control-s4 | deep | 50 | 0 | 0 | 0.0 | 18 |
| control-s4 | deep | 100 | 0 | 0 | 0.0 | 18 |
| control-s4 | wide | 25 | 9 | 3 | 0.15 | 20 |
| control-s4 | wide | 50 | 10 | 3 | 0.15 | 20 |
| control-s4 | wide | 100 | 10 | 3 | 0.15 | 20 |

OpenAlex calls 0 (cache hits 2610), wall 489.8 s.
