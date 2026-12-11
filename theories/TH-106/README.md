# TH-106: RepoAudit: Demand-Driven Call-Graph Path Auditing

- **Status (Theorycraft ledger):** `accepted`
- **Question:** Q3
- **Paper:** Guo et al. (Purdue), "RepoAudit: An Autonomous LLM-Agent for Repository-Level Code Auditing" (arXiv:2501.18160) <https://arxiv.org/abs/2501.18160>
- **Benchmarks it ran on:** `fb-fastapi`, `fcs-189`, `frontier-spec-ab`, `ircv3`, `lossy-dna`, `promql`, `scb-dag_execution`, `scb-file_backup`, `smt-uflra`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Three-step autonomous repository audit without relying on pre-existing tests: Initiator identifies entry points/changed functions, Explorer traces inter-procedural caller/callee data flows with memory, and Validator checks path-condition satisfiability to eliminate infeasible bug reports before fixing.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/`](../../benchmarks/ircv3/experiments/2026-12-06-wave13-ircv3/)
- [`benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/`](../../benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/)
- [`benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/`](../../benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/)
- [`benchmarks/scb-dag_execution/experiments/2026-12-07-wave16a-scb-dag-execution/`](../../benchmarks/scb-dag_execution/experiments/2026-12-07-wave16a-scb-dag-execution/)
- [`benchmarks/lossy-dna/experiments/2026-12-07-wave16d-lossy-dna/`](../../benchmarks/lossy-dna/experiments/2026-12-07-wave16d-lossy-dna/)
- [`benchmarks/fcs-189/experiments/2026-12-07-wave16f-fcs189/`](../../benchmarks/fcs-189/experiments/2026-12-07-wave16f-fcs189/)
- [`lib/experiments/2026-12-07-wave17-gated-repoaudit/`](../../lib/experiments/2026-12-07-wave17-gated-repoaudit/)
- [`benchmarks/smt-uflra/experiments/2026-12-07-wave20-smt-uflra/`](../../benchmarks/smt-uflra/experiments/2026-12-07-wave20-smt-uflra/)
- [`benchmarks/promql/experiments/2026-12-07-wave21-promql-v2/`](../../benchmarks/promql/experiments/2026-12-07-wave21-promql-v2/)
- [`benchmarks/scb-file_backup/experiments/2026-12-08-wave22-claude-interleaved/`](../../benchmarks/scb-file_backup/experiments/2026-12-08-wave22-claude-interleaved/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).
- Withheld wave directories: `2026-12-07-wave16g-frontier-spec-ab`.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
