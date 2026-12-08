# TH-097: Hardened Clean-Slate + Public argmin

- **Theory ID:** `TH-097`
- **Status:** `confirmed`
- **Reference Citation:** Extends TH-090 / Laban et al. (arXiv:2505.06120) with public-only argmin fallback gate
- **Reference URL:** https://arxiv.org/abs/2505.06120
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fcs-189`, `fcs-207`, `lossy-dna`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers` (`SIGNIFICANT_GAIN`, `n=5`), `algotune-vanderpol` (`SIGNIFICANT_GAIN`, `n=5`), `algotune-vertex-cover` (`SIGNIFICANT_GAIN` vs CONTROL at `n=8`, `p=0.0379`; ties `BoN-2`, `p=0.72`), `fcs-207` (`SIGNIFICANT_GAIN` vs CONTROL at `n=4`, `p=0.0159`; ties `BoN-2`, `p=0.69`), `lossy-dna` (`NOISE`, `n=4`), `fcs-189` (`NOISE`, `n=4`), `scb-file_backup` (`NOISE`, `n=4`)

## Distillation vs. Compute Boundary (updated Wave 20 & Wave 21)

- **Beats compute-matched baselines (`TH-120` `BoN-3`):** Hydrogen `algotune-burgers` (`371.2×` vs `274.7×` BoN-3, `δ=+1.00`, `p=0.0159`) and Hydrogen `algotune-vanderpol` (`4,454×` vs `2,821×` BoN-3 at `0.94×` tokens, `δ=+0.68`, `p=0.0952`).
- **Beats `CONTROL` (`SIGNIFICANT_GAIN`) but ties `TH-116` (`BoN-2`) — gain attributable to compute, not distillation:** `algotune-vertex-cover` (`N=8` Wave 21: `1,224×` vs `586×` CONTROL, `CI90=[+99.7, +801.2]`, `δ=+0.62`, `p=0.0379`; ties `BoN-2` `1,068×`, `δ=+0.12`, `p=0.72`, with `BoN-2` at `0.70×` of `TH-097` tokens) and `fcs-207` (`41.716` vs `40.760` CONTROL, `δ=+1.00`, `p=0.0159`, `R2` 4/4 wins at `3.24×` tok; ties `BoN-2` `41.859` med, `δ=-0.25`, `p=0.69`, with `BoN-2` at `0.87×` tokens).
- **Cross-model Neon (`gemini-4-neon-medium`, Wave 20 at `1800s` timeout, clearing Wave 19's `900s` timeout confound):**
  - **`algotune-vanderpol` (`0/8` timeouts, `4/4` R2 public wins, `3/4 ok` — `s4` failed `4/5` held-out after `19,389×` pub):** `15,400×` med (`[10,086, 15,400, 25,594]`, `544k` tok) vs `TH-120` `BoN-3` `7,525×` (`[5,707, 5,927, 9,123, 9,411]`, `670k` tok) and `CONTROL` `5,307×` (`3/4 ok`). Zero overlap above `TH-120` (`+7,875×` med, `2.05×` faster, `δ=+1.000`, exact MW-U `p=0.0571` at `0.81×` of `TH-120` tokens) — **`PROMISING / UNDERPOWERED` at `n=3 vs 4`** (Welch `CI90=[-3,606, +22,576]`).
  - **`algotune-burgers` (`4/4 ok`, `1/8` R2 timeout, `2/4` R2 wins):** `368.7×` med vs `CONTROL` `343.2×` (`δ=+0.250`, `p=0.6857`) and `TH-120` `416.1×` (`δ=-0.625`, `p=0.2000`) — **`NOISE`** (Neon single-shot `CONTROL` already reaches the Cython PDE ceiling that Hydrogen needed `TH-097` to reach).
- **`NOISE`:** `lossy-dna` (`1.4200` vs `1.4199` bpb), `fcs-189` (`53.7` vs `53.5` med, `2.41×` tok), `scb-file_backup` (`70.2%` vs `71.9%` med, `2.41×` tok), Neon `algotune-burgers`.
- **Record:** `TH-097` distillation adds real lift beyond compute-matched `BoN-3` when substantial algorithmic headroom remains (Hydrogen `burgers` & `vanderpol`; Neon `vanderpol` zero-overlap `+7,875×` at `0.81×` tokens, `p=0.0571`, `n=3v4`), ties `BoN-2` on `fcs-207` and `algotune-vertex-cover`, and collapses to `NOISE` once the base model already saturates the optimization ceiling (Neon `burgers`).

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
