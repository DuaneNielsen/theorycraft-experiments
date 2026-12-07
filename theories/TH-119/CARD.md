# TH-119: Stacked Champions: MapCoder Build + RepoAudit Review

- **Theory ID:** `TH-119`
- **Status:** `testing`
- **Reference Citation:** Composition of MapCoder (ACL 2024, arXiv:2405.11403) + RepoAudit (arXiv:2501.18160)
- **Reference URL:** https://arxiv.org/abs/2501.18160
- **Relevant Benchmarks:** `frontier-spec-ab`, `ircv3`, `lossy-dna`, `scb-dag_execution`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `frontier-spec-ab`, `ircv3`, `lossy-dna`, `scb-dag_execution`, `scb-file_backup`

## Hypothesis

Combining our #1 Q2 workflow builder (TH-065 MapCoder, 0.84x tokens) with our #1 Q3 code-review verifier (TH-106 RepoAudit, 2/2 SIGNIFICANT_GAIN) outperforms either alone and beats compute-matched BoN-2 (TH-116).

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
