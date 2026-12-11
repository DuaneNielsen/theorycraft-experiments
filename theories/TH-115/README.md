# TH-115: Retrieve-Rerank + Zero-Assumption API Audit (OpenScholar + CiteCheck)

- **Status (Theorycraft ledger):** `testing`
- **Question:** Q4
- **Paper:** OpenScholar: Synthesizing Scientific Literature with Retrieval-Augmented LMs (AI2/UW, arXiv:2411.14199) <https://arxiv.org/abs/2411.14199>
- **Benchmarks it ran on:** `autoresearch-bench`, `autoresearch-bench-s42`, `frontier-ai-lit-2026`, `theory-yield-q2`, `theory-yield-q4`
- **Kind:** has its own code (below)

**Hypothesis:** Pairing LLM relevance reranking with mandatory live OpenAlex/arXiv ID verification eliminates citation hallucination while boosting precision and calibrated abstention.

[`CARD.md`](CARD.md) is the protocol card: hypothesis, citation, the exact prompt or protocol, and results to date. The arm prompts as run are also in [`lib/theories_catalog.py`](../../lib/theories_catalog.py) and in the wave runners.

## Its own code

- [`benchmarks/autoresearch-bench/mechanisms/rerank.py`](../../benchmarks/autoresearch-bench/mechanisms/rerank.py)
- [`benchmarks/autoresearch-bench/stage1_th115_rerank.py`](../../benchmarks/autoresearch-bench/stage1_th115_rerank.py)
- [`benchmarks/autoresearch-bench/test_mech_rerank.py`](../../benchmarks/autoresearch-bench/test_mech_rerank.py)

These files stay inside `benchmarks/autoresearch-bench/` because the mechanism framework (`lit_search.py`, `mechanisms/`) imports them from there.

Runs cite code as `{repo, commit, path}`, with `repo` = `DuaneNielsen/theorycraft-experiments` and `path` one of the directories above.
