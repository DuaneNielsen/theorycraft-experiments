# Stage 1 TH-115: OpenScholar-reranker rerank vs Sonnet CONTROL (own-pool variant: pool = only the seed run's papers)

Verdict (composite): **NOISE**

Mechanism: pool = QR1 OpenAlex top-100 + the seed run's own papers; cross-encoder rerank with OpenSciLM/OpenScholar_Reranker; Deep = top-1 (none stays none), Wide = top-k with k = len(original answer).

## Paired difference vs CONTROL (TH-115 minus CONTROL)

| metric | mean diff | CI90 | verdict |
|---|---|---|---|
| composite | -0.0005 | [-0.0016, +0.0000] | NOISE |
| deep | +0.0000 | [+0.0000, +0.0000] | NOISE |
| wide | -0.0011 | [-0.0032, +0.0000] | NOISE |

Bootstrap: 10000 resamples, seed 42, unit = task (Deep/Wide stratified), diff averaged over the 3 seed_runs.

## Per seed_run

| seed_run | composite ctrl | composite th115 | diff | deep diff | wide diff |
|---|---|---|---|---|---|
| control-s2 | 0.2263 | 0.2263 | +0.0000 | +0.0000 | +0.0000 |
| control-s3 | 0.1961 | 0.1961 | +0.0000 | +0.0000 | +0.0000 |
| control-s4 | 0.2282 | 0.2266 | -0.0016 | +0.0000 | -0.0032 |

## Recall@k of the full reranked list (positive tasks, all types)

| seed_run | recall@10 | recall@25 | recall@50 |
|---|---|---|---|
| control-s2 | 0.2666 | 0.2703 | 0.2736 |
| control-s3 | 0.2306 | 0.2453 | 0.2453 |
| control-s4 | 0.2685 | 0.2700 | 0.2700 |

## Cost

- OpenAlex calls: 0 (cache hits 564), arXiv calls: 0
- Reranker GPU seconds: 28.26; wall time: 35.9 s; Claude tokens: 0

## Per task (mean over the 3 seed_runs)

| task | type | control | th115 | diff |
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
| arb-wide-001 | wide | 0.037 | 0.037 | +0.000 |
| arb-wide-002 | wide | 0.112 | 0.112 | +0.000 |
| arb-wide-003 | wide | 0.000 | 0.000 | +0.000 |
| arb-wide-004 | wide | 0.156 | 0.156 | +0.000 |
| arb-wide-005 | wide | 0.081 | 0.081 | +0.000 |
| arb-wide-006 | wide | 0.248 | 0.248 | +0.000 |
| arb-wide-007 | wide | 0.020 | 0.020 | +0.000 |
| arb-wide-008 | wide | 0.265 | 0.265 | +0.000 |
| arb-wide-009 | wide | 0.188 | 0.167 | -0.021 |
| arb-wide-010 | wide | 0.076 | 0.076 | +0.000 |
| arb-wide-011 | wide | 0.133 | 0.133 | +0.000 |
| arb-wide-012 | wide | 0.022 | 0.022 | +0.000 |
| arb-wide-013 | wide | 0.024 | 0.024 | +0.000 |
| arb-wide-014 | wide | 0.061 | 0.061 | +0.000 |
| arb-wide-015 | wide | 0.132 | 0.132 | +0.000 |
| arb-wide-016 | wide | 0.032 | 0.032 | +0.000 |
| arb-wide-017 | wide | 0.135 | 0.135 | +0.000 |
| arb-wide-018 | wide | 0.030 | 0.030 | +0.000 |
| arb-wide-019 | wide | 0.123 | 0.123 | +0.000 |
| arb-wide-020 | wide | 0.132 | 0.132 | +0.000 |
