# TH-113: Academic Genealogy & Lab-Tree Expansion

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q4
- **Paper:** No direct source paper (the earlier citation did not resolve). Nearest evidence: Sahu et al. arXiv:2605.29234, human reference lists cite direct collaborators 2.5x more than AI re-rankers. <https://arxiv.org/abs/2605.29234>
- **Benchmarks it ran on:** `autoresearch-bench`, `autoresearch-bench-s42`, `frontier-ai-lit-2026`, `theory-yield-q2`, `theory-yield-q4`
- **Kind:** has its own code (below)

**Hypothesis:** Tracing prolific authors, co-author clusters, and lab/advisor publication lineages surfaces recent or differently-named work before it accumulates citations.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`benchmarks/autoresearch-bench/mechanisms/lineage.py`](../../benchmarks/autoresearch-bench/mechanisms/lineage.py)
- [`benchmarks/autoresearch-bench/stage1_lineage.py`](../../benchmarks/autoresearch-bench/stage1_lineage.py)
- [`benchmarks/autoresearch-bench/stage1_lineage_append.py`](../../benchmarks/autoresearch-bench/stage1_lineage_append.py)
- [`benchmarks/autoresearch-bench/test_mech_lineage.py`](../../benchmarks/autoresearch-bench/test_mech_lineage.py)

These files stay inside `benchmarks/autoresearch-bench/` because the mechanism framework (`lit_search.py`, `mechanisms/`) imports them from there.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
