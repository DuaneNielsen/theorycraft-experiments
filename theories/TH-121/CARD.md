# TH-121: Regression-Gated RepoAudit (Stage-1 Snapshot + Self-Test & Reproducer Gate)

- **Theory ID:** `TH-121`
- **Status:** `testing`
- **Reference Citation:** Regression-gated extension of Guo et al. (Purdue), "RepoAudit: An Autonomous LLM-Agent for Repository-Level Code Auditing" (arXiv:2501.18160)
- **Reference URL:** https://arxiv.org/abs/2501.18160
- **Relevant Benchmarks:** `frontier-spec-ab`, `ircv3`, `lossy-dna`, `scb-dag_execution`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `scb-dag_execution` (`N=6`, `NOISE`, eliminated `TH-106` harm), `scb-file_backup` (`N=4`, `NOISE`), `lossy-dna` (`N=4`, `NOISE`), `frontier-spec-ab` (`N=1` `v0` smoke)

## Hypothesis

Preserving the verified Stage-1 implementation in an isolated snapshot, running `TH-106` RepoAudit in Stage 2 requiring an executable failing reproducer for any edit to passing code, and mechanically gating acceptance on (a) zero regressions on public checks, (b) zero regressions on Stage 1's own unmodified unit test suite, and (c) verified reproducer failure on Stage 1 + pass on Stage 2 eliminates `TH-106`'s over-editing harm on near-ceiling tasks (`scb-dag_execution`) while preserving its 4-benchmark wins (`lossy-dna`, `scb-file_backup`, `frontier-spec-ab`, `ircv3`).

## Protocol / Prompt (Tightened Gate, v1)

Implemented in `experiments/2026-12-07-wave17-gated-repoaudit/run_w17_gated.py` (15/15 unit tests in `test_gate.py`):

1. **Stage 1 (Build & Isolated Snapshot):** Run standard single-agent build from the benchmark spec in `stage1/`. Snapshot `stage1/` cleanly on disk (NEVER overwritten). Evaluate `stage1/` strictly on the **public/visible check suite** (zero held-out leakage) to record `stage1_public_score` and `stage1_passed_items`.
2. **Stage 2 (Proof-Gated RepoAudit with Executable Reproducer):** Copy `stage1/` → `stage2/`. Run `TH-106` RepoAudit (Initiator → Explorer → Validator → Fix) in `stage2/`, instructing the reviewer to ONLY apply a fix when it can identify a concrete spec violation or dataflow defect, and **before editing any implementation file**, write an executable reproducer script (`_th121_reproducer.py` / `_th121_reproducer.mjs`) that fails on unmodified Stage 1 and passes on Stage 2.
3. **Tightened Regression Gate (ZERO held-out leakage):**
   - **Public Check Gate:** Evaluate `stage2/` on the exact same public/visible check suite. Require `stage2` valid, zero regressions (`stage1_passed_items ⊆ stage2_passed_items`), and non-decreasing score (`stage2.score >= stage1.score`, or `<=` for `lossy-dna` bpb).
   - **Stage-1 Self-Test Gate:** Discover Stage 1's own generated test files (`test_*.py`, `*_test.py`, `*.test.mjs`), run them unmodified against `stage1/`, then overlay those **unmodified** Stage-1 test files onto a temp copy of `stage2/` (preventing Stage 2 from deleting or weakening Stage 1's tests) and require zero regressions (`stage1_self_passed ⊆ stage2_self_passed`).
   - **Executable Reproducer Gate:** Diff implementation files between `stage1/` and `stage2/`. If Stage 2 made no code changes, accept cleanly (`no_code_changes`). If Stage 2 modified passing code without strictly improving the public check score, mechanically execute `_th121_reproducer.*` in isolated temp copies of `stage1/` (must exit non-zero) and `stage2/` (must exit 0). Otherwise revert cleanly to `stage1/` (`reverted_to_stage1`).
4. **Held-Out Official Eval:** Archive `_th121_reproducer.*` to `logs/stage2/`, remove it from `stage2/`, and run the official held-out evaluator ONLY on the gate winner (`stage2/` if accepted, `stage1/` if reverted). Sum `Stage 1 + Stage 2` tokens and agent wall time.

## TH-121-v0 Smoke Evidence (Public-Only Gate, Preserved)

Before tightening the gate with Stage-1 self-tests and executable reproducers, two `TH-121-v0` (public-only gate) smoke runs were executed and recorded in Theorycraft (preserved as `TH-121-v0` evidence):

- `run-000895-scb-dag-execution-th-121` (`scb-dag_execution`, `agy` H2M, `ledger-host`): `stage1_public=11/11`, `stage2_public=11/11` (`tie_zero_regressions`, zero code diff between `stage1` and `stage2`), held-out `42/51` (`82.35%` vs `CONTROL` median `94.12%`, min `84.31%`), `605,980` tokens, `737.3s` wall. Archived at `/data/archive/research-evidence/scb-dag_execution/run-000895-scb-dag-execution-th-121`.
- `run-000896-frontier-spec-ab-th-121` (`frontier-spec-ab` prose, `claude` Sonnet 5.5, `devhost`): `stage1_public=16/16`, `stage2_public=16/16` (`tie_zero_regressions`), held-out `s_test=0.7647` (`26/34` hidden, `42/50` overall), `725,909` tokens (cache-inclusive), `225.2s` wall. Archived at `/data/archive/research-evidence/frontier-spec-ab/run-000896-frontier-spec-ab-th-121`.

These runs demonstrated that a public-only gate saturates (`11/11`, `16/16`) and cannot prevent unproved edits on saturated public checks, motivating the tightened v1 gate (Stage-1 self-tests + executable failing reproducer).

## Protocol / Prompt (v2 — Adaptive-Gate RepoAudit, Pre-Registered 2026-12-07)

**Pre-registered before any Wave 18 run.** Wave 17 (`v1`) showed that requiring an executable failing reproducer on every benchmark 100% eliminated `TH-106`'s `SIGNIFICANT_HARM` on near-ceiling `scb-dag_execution` (`N=5` tightened: med `94.12%`, mean `94.51%` vs `CONTROL` `92.75%`), but made Stage 2 overly conservative (~50% `no_code_changes`) on continuous / non-saturated tasks (`lossy-dna`, `scb-file_backup`).

`TH-121` v2 keeps the same isolated Stage-1 snapshot and unmodified Stage-1 self-test overlay, and **routes Stage 2 + the acceptance gate strictly from pre-Stage-2 public check properties (`stage1_pub`) — zero held-out leakage, zero benchmark-name hardcoding**:

1. **Pre-Stage-2 Routing Rule (`select_adaptive_gate_regime(stage1_pub)`):**
   - **Regime A — `strict_reproducer_gate`** is selected **iff** the public check is discrete (`lower_is_better == False`), `stage1_pub.valid == True`, AND the public check suite is **saturated** (`stage1_pub.score >= 1.0`).
     - *Stage 2 prompt:* strict proof-gated RepoAudit requiring an executable failing reproducer (`_th121_reproducer.*`) before any edit to passing code.
     - *Gate:* public non-regression + unmodified Stage-1 self-test overlay zero-regression + mechanical reproducer verification (`s1_rc != 0`, `s2_rc == 0`) if implementation files changed.
   - **Regime B — `monotonic_public_gate`** is selected **iff** the public check is **continuous** (`lower_is_better == True`, e.g., `lossy-dna` `public/` `bpb`), **OR** Stage 1 is invalid (`not stage1_pub.valid`), **OR** discrete public checks are **non-saturated** (`stage1_pub.score < 1.0`).
     - *Stage 2 prompt:* full `TH-106` RepoAudit (fix defects / optimize bottlenecks aggressively; do not weaken Stage-1 unit tests; no `_th121_reproducer.*` required).
     - *Gate:* public non-regression + unmodified Stage-1 self-test overlay zero-regression + monotonic public score (`stage2.score <= stage1.score` for `lower_is_better`, else `stage2.score >= stage1.score`).
2. **Evidence Separation:** Wave 18 `TH-121` v2 runs are tagged with `wave = "wave18-smoke"` / `"wave18-adaptive-gate"` under `theory_id = "TH-121"` (restarting at `testing` per the draft version rule while preserving `v0` and `v1` evidence).
