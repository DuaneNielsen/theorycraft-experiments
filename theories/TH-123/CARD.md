# TH-123: Cross-Family RepoAudit (Claude Sonnet 5.5 Auditing Hydrogen Stage 1)

- **Theory ID:** `TH-123`
- **Status:** `testing`
- **Reference Citation:** Cross-family extension of Guo et al. (Purdue), "RepoAudit: An Autonomous LLM-Agent for Repository-Level Code Auditing" (arXiv:2501.18160)
- **Reference URL:** https://arxiv.org/abs/2501.18160
- **Relevant Benchmarks:** `scb-dag_execution`, `scb-file_backup`
- **Declared Scope:** Post-build auditing of multi-checkpoint discrete conformance implementations where same-model auditing risks spec-misinterpretation regressions (`scb-dag_execution`, `scb-file_backup`).

## Hypothesis

Wave 18 (`TH-121` v2) demonstrated that same-model post-build auditing (`agy` Hydrogen auditing Hydrogen) still causes `SIGNIFICANT_HARM` on near-ceiling `scb-dag_execution` (`86.27%` vs `92.75%`, `MW-U p=0.0117`) even with a mechanical reproducer gate, because same-model auditors share spec-misinterpretation biases. Replacing the Stage-2 auditor with an **independent model family** (`claude-sonnet-5-5` running `TH-106` RepoAudit on Hydrogen's frozen `stage1/` snapshot, gated on public + unmodified Stage-1 self-test non-regression) breaks shared spec-misinterpretation bias — eliminating near-ceiling harm on `scb-dag_execution` while preserving or boosting `TH-106`'s `+6.8pp` lift on `scb-file_backup`.

## Protocol / Prompt

Implemented in `experiments/2026-12-07-wave17-gated-repoaudit/run_w17_gated.py` (`--arm TH-123 --runner agy --model gemini-4-hydrogen-medium --stage2-runner claude --stage2-model claude-sonnet-5-5`):

1. **Stage 1 (Hydrogen Build & Frozen Snapshot):** Run standard multi-checkpoint build using `agy` / `gemini-4-hydrogen-medium` in `stage1/`. Preserve `stage1/` untouched and score on public checks only.
2. **Stage 2 (Cross-Family RepoAudit by Claude Sonnet 5.5):** Copy `stage1/` → `stage2/`. Run `TH-106` RepoAudit with `claude` / `claude-sonnet-5-5` (`MONOTONIC_PUBLIC_ADDENDUM` — zero regressions on Stage-1 unit tests and public checks; no same-model reproducer choke).
3. **Regression Gate (`cross_family_monotonic_gate`, ZERO held-out leakage):** Accept `stage2/` iff valid, zero regressions on public checks, zero regressions on unmodified Stage-1 self-tests (`run_stage1_self_tests` overlay), and non-decreasing public score. Otherwise revert cleanly to `stage1/`.
4. **Held-Out Official Eval:** Run the official `slop-code` held-out evaluator ONLY on the gate winner. Record summed `Stage 1 + Stage 2` tokens and agent wall time under `model = gemini-4-hydrogen-medium` (with `stage2_model = claude-sonnet-5-5` in `run_summary.json` and `manifest.json`).

## Wave 19 Empirical Results (`12/12` `ok`, `N=6` × 2)

- **`scb-dag_execution` (`N=6`):** `[92.16%, 94.12%, 94.12%, 96.08%, 96.08%, 98.04%]`, med/mean **`95.10%`** vs `CONTROL` (`N=10`, `92.75%`, `+2.35pp`, `CI90 [-0.01pp, +4.72pp]`, `Hedges' g = +0.754`, `zero harm`). Significantly beats same-model `TH-106` (**`+4.41pp`**, `MW-U p=0.0238`, `Cliff's δ=+0.917`) and same-model `TH-121` v2 (**`+8.82pp`**, `MW-U p=0.0065`, `Cliff's δ=+0.967`), and beats `TH-116` `BoN-2` (**`+2.45pp`**, `CI90 [+0.64pp, +4.26pp]`).
- **`scb-file_backup` (`N=6`):** `[52.81%, 71.91%, 73.03%, 73.03%, 73.03%, 73.03%]`, med **`73.03%`** / mean **`69.48%`** vs `CONTROL` (`N=20`, `66.24%`, `+3.24pp`, `CI90 [-4.47pp, +10.94pp]`, `zero harm`); all `4/4` runs edited by Sonnet 5.5 hit `73.03%`.
- **Theorycraft `rule-advice` (Wave 19):** Later flagged `no_interleaved_control` under the interleaved-control rule; re-tested in Wave 23.

## Wave 23 Interleaved-Control Re-Test (`12/12` `ok`, `scb-dag_execution`, `N=6` per arm)

- **Design:** Same-launch interleaved Hydrogen `CONTROL` (`N=6`) + `TH-123` (`N=6`, Claude Sonnet 5.5 Stage-2 auditor) on `scb-dag_execution` (`wave23-smoke` + `wave23-th123-interleaved`, smoke gates posted, all 12 runs archived to archive-disk; Theorycraft log `log-e1b834dede484c19ba68a98bbb654b0d`).
- **Official `jeffreys_net_bits` (`delta_min = 4.6 bits`):** **`+12.47 bits`** (`2.71× delta_min`), Welch 90% CI `[-3.78, +28.72]`, Hedges' `g = +0.824`, Cliff's `δ = +0.667`, exact MW-U `p = 0.0649`, progress `88.2% → 93.5%`, verdict **`INCONCLUSIVE`** (one `32/51` control crash `run-001173` inflated control SD to `13.97 bits` and pulled `df` to `5.09`).
- **Pass Rate & Variance Reduction:** `TH-123` hit **`47–48/51` on 6/6 runs (`93.14% ± 1.07%`)** vs `CONTROL` **`84.64% ± 11.33%`** (`32–48/51`, median `87.25%`) — **91% SD reduction**, `+8.50pp` mean / `+5.88pp` median lift; excluding the `32/51` control outlier yields `+4.12pp` (`CI90 [+0.27pp, +7.97pp]`, `g = +1.333`, **`ACCEPT`**).
- **vs Reused `TH-116` (`BoN-2`, `N=4`):** `+0.50 bits` (`CI90 [-0.78, +1.79]`, parity near ceiling at `1.97×` control tokens).
- **Status:** Remains **`testing`** (`implied_status: testing`, `matches_current: true`; `1` powered interleaved cell).
