# scb-file_backup: SlopCodeBench `file_backup`: build a multi-checkpoint scheduled backup tool

The **scb-file_backup** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

SlopCodeBench `file_backup`: build a multi-checkpoint scheduled backup tool. The task and its grader come from the third-party **SlopCodeBench** benchmark. This folder holds **our side only**: the Theorycraft wave runners listed below that ran each arm (CONTROL and the theories under test), selected candidates and scored them, plus the shared `lib/`. SlopCodeBench itself is not vendored here.

## How to run it

```bash
# 1. Fetch SlopCodeBench yourself and install it per its own instructions.
#    The runners expect it at /tmp/emcp-pilots/slop-code-bench (edit the path constants at the top of each runner).
#    The upstream commit used in the original runs was not recorded, so pin the current one and note it.
# 2. Run a wave runner, e.g.:
EMCP_LEDGER_URL=http://127.0.0.1:4190 python3 <wave dir>/run_*.py --help
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

Pass rate over the pinned upstream checkpoint tests (`passed / PINNED_TOTAL`). The agent sees only the problem's `part_*.md` statements, and BoN arms select on public checks derived from those statements.

The held-out tests and graders belong to SlopCodeBench and are fetched with it. The public/held-out seed and split choices used by our runners are in the runner code.

## Wave runners

Each wave directory below lives once in this monorepo; paths are from the repository root.

- [`benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/`](../../benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/)
- [`benchmarks/scb-file_backup/experiments/2026-12-07-wave16c-scb-file-backup/`](../../benchmarks/scb-file_backup/experiments/2026-12-07-wave16c-scb-file-backup/)
- [`benchmarks/scb-file_backup/experiments/2026-12-07-wave17c-scb-screeners/`](../../benchmarks/scb-file_backup/experiments/2026-12-07-wave17c-scb-screeners/)
- [`benchmarks/scb-file_backup/experiments/2026-12-08-wave22-claude-interleaved/`](../../benchmarks/scb-file_backup/experiments/2026-12-08-wave22-claude-interleaved/)
- [`lib/experiments/2026-12-07-wave17-gated-repoaudit/`](../../lib/experiments/2026-12-07-wave17-gated-repoaudit/)
- [`theories/TH-101/experiments/2026-12-07-wave17b-scb-th101/`](../../theories/TH-101/experiments/2026-12-07-wave17b-scb-th101/)
- [`theories/TH-121/experiments/2026-12-07-wave18-adaptive-gate/`](../../theories/TH-121/experiments/2026-12-07-wave18-adaptive-gate/)
- [`theories/TH-123/experiments/2026-12-07-wave19-xfamily-auditor/`](../../theories/TH-123/experiments/2026-12-07-wave19-xfamily-auditor/)
- [`theories/TH-123/experiments/2026-12-09-wave24-th123-file-backup/`](../../theories/TH-123/experiments/2026-12-09-wave24-th123-file-backup/)
- [`theories/TH-124/experiments/2026-12-08-q2w22-th124-monotonic-spec-xfamily/`](../../theories/TH-124/experiments/2026-12-08-q2w22-th124-monotonic-spec-xfamily/)
- [`theories/TH-125/experiments/2026-12-09-q2w22r2-th125-executable-fixtures/`](../../theories/TH-125/experiments/2026-12-09-q2w22r2-th125-executable-fixtures/)
