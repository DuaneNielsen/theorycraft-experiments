# TH-093: Typed Schema + Invariants TOML

- **Status (Theorycraft ledger):** `accepted`
- **Question:** Q1
- **Benchmarks it ran on:** `bitemp-policy`, `frontier-plan-engine`, `frontier-spec-ab`, `minimail-spec-ab`
- **Kind:** has its own code (below)

**Hypothesis:** Replace narrative prose requirements with a machine-readable typed TOML contract declaring exact data schemas, error codes, ordering rules, and formal invariants. Hypothesis: unambiguous typed contracts eliminate hidden corner-case failures.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`theories/TH-093/experiments/2026-12-07-q1w1-bitemp-transfer/`](../../theories/TH-093/experiments/2026-12-07-q1w1-bitemp-transfer/) (wave run for this theory)
- [`theories/TH-093/experiments/2026-12-08-q1w6-mvcc-ssi-second-benchmark/`](../../theories/TH-093/experiments/2026-12-08-q1w6-mvcc-ssi-second-benchmark/) (wave run for this theory)
- [`benchmarks/bitemp-policy/specs/th093_spec.toml`](../../benchmarks/bitemp-policy/specs/th093_spec.toml)
- [`benchmarks/bitemp-policy/specs/th093_degraded.toml`](../../benchmarks/bitemp-policy/specs/th093_degraded.toml)
- [`benchmarks/bitemp-policy/specs/hybrid/th093_spec.toml`](../../benchmarks/bitemp-policy/specs/hybrid/th093_spec.toml)

These spec arms stay inside `benchmarks/bitemp-policy/specs/`, where the benchmark runner reads them.

## Not included

- Code for its runs on `frontier-plan-engine`, `frontier-spec-ab`, `minimail-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).
- Withheld wave directories: `2026-12-07-q1w2-frontier-spec-ab-2x2`, `2026-12-08-q1w4-frontier-spec-ab-neon`.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
