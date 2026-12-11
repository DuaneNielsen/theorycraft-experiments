# TH-104: Readable Rehearsal Simulation Code (.sim.js)

- **Status (Theorycraft ledger):** `accepted`
- **Question:** Q1
- **Benchmarks it ran on:** `frontier-spec-ab`
- **Kind:** has its own code (below)

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`benchmarks/bitemp-policy/specs/th104_bitemp.sim.js`](../../benchmarks/bitemp-policy/specs/th104_bitemp.sim.js)
- [`benchmarks/bitemp-policy/specs/hybrid/th104_bitemp.sim.js`](../../benchmarks/bitemp-policy/specs/hybrid/th104_bitemp.sim.js)

These spec arms stay inside `benchmarks/bitemp-policy/specs/`, where the benchmark runner reads them.

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
