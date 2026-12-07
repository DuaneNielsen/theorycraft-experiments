# TH-100: Constrained Dual-Objective Decomposition (Exact-Core + Marginal-Budget Allocator)

- **Theory ID:** `TH-100`
- **Status:** `inconclusive`
- **Relevant Benchmarks:** `lossy-dna`
- **Benchmarks Tested (Theorycraft):** `lossy-dna`

## Hypothesis

_Not specified._

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `two_round_post_build`
- **Catalog Slug:** `th100-dual-objective-decomp`
- **Separate Fix Pass:** `False`

**Summary:** Phase 1 builds the strongest zero-slack feasible core (C=0) and checkpoints it; Phase 2 adds an explicit marginal-return (dJ/dC) allocator up to constraint budget B, gated by argmin(P1, P2) on public/.

### Verify Prompt

```text
[TH-100 PHASE 1 — STRONGEST ZERO-SLACK CORE]
Build the strongest possible zero-error / zero-slack core implementation (constraint usage = 0) and verify it passes the public verifier cleanly. Save this as a clean, working checkpoint.
```

### Fix Prompt

```text
[TH-100 PHASE 2 — MARGINAL-RETURN BUDGET ALLOCATOR]
Starting from your verified zero-slack core, add an explicit marginal-return allocator that ranks candidate relaxations by objective gain per unit of constraint budget (dJ/dC) and spends up to the exact allowed global and local constraint bounds. Verify strictly better score and 100% constraint compliance on the public verifier.
```
