# TH-095: Black-Box Simulator

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q1
- **Benchmarks it ran on:** `frontier-spec-ab`, `minimail-spec-ab`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Provide an interactive black-box reference simulator the agent can probe with arbitrary inputs instead of reading a written specification. Hypothesis: active black-box probing matches or beats written specs.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Not included

- Code for its runs on `frontier-spec-ab`, `minimail-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` this folder (no code of its own is published).
