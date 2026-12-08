# TH-106: RepoAudit: Demand-Driven Call-Graph Path Auditing

- **Theory ID:** `TH-106`
- **Status:** `confirmed`
- **Reference Citation:** Guo et al. (Purdue), "RepoAudit: An Autonomous LLM-Agent for Repository-Level Code Auditing" (arXiv:2501.18160)
- **Reference URL:** https://arxiv.org/abs/2501.18160
- **Relevant Benchmarks:** `fb-fastapi`, `fcs-189`, `frontier-spec-ab`, `ircv3`, `lossy-dna`, `promql`, `scb-dag_execution`, `scb-file_backup`, `smt-uflra`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fcs-189`, `frontier-spec-ab`, `ircv3`, `lossy-dna`, `promql`, `scb-dag_execution`, `scb-file_backup`, `smt-uflra`

## Hypothesis

Three-step autonomous repository audit without relying on pre-existing tests: Initiator identifies entry points/changed functions, Explorer traces inter-procedural caller/callee data flows with memory, and Validator checks path-condition satisfiability to eliminate infeasible bug reports before fixing.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
