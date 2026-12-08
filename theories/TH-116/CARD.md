# TH-116: Best-of-2 Independent + Public argmax (Compute-Matched Control)

- **Theory ID:** `TH-116`
- **Status:** `confirmed`
- **Reference Citation:** Compute-matched Best-of-N baseline for Q2 workflow attribution
- **Relevant Benchmarks:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fcs-189`, `frontier-spec-ab`, `ircv3`, `lossy-dna`, `promql`, `scb-dag_execution`, `scb-file_backup`, `smt-uflra`
- **Benchmarks Tested (Theorycraft):** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fcs-189`, `frontier-spec-ab`, `ircv3`, `lossy-dna`, `promql`, `scb-dag_execution`, `scb-file_backup`, `smt-uflra`

## Hypothesis

Running 2 independent single-agent builds from scratch, saving both programs, and selecting the fastest valid program on public checks isolates pure 2x compute/sampling gain from distilled clean-slate restart (TH-097).

## Protocol / Prompt

_Implemented directly in the wave runner or benchmark harness (not stored in `lib/theories_catalog.py`)._
