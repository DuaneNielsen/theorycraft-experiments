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
