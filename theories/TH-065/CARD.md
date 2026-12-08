# TH-065: MapCoder 4-Stage Pipeline

- **Theory ID:** `TH-065`
- **Owner:** `Q2` (`Q2-AGENT-WORKFLOW`)
- **Status:** `testing` (relabelled from `accepted` on 2026-12-08 under Theorycraft's 2-cell powered rule: Q3-VERIFY-DEBUG recorded the ledger `status_change` citing 12 ok runs with `0/12` cells powered and pooled `g = -0.15`, `CI [-0.48, +0.17]` [`09d3311`]; Q2's owner audit [`b450848`] cites the 5 ok `scb-file_backup` runs showing `+7.09pp`, `p=0.029` at `0.84×` tokens as the lone positive cell, `N=5 < 6`, with `NOISE`/`REJECT` across all other tested benchmarks)
- **Reference Citation:** Islam et al., "MapCoder: Multi-Agent Code Generation for Competitive Problem Solving" (ACL 2024, arXiv:2405.11403)
- **Reference URL:** https://arxiv.org/abs/2405.11403
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `frontier-spec-ab`, `ircv3`, `lossy-dna`, `scb-dag_execution`, `scb-file_backup`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fb-pytest`, `fcs-189`, `fcs-207`, `frontier-spec-ab`, `ircv3`, `lossy-dna`, `scb-dag_execution`, `scb-file_backup`

## Hypothesis

MapCoder 4-Stage Pipeline (Wave 9 optimization & conformance screening).

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `build`
- **Catalog Slug:** `th065-mapcoder`
- **Separate Fix Pass:** `False`

**Summary:** Explicit 4-stage flow: Retrieval of patterns/pitfalls -> Planning -> Code Generation -> Live Debugging.

### Build Prefix

```text
[MAPCODER 4-STAGE PIPELINE]
Execute this task in 4 explicit stages:
1. RETRIEVAL: Identify the relevant algorithms, language/library idioms, protocol/API semantics, and common failure modes for this class of problem.
2. PLANNING: Design the concrete modules, data structures, function signatures, and control flow before editing code.
3. CODE GENERATION: Implement the planned design cleanly and completely.
4. DEBUGGING: Run targeted end-to-end tests against the specification, diagnose any discrepancies, and fix them until all checks pass.
```
