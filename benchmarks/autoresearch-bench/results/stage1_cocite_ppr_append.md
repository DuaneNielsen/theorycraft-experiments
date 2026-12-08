# Stage 1: TH-112 cocite-ppr, append variant (Sonnet answer kept, new candidates added)

Deep: Sonnet's answer unchanged (a none answer stays none: no anchor to run the mechanism on); Wide: answer + top-m NEW candidates

## Paired difference vs CONTROL (bootstrap CI90 over tasks)

| variant | metric | mean diff | CI90 | verdict |
| --- | --- | --- | --- | --- |
| append_m5 | composite | -0.0060 | [-0.0134, +0.0009] | NOISE |
| append_m5 | deep | +0.0000 | [+0.0000, +0.0000] | NOISE |
| append_m5 | wide | -0.0120 | [-0.0269, +0.0017] | NOISE |
| append_m10 | composite | -0.0120 | [-0.0210, -0.0040] | SIGNIFICANT_HARM |
| append_m10 | deep | +0.0000 | [+0.0000, +0.0000] | NOISE |
| append_m10 | wide | -0.0240 | [-0.0420, -0.0079] | SIGNIFICANT_HARM |

## Per seed_run

| variant | seed_run | metric | control | mechanism | diff |
| --- | --- | --- | --- | --- | --- |
| append_m5 | control-s2 | composite_score | 0.2263 | 0.2215 | -0.0048 |
| append_m5 | control-s2 | deep_score | 0.3500 | 0.3500 | +0.0000 |
| append_m5 | control-s2 | wide_score | 0.1027 | 0.0931 | -0.0096 |
| append_m5 | control-s3 | composite_score | 0.1961 | 0.1909 | -0.0052 |
| append_m5 | control-s3 | deep_score | 0.3000 | 0.3000 | +0.0000 |
| append_m5 | control-s3 | wide_score | 0.0922 | 0.0817 | -0.0105 |
| append_m5 | control-s4 | composite_score | 0.2282 | 0.2202 | -0.0080 |
| append_m5 | control-s4 | deep_score | 0.3500 | 0.3500 | +0.0000 |
| append_m5 | control-s4 | wide_score | 0.1064 | 0.0905 | -0.0160 |
| append_m10 | control-s2 | composite_score | 0.2263 | 0.2154 | -0.0109 |
| append_m10 | control-s2 | deep_score | 0.3500 | 0.3500 | +0.0000 |
| append_m10 | control-s2 | wide_score | 0.1027 | 0.0808 | -0.0219 |
| append_m10 | control-s3 | composite_score | 0.1961 | 0.1855 | -0.0106 |
| append_m10 | control-s3 | deep_score | 0.3000 | 0.3000 | +0.0000 |
| append_m10 | control-s3 | wide_score | 0.0922 | 0.0710 | -0.0212 |
| append_m10 | control-s4 | composite_score | 0.2282 | 0.2137 | -0.0145 |
| append_m10 | control-s4 | deep_score | 0.3500 | 0.3500 | +0.0000 |
| append_m10 | control-s4 | wide_score | 0.1064 | 0.0774 | -0.0290 |

## Rescue: gold papers in the first N new candidates that Sonnet's answer lacked (seed_runs pooled)

| split | N | pairs | gold missing | rescued | per pair | pairs with >=1 | share |
| --- | --- | --- | --- | --- | --- | --- | --- |
| deep | 25 | 54 | 34 | 0 | 0.0 | 0 | 0.0 |
| deep | 50 | 54 | 34 | 0 | 0.0 | 0 | 0.0 |
| deep | 100 | 54 | 34 | 0 | 0.0 | 0 | 0.0 |
| wide | 25 | 60 | 556 | 39 | 0.65 | 24 | 0.4 |
| wide | 50 | 60 | 556 | 53 | 0.8833 | 29 | 0.4833 |
| wide | 100 | 60 | 556 | 86 | 1.4333 | 36 | 0.6 |
