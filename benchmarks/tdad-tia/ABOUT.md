# tdad-tia: Test-impact analysis on Flask

The **tdad-tia** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

An agent implements feature changes in Flask while avoiding regressions in the existing unit tests. The benchmark evaluates test-impact analysis (TDAD-TIA).

## How to run it

```bash
cd benchmarks/tdad-tia
python3 score.py --list-tasks
python3 score.py --task <id> <flask-workspace> --json
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

Per task: the feature tests pass and no previously passing test regresses. The score is the overall pass rate (the `overall_pass_rate` scorer). Flask itself is cloned by the user and is not redistributed.

Hidden tests and gold sets are included. This folder contains the full scoring material, so the benchmark is not contamination-protected.

## Wave runners

None: the runs on this benchmark were driven from the benchmark directory itself.
