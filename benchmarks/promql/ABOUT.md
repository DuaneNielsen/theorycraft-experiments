# promql: Prometheus PromQL + TSDB

The **promql** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

An agent builds a Rust Prometheus-compatible TSDB and PromQL HTTP server. It is evaluated by the CNCF [prometheus/compliance](https://github.com/prometheus/compliance) PromQL suite (pinned at `6ae8d35d`): 541 upstream cases plus 198 extended cases in `harness/extended_queries.yml`, each compared with official Prometheus v3.13.5.

## How to run it

```bash
cd benchmarks/promql
python3 score.py --oracle                     # Prometheus vs itself (downloads the oracle binary)
python3 score.py --bin <your-server> --json-out results/candidate.json
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

The fraction of conformance queries whose results match the Prometheus oracle. The upstream compliance suite is Apache-2.0 and is pulled as a Go module, not vendored. The upstream-derived cases keep that licence.

Hidden tests and gold sets are included. This folder contains the full scoring material, so the benchmark is not contamination-protected.

## Wave runners

Each wave directory below lives once in this monorepo; paths are from the repository root.

- [`benchmarks/promql/experiments/2026-12-07-wave21-promql-v2/`](../../benchmarks/promql/experiments/2026-12-07-wave21-promql-v2/)
