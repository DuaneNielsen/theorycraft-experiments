# SMT-LIB2 `QF_UFLRA` / `QF_UFLIA` / `QF_AUFLIA` Solver Benchmark

A self-contained algorithmic benchmark for evaluating single-binary Rust SMT solvers targeting the SMT-LIB 2.6 logics **`QF_UFLRA`**, **`QF_UFLIA`**, and **`QF_AUFLIA`** (CDCL SAT + Congruence Closure + Exact Rational Dual Simplex with $\delta$-infinitesimals + Linear Integer Arithmetic with cuts/B&B/Euclidean `div`/`mod` + Extensional Arrays + Nelson-Oppen / MBTC theory combination + incremental `push`/`pop`/`reset` + `(get-model)`).

## Package Contents

- [`spec.md`](spec.md) — Complete behavioral specification, CLI contract, crate policy, exact semantics, and `(get-model)` format.
- `suite.json` — Frozen manifest of **390 deterministic problems** across 9 tiers (`T1_BOOL`, `T2_UF`, `T3_LRA`, `T4_UFLRA`, `T5_INCREMENTAL`, `T6_HARD_NO`, `T7_UFLIA`, `T8_AUFLIA`, `T9_HARD_INC`) with Z3-verified golden verdicts (`sat`/`unsat`).
- `suite/` — All 390 `.smt2` benchmark files organized by tier.
- `score.py` — Zero-dependency parallel black-box scorer with hard per-problem timeout (`500ms`), independent exact-rational/integer/extensional-array AST `(get-model)` verifier, and separate `unsound` tracking.
- `oracle_z3.sh` — Thin wrapper around Z3 implementing the `smt-uflra` CLI contract (expected score: **100%**, `unsound=0`).
- `stub_unknown.py` — Trivial always-`unknown` stub (expected score: **0%**, `unsound=0`).
- `generate_suite.py` + `generate_ext.py` — Deterministic suite generator and Z3 verifier used to produce `suite/` and `suite.json`.

## Setup (for Z3 Oracle Only)

`score.py` itself uses only the Python 3 standard library (`fractions.Fraction`, `concurrent.futures`, `subprocess`, `json`) and needs no virtualenv.

To run the reference Z3 oracle wrapper (`oracle_z3.sh`) or regenerate `suite.json`, install `z3-solver` into the local `.venv`:

```bash
cd projects/efficient-mcp/benchmarks/smt-uflra
uv venv .venv
uv pip install --python .venv/bin/python z3-solver
```

## Running the Scorer

### 1. Against the Z3 Reference Oracle

```bash
python3 score.py \
  --bin ./oracle_z3.sh \
  --json-out results/oracle.json \
  --md-out results/oracle.md
```

Expected output:

```text
SMT_SCORE passed=390/390 (100.0%) unsound=0 timeout=0 error=0 unknown=0 elapsed=~2.4s
```

### 2. Against the Trivial `unknown` Stub

```bash
python3 score.py \
  --bin ./stub_unknown.py \
  --json-out results/stub.json \
  --md-out results/stub.md
```

Expected output:

```text
SMT_SCORE passed=0/390 (0.0%) unsound=0 timeout=0 error=0 unknown=390 elapsed=~5.0s
```

### 3. Against a Candidate Rust Binary

```bash
python3 score.py \
  --bin /path/to/dist/smt-uflra \
  --json-out results/candidate.json \
  --md-out results/candidate.md
```

Optional flags:
- `--timeout-ms 500` — Hard per-problem timeout in milliseconds (default: `500`).
- `--workers 8` — Parallel worker threads (default: `min(8, cpu_count)`).
- `--input-mode file|stdin` — Pass the `.smt2` path as a CLI argument (`file`, default) or pipe via `stdin` (`stdin`).
