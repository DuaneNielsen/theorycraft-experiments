# TH-098: Profile- & Bottleneck-Guided Iterative Search

- **Theory ID:** `TH-098`
- **Status:** `testing` (relabelled from `rejected` on 2026-12-08 per Theorycraft status rule: only 1 cell `lossy-dna/gemini` tested)
- **Relevant Benchmarks:** `lossy-dna`
- **Benchmarks Tested (Theorycraft):** `lossy-dna`

## Hypothesis

_Not specified._

## Protocol / Prompt (`lib/theories_catalog.py`)

- **Catalog Kind:** `build`
- **Catalog Slug:** `th098-profile-guided-search`
- **Separate Fix Pass:** `False`

**Summary:** Build a valid MVP in the first 25% of time, instrument per-file/stage cost attribution on public/, then run >=3 checkpointed Hypothesize -> Edit -> Score-on-public -> Keep-or-Revert cycles.

### Build Suffix

```text
[TH-098 PROFILE- & BOTTLENECK-GUIDED ITERATIVE SEARCH]
1. Deliver a 100%-valid MVP within the first 25% of your budget and save a working checkpoint.
2. Instrument per-file or per-stage cost/error attribution on the public verifier to locate the single largest bottleneck.
3. Run at least 3 disciplined cycles of: Hypothesize one concrete improvement -> Edit -> Score on public verifier -> Keep ONLY if valid and strictly improved, otherwise Revert to the last checkpoint.
```
