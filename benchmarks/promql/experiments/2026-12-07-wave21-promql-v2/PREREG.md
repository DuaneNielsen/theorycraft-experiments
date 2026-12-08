# Pre-Registration — Wave 21: `TH-106` & `TH-077` vs `TH-116` BoN-2 on `promql` v2

**Date:** 2026-12-08  
**Initiative:** `Q3-VERIFY-DEBUG` (`Q3-M-W21-PROMQL-V2`)  
**Benchmark:** `promql` (`v2`, 739 Prometheus `v3.13.5`-verified conformance cases, `delta_min = 0.01`, official metric = pass rate)  
**Model & Host:** `agy` / `gemini-4-hydrogen-medium` on `ledger-host` (`rustc 1.100.0`, `720s` per-stage timeout)

## Research Question
Does post-build **RepoAudit (`TH-106`)** or **TraceCoder (`TH-077`)** beat single-pass **`CONTROL`** (`95.3%` baseline, `N=3` existing `v2` runs) and compute-matched **Best-of-2 (`TH-116`)** on the 739-case Prometheus `v3.13.5`-verified `promql` v2 conformance benchmark?

## Experimental Design
- **Arms (`N=6` per arm):**
  - `CONTROL`: 3 existing `promql` `v2` Hydrogen runs (`promql-v2-control-h2m-s1..s3`) + **3 new runs** (including 1 clean smoke) → `N=6`.
  - `TH-106` (RepoAudit): Stage 1 build + Stage 2 demand-driven call-graph/dataflow audit & repair + release rebuild → **6 runs** (including 1 clean smoke).
  - `TH-077` (TraceCoder): Stage 1 build + Round 1 `EMCP_TRACE=1` runtime-trace causal analysis + workspace-local `.emcp_th077_lessons.md` + Round 2 deep boundary trace & cleanup + release rebuild → **6 runs** (including 1 clean smoke).
  - `TH-116` (`BoN-2`, compute-matched control): 2 independent Stage-1 builds; winner selected purely on local public check (binary health + `cargo test` pass count + `/api/v1/query` smoke) → **6 runs**.
- **Smoke Gate:** 3-run smoke (`1 CONTROL`, `1 TH-106`, `1 TH-077`) verifying end-to-end build, 739-case Prometheus `v3.13.5` scoring, Theorycraft streaming, and archive-disk archival. Clean smoke runs count toward `N=6`.
- **Statistical Plan (`delta_min = 0.01`):**
  - Primary metric: official held-out pass rate (`passed / 739`).
  - Pairwise comparisons (`TH-106` vs `CONTROL`, `TH-077` vs `CONTROL`, `TH-116` vs `CONTROL`, `TH-106` vs `TH-116`, `TH-077` vs `TH-116`): median, mean ± SD, Welch's `CI90`, Hedges' `g`, exact two-sided Mann-Whitney U `p`, Cliff's `δ`, token & wall-time ratios.
  - Decision rule: `ACCEPT` if `CI90_low >= 0.01`, `SIGNIFICANT_HARM` if `CI90_high < 0`, `REJECT` if `CI90_high < 0.01`, else `INCONCLUSIVE`.
- **Evidence & Archival:** Every Wave 21 run archived to `/data/archive/research-evidence/promql/<run-id>/` with `evidence_path` recorded in Theorycraft.
