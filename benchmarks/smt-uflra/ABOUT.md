# smt-uflra: SMT-LIB2 QF_UFLRA / QF_UFLIA / QF_AUFLIA solver

The **smt-uflra** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

An agent builds a single-binary Rust SMT solver for the SMT-LIB 2.6 logics QF_UFLRA, QF_UFLIA and QF_AUFLIA (CDCL SAT, congruence closure, exact rational simplex, integer arithmetic, arrays, theory combination, incremental push/pop, `(get-model)`). The suite is 390 deterministic problems in 9 tiers with Z3-verified sat/unsat verdicts.

## How to run it

```bash
cd benchmarks/smt-uflra
python3 score.py --bin ./oracle_z3.sh --json-out results/oracle.json --md-out results/oracle.md   # reference: 100%
python3 score.py --bin <your-solver> --json-out results/candidate.json --md-out results/candidate.md
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

`score.py` runs every problem black-box with a hard per-problem timeout, checks the verdict against the golden one, and verifies any returned model with an independent exact-arithmetic checker. The headline is the pass fraction. Wrong verdicts are counted separately as `unsound`.

Hidden tests and gold sets are included. This folder contains the full scoring material, so the benchmark is not contamination-protected.

## Wave runners

Each wave directory below lives once in this monorepo; paths are from the repository root.

- [`benchmarks/smt-uflra/experiments/2026-12-07-wave20-smt-uflra/`](../../benchmarks/smt-uflra/experiments/2026-12-07-wave20-smt-uflra/)
