# swe-refactor: Java Extract-and-Move-Method refactoring

The **swe-refactor** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

An agent performs directed Java Extract-and-Move-Method refactorings across Apache Commons repositories. Behaviour preservation is checked with JUnit and the refactoring itself with RefactoringMiner AST checks.

## How to run it

```bash
cd benchmarks/swe-refactor
python3 score.py --manifest manifest.json --repos-dir <checkouts> --rm-bin <RefactoringMiner> --task <id> --workspace <ws>
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

Per task, pass only if the tests still pass and RefactoringMiner detects the requested refactoring. The score is the overall pass rate (the `overall_pass_rate` scorer). The Apache Commons repositories are cloned by the user and are not redistributed.

Hidden tests and gold sets are included. This folder contains the full scoring material, so the benchmark is not contamination-protected.

## Wave runners

None: the runs on this benchmark were driven from the benchmark directory itself.
