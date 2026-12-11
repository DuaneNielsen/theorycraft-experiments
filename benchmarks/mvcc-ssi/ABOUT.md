# mvcc-ssi: MVCC + Serializable Snapshot Isolation KV engine

The **mvcc-ssi** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

An agent builds an in-memory MVCC key-value engine with Serializable Snapshot Isolation that speaks NDJSON over stdin/stdout. The 219 deterministic tests cover the protocol, Hermitage SI and SSI anomalies, non-blocking liveness, and randomised conflict-free and high-contention histories.

## How to run it

```bash
cd benchmarks/mvcc-ssi
python3 score.py --bin ./oracle.py --json-out results/oracle.json --md-out results/oracle.md   # reference: 100%
python3 score.py --bin dist/mvcc-ssi --json-out results/candidate.json --md-out results/candidate.md
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

`score.py` replays each test history against the binary and compares every reply with the reference engine `oracle.py`. The score is the fraction of tests passed. `experiments/` holds the wave runner that produced the recorded runs, with a public/hidden split (`split.json`).

Hidden tests and gold sets are included. This folder contains the full scoring material, so the benchmark is not contamination-protected.

## Wave runners

Each wave directory below lives once in this monorepo; paths are from the repository root.

- [`theories/TH-093/experiments/2026-12-08-q1w6-mvcc-ssi-second-benchmark/`](../../theories/TH-093/experiments/2026-12-08-q1w6-mvcc-ssi-second-benchmark/)
