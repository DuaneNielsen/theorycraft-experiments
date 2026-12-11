# TH-110: Agentic Symbolic Execution Review

- **Status (Theorycraft ledger):** `inconclusive`
- **Question:** Q3
- **Paper:** Bug Finding with Agentic Symbolic Execution (Nov 2026) 
- **Benchmarks it ran on:** `fb-fastapi`, `frontier-spec-ab`, `ircv3`, `scb-file_backup`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Equip the reviewer agent with a symbolic/property checker (e.g. CrossHair / Z3 / Hypothesis) to mathematically synthesize concrete counterexample inputs on boundary conditions rather than relying on prose code inspection.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/`](../../benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/)
- [`benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/`](../../benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/)
- [`benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/`](../../benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/)
- [`benchmarks/ircv3/experiments/2026-12-09-wave25-q3-elimination-sweep/`](../../benchmarks/ircv3/experiments/2026-12-09-wave25-q3-elimination-sweep/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
