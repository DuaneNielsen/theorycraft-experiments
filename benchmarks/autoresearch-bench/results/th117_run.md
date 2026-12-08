# TH-117 / TH-118 paired run (autoresearch-bench-s42, 10-task subset, N=3)

Run: th117.py --arms SONNET,SONNET-DR,OPUS --samples 3 --max-usd 40 (2026-12-07). 90 sessions, 0 errors, every session wrote a scored submission. Measured spend **$24.07** (cap $40). Raw: results/th117_run.json. Telemetry: every session exported to cc-cost-tracker (bench=th117).

## Composite (lit_discovery_eval) per sample

| arm | s1 | s2 | s3 | spend |
|---|---|---|---|---|
| SONNET (CONTROL) | 0.045 | 0.145 | 0.264 | $4.39 |
| SONNET-DR (TH-118) | 0.163 | 0.163 | 0.169 | $10.73 |
| OPUS (TH-117) | 0.457 | 0.343 | 0.242 | $8.96 |

## Paired per-task difference vs SONNET (bootstrap over the 10 tasks, 10,000 resamples, CI90)

| theory | split | mean diff | CI90 | verdict |
|---|---|---|---|---|
| TH-117 (OPUS) | all | +0.1959 | [0.0581, 0.3909] | GAIN |
| TH-117 (OPUS) | deep | +0.4 | [0.2, 0.6667] | GAIN |
| TH-117 (OPUS) | wide | -0.0082 | [-0.0203, 0.0039] | NOISE |
| TH-118 (SONNET-DR) | all | +0.0136 | [-0.0605, 0.0846] | NOISE |
| TH-118 (SONNET-DR) | deep | +0 | [-0.1333, 0.1333] | NOISE |
| TH-118 (SONNET-DR) | wide | +0.0272 | [0.0165, 0.0349] | GAIN |

Theorycraft (run-level Welch, within claude-sonnet-5-5): TH-118 NOISE, delta +0.014, CI90 [-0.171, +0.198]. Opus vs Sonnet is cross-model, which Theorycraft cannot score yet; a run-level Welch by hand gives delta +0.196, CI90 about [+0.01, +0.38]: GAIN, agreeing with the paired analysis.

## Per task (score per sample)

- arb-deep-004: S 0.00/0.00/0.00 | DR 0.00/0.00/0.00 | O 0.00/0.00/0.00
- arb-deep-007: S 0.00/1.00/1.00 | DR 1.00/1.00/1.00 | O 1.00/1.00/1.00
- arb-deep-012: S 0.00/0.00/0.00 | DR 0.00/0.00/0.00 | O 1.00/1.00/1.00
- arb-deep-019: S 0.00/0.00/0.00 | DR 0.00/0.00/0.00 | O 1.00/0.00/0.00
- arb-deep-014: S 0.00/0.00/1.00 | DR 0.00/0.00/0.00 | O 1.00/1.00/0.00
- arb-wide-007: S 0.03/0.03/0.00 | DR 0.03/0.00/0.04 | O 0.07/0.03/0.00
- arb-wide-005: S 0.13/0.08/0.12 | DR 0.12/0.16/0.15 | O 0.07/0.11/0.11
- arb-wide-017: S 0.09/0.15/0.16 | DR 0.16/0.13/0.20 | O 0.15/0.13/0.13
- arb-wide-001: S 0.00/0.00/0.11 | DR 0.07/0.09/0.07 | O 0.00/0.00/0.00
- arb-wide-008: S 0.20/0.18/0.25 | DR 0.25/0.25/0.22 | O 0.27/0.17/0.18

## Reading

- **TH-117 (model power): SIGNIFICANT_GAIN.** Opus beats Sonnet by +0.20 composite, all of it on Deep (+0.40: it solves deep-012 3/3 and deep-014 2/3, where Sonnet is 0/3 and 1/3). Wide is unchanged. Cost about 2x Sonnet per task. Caveat: the Deep gain rests on 5 tasks.
- **TH-118 (deep research): NOISE overall.** Small, consistent Wide gain (+0.027, CI90 [+0.017, +0.035]) and nothing on Deep, at about 2.4x Sonnet's cost. It is also far steadier across samples (0.163-0.169 vs Sonnet 0.045-0.264).
- Sonnet's own sample-to-sample spread is large (0.045 to 0.264), so N=3 runs of a 10-task subset are the minimum that shows anything.
