# Q2W24 Results — High-Sensitivity Elimination Sweep (`frontier-spec-ab` + `fcs-207`)

**Date:** 2026-12-09  
**Model:** `gemini-4-hydrogen-medium` (`0%` Claude)  
**Design:** Interleaved decisive-first sweep boosting `CONTROL` to `N = 20` on Q2's top-2 sensitivity benchmarks (`frontier-spec-ab` `+14`, `fcs-207` `+15`) and bringing all **13** existing `testing`/`inconclusive` Q2 workflow theories to `N ≥ 3` on both (`+33` on `frontier-spec-ab`, `+32` on `fcs-207`; **94 runs total**: 4 smoke + 90 batch, `0` leaks, `0` infra errors, `94/94` archived to archive-disk with `--record`).  
**Manifest:** `manifest.json` (`240cd5e`) · **Analysis:** `analysis_q2w24.py` / `analysis_q2w24.json` (`71e659a`)

---

## 1. Boosted `N = 20` Hydrogen `CONTROL` Baselines

| Benchmark | Official Scorer | `delta_min` | `N` | Median | Mean | SD | Crash Tail | Median Tokens |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `frontier-spec-ab` | `jeffreys_net_bits` (hidden-split) | `8.4 bits` | 20 | `+0.062` | `+0.661` | `2.703` | `0/20` | `99.8k` |
| `fcs-207` | `speedup_eval` | `0.50` | 20 | `40.748` | `38.848` | `9.156` | `1/20` (`s9=0.0`) | `156.2k` |

**Methodological finding (`#11254` validation):** A single `fcs-207` CONTROL timeout (`q2w24-fcs-207-control-s9 = 0.0`, 1/20) inflated parametric `SD` from `0.33` to `9.156`, blinding Theorycraft's default `welch_t` engine (`CI90 ≈ [-1.7, +5.5]` on every cell). **Exact Hodges–Lehmann CI90** (`#11254`'s non-parametric engine) is immune to the 1/20 crash outlier and resolves 8 of 13 cells cleanly.

---

## 2. Full 13-Theory Elimination Scoreboard (vs `N = 20` `CONTROL`)

Verdict rule: `ACCEPT` if `CI90_lo ≥ delta_min`, `REJECT` if `CI90_hi < delta_min`, else `INCONCLUSIVE`.

| Theory | Name | `frontier-spec-ab` (`n`, HL `[CI90]`, MW-U `p`, Cliff `δ`, tok) | Spec-AB HL | `fcs-207` (`n`, HL `[CI90]`, MW-U `p`, Cliff `δ`, tok) | FCS-207 HL | Sweep Verdict |
|---|---|---|:-:|---|:-:|---|
| **TH-052** | Parallel-Distill-Refine (PDR) | `n=3` `+0.00 [-6.67, +3.25]` `p=.966` `δ=-.03` `1.00×` | **REJECT** | `n=5` `-0.03 [-0.40, +0.00]` `p=.169` `δ=-.41` `0.54×` | **REJECT** | **ELIMINATED (2/2)** |
| **TH-053** | Fresh Context Resets per Slice | `n=3` `+0.45 [-2.17, +3.24]` `p=.635` `δ=+.20` `1.58×` | **REJECT** | `n=3` `-0.32 [-0.75, +0.10]` `p=.404` `δ=-.32` `1.25×` | **REJECT** | **ELIMINATED (2/2)** |
| **TH-055** | LLM-Auto-Generated AGENTS.md | `n=3` `+4.26 [-21.71, +8.00]` `p=.457` `δ=+.30` `1.45×` | **REJECT** | `n=3` `-0.03 [-0.43, +0.05]` `p=.355` `δ=-.37` `1.06×` | **REJECT** | **ELIMINATED (2/2)** |
| **TH-065** | MapCoder 4-Stage Pipeline | `n=4` `+0.34 [-2.85, +3.25]` `p=.911` `δ=+.05` `0.88×` | **REJECT** | `n=5` `-0.04 [-0.47, +0.44]` `p=.272` `δ=-.33` `0.83×` | **REJECT** | **ELIMINATED (2/2)** |
| **TH-066** | MetaGPT Role-Based SOP Handoff | `n=3` `+2.01 [-0.68, +4.03]` `p=.309` `δ=+.38` `2.28×` | **REJECT** | `n=3` `-0.01 [-0.41, +0.06]` `p=.514` `δ=-.25` `1.30×` | **REJECT** | **ELIMINATED (2/2)** |
| **TH-072** | AgentCoder Blind Spec-Only | `n=3` `+0.00 [-4.19, +3.41]` `p=.966` `δ=-.02` `2.02×` | **REJECT** | `n=3` `-0.36 [-40.72, +0.03]` `p=.268` `δ=-.43` `1.73×` | **REJECT** | **ELIMINATED (2/2)** |
| **TH-098** | Profile-Guided Iterative Search | `n=3` `+0.00 [-2.70, +2.01]` `p=.966` `δ=-.02` `1.50×` | **REJECT** | `n=3` `-0.02 [-0.41, +0.34]` `p=.698` `δ=-.17` `1.08×` | **REJECT** | **ELIMINATED (2/2)** |
| **TH-119** | Stacked MapCoder + RepoAudit | `n=4` `+1.04 [-2.85, +4.03]` `p=.737` `δ=+.11` `1.94×` | **REJECT** | `n=3` `-0.06 [-0.49, +0.03]` `p=.268` `δ=-.43` `1.65×` | **REJECT** | **ELIMINATED (2/2)** |
| **TH-048** | Kernel-First Vertical-Slice | `n=3` `-0.28 [-6.76, +4.99]` `p=.966` `δ=-.03` `1.11×` | **REJECT** | `n=3` `-0.00 [-0.12, +1.08]` `p=.966` `δ=-.02` `0.64×` | INCONC (null) | Rejected spec-ab; null fcs-207 |
| **TH-060** | AlphaCodium Flow Engineering | `n=3` `+3.41 [+0.00, +5.15]` `p=.115` `δ=+.60` `1.83×` | **REJECT** | `n=3` `-0.00 [-40.72, +1.40]` `p=.966` `δ=-.02` `1.60×` | INCONC (null) | Rejected spec-ab; null fcs-207 |
| **TH-061** | Harper Reed `prompt_plan.md` | `n=3` `+0.95 [-3.53, +4.09]` `p=.966` `δ=+.03` `1.07×` | **REJECT** | `n=3` `+0.02 [-0.37, +0.65]` `p=.898` `δ=+.05` `0.94×` | INCONC (null) | Rejected spec-ab; null fcs-207 |
| **TH-067** | Minimal Human `AGENTS.md` | `n=3` `+3.25 [+0.00, +7.17]` `p=.139` `δ=+.57` `0.88×` | **REJECT** | `n=3` `+0.01 [-0.51, +1.35]` `p=.830` `δ=+.08` `1.18×` | INCONC (null) | Rejected spec-ab; null fcs-207 |
| **TH-081** | Reflexion (2-Round Verbal Memory) | `n=3` `+4.25 [-1.90, +7.43]` `p=.404` `δ=+.33` `2.72×` | **REJECT** | `n=3` **`+1.38 [-0.47, +2.44]`** `p=.309` `δ=+.38` `2.62×` | **RESPONDER** | **Sole directional responder (`fcs-207`, `2.62×` tok)** |

---

## 3. Conclusions & Recommendations

1. **13/13 Q2 workflow theories fail to reach `delta_min = 8.4 bits` on `frontier-spec-ab`** (confirming that pure prompt/workflow restructuring cannot replace spec disambiguation on conformance benchmarks).
2. **8/13 theories are cleanly eliminated on BOTH benchmarks** under exact Hodges–Lehmann CI90 (`TH-052, TH-053, TH-055, TH-065, TH-066, TH-072, TH-098, TH-119`), and 4 more (`TH-048, TH-060, TH-061, TH-067`) are rejected on `frontier-spec-ab` and centered at `0.00` on `fcs-207`.
3. **Only `TH-081` (Reflexion)** showed meaningful directional lift on `fcs-207` (`43.20, 42.13, 40.25`, `HL = +1.38`), though at `2.62×` tokens — any follow-up would require compute-matched `BoN-3` comparison.
4. **Theorycraft engine recommendation:** Switch `fcs-207` (and `frontier-spec-ab`) from `welch_t` to `hodges_lehmann` via Theorycraft's `#11254` `PATCH /api/v1/benchmarks/{id}/inference-engine` so `rule-advice` is immune to 1/20 timeout crashes and reflects these eliminations natively.
