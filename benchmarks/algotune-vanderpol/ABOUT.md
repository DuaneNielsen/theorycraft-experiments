# algotune-vanderpol: AlgoTune `ode_stiff_vanderpol`: speed up a stiff Van der Pol ODE solver

The **algotune-vanderpol** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

AlgoTune `ode_stiff_vanderpol`: speed up a stiff Van der Pol ODE solver. The task and its grader come from the third-party **AlgoTune** benchmark. This folder holds **our side only**: the Theorycraft wave runners listed below that ran each arm (CONTROL and the theories under test), selected candidates and scored them, plus the shared `lib/`. AlgoTune itself is not vendored here.

## How to run it

```bash
# 1. Fetch AlgoTune yourself and install it per its own instructions.
#    The runners expect it at /tmp/emcp-pilots/AlgoTune (edit the path constants at the top of each runner).
#    The upstream commit used in the original runs was not recorded, so pin the current one and note it.
# 2. Run a wave runner, e.g.:
EMCP_LEDGER_URL=http://127.0.0.1:4190 python3 <wave dir>/run_*.py --help
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

Speedup over the AlgoTune reference solver: the geometric mean of per-seed reference/candidate time ratios on held-out seeds (`eval_at.py`, seeds 101-105). The score is 0 if any seed is invalid. Arms pick a candidate on public seeds (11-15) only. In Theorycraft this is the `speedup_eval` / `log_gap_score` family.

The held-out tests and graders belong to AlgoTune and are fetched with it. The public/held-out seed and split choices used by our runners are in the runner code.

## Wave runners

Each wave directory below lives once in this monorepo; paths are from the repository root.

- [`benchmarks/algotune-vanderpol/experiments/2026-12-08-q2w23-neon-vanderpol-powerup/`](../../benchmarks/algotune-vanderpol/experiments/2026-12-08-q2w23-neon-vanderpol-powerup/)
- [`lib/experiments/2026-12-06-wave14-algotune/`](../../lib/experiments/2026-12-06-wave14-algotune/)
- [`lib/experiments/2026-12-07-wave19-neon-algotune/`](../../lib/experiments/2026-12-07-wave19-neon-algotune/)
- [`lib/experiments/2026-12-07-wave20-neon-1800s/`](../../lib/experiments/2026-12-07-wave20-neon-1800s/)
- [`lib/experiments/2026-12-09-q2w24-elimination-sweep/`](../../lib/experiments/2026-12-09-q2w24-elimination-sweep/)
- [`theories/TH-120/experiments/2026-12-07-wave17a-algotune-bon3/`](../../theories/TH-120/experiments/2026-12-07-wave17a-algotune-bon3/)
