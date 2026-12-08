# Stage 1 TH-115: OpenScholar-reranker rerank vs Sonnet CONTROL

Verdict (composite): **SIGNIFICANT_HARM**

Mechanism: pool = QR1 OpenAlex top-100 + the seed run's own papers; cross-encoder rerank with OpenSciLM/OpenScholar_Reranker; Deep = top-1 (none stays none), Wide = top-k with k = len(original answer).

## Paired difference vs CONTROL (TH-115 minus CONTROL)

| metric | mean diff | CI90 | verdict |
|---|---|---|---|
| composite | -0.1925 | [-0.2719, -0.1179] | SIGNIFICANT_HARM |
| deep | -0.3333 | [-0.4833, -0.1833] | SIGNIFICANT_HARM |
| wide | -0.0517 | [-0.0759, -0.0307] | SIGNIFICANT_HARM |

Bootstrap: 10000 resamples, seed 42, unit = task (Deep/Wide stratified, diff averaged over the 3 seed_runs).

## Per seed_run

| seed_run | composite ctrl | composite th115 | diff | deep diff | wide diff |
|---|---|---|---|---|---|
| control-s2 | 0.2263 | 0.0219 | -0.2044 | -0.3500 | -0.0588 |
| control-s3 | 0.1961 | 0.0273 | -0.1688 | -0.3000 | -0.0375 |
| control-s4 | 0.2282 | 0.0238 | -0.2044 | -0.3500 | -0.0589 |

## Recall@k of the full reranked list (positive tasks, all types)

| seed_run | recall@10 | recall@25 | recall@50 |
|---|---|---|---|
| control-s2 | 0.0451 | 0.0876 | 0.1702 |
| control-s3 | 0.0475 | 0.0928 | 0.1383 |
| control-s4 | 0.0529 | 0.0789 | 0.1496 |

## Cost

- OpenAlex calls: 360 (cache hits 244), arXiv calls: 0
- Reranker GPU seconds: 31.93; wall time: 241.6 s; Claude tokens: 0

## Per task (mean over the 3 seed_runs)

| task | type | control | th115 | diff |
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
| arb-wide-002 | wide | 0.112 | 0.028 | -0.084 |
| arb-wide-003 | wide | 0.000 | 0.000 | +0.000 |
| arb-wide-004 | wide | 0.156 | 0.026 | -0.130 |
| arb-wide-005 | wide | 0.081 | 0.028 | -0.053 |
| arb-wide-006 | wide | 0.248 | 0.000 | -0.248 |
| arb-wide-007 | wide | 0.020 | 0.020 | +0.000 |
| arb-wide-008 | wide | 0.265 | 0.117 | -0.148 |
| arb-wide-009 | wide | 0.188 | 0.167 | -0.021 |
| arb-wide-010 | wide | 0.076 | 0.037 | -0.040 |
| arb-wide-011 | wide | 0.133 | 0.133 | +0.000 |
| arb-wide-012 | wide | 0.022 | 0.000 | -0.022 |
| arb-wide-013 | wide | 0.024 | 0.000 | -0.024 |
| arb-wide-014 | wide | 0.061 | 0.024 | -0.037 |
| arb-wide-015 | wide | 0.132 | 0.059 | -0.073 |
| arb-wide-016 | wide | 0.032 | 0.011 | -0.021 |
| arb-wide-017 | wide | 0.135 | 0.135 | +0.000 |
| arb-wide-018 | wide | 0.030 | 0.000 | -0.030 |
| arb-wide-019 | wide | 0.123 | 0.109 | -0.015 |
| arb-wide-020 | wide | 0.132 | 0.045 | -0.087 |
