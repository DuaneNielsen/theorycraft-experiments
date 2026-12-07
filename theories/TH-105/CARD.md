# TH-105: BitsAI-CR: Two-Stage RuleChecker + Precision ReviewFilter

- **Theory ID:** `TH-105`
- **Status:** `inconclusive`
- **Reference Citation:** Sun et al. (ByteDance), "BitsAI-CR: Automated Code Review via LLM in Practice" (FSE 2025, arXiv:2501.15134)
- **Reference URL:** https://arxiv.org/abs/2501.15134
- **Relevant Benchmarks:** `fb-fastapi`, `frontier-spec-ab`, `ircv3`, `promql`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `ircv3`, `scb-file_backup`

## Hypothesis

Two-stage automated code review: Stage 1 scans code hunks against a compact taxonomy of atomic defect rules (correctness, edge cases, contract invariants); Stage 2 runs a separate conclusion-first ReviewFilter that suppresses any finding without a concrete failure path, eliminating reviewer overcorrection.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
