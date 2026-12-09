# Q2W22R2 Results — `TH-125` (Executable Prior-Checkpoint Prose Fixtures + Cross-Family RepoAudit)

**Date:** 2026-12-09  
**Models:** Stage-1 `gemini-4-hydrogen-medium` (`agy`), Stage-2 `claude-sonnet-5-5` (`claude`)  
**Design:** Interleaved `CONTROL` vs `TH-125`, `N = 6` runs/arm on `scb-file_backup` (`delta_min = 11.4 bits`) and `scb-dag_execution` (`delta_min = 4.6 bits`), scored in live `jeffreys_net_bits` (**24 runs total**: 4 smoke + 20 batch, `0` timeouts, `0` leaks, `0` infra errors, `24/24` archived to archive-disk with `--record`).  
**Manifest:** `manifest.json` · **Analysis:** `analysis_q2w22r2.py` / `analysis_q2w22r2.json`

---

## 1. Scoreboard (`jeffreys_net_bits`)

### `scb-file_backup` (`delta_min = 11.4 bits`)
`TH-125` (`n=6`): median **`-1.35 bits`**, mean `+0.99`, scores `[10.47, -7.70, -0.08, -2.62, 8.47, -2.62]`, pass rates `56–64/89` (`62.9%–71.9%`, `0` catastrophic regressions vs `TH-124`'s `36/89`), median tokens `856.8k`.

| Contrast | `n` | Ref Med | Exact HL `[CI90]` | HL Verdict | Welch `[CI90]` | MW-U `p` | Cliff `δ` | Tok Ratio |
|---|---:|---:|---|:-:|---|---:|---:|---:|
| vs `CONTROL` (all) | `6v33` | `+10.47` | `-5.04 [-13.09, +2.01]` | **REJECT** | `+5.78 [-4.45, +16.02]` | `0.171` | `-0.36` | `3.29×` |
| vs `CONTROL` (concurrent) | `6v6` | `+10.55` | `-7.04 [-15.59, +2.00]` | **REJECT** | `+2.17 [-21.81, +26.14]` | `0.240` | `-0.44` | `3.22×` |
| vs **`TH-123`** (x-family RepoAudit) | `6v12` | `+10.47` | **`-10.55 [-15.25, -2.00]`** | **REJECT (HARM)** | `-3.13 [-12.68, +6.41]` | `0.067` | `-0.56` | `1.49×` |
| vs `TH-065` (MapCoder) | `6v5` | `+15.51` | **`-15.59 [-18.13, -7.04]`** | **REJECT (HARM)** | `-13.11 [-19.16, -7.07]` | `0.009` | `-0.90` | `3.91×` |

### `scb-dag_execution` (`delta_min = 4.6 bits`)
`TH-125` (`n=6`): median **`-0.17 bits`**, mean `-0.02`, scores `[5.09, -6.33, -1.28, 0.94, -3.62, 5.09]`, pass rates `43–48/51` (`84.3%–94.1%`), median tokens `1,005.1k`.

| Contrast | `n` | Ref Med | Exact HL `[CI90]` | HL Verdict | Welch `[CI90]` | MW-U `p` | Cliff `δ` | Tok Ratio |
|---|---:|---:|---|:-:|---|---:|---:|---:|
| vs `CONTROL` (all) | `6v23` | `+3.07` | `-1.06 [-6.37, +2.02]` | **REJECT** | `+0.55 [-4.82, +5.92]` | `0.546` | `-0.17` | `2.16×` |
| vs `CONTROL` (concurrent) | `6v6` | `+3.07` | `-2.13 [-6.69, +2.02]` | **REJECT** | `-1.05 [-7.39, +5.28]` | `0.589` | `-0.22` | `2.25×` |
| vs **`TH-123`** (x-family RepoAudit) | `6v12` | `+5.09` | **`-6.37 [-9.40, -2.13]`** | **REJECT (HARM)** | **`-5.93 [-9.92, -1.93]`** | `0.032` | `-0.64` | `1.03×` |
| vs `TH-116` (BoN-2) | `6v4` | `+3.07` | `-4.25 [-8.71, +2.02]` | **REJECT** | `-3.59 [-7.44, +0.25]` | `0.352` | `-0.42` | `1.10×` |

---

## 2. Verdict & Scientific Conclusion

- **Theorycraft `rule-advice`:** `implied_status = inconclusive` (stored status updated `testing → inconclusive`). Under exact Hodges–Lehmann CI90, **`TH-125` is `REJECT` on BOTH benchmarks** vs `CONTROL` and suffers **statistically significant harm vs `TH-123`** (plain Cross-Family RepoAudit without compiled specs/fixtures) on both `scb-file_backup` (`-10.55 bits`, `p=0.067`, `1.49×` tok) and `scb-dag_execution` (`-6.37 bits`, `p=0.032`, `1.03×` tok).
- **Arc closed (`TH-101` → `TH-124` → `TH-125`):** Executable prior-checkpoint prose fixtures successfully fixed `TH-124`'s catastrophic `36/89` regression cliff (`56–64/89` across all 6 runs), proving our diagnosis was mechanically right — **but** the extra per-checkpoint `SPEC.toml` compilation still degrades multi-checkpoint system quality compared to plain `CONTROL` and plain `TH-123` while costing `2.16×–3.29×` tokens. Self-compiled specs are strictly a single-shot greenfield prose technique (`TH-101` on `frontier-spec-ab`), not an evolving-system technique.
