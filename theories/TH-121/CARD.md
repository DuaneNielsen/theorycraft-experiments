# TH-121: Regression-Gated RepoAudit (Stage-1 Snapshot + Public-Check Gate)

- **Theory ID:** `TH-121`
- **Status:** `testing`
- **Reference Citation:** Regression-gated extension of Guo et al. (Purdue), "RepoAudit: An Autonomous LLM-Agent for Repository-Level Code Auditing" (arXiv:2501.18160)
- **Reference URL:** https://arxiv.org/abs/2501.18160
- **Relevant Benchmarks:** `frontier-spec-ab`, `ircv3`, `lossy-dna`, `scb-dag_execution`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** _(pending Wave 17)_

## Hypothesis

Preserving the verified Stage-1 implementation in an isolated snapshot, running `TH-106` RepoAudit in Stage 2 requiring concrete proof-of-bug for edits, and accepting Stage 2 only if public/visible checks pass without regression eliminates `TH-106`'s over-editing harm on near-ceiling tasks (`scb-dag_execution`) while preserving its 4-benchmark wins (`lossy-dna`, `scb-file_backup`, `frontier-spec-ab`, `ircv3`).

## Protocol / Prompt

Implemented in `experiments/2026-12-07-wave17-gated-repoaudit/run_w17_gated.py`:

1. **Stage 1 (Build & Isolated Snapshot):** Run standard single-agent build from the benchmark spec in `stage1/`. Snapshot `stage1/` cleanly on disk (NEVER overwritten). Evaluate `stage1/` strictly on the **public/visible check suite** (zero held-out leakage) to record `stage1_public_score` and `stage1_passed_items`.
2. **Stage 2 (Proof-Gated RepoAudit):** Copy `stage1/` → `stage2/`. Run `TH-106` RepoAudit (Initiator → Explorer → Validator → Fix) in `stage2/`, instructing the reviewer to ONLY apply a fix when it can identify a concrete spec violation or dataflow defect, and to verify against the public checks before finishing.
3. **Public Regression Gate (ZERO held-out leakage):** Evaluate `stage2/` on the exact same **public/visible check suite**.
   - For pass/fail public suites (`scb-dag_execution`, `scb-file_backup`, `frontier-spec-ab`): accept `stage2/` **ONLY if** `stage2` is valid (no crash/missing entrypoint), `stage1_passed_items ⊆ stage2_passed_items` (zero regressions on any previously passing public check), AND `stage2_public_score >= stage1_public_score`.
   - For continuous minimization benchmarks (`lossy-dna`): accept `stage2/` **ONLY if** `stage2` is valid (`valid == true`, all distortion/runtime bounds satisfied) AND (`stage1` was invalid OR `stage2_public_bpb <= stage1_public_bpb`).
   - Otherwise, revert cleanly to `stage1/` (`gate_decision = "reverted_to_stage1"` vs `"accepted_stage2"`).
4. **Held-Out Official Eval:** Run the official held-out evaluator ONLY on the gate winner (`stage2/` if accepted, `stage1/` if reverted). Record `stage1_public`, `stage2_public`, `gate_decision`, and sum `Stage 1 + Stage 2` tokens and agent wall time.
