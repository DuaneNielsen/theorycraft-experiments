# fcs-207: Frontier-CS algorithmic problem 207 (C++)

The **fcs-207** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

Frontier-CS algorithmic problem 207 (C++). The task and its grader come from the third-party **Frontier-CS (algorithmic track)** benchmark. This folder holds **our side only**: the Theorycraft wave runners listed below that ran each arm (CONTROL and the theories under test), selected candidates and scored them, plus the shared `lib/`. Frontier-CS (algorithmic track) itself is not vendored here.

## How to run it

```bash
# 1. Fetch Frontier-CS (algorithmic track) yourself and install it per its own instructions.
#    The runners expect it at /tmp/emcp-bench-survey/Frontier-CS (edit the path constants at the top of each runner).
#    The upstream commit used in the original runs was not recorded, so pin the current one and note it.
# 2. Run a wave runner, e.g.:
EMCP_LEDGER_URL=http://127.0.0.1:4190 python3 <wave dir>/run_*.py --help
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

Mean per-test-case score (0-100) from the upstream problem checker over the problem's hidden `testdata/`. The agent sees only `statement.txt`. Selection uses a synthetic public suite. Note: "Frontier-CS" is a third-party benchmark name and is unrelated to any internal tool.

The held-out tests and graders belong to Frontier-CS (algorithmic track) and are fetched with it. The public/held-out seed and split choices used by our runners are in the runner code.

## Wave runners

Each wave directory below lives once in this monorepo; paths are from the repository root.

- [`benchmarks/fcs-207/experiments/2026-12-06-wave12-fcs207/`](../../benchmarks/fcs-207/experiments/2026-12-06-wave12-fcs207/)
- [`lib/experiments/2026-12-09-q2w24-elimination-sweep/`](../../lib/experiments/2026-12-09-q2w24-elimination-sweep/)
- [`theories/TH-097/experiments/2026-12-07-wave18a-fcs207-th097/`](../../theories/TH-097/experiments/2026-12-07-wave18a-fcs207-th097/)
