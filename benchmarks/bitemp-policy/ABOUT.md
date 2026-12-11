# bitemp-policy: Bitemporal stratified policy-rule engine

The **bitemp-policy** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

An agent builds a single-binary Rust CLI that implements a bitemporal stratified policy-rule engine with sub-interval conflict resolution, transaction-time diffing and minimal derivation/conflict witness proofs. There are 240 deterministic test cases in six tiers.

## How to run it

```bash
cd benchmarks/bitemp-policy
python3 score.py --bin oracle.py --json-out /tmp/bitemp-oracle.json --md-out /tmp/bitemp-oracle.md   # reference: 100%
python3 score.py --bin dist/bitemp-policy --json-out /tmp/bitemp-candidate.json --md-out /tmp/bitemp-candidate.md
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

`score.py` runs each case black-box against the binary and compares it with the exact reference engine `oracle.py`. Explanation proofs are checked by an independent minimal-proof validator. The score is the fraction passed. `specs/` holds the alternative spec formats used as experiment arms. The TH-104 arm needs the Rehearsal simulator CLI, which is not part of this monorepo.

Hidden tests and gold sets are included. This folder contains the full scoring material, so the benchmark is not contamination-protected.

## Wave runners

Each wave directory below lives once in this monorepo; paths are from the repository root.

- [`theories/TH-093/experiments/2026-12-07-q1w1-bitemp-transfer/`](../../theories/TH-093/experiments/2026-12-07-q1w1-bitemp-transfer/)
