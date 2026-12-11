# ircv3: IRCv3 chat server

The **ircv3** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

An agent builds a standalone Rust IRC/IRCv3 chat server. It is scored black-box against a pinned subset of [ProgVal/irctest](https://github.com/ProgVal/irctest) (commit `7d5d761b`, 206 tests in 36 modules), verified against the [ergochat/ergo](https://github.com/ergochat/ergo) v2.19.1 reference server.

## How to run it

```bash
cd benchmarks/ircv3
python3 score.py --help    # first run creates a venv and installs irctest at the pinned commit
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

The fraction of the 206 pinned irctest tests the server passes. irctest is fetched at its pinned commit, not vendored, and keeps its own licence.

Hidden tests and gold sets are included. This folder contains the full scoring material, so the benchmark is not contamination-protected.

## Wave runners

Each wave directory below lives once in this monorepo; paths are from the repository root.

- [`benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/`](../../benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/)
- [`benchmarks/ircv3/experiments/2026-12-07-wave16b-ircv3/`](../../benchmarks/ircv3/experiments/2026-12-07-wave16b-ircv3/)
- [`benchmarks/ircv3/experiments/2026-12-09-wave25-q3-elimination-sweep/`](../../benchmarks/ircv3/experiments/2026-12-09-wave25-q3-elimination-sweep/)
