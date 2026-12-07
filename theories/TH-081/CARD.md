# TH-081: Reflexion: 2-Round Verbal Episodic Self-Reflection Memory

- **Theory ID:** `TH-081`
- **Status:** `inconclusive`
- **Reference Citation:** Shinn et al., "Reflexion: Language Agents with Verbal Reinforcement Learning" (NeurIPS 2023, arXiv:2303.11366)
- **Reference URL:** https://arxiv.org/abs/2303.11366
- **Relevant Benchmarks:** `fb-fastapi`, `fb-pytest`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `fb-fastapi`, `fb-pytest`, `scb-file_backup`

## Hypothesis

Reflexion: 2-Round Verbal Episodic Self-Reflection Memory (two_round_post_build theory evaluated in Wave 8).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `two_round_post_build`
- **Catalog Slug:** `th081-reflexion`
- **Separate Fix Pass:** `True`

**Summary:** 2 test-reflect-repair cycles maintaining a verbal episodic reflection memory diagnosing why prior mental models failed.

### Verify Prompt

```text
[TH-081 REFLEXION — ROUND 1: PROBE, REFLECT & REPAIR]
Execute Round 1 of Reflexion:
1. Write and run targeted specification probes against your current implementation covering core flows, edge cases, and error handling.
2. For every failure or subtle mismatch, write a structured verbal episodic reflection in `/tmp/emcp_th081_reflexion.md` explicitly diagnosing:
   - What went wrong,
   - WHY the prior mental model/assumption was wrong,
   - What concrete invariant rule to enforce going forward.
3. Apply Round 1 fixes guided by `/tmp/emcp_th081_reflexion.md` and re-verify (keep `/tmp/emcp_th081_reflexion.md` for Round 2).
```

### Fix Prompt

```text
[TH-081 REFLEXION — ROUND 2: CUMULATIVE REFLECTION, REPAIR & CLEANUP]
Execute Round 2 of Reflexion:
1. Read `/tmp/emcp_th081_reflexion.md` to review all Round 1 reflections and rules.
2. Run a second, deeper round of specification probes targeting remaining edge cases, boundary combinations, and failure modes.
3. Append any new reflections to `/tmp/emcp_th081_reflexion.md`, apply final fixes adhering to all cumulative rules, and re-verify zero regressions.
4. Remove temporary probe scripts and `/tmp/emcp_th081_reflexion.md` before finishing.
```
