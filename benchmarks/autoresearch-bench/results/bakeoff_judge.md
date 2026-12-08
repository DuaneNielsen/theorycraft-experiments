# Bake-off: judge slot (Q4-T20-BAKEOFF-JUDGE)

Every Deep judge-set chunk (18 tasks x 5 papers x top-10 chunks) scored 0-10 with the unchanged PaperQA2 RCS prompt (`paperqa.prompts.summary_prompt`, score by `paperqa.utils.extract_score`). Paper score = max chunk score. Scores are clamped to 0-10 (clamps counted); an unparseable or failed call scores 0 and is counted as a parse failure. Bootstrap over tasks, 10000 resamples, seed 20261207, CI90. Gold read only by the scorer. Not recorded in Theorycraft.

- AUROC: gold paper vs its 4 hard negatives per task (ties half), mean over tasks.
- Gold first: gold strictly top; a k-way top tie shares 1/k.
- Wall is per 100 calls at the listed parallelism (the local candidates are GPU-shared, so wall is indicative).
- Luna USD is an estimate: codex reports tokens, not dollars; assumed list prices {'input': 2.5, 'cached': 0.25, 'output': 15.0} USD per 1M tokens. Haiku USD is measured (claude total_cost_usd).

| candidate | AUROC | gold first | not 0/1 | parse fail | clamped | wall/100 | USD/100 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Qwen3.5-9B Q4_K_XL (current) | 0.674 [0.569, 0.778] | 0.436 [0.275, 0.600] | 4.8% | 0 / 848 | 0 | 181 s (x4) | 0.00 |
| Qwen3.8-27B UD-Q4_K_M | 0.896 [0.819, 0.965] | 0.802 [0.669, 0.919] | 4.1% | 0 / 848 | 0 | 149 s (x4) | 0.00 |
| Gemma 4 26B-A4B UD-Q4_K_M | 0.917 [0.847, 0.972] | 0.807 [0.672, 0.928] | 5.9% | 0 / 848 | 0 | 93 s (x4) | 0.00 |
| Claude Haiku 5.5 (claude -p) | 0.896 [0.840, 0.944] | 0.676 [0.528, 0.824] | 35.4% | 3 / 848 | 5 | 170 s (x4) | 0.10 |

Paired AUROC difference vs Qwen3.5-9B (CI excluding 0 is marked **real**):

| candidate | diff AUROC |
| --- | --- |
| Qwen3.8-27B UD-Q4_K_M | +0.222 [+0.132, +0.319] **real** |
| Gemma 4 26B-A4B UD-Q4_K_M | +0.243 [+0.118, +0.361] **real** |
| Claude Haiku 5.5 (claude -p) | +0.222 [+0.097, +0.347] **real** |

## Pick (pre-registered: best AUROC; within 0.02 of best, take the cheaper then faster)

**Gemma 4 26B-A4B UD-Q4_K_M**; contenders within 0.02 of the best AUROC: Gemma 4 26B-A4B UD-Q4_K_M.

## Not run

- GPT-6-Luna (newest codex accepts: gpt-6-luna; telemetry [otel] enabled, collector listening on 127.0.0.1:14320): the one-call smoke failed with 'You have hit your usage limit ... try again at Dec 30th, 2026'. No Luna call was scored; paid spend 0 for Luna. Luna stays out of this bake-off.
