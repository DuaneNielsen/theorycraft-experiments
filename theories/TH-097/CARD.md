# TH-097: Hardened Clean-Slate + Public argmin

- **Theory ID:** `TH-097`
- **Status:** `confirmed`
- **Reference Citation:** Extends TH-090 / Laban et al. (arXiv:2505.06120) with public-only argmin fallback gate
- **Reference URL:** https://arxiv.org/abs/2505.06120
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fcs-189`, `fcs-207`, `lossy-dna`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers` (`SIGNIFICANT_GAIN`, `n=5`), `algotune-vanderpol` (`SIGNIFICANT_GAIN`, `n=5`), `algotune-vertex-cover` (`2.2×` med, `δ=+0.50`, `n=4`), `lossy-dna` (`NOISE`, `n=4`), `fcs-189` (`NOISE`, `n=4`), `scb-file_backup` (`NOISE`, `n=4`)

## Transfer Boundary (as of Wave 17)

- **Wins:** AlgoTune ×3 (`algotune-burgers` `371.2×` vs `276.7×`, `algotune-vanderpol` `4,454×` vs `2,071×`, `algotune-vertex-cover` `1,181×` vs `529×`), outperforming compute-matched `TH-120` (`BoN-3`) on both `burgers` (`δ=+1.00`, `p=0.0159`) and `vanderpol` (`δ=+0.68`, `p=0.0952` at `0.94×` tokens).
- **`NOISE`:** `lossy-dna` (`1.4200` vs `1.4199` bpb), `fcs-189` (`53.7` vs `53.5` med, `2.41×` tok), `scb-file_backup` (`70.2%` vs `71.9%` med, `2.41×` tok).
- **Working hypothesis:** `TH-097` helps on continuous optimization with a clean public scoring signal, not on conformance. Wave 18A tests transfer to `fcs-207` (`CV=0.81%`).

## Hypothesis

_Not specified._

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `clean_slate_restart`
- **Catalog Slug:** `th097-clean-slate-argmin`
- **Separate Fix Pass:** `True`

**Summary:** Distill baseline into <=60-line BRIEF.md with per-component cost breakdown, rebuild from scratch in an empty workspace, and apply deterministic argmin(baseline, rebuild) strictly on public/ to eliminate rebuild timeout/validity regressions.

### Verify Prompt

```text
[TH-097 STAGE 1 — DISTILL BASELINE INTO CLEAN BRIEF]
Profile the existing baseline implementation on the public dataset/tests.
Write a factual `BRIEF.md` (<= 60 lines) containing ONLY:
1. Exact correctness/constraint contract and edge cases.
2. Baseline algorithm summary + measured per-component/per-file public score breakdown.
3. Top 2-3 high-leverage architectural or algorithmic bottlenecks to beat the baseline.
Do NOT modify the baseline or include dead-end chatter.
```

### Fix Prompt

```text
[TH-097 STAGE 2 — CLEAN-SLATE REBUILD FROM DISTILLED BRIEF]
You are starting in a clean empty workspace with the specification and `BRIEF.md`.
Implement a clean, superior solution from scratch addressing the bottlenecks in `BRIEF.md`.
Verify 100% constraint compliance and beat the baseline on the public verifier before finishing.
```
