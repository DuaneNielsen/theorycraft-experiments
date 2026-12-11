# scim2: SCIM 2.0 provisioning server

The **scim2** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

An agent builds an RFC 7643/7644 SCIM 2.0 identity-provisioning HTTP server: Users, Groups, PATCH, filter expressions, bulk operations and ETags.

## How to run it

```bash
cd benchmarks/scim2
pip install -r requirements.txt
python3 score.py --help
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

The fraction of 342 conformance tests passed, from 0.0 to 1.0. In Theorycraft this is the `oracle_pass_rate` scorer.

Hidden tests and gold sets are included. This folder contains the full scoring material, so the benchmark is not contamination-protected.

## Wave runners

None: the runs on this benchmark were driven from the benchmark directory itself.
