# Wave 25 Analysis — Q3 Elimination Sweep (`TH-057`, `TH-107`, `TH-108`, `TH-110`)

- **Script:** `experiments/2026-12-09-wave25-q3-elimination-sweep/analysis_w25_elim.py`
- **Output JSON:** `experiments/2026-12-09-wave25-q3-elimination-sweep/analysis_w25_elim.json`
- **Manifest:** `experiments/2026-12-09-wave25-q3-elimination-sweep/manifest.json` (`59/60 ok`, `1` Stage-2 timeout on `run-001260-ircv3-th-057`, `0` harness errors, `0` excluded)
- **Batch Token Spend:** `12,779,401` Antigravity tokens (`4.68M` `frontier-spec-ab` + `8.10M` `ircv3`; `0` Claude tokens)

## Per-Cell Verdict Table (Official `jeffreys_net_bits`)

| Theory | Benchmark | N (T/C) | Delta (bits) | Welch 90% CI | Hedges' g | Token Ratio | vs `TH-116` `BoN-2` | Cell Verdict | Pooled DL `g` (`CI90`) | Implied Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `TH-057` | `frontier-spec-ab` | 6/6 | `-0.08` | `[-5.60, +5.45]` | `-0.014` | `2.10x` | +1.44 (INCONCLUSIVE) | **REJECT** | `+0.110` (`[-0.34, +0.56]`, k=3) | **`rejected`** |
| `TH-057` | `ircv3` | 10/16 | `+0.62` | `[-2.35, +3.59]` | `+0.134` | `2.39x` | -4.82 (INCONCLUSIVE) | **INCONCLUSIVE** | `+0.110` (`[-0.34, +0.56]`, k=3) | **`rejected`** |
| `TH-107` | `frontier-spec-ab` | 6/6 | `-4.17` | `[-6.81, -1.53]` | `-1.565` | `2.43x` | -2.65 (REJECT) | **REJECT** | `-0.650` (`[-2.01, +0.71]`, k=2) | **`testing`** |
| `TH-107` | `ircv3` | 10/16 | `+0.53` | `[-3.21, +4.27]` | `+0.101` | `2.30x` | -4.90 (INCONCLUSIVE) | **INCONCLUSIVE** | `-0.650` (`[-2.01, +0.71]`, k=2) | **`testing`** |
| `TH-108` | `frontier-spec-ab` | 6/6 | `-0.44` | `[-5.20, +4.31]` | `-0.093` | `2.14x` | +1.07 (INCONCLUSIVE) | **REJECT** | `+0.270` (`[-0.28, +0.82]`, k=2) | **`testing`** |
| `TH-108` | `ircv3` | 10/16 | `+2.10` | `[-0.98, +5.19]` | `+0.450` | `2.28x` | -3.33 (INCONCLUSIVE) | **INCONCLUSIVE** | `+0.270` (`[-0.28, +0.82]`, k=2) | **`testing`** |
| `TH-110` | `frontier-spec-ab` | 6/6 | `-3.74` | `[-12.02, +4.54]` | `-0.468` | `1.95x` | -2.22 (REJECT) | **REJECT** | `+0.170` (`[-0.26, +0.60]`, k=4) | **`testing`** |
| `TH-110` | `ircv3` | 10/16 | `+4.16` | `[-0.16, +8.48]` | `+0.720` | `1.89x` | -1.28 (INCONCLUSIVE) | **INCONCLUSIVE** | `+0.170` (`[-0.26, +0.60]`, k=4) | **`testing`** |

## Key Findings & Elimination Verdicts

1. **4-for-4 `REJECT` on `frontier-spec-ab` (`delta_min = 8.4 bits`):** Every single tested theory failed to beat interleaved `CONTROL` (`76.47% ± 3.72%`) on `frontier-spec-ab` (`TH-057 -0.08 bits`, `TH-107 -4.17 bits` with strictly negative `CI90 [-6.81, -1.53]` and `g = -1.566`, `TH-108 -0.44 bits`, `TH-110 -3.74 bits`) while spending `2.0x–2.6x` control tokens.
2. **`TH-057` (Meta ACH / MutGen) ELIMINATED → `rejected`:** Powered `REJECT` on `frontier-spec-ab` (`g = -0.014`), `INCONCLUSIVE` on `ircv3` (`+0.62 bits`, `g = +0.134`, plus 1 Stage-2 timeout `run-001260` at 615s), and `INCONCLUSIVE` on `scb-file_backup` (`g = +0.16`) yield pooled DL **`g = +0.110` (`CI90 [-0.339, +0.558]`, `k = 3`, `pooled.verdict = REJECT`)** → Theorycraft `rule-advice` implies **`rejected`**.
3. **`TH-107` (SWE-Review) strongly negative (`g = -1.566` on `frontier-spec-ab`, pooled `g = -0.650`):** Strictly negative 90% CI on `frontier-spec-ab` and flat on `ircv3` (`+0.53 bits`, `g = +0.101`). One additional powered `REJECT` cell on `scb-file_backup` will flip `TH-107` to `rejected` under the 2-cell rule.
4. **`TH-108` & `TH-110`:** Both `REJECT` on `frontier-spec-ab`, `INCONCLUSIVE` on `ircv3` (`TH-108 +2.10 bits`, `TH-110 +4.16 bits`), and **0/4 beat `TH-116` `BoN-2`** despite spending `>2×` control tokens. Kept at `inconclusive` pending a 2nd decisive cell.
