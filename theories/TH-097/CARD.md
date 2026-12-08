# TH-097: Hardened Clean-Slate + Public argmin

- **Theory ID:** `TH-097`
- **Status:** `confirmed`
- **Reference Citation:** Extends TH-090 / Laban et al. (arXiv:2505.06120) with public-only argmin fallback gate
- **Reference URL:** https://arxiv.org/abs/2505.06120
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fcs-189`, `fcs-207`, `lossy-dna`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers` (`SIGNIFICANT_GAIN`, `n=5`), `algotune-vanderpol` (`SIGNIFICANT_GAIN`, `n=5`), `fcs-207` (`SIGNIFICANT_GAIN`, `n=4`), `algotune-vertex-cover` (`2.2×` med, `δ=+0.50`, `n=4`), `lossy-dna` (`NOISE`, `n=4`), `fcs-189` (`NOISE`, `n=4`), `scb-file_backup` (`NOISE`, `n=4`)

## Distillation vs. Compute Boundary (updated Wave 18A)

- **Beats compute-matched baselines (`TH-120` `BoN-3`):** `algotune-burgers` (`371.2×` vs `274.7×` BoN-3, `δ=+1.00`, `p=0.0159`) and `algotune-vanderpol` (`4,454×` vs `2,821×` BoN-3 at `0.94×` tokens, `δ=+0.68`, `p=0.0952`).
- **Beats `CONTROL` but ties `TH-116` (`BoN-2`) — gain attributable to compute, not distillation:** `fcs-207` (`41.716` vs `40.760` CONTROL, `δ=+1.00`, `p=0.0159`, `R2` 4/4 wins at `3.24×` tok; ties `BoN-2` `41.859` med, `δ=-0.25`, `p=0.69`, with `BoN-2` at `0.87×` tokens) and `algotune-vertex-cover` (`1,181×` vs `529×` CONTROL; ties `BoN-2` `1,068×`, `δ=0.00`, with `BoN-2` at `0.62×` tokens).
- **`NOISE`:** `lossy-dna` (`1.4200` vs `1.4199` bpb), `fcs-189` (`53.7` vs `53.5` med, `2.41×` tok), `scb-file_backup` (`70.2%` vs `71.9%` med, `2.41×` tok), and **Neon (`gemini-4-neon-medium`) AlgoTune** (Wave 19, `900s` timeout): `algotune-burgers` (`364.8×` vs `367.6×` CONTROL, `δ=-0.25`, `NOISE`) and `algotune-vanderpol` (`n=3/4 ok` med `12,516×` vs `5,885×` CONTROL, `CI90=[-1,112, +14,634]`, `NOISE` — all 3 `ok` winners came from Round 1 rather than Round 2 distillation; `8/14` `TH-097` rounds hit `900s`; `TH-120` `BoN-3` was the sole `SIGNIFICANT_GAIN` on Neon vanderpol at `8,228×`).
- **Record:** `TH-097` beats compute-matched baselines (`TH-120` `BoN-3`) on Hydrogen `algotune-burgers` and `algotune-vanderpol`; on `fcs-207` and `algotune-vertex-cover`, it helps only as much as `BoN-2` does; on Neon (`gemini-4-neon-medium`), distillation lift did **not** replicate (`NOISE` on both `burgers` and `vanderpol`).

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
