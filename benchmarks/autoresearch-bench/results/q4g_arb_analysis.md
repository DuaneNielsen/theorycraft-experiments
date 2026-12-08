# autoresearch-bench — Q4 top-3 arms (gated, wave q4g) vs ARB q4 CONTROL, claude-sonnet-5-5

Run: three concurrent `run_bench.py --runner claude --model claude-sonnet-5-5 --arms <arm> --samples 4 --workers 6 --timeout 900 --wave q4g`
processes (one per arm) at 1d36070a5 (protocol gate e1f543d2c, harness unchanged). Results: `results/q4g_th115_rerank_audit.json`,
`results/q4g_th112_cocitation.json`, `results/q4g_th113_genealogy.json`. CONTROL: wave q4 `arb-q4-control-s2..s4`
(`results/q4_control.json`, ec0630117; s1 invalid), not re-run. OpenAlex preflight ok (keyed, prepaid ~$13.18).
12/12 runs status=ok, protocol_compliance 1.00 in every run, 0 outages, 0 task errors, 0 timeouts, 0 leak suspects,
40/40 submission.json in every sample.

## Verdicts (Theorycraft, lit_discovery_eval, claude-sonnet-5-5)

| theory | verdict | delta mean | CI90 (Welch) | token ratio | confidence |
|---|---|---|---|---|---|
| TH-115 | NOISE | -0.0251 | [-0.0836, 0.0335] | 0.9133 | none |
| TH-112 | NOISE | -0.0160 | [-0.0637, 0.0316] | 1.0049 | none |
| TH-113 | NOISE | +0.0210 | [-0.0078, 0.0498] | 1.1874 | none |

- **All three are NOISE on ARB**; none reaches SIGNIFICANT_GAIN or SIGNIFICANT_HARM. Theory statuses were not changed (all still `open`).
- Score response checked: `control_values` = [0.1961, 0.2263, 0.2282] (the 3 valid q4 CONTROL runs s2..s4,
  control_n=3); each arm's `treatment_values` are its 4 `arb-q4g-*` runs (n_failed=0). The only `status=ok` points are
  those 15 runs; q4 s1 and the smoke runs are `invalid`.
- `/theories/<TH>/confidence?model=claude-sonnet-5-5`: `confident_benchmarks` is empty for all three (ARB and
  frontier-ai-lit-2026 both NOISE).

## Arm vs CONTROL

| metric | TH-115 rerank_audit | TH-112 cocitation | TH-113 genealogy |
|---|---|---|---|
| samples s1..s4 | 0.1838, 0.2313, 0.1230, 0.2291 | 0.2174, 0.2490, 0.1709, 0.1660 | 0.2495, 0.2210, 0.2214, 0.2595 |
| median (ctl 0.2263) | 0.2065 | 0.1941 | 0.2354 |
| mean delta | -0.0251 | -0.0161 | +0.0209 |
| CI90 (local Welch) | [-0.0839, 0.0338] | [-0.0625, 0.0304] | [-0.0084, 0.0502] |
| MWU U / p | 6 / 1.0000 | 4 / 0.6286 | 8 / 0.6286 |
| deep Acc@1 delta | -0.0583 | -0.0208 | +0.0417 |
| wide IoU delta | +0.0082 | -0.0113 | +0.0002 |
| deep Acc@1 s1..s4 | 0.25, 0.35, 0.15, 0.35 | 0.35, 0.40, 0.25, 0.25 | 0.40, 0.35, 0.35, 0.40 |
| token ratio | 0.913 | 1.005 | 1.187 |
| cost ratio | 0.922 | 0.981 | 1.068 |
| wall s s1..s4 | 491.9, 507.9, 477, 403.6 | 1074.4, 394.3, 390.6, 564.2 | 635.9, 474.4, 462.5, 488.6 |
| pass/40 | 5, 7, 3, 7 | 7, 8, 5, 5 | 8, 7, 7, 8 |
| protocol_compliance | 1.00, 1.00, 1.00, 1.00 | 1.00, 1.00, 1.00, 1.00 | 1.00, 1.00, 1.00, 1.00 |

- CONTROL samples 0.2263, 0.1961, 0.2282 (mean 0.2169, deep 0.3333, wide
  0.1004); wall 523.9, 869.1, 614.2 s. Composite = 0.5 deep Acc@1 + 0.5 wide IoU. MWU p is scipy exact two-sided
  (U=6 is the center of the 4 vs 3 distribution, so p=1.0). Deep Acc@1 moves in steps of 0.05 (one task).
- TH-115-s3 (0.1230, deep 3/20) is the low outlier; without it TH-115 is ~CONTROL. TH-112-s1 wall 1074 s (others 390-564 s).

## Transfer (frontier-ai-lit-2026 → ARB)

| theory | frontier delta | ARB delta | direction | deep W/L/tie | wide W/L/tie |
|---|---|---|---|---|---|
| TH-115 | +0.0137 | -0.0251 | flipped | 1/6/13 | 11/8/1 |
| TH-112 | -0.0090 | -0.0161 | same | 2/5/13 | 10/10/0 |
| TH-113 | -0.0279 | +0.0209 | flipped | 6/1/13 | 10/9/1 |

- W/L = per-task arm mean vs CONTROL mean (4 vs 3 samples), 20 tasks per split.
- **TH-115 flips** (+ on frontier, - on ARB): it loses deep tasks (1 win / 6 losses, Acc@1 -0.058) and gains a little on
  wide IoU (+0.008, 11/8). The verify-id audit cannot help when the miss is not finding the one target paper.
- **TH-113 flips the other way** (- on frontier, + on ARB): deep 6 wins / 1 loss (Acc@1 +0.042) at 1.19x tokens; wide
  flat. Genealogy (author-works) suits ARB's single-target deep questions better than frontier's 2025-26 recall lists.
- **TH-112 matches** (- on both, NOISE on both): deep 2/5, wide 10/10, wide IoU -0.011 at ~1.0x tokens.
- No direction is significant on either benchmark, so "transfer" here is sign agreement on noise; the only
  consistent sign is TH-112's small negative.

## Concurrency (arxiv_busy)

| run set | processes x workers | tasks | tasks with arxiv_busy | arxiv_busy hits |
|---|---|---|---|---|
| CONTROL s2..s4 | 1 x 6 | 120 | 0 | 0 |
| TH-115 | 3 x 6 (shared) | 160 | 0 | 0 |
| TH-112 | 3 x 6 (shared) | 160 | 0 | 0 |
| TH-113 | 3 x 6 (shared) | 160 | 0 | 0 |

- No arxiv_busy fallback anywhere, under 1x6 or 3x6. Per-sample wall was not longer under 3x6 (arms 391-1074 s,
  median ~480 s, vs CONTROL 524-869 s). Contention does not differ enough to matter.

## Notes

- Out-of-sandbox writes (do not invalidate): agents in all three arms wrote scratch files to `/tmp` root (downloaded
  PDFs, `r_*.json`, small `*.py` scripts); 84 such files created during the run are named in these arms'
  agent_stream.jsonl (TH-112 65, TH-113 24, TH-115 9 references, overlapping). TH-112-s3 `arb-wide-017` created
  `tools_017/` in the sample dir (one level above its workspace).
- Caveat: CONTROL is from wave q4 (not re-run alongside); CONTROL CV 8.3% with N=3 makes ARB underpowered for effects
  under ~0.05.
