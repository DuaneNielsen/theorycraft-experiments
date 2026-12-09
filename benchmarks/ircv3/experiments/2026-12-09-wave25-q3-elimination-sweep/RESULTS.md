# Wave 25 Results — Q3 Elimination Sweep (`TH-057`, `TH-107`, `TH-108`, `TH-110`)

- **Wave IDs:** `wave25-smoke` (`10/10 ok`) + `wave25-q3-elim` (`49/50 ok`, `1` Stage-2 timeout on `run-001260-ircv3-th-057` at 615s) = **`59/60 ok`** (`0` harness errors, `0` excluded)
- **Benchmarks:** `frontier-spec-ab` (`v1`, 34 hidden tests, `delta_min = 8.4 bits` / `0.05` `s_test`) and `ircv3` (`v1`, 186 pinned tests, `delta_min = 2.9 bits` / `0.005` `pass_rate`)
- **Model:** `gemini-4-hydrogen-medium` (`agy` only, **`0` Claude tokens**)
- **Batch Token Spend:** `12,779,401` Antigravity tokens (`4.68M` `frontier-spec-ab` + `8.10M` `ircv3`; strictly under the `15M` budget cap)
- **Evidence:** All 60 raw run directories archived to `/data/archive/research-evidence/<benchmark>/<run_id>` with `--record`; smoke gates posted for all 8 `(benchmark, theory)` pairs across both `wave25-smoke` and `wave25-q3-elim`.
- **Theorycraft Updates:**
  - **`TH-057`:** Flipped **`inconclusive → rejected`** (status-change log citing all Wave 25 ok runs + interleaved controls; matches `rule-advice`).
  - **`TH-107`:** `log-a1d07af69a9b4721865923415cbe35aa`
  - **`TH-108`:** `log-7a84489c754146edaed2813fd86e35cf`
  - **`TH-110`:** `log-a2ff759f47134ae09df76a4ceeb3a2e5`
- **Analysis Script & Output:** [`analysis_w25_elim.py`](analysis_w25_elim.py), [`analysis_w25_elim.json`](analysis_w25_elim.json), [`ANALYSIS.md`](ANALYSIS.md)

## Headline Results

1. **4-for-4 `REJECT` on `frontier-spec-ab` (`N=6/6` interleaved, `delta_min = 8.4 bits`):**
   - `TH-057` (MutGen): `-0.08 bits` (`CI90 [-5.60, +5.45]`, `g = -0.014`, `2.09×` tok) → **`REJECT`**
   - `TH-107` (SWE-Review): **`-4.17 bits` (`CI90 [-6.81, -1.53]`, `g = -1.566`, `2.58×` tok)** → **`REJECT` (strictly negative 90% CI)**
   - `TH-108` (Counterfactual Proof-of-Bug): `-0.44 bits` (`CI90 [-5.20, +4.31]`, `g = -0.093`, `2.09×` tok) → **`REJECT`**
   - `TH-110` (Agentic Symbolic Execution): `-3.74 bits` (`CI90 [-12.02, +4.54]`, `g = -0.468`, `2.00×` tok) → **`REJECT`**
2. **`ircv3` (`N=10/16`, `delta_min = 2.9 bits`):** All 4 arms resolved to **`INCONCLUSIVE`** (`TH-057 +0.62 bits`, `TH-107 +0.53 bits`, `TH-108 +2.10 bits`, `TH-110 +4.16 bits`), with **0/4 beating `TH-116` `BoN-2`** despite spending `2.0×–2.6×` control tokens.
3. **Theory Elimination Outcome:**
   - **`TH-057` (Meta ACH / MutGen):** **ELIMINATED (`rejected`)** — pooled DL across `k=3` powered cells (`frontier-spec-ab`, `ircv3`, `scb-file_backup`) is `g = +0.110` (`CI90 [-0.339, +0.558]`, **`pooled.verdict = REJECT`**).
   - **`TH-107` (SWE-Review):** Strongly negative (`g = -1.566` on `frontier-spec-ab`, pooled `g = -0.650`, `k=2`); one more powered `REJECT` cell (e.g. `scb-file_backup`) will eliminate it under the 2-cell rule.
   - **`TH-108` & `TH-110`:** Zero `ACCEPT` cells across 2–4 benchmarks, 0/4 vs `TH-116` `BoN-2`; kept at `inconclusive` pending a 2nd decisive `REJECT` cell.
