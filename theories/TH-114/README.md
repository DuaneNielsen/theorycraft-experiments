# TH-114: Multi-Phase Full-Text RAG + Query Refinement (PaperQA2)

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q4
- **Paper:** PaperQA2: Language Agents Achieve Superhuman Synthesis of Scientific Knowledge (FutureHouse, arXiv:2409.13740) <https://arxiv.org/abs/2409.13740>
- **Benchmarks it ran on:** `autoresearch-bench-s42`, `frontier-ai-lit-2026`, `theory-yield-q2`, `theory-yield-q4`
- **Kind:** has its own code (below)

**Hypothesis:** Iterative query reformulation combined with full-text section inspection and contradiction/negative-result hunting improves lineage coverage and contrasting-paper recall.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`benchmarks/autoresearch-bench/mechanisms/fulltext_rag.py`](../../benchmarks/autoresearch-bench/mechanisms/fulltext_rag.py)
- [`benchmarks/autoresearch-bench/test_mech_fulltext_rag.py`](../../benchmarks/autoresearch-bench/test_mech_fulltext_rag.py)

These files stay inside `benchmarks/autoresearch-bench/` because the mechanism framework (`lit_search.py`, `mechanisms/`) imports them from there.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
