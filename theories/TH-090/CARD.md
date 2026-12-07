# TH-090: Clean-Slate Distilled Restart

- **Theory ID:** `TH-090`
- **Status:** `retired`
- **Reference Citation:** Laban et al. (Microsoft/Salesforce), "LLMs Get Lost in Multi-Turn Conversation" (arXiv:2505.06120)
- **Reference URL:** https://arxiv.org/abs/2505.06120
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`

## Hypothesis

After an initial implementation pass, distill all hard-won algorithmic insights, failure modes, and invariants into a compact BRIEF.md, wipe the working code, and rebuild clean-slate from BRIEF.md. Hypothesis: escaping sunk-cost code structure unlocks 10x+ algorithmic leaps.

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `clean_slate_restart`
- **Catalog Slug:** `th090-clean-slate-restart`
- **Separate Fix Pass:** `True`

**Summary:** Distill a baseline run's discovered constraints, measured profile/score, and bottleneck into a concise BRIEF.md, then discard all intermediate turns and old draft code and rebuild from scratch in a fresh session.

### Verify Prompt

```text
[TH-090 STAGE 1 — DISTILL BASELINE INTO CLEAN BRIEF]
Inspect the existing baseline implementation and benchmark/profile it locally against the specification.
Write a concise, factual `BRIEF.md` (<= 80 lines) containing ONLY:
1. Non-negotiable spec/correctness constraints and edge cases discovered.
2. Summary of the baseline algorithm/architecture and its exact measured local score/runtime bottleneck.
3. 2-3 concrete architectural or algorithmic improvements that directly address the bottleneck.
Do NOT include dead-end guesses, raw error logs, or trial-and-error chatter.
```

### Fix Prompt

```text
[TH-090 STAGE 2 — CLEAN-SLATE REBUILD FROM DISTILLED BRIEF]
You are starting in a clean, empty workspace with the original specification plus `BRIEF.md` (distilled from an earlier baseline attempt).
Implement a clean, superior solution from scratch using the verified constraints and bottleneck analysis in `BRIEF.md`. Test correctness and verify performance against the baseline target before finishing.
```
