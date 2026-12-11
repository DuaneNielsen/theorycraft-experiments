# fb-fastapi: FeatureBench FastAPI task: implement a feature in FastAPI under held-out fail-to-pass tests

The **fb-fastapi** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

FeatureBench FastAPI task: implement a feature in FastAPI under held-out fail-to-pass tests. The task and its grader come from the third-party **FeatureBench** benchmark. This folder holds **our side only**: the Theorycraft wave runners listed below that ran each arm (CONTROL and the theories under test), selected candidates and scored them, plus the shared `lib/`. FeatureBench itself is not vendored here.

## How to run it

```bash
# 1. Fetch FeatureBench yourself and install it per its own instructions.
#    The runners expect it at /tmp/emcp-pilots/FeatureBench (edit the path constants at the top of each runner).
#    The upstream commit used in the original runs was not recorded, so pin the current one and note it.
# 2. Run a wave runner, e.g.:
EMCP_LEDGER_URL=http://127.0.0.1:4190 python3 <wave dir>/run_*.py --help
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

Canonical fail-to-pass pass rate: 10 held-out FAIL_TO_PASS tests (`tests/test_compat.py` is deleted from the testbed before the agent runs, then restored for grading).

The held-out tests and graders belong to FeatureBench and are fetched with it. The public/held-out seed and split choices used by our runners are in the runner code.

## Wave runners

Each wave directory below lives once in this monorepo; paths are from the repository root.

- [`benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/`](../../benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/)
