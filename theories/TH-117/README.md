# TH-117: Model power: Opus beats Sonnet at literature discovery

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q4
- **Benchmarks it ran on:** `autoresearch-bench-s42`, `theory-yield-q2`, `theory-yield-q4`
- **Kind:** has its own code (below)

**Hypothesis:** Opus 5.5, run alone in the same lean single-agent harness, finds more of the right papers than Sonnet 5.5 alone on autoresearch-bench-s42 (paired 10-task subset, N=3; Deep Acc@1, Wide IoU). Arm OPUS vs CONTROL SONNET. Split from the earlier combined TH-117 on Duane's call (2026-12-07); deep research is TH-118.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`benchmarks/autoresearch-bench/th117.py`](../../benchmarks/autoresearch-bench/th117.py)
- [`benchmarks/autoresearch-bench/test_th117.py`](../../benchmarks/autoresearch-bench/test_th117.py)
- [`benchmarks/autoresearch-bench/data/th117_subset.json`](../../benchmarks/autoresearch-bench/data/th117_subset.json)

These files stay inside `benchmarks/autoresearch-bench/` because the mechanism framework (`lit_search.py`, `mechanisms/`) imports them from there.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
