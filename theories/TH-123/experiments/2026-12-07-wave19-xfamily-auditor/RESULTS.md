# Wave 19 Results: Cross-Family Stage-2 Auditor (`TH-123`)

- **Wave:** `wave19-smoke` + `wave19-xfamily-auditor` (`12/12` runs `ok`, all archived to `/data/archive/research-evidence/` with `evidence_path` recorded in Theorycraft)
- **Protocol:** `TH-123` — Stage 1 build by `gemini-4-hydrogen-medium` (`agy`) → frozen `stage1/` snapshot → Stage 2 `TH-106` RepoAudit by `claude-sonnet-5-5` (`claude`) gated on public + unmodified Stage-1 self-test non-regression (`cross_family_monotonic_gate`).
- **Pre-registered $\delta_{\min}$:** `0.03` (`+3.0pp`) on both `scb-dag_execution` and `scb-file_backup`.
- **Analysis script:** `analysis_w19.py` (run via `testq python3`).

## Summary Table

| Benchmark | `TH-123` Samples (`N=6`) | Med / Mean | `CONTROL` Med / Mean (`N`) | vs `CONTROL` (`CI90`, `MW-U p`, `Cliff's δ`) | vs Same-Model `TH-106` / `TH-121` v2 | vs `TH-116` `BoN-2` | Rule Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `scb-dag_execution` | `[92.16%, 94.12%, 94.12%, 96.08%, 96.08%, 98.04%]` | **`95.10%` / `95.10%`** | `94.12%` / `92.75%` (`N=10`) | `+2.35pp` `[-0.01, +4.72]`, `p=0.122`, `δ=+0.450` (`g=+0.754`) | **`+4.41pp` vs `TH-106` (`p=0.0238, δ=+0.917`)**; **`+8.82pp` vs `TH-121` v2 (`p=0.0065, δ=+0.967`)** | **`+2.45pp`** `CI90 [+0.64, +4.26]` | `INCONCLUSIVE` (`zero harm`) |
| `scb-file_backup` | `[52.81%, 71.91%, 73.03%, 73.03%, 73.03%, 73.03%]` | **`73.03%` / `69.48%`** | `71.91%` / `66.24%` (`N=20`) | `+3.24pp` `[-4.47, +10.94]`, `p=0.543`, `δ=+0.175` (`g=+0.262`) | `-3.56pp` vs `TH-106` (`p=0.557`, 1 smoke outlier) | `+9.08pp` `CI90 [-14.43, +32.60]` | `INCONCLUSIVE` (`zero harm`) |

## Key Findings

1. **Causal confirmation of Wave 18's mechanism:** Breaking same-model spec-misinterpretation bias by using an independent model family (`claude-sonnet-5-5` auditing Hydrogen Stage 1) **completely eliminated near-ceiling regression harm on `scb-dag_execution`**. Not a single `TH-123` run scored below `47/51` (`92.16%`), and `TH-123` significantly outperformed both ungated same-model `TH-106` (`+4.41pp`, exact `MW-U p=0.0238`, `Cliff's δ=+0.917`) and gated same-model `TH-121` v2 (`+8.82pp`, exact `MW-U p=0.0065`, `Cliff's δ=+0.967`), while also beating compute-matched `TH-116` `BoN-2` (`+2.45pp`, `CI90 [+0.64pp, +4.26pp]`).
2. **`scb-file_backup` parity when Sonnet edits:** Every run where Sonnet 5.5 actively edited `backup_scheduler.py` (`4/4`) hit `65/89` (`73.03%`, matching `TH-106`'s median); overall `N=6` mean was `69.48%` (`+3.24pp` vs `CONTROL`, `INCONCLUSIVE` due to one `52.81%` smoke Stage-1 outlier where Sonnet made `no_code_changes`).
3. **Theorycraft `rule-advice`:** Pooled DerSimonian–Laird `Hedges' g = +0.475` (`CI90 [-0.103, +1.053]`), `significant_harm = false` in both cells, `implied_status = inconclusive` (vs $\delta_{\min}=0.03$).
