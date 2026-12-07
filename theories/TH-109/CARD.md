# TH-109: Adversarial Prosecutor / Defense + Semi-Formal Path Certificates

- **Theory ID:** `TH-109`
- **Status:** `inconclusive`
- **Reference Citation:** Adversarial Review & Semi-Formal Code Reasoning / SecPRBench (2026)
- **Relevant Benchmarks:** `frontier-spec-ab`, `ircv3`, `promql`
- **Benchmarks Tested (Theorycraft):** `ircv3`

## Hypothesis

Decouple review into a Prosecutor agent (proposes a step-by-step semi-formal execution trace proving a spec violation) and a Defense agent (attempts to refute reachability or prove spec compliance). Only defects surviving adversarial refutation are patched.

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
