# BITEMP-POLICY Benchmark

**BITEMP-POLICY** is a self-contained, contamination-free greenfield benchmark for building a single-binary Rust CLI (`dist/bitemp-policy`) that implements a **bitemporal stratified policy-rule engine** with **sub-interval conflict resolution**, **transaction-time diffing**, and **minimal derivation/conflict witness proofs**.

## Contents

| File | Purpose |
| --- | --- |
| `spec.md` | Complete behavioral specification (data model, stratification, 3-axis conflict resolution, NDJSON protocol, minimal proof rules, error codes). |
| `oracle.py` | Provably exact elementary-interval Python reference engine (runnable as an executable SUT) plus an independent minimal-proof validator (`validate_explain_proof`). |
| `suite.json` | 240 deterministic tiered test cases (`T1`–`T6`). |
| `score.py` | Fast parallel black-box scorer with per-test timeouts, JSON/Markdown reporting, and `BITEMP_SCORE` summary output. |

## Test Tiers (`suite.json`)

| Tier | Cases | Coverage |
| --- | ---: | --- |
| `T1` | 35 | Basic bitemporal facts/rules, half-open boundaries, `tx_t` time travel, validation & error codes |
| `T2` | 40 | Retroactive `RETRACT_FACT` splits, partial/full `REVOKE_RULE`, historical `tx_t` preservation |
| `T3` | 45 | Stratified rules, interval-intersection joins, `NOT` interval subtraction, positive recursion, negative-cycle rejection |
| `T4` | 40 | 3-axis conflict resolution (`priority -> specificity -> deny-overrides`) & maximal uniform sub-interval coalescing |
| `T5` | 40 | Point/window `DIFF` and `EXPLAIN` minimal derivation & conflict witness trees |
| `T6` | 40 | Frozen seeded random bitemporal histories combining all invariants |

## Running the Scorer

### Against the Reference Oracle (expected: 100%)

```bash
python3 score.py \
  --bin oracle.py \
  --json-out /tmp/bitemp-oracle.json \
  --md-out /tmp/bitemp-oracle.md
```

### Against a Candidate Rust Binary

```bash
python3 score.py \
  --bin dist/bitemp-policy \
  --json-out /tmp/bitemp-candidate.json \
  --md-out /tmp/bitemp-candidate.md
```

### Options

- `--bin <path>`: Executable binary or `.py` script to score (required).
- `--suite <path>`: Path to test suite JSON (default: `suite.json`).
- `--json-out <path>`: Write full structured JSON report.
- `--md-out <path>`: Write Markdown summary & sample failures table.
- `--timeout <sec>`: Per-test timeout in seconds (default: `5.0`).
- `--workers <n>`: Parallel worker threads (default: `min(12, cpu_count)`).
