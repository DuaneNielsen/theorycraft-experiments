# Stage 1: TH-112 cocite-ppr on Sonnet CONTROL seeds

Model label stage1-sonnet-seeds-v1; 120 (task, seed_run) pairs; wall 272.0 s; uncached OpenAlex calls 0; cache hits 1370; GPU-seconds 141.22.

## Paired difference vs CONTROL (pooled seed_runs, bootstrap CI90 over tasks)

| metric | mean diff | CI90 | verdict |
| --- | --- | --- | --- |
| composite | -0.1784 | [-0.2575, -0.1030] | SIGNIFICANT_HARM |
| deep | -0.3167 | [-0.4667, -0.1667] | SIGNIFICANT_HARM |
| wide | -0.0401 | [-0.0605, -0.0207] | SIGNIFICANT_HARM |

## Per seed_run

| seed_run | metric | control | mechanism | diff |
| --- | --- | --- | --- | --- |
| control-s2 | composite_score | 0.2263 | 0.0307 | -0.1957 |
| control-s2 | deep_score | 0.3500 | 0.0000 | -0.3500 |
| control-s2 | wide_score | 0.1027 | 0.0613 | -0.0414 |
| control-s3 | composite_score | 0.1961 | 0.0314 | -0.1647 |
| control-s3 | deep_score | 0.3000 | 0.0000 | -0.3000 |
| control-s3 | wide_score | 0.0922 | 0.0627 | -0.0295 |
| control-s4 | composite_score | 0.2282 | 0.0534 | -0.1748 |
| control-s4 | deep_score | 0.3500 | 0.0500 | -0.3000 |
| control-s4 | wide_score | 0.1064 | 0.0568 | -0.0496 |

## Recall of the full ranked list (positive tasks, seed_runs pooled)

| list | split | n | R@10 | R@25 | R@50 |
| --- | --- | --- | --- | --- | --- |
| mechanism | deep | 54 | 0.018 | 0.018 | 0.018 |
| mechanism | wide | 60 | 0.103 | 0.164 | 0.211 |
| mechanism | all | 114 | 0.063 | 0.095 | 0.120 |
| original answer | deep | 54 | 0.370 | 0.370 | 0.370 |
| original answer | wide | 60 | 0.154 | 0.168 | 0.168 |
| original answer | all | 114 | 0.256 | 0.264 | 0.264 |

## Where the original answer's papers land in the mechanism ranking

565 resolved original papers: median rank 49; at rank 1 0.0195; top 10 0.2142; top 25 0.3611. Deep only: median rank 115, at rank 1 0.0.

## Mechanism execution

- pairs where the mechanism ran: 93; Deep none answers kept as none: 27; fallback to the original answer (no anchor resolved): 0
- PPR converged: 93; non-zero co-citation: 92; passing the agent structural check (>= 3 anchors, >= 200 nodes or whole graph): 57; median graph nodes: 383

## Per task (mean over seed_runs)

| task | type | control | mechanism | diff |
| --- | --- | --- | --- | --- |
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
| arb-deep-012 | deep | 0.333 | 0.333 | +0.000 |
| arb-deep-013 | deep | 0.667 | 0.000 | -0.667 |
| arb-deep-014 | deep | 0.667 | 0.000 | -0.667 |
| arb-deep-015 | deep | 1.000 | 0.000 | -1.000 |
| arb-deep-016 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-017 | deep | 1.000 | 0.000 | -1.000 |
| arb-deep-018 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-019 | deep | 0.000 | 0.000 | +0.000 |
| arb-deep-020 | deep | 0.000 | 0.000 | +0.000 |
| arb-wide-001 | wide | 0.037 | 0.000 | -0.037 |
| arb-wide-002 | wide | 0.112 | 0.065 | -0.047 |
| arb-wide-003 | wide | 0.000 | 0.000 | +0.000 |
| arb-wide-004 | wide | 0.156 | 0.086 | -0.070 |
| arb-wide-005 | wide | 0.081 | 0.030 | -0.051 |
| arb-wide-006 | wide | 0.248 | 0.096 | -0.152 |
| arb-wide-007 | wide | 0.020 | 0.000 | -0.020 |
| arb-wide-008 | wide | 0.265 | 0.265 | +0.000 |
| arb-wide-009 | wide | 0.188 | 0.257 | +0.069 |
| arb-wide-010 | wide | 0.076 | 0.076 | +0.000 |
| arb-wide-011 | wide | 0.133 | 0.000 | -0.133 |
| arb-wide-012 | wide | 0.022 | 0.048 | +0.026 |
| arb-wide-013 | wide | 0.024 | 0.000 | -0.024 |
| arb-wide-014 | wide | 0.061 | 0.000 | -0.061 |
| arb-wide-015 | wide | 0.132 | 0.000 | -0.132 |
| arb-wide-016 | wide | 0.032 | 0.033 | +0.000 |
| arb-wide-017 | wide | 0.135 | 0.051 | -0.084 |
| arb-wide-018 | wide | 0.030 | 0.000 | -0.030 |
| arb-wide-019 | wide | 0.123 | 0.115 | -0.009 |
| arb-wide-020 | wide | 0.132 | 0.086 | -0.047 |
