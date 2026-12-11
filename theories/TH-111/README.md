# TH-111: 2-Hop Citation Snowballing (GoR)

- **Status (Theorycraft ledger):** `retired`
- **Question:** Q4
- **Paper:** Sahu, Charlin, Pal, "Rethinking Literature Search Evaluation" (arXiv:2605.29234): bibliography-expansion Deep Research pipeline <https://arxiv.org/abs/2605.29234>
- **Benchmarks it ran on:** `autoresearch-bench-s42`, `frontier-ai-lit-2026`, `theory-yield-q2`, `theory-yield-q4`
- **Kind:** has its own code (below)

**Hypothesis:** Seeding with semantic/keyword search and expanding 2-hop forward (citing) and backward (referenced) citation neighborhoods over OpenAlex/arXiv lifts literature recall dramatically over flat search.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`benchmarks/autoresearch-bench/mechanisms/snowball.py`](../../benchmarks/autoresearch-bench/mechanisms/snowball.py)
- [`benchmarks/autoresearch-bench/stage1_snowball.py`](../../benchmarks/autoresearch-bench/stage1_snowball.py)
- [`benchmarks/autoresearch-bench/stage1_snowball_append.py`](../../benchmarks/autoresearch-bench/stage1_snowball_append.py)
- [`benchmarks/autoresearch-bench/test_mech_snowball.py`](../../benchmarks/autoresearch-bench/test_mech_snowball.py)

These files stay inside `benchmarks/autoresearch-bench/` because the mechanism framework (`lit_search.py`, `mechanisms/`) imports them from there.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
