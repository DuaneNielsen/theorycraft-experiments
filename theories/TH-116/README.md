# TH-116: Best-of-2 Independent + Public argmax (Compute-Matched Control)

- **Status (Theorycraft ledger):** `accepted`
- **Question:** Q3
- **Paper:** Compute-matched Best-of-N baseline for Q2 workflow attribution 
- **Benchmarks it ran on:** `algotune-burgers`, `algotune-vanderpol`, `algotune-vertex-cover`, `fb-fastapi`, `fcs-189`, `fcs-207`, `frontier-spec-ab`, `ircv3`, `lossy-dna`, `promql`, `scb-dag_execution`, `scb-file_backup`, `smt-uflra`
- **Kind:** prompt-only: its arm is the prompt in [`CARD.md`](CARD.md), run by shared wave runners

**Hypothesis:** Running 2 independent single-agent builds from scratch, saving both programs, and selecting the fastest valid program on public checks isolates pure 2x compute/sampling gain from distilled clean-slate restart (TH-097).

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Shared wave runners that ran this theory

- [`lib/experiments/2026-12-06-wave14-algotune/`](../../lib/experiments/2026-12-06-wave14-algotune/)
- [`benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/`](../../benchmarks/scb-file_backup/experiments/2026-12-06-wave15-scb-file-backup/)
- [`benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/`](../../benchmarks/fb-fastapi/experiments/2026-12-06-wave15-fb-fastapi/)
- [`benchmarks/scb-dag_execution/experiments/2026-12-07-wave16a-scb-dag-execution/`](../../benchmarks/scb-dag_execution/experiments/2026-12-07-wave16a-scb-dag-execution/)
- [`benchmarks/ircv3/experiments/2026-12-07-wave16b-ircv3/`](../../benchmarks/ircv3/experiments/2026-12-07-wave16b-ircv3/)
- [`benchmarks/algotune-vertex-cover/experiments/2026-12-07-wave16e-algotune-vc/`](../../benchmarks/algotune-vertex-cover/experiments/2026-12-07-wave16e-algotune-vc/)
- [`benchmarks/lossy-dna/experiments/2026-12-07-wave16d-lossy-dna/`](../../benchmarks/lossy-dna/experiments/2026-12-07-wave16d-lossy-dna/)
- [`benchmarks/fcs-189/experiments/2026-12-07-wave16f-fcs189/`](../../benchmarks/fcs-189/experiments/2026-12-07-wave16f-fcs189/)
- [`lib/experiments/2026-12-07-wave17-gated-repoaudit/`](../../lib/experiments/2026-12-07-wave17-gated-repoaudit/)
- [`theories/TH-097/experiments/2026-12-07-wave18a-fcs207-th097/`](../../theories/TH-097/experiments/2026-12-07-wave18a-fcs207-th097/)
- [`benchmarks/algotune-vertex-cover/experiments/2026-12-07-wave21-vc-powerup/`](../../benchmarks/algotune-vertex-cover/experiments/2026-12-07-wave21-vc-powerup/)
- [`benchmarks/smt-uflra/experiments/2026-12-07-wave20-smt-uflra/`](../../benchmarks/smt-uflra/experiments/2026-12-07-wave20-smt-uflra/)
- [`benchmarks/promql/experiments/2026-12-07-wave21-promql-v2/`](../../benchmarks/promql/experiments/2026-12-07-wave21-promql-v2/)
- [`benchmarks/scb-file_backup/experiments/2026-12-08-wave22-claude-interleaved/`](../../benchmarks/scb-file_backup/experiments/2026-12-08-wave22-claude-interleaved/)

## Not included

- Code for its runs on `frontier-spec-ab` is withheld: those benchmarks are built on a private planning-tool format (frontier-spec-ab, frontier-plan-engine) or await a ruling (minimail-spec-ab).
- Withheld wave directories: `2026-12-07-wave16g-frontier-spec-ab`.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
