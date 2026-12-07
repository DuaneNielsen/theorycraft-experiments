# TH-107: SWE-Review: Closed-Loop Repo-Exploring PR Review

- **Theory ID:** `TH-107`
- **Status:** `inconclusive`
- **Reference Citation:** Wang et al., "SWE-Review: Closing the Loop on Issue Resolution with Agentic Code Review" (arXiv:2607.06065)
- **Reference URL:** https://arxiv.org/abs/2607.06065
- **Relevant Benchmarks:** `frontier-spec-ab`, `ircv3`, `promql`
- **Benchmarks Tested (Theorycraft):** `ircv3`

## Hypothesis

Replace static diff review with an active repo-exploring reviewer agent in a generate -> review -> revise loop that inspects callers, callees, and spec invariants across files before issuing structured revision tickets.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
