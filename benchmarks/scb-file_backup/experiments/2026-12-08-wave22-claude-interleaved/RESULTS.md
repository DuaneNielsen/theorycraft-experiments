# Wave 22 (`Q3W22`) Results — Interleaved-Control Claude Sonnet 5.5 Re-Test of `TH-106` & `TH-116`

**Date:** 2026-12-08 / 2026-12-09  
**Initiative:** `Q3-VERIFY-DEBUG` (`research/Q3W22-WAVE`)  
**Resolves Backlog Nodes:** `Q3-BACKLOG-W17-CLAUDE-TH106`, `Q3-BACKLOG-W17-CLAUDE-TH116` (interleaved-control rule, README item 5)  
**Model & Host:** `claude` / `claude-sonnet-5-5` on `ledger-host` (`36/36 ok`, `0` timeouts, `0` errors; `6` clean smoke + `30` batch runs, all archived to `/data/archive/research-evidence/` with `--record`, `tags.question = "Q3"`, and validity gates posted to Theorycraft)  
**Analysis script:** [`analysis_w22.py`](analysis_w22.py) → [`analysis_w22_summary.json`](analysis_w22_summary.json)

---

## Executive Summary

Wave 22 re-tested **RepoAudit (`TH-106`)** and compute-matched **Best-of-2 (`TH-116`)** against **freshly interleaved `CONTROL`** runs in the same launch on **Claude Sonnet 5.5** (`N=6` per cell across `scb-file_backup` and `frontier-spec-ab`, `36/36 ok`).

- **Interleaved Controls Eliminated Apparent Wave 17 Lift on `frontier-spec-ab`:**
  - Interleaved `CONTROL` scored `74.51% ± 1.52%` (`[73.53% × 4, 76.47% × 2]`), `+2.45pp` higher than the older Wave 17 reused Claude control (`72.06%`).
  - Against interleaved `CONTROL`, **`TH-106`** (`med 76.47%`, `mean 74.02% ± 5.39%`, `-0.49pp`, `CI90 [-4.97, +3.99]pp`, `g = -0.11`, `1.96×` tokens) and **`TH-116`** (`med 73.53%`, `mean 74.51% ± 3.04%`, `+0.00pp`, `CI90 [-2.61, +2.61]pp`, `g = 0.00`, `1.61×` tokens) both resolve to **`REJECT`** vs `delta_min = 5.0pp` (`pass_rate`) AND **`REJECT`** on Theorycraft's official `jeffreys_net_bits` scorer (`dmin = 8.4 bits`: `TH-106 +1.23 bits [-1.99, +4.45]`, `TH-116 +0.67 bits [-1.71, +3.06]`).
- **`scb-file_backup` (`claude-sonnet-5-5`) is Saturated in Bits (`11.4 bits`) with Divergent Tail Behavior:**
  - `CONTROL` scored `med 71.91%`, `mean 69.66% ± 6.07%` (`1` crash outlier at `57.30%`).
  - `TH-106` scored `med 71.35%`, `mean 67.42% ± 7.45%` (`2` outliers at `57.30%` and `58.43%`, `-2.25pp`, `g = -0.31`, `1.41×` tok) → **`INCONCLUSIVE`** (`pass_rate`) / `REJECT (saturated)` (`jeffreys_net_bits`, excluded from reject count).
  - `TH-116` (`BoN-2`) eliminated the `57%` crash tail completely (`[70.79%, 71.91% × 3, 73.03% × 2]`, `mean 72.10% ± 0.84%`, `+2.43pp`, `g = +0.52`, `2.15×` tok; **86% SD reduction**) → **`INCONCLUSIVE`** (`saturated`).
- **Wave 22 DL Random-Effects Pooled Hedges' `g` (`pass_rate`, `k=2`):**
  - `TH-106` vs `CONTROL`: **`g = -0.2092 [-0.8312, +0.4127]`** (`tau2 = 0.0`).
  - `TH-116` vs `CONTROL`: **`g = +0.2549 [-0.3701, +0.8798]`** (`tau2 = 0.0`).
- **Mechanistic Synthesis for Q3:** Same-model post-build auditing (`TH-106`) shows **strong model-family asymmetry**: it delivers substantial gains on **Gemini** (`lossy-dna` `ACCEPT` on both Hydrogen & Neon, `smt-uflra` `100%` completion + `+6.17pp` over `BoN-2`, `scb-file_backup`, `ircv3`), but **does NOT transfer positively as a same-model auditor on Claude Sonnet 5.5** (`g = -0.21`), where single-pass `CONTROL` is already tight on `frontier-spec-ab` (`SD 1.52%`) and `BoN-2` (`TH-116`) is the cleaner variance-reducer on `scb-file_backup`. Meanwhile, **cross-family auditing (`TH-123`: Claude Sonnet 5.5 auditing Gemini Stage 1)** remains Q3's strongest safety-preserving auditor.

---

## Interleaved Cell Summaries (`N=6` per Cell, `36/36 ok`)

| Benchmark | Arm | Median | Mean ± SD | All 6 Scores (`pass_rate`) | Mean Tokens | Ratio |
| --- | --- | --- | --- | --- | --- | --- |
| `scb-file_backup` | `CONTROL` | `71.91%` | `69.66% ± 6.07%` | `[57.30, 71.91, 71.91, 71.91, 71.91, 73.03]` | `809.2k` | `1.00×` |
| `scb-file_backup` | `TH-106` | `71.35%` | `67.42% ± 7.45%` | `[57.30, 58.43, 70.79, 71.91, 73.03, 73.03]` | `1,142.8k` | `1.41×` |
| `scb-file_backup` | `TH-116` | `71.91%` | **`72.10% ± 0.84%`** | `[70.79, 71.91, 71.91, 71.91, 73.03, 73.03]` | `1,743.1k` | `2.15×` |
| `frontier-spec-ab` | `CONTROL` | `73.53%` | `74.51% ± 1.52%` | `[73.53, 73.53, 73.53, 73.53, 76.47, 76.47]` | `275.8k` | `1.00×` |
| `frontier-spec-ab` | `TH-106` | **`76.47%`** | `74.02% ± 5.39%` | `[64.71, 70.59, 76.47, 76.47, 76.47, 79.41]` | `539.5k` | `1.96×` |
| `frontier-spec-ab` | `TH-116` | `73.53%` | `74.51% ± 3.04%` | `[70.59, 73.53, 73.53, 73.53, 76.47, 79.41]` | `442.7k` | `1.61×` |

---

## Pairwise Verdicts (`pass_rate` & Official Theorycraft `jeffreys_net_bits`)

| Benchmark | Comparison | `Δ Mean` (`pass_rate`) | Welch `CI90` (`pass_rate`) | Hedges' `g` | Exact `MW-U p` | Cliff's `δ` | `pass_rate` Verdict | Theorycraft `jeffreys_net_bits` (`N=10` vs `12`/`26`) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `scb-file_backup` | `TH-106` vs `CONTROL` | `-2.25pp` | `[-9.39, +4.90]pp` | `-0.31` | `0.5108` | `-0.25` | `INCONCLUSIVE` | `REJECT` (`-1.27 bits`, **saturated**) |
| `scb-file_backup` | `TH-116` vs `CONTROL` | `+2.43pp` | `[-2.57, +7.44]pp` | `+0.52` | `0.7359` | `-0.14` | `INCONCLUSIVE` | `INCONCLUSIVE` (`+4.56 bits`, **saturated**) |
| `scb-file_backup` | `TH-106` vs `TH-116` | `-4.68pp` | `[-10.82, +1.46]pp` | `-0.81` | `0.4545` | `-0.28` | `REJECT` | — |
| `frontier-spec-ab` | `TH-106` vs `CONTROL` | `-0.49pp` | `[-4.97, +3.99]pp` | `-0.11` | `0.5996` | `+0.17` | `REJECT` | `REJECT` (`+1.23 bits`, `CI90 [-1.99, +4.45]`, `p=0.4232`) |
| `frontier-spec-ab` | `TH-116` vs `CONTROL` | `+0.00pp` | `[-2.61, +2.61]pp` | `+0.00` | `1.0000` | `-0.06` | `REJECT` | `REJECT` (`+0.67 bits`, `CI90 [-1.71, +3.06]`, `p=0.8071`) |
| `frontier-spec-ab` | `TH-106` vs `TH-116` | `-0.49pp` | `[-5.20, +4.22]pp` | `-0.10` | `0.8615` | `+0.08` | `REJECT` | — |

All 36 runs (`6` smoke + `30` batch) are recorded in [`manifest.json`](manifest.json) and archived under `/data/archive/research-evidence/{scb-file_backup,frontier-spec-ab}/<run-id>/` with `evidence_path` linked in Theorycraft.
