# TH-112: Bibliographic Coupling + Co-Citation PPR

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q4
- **Paper:** Mechanism from classical bibliometrics (Kessler coupling, Small co-citation, personalised PageRank); SciNet (arXiv:2601.03260) is a benchmark, not the method <https://arxiv.org/abs/2601.03260>
- **Benchmarks it ran on:** `autoresearch-bench`, `autoresearch-bench-s42`, `frontier-ai-lit-2026`, `theory-yield-q2`, `theory-yield-q4`
- **Kind:** has its own code (below)

**Hypothesis:** Ranking candidate papers via shared-reference bibliographic coupling and forward co-citation Personalized PageRank merged with semantic embeddings bridges terminology silos across subfields.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`benchmarks/autoresearch-bench/mechanisms/cocite_ppr.py`](../../benchmarks/autoresearch-bench/mechanisms/cocite_ppr.py)
- [`benchmarks/autoresearch-bench/stage1_cocite_ppr.py`](../../benchmarks/autoresearch-bench/stage1_cocite_ppr.py)
- [`benchmarks/autoresearch-bench/test_mech_cocite_ppr.py`](../../benchmarks/autoresearch-bench/test_mech_cocite_ppr.py)
- [`benchmarks/autoresearch-bench/test_stage1_cocite_ppr.py`](../../benchmarks/autoresearch-bench/test_stage1_cocite_ppr.py)

These files stay inside `benchmarks/autoresearch-bench/` because the mechanism framework (`lit_search.py`, `mechanisms/`) imports them from there.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
