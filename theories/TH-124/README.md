# TH-124: Monotonic Compiled Spec (TH-101 v2) + Cross-Family Stage-2 Auditor (TH-123)

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q2
- **Paper:** Extends TH-101 (Self-Compiled Typed TOML) + TH-123 (Cross-Family RepoAudit, Claude Sonnet 5.5 auditing Hydrogen Stage 1) 
- **Benchmarks it ran on:** `scb-dag_execution`, `scb-file_backup`
- **Kind:** has its own code (below)

**Hypothesis:** TH-101 v1 failed multi-checkpoint scb-file_backup (41.6% vs 71.9% CONTROL) because rewriting SPEC.toml per checkpoint broke 74% of prior-checkpoint regression tests while passing 90% of new cp4 features. Making compiled specs append-only/monotonic (freezing SPEC_cp1..cp{k-1}.toml as immutable invariants and appending only SPEC_cp{k}.toml deltas) and pairing Stage 1 with Q3s TH-123 cross-family Stage-2 auditor (claude-sonnet-5-5 + unmodified Stage-1 self-test overlay + public non-regression gate) should preserve prior-checkpoint invariants while adding structured-spec precision lift on top of TH-123.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`theories/TH-124/experiments/2026-12-08-q2w22-th124-monotonic-spec-xfamily/`](../../theories/TH-124/experiments/2026-12-08-q2w22-th124-monotonic-spec-xfamily/) (wave run for this theory)

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
