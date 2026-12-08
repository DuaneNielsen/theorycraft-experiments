# Stage 1 CONTROL baseline (mechbench)

Replaces the agent-based CONTROL. Deterministic, LLM-free retrieval. Written 2026-12-06 (PST) against code commit
`5aca162c8` (run 2026-12-07T07:00:10+00:00, tree dirty in the bench dir: mechbench.py and its tests were not yet committed).

## What it is

TH-111..TH-115 are retrieval mechanisms, so Stage 1 measures retrieval directly, with no LLM call and no agent.
`mechbench.py` does two things and keeps them apart:

1. `seeds`: for each of the 40 tasks (20 Deep, 20 Wide in `tasks.jsonl`) build a query from the question text,
   run plain keyword search through `lit_search.search_openalex`, and keep the top 100 deduped results as the
   task's ranked list. All 40 lists are written to `data/mechbench_seeds.json`: the fixed SEED set every
   mechanism arm starts from. This step is blind to gold: `load_public_tasks` hands it only `task_id`, `type`
   and `question`. `verified_cache.json` is never read.
2. `score`: score that ranking against gold with `eval_submission`'s own matching (`extract_gt_papers`,
   `papers_match`, `score_task`). Gold is read only here. Output: `results/mechbench_control.json` (per-task and
   aggregate) and `results/mechbench_control.md` (tables).

CONTROL is the plain search ranking itself. Reproduce:

```bash
export OPENALEX_API_KEY="$(secret get example.openalex-api-key)"
python3 mechbench.py seeds        # data/mechbench_seeds.json (40 OpenAlex calls, ~2.5 min)
python3 mechbench.py score        # results/mechbench_control.{json,md}
python3 mechbench.py compare a.json b.json   # determinism diff of two seeds files
testq python3 -m pytest -q test_mechbench.py
```

## Why it replaces the agent CONTROL

The Q4 agent CONTROL ran about 1,467 `claude -p` sessions for about $162 API-equivalent, and the Q4 arms were not
valid tests of the theories (`Q4_FAIR_DESIGN.md` section 2: the mechanisms never ran as specified, so the arms
compared agents, not mechanisms). A retrieval mechanism can be measured directly: same seeds in, ranked list out,
scored against gold. That is a few dozen API calls, no model variance and no agent behaviour to confound.
The old agent results in `results/q4_*.json` are not comparable to these numbers and are not a baseline for anything.

## Query rule (QR1, same for every task, fixed before gold was scored)

1. Take the task question; NFKD-fold to ASCII and lowercase.
2. Tokens are maximal runs of `[a-z0-9]` (hyphens and apostrophes split words).
3. Drop tokens shorter than 3 characters and tokens in the fixed `STOPWORDS` list in `mechbench.py` (English function
   words plus question boilerplate: paper, research, study, title, proposed, ...).
4. Drop repeated tokens, keep the first occurrence.
5. Keep the first 24 tokens.
6. OpenAlex query = the tokens joined with ` OR `. OpenAlex search is conjunctive: the plain 24-word string returned
   0 to 9 hits, so OR-joining is what makes it a ranked keyword search. Per-page 100, no year filter.

Example (arb-deep-001): the QR1 keyword string of that task's question (not shipped; `fetch_data.sh` rebuilds the questions, and `mechbench.build_query` derives it)

Sources: **OpenAlex only.** The agent CONTROL prompt names both `search-openalex` and `search-arxiv`. From this host the
arXiv API answers one request and then HTTP 429 with minutes of backoff, after which `lit_search.search_arxiv` silently
falls back to OpenAlex (measured: 106 s for one query, 3 results). An arXiv leg would be slow, non-reproducible and
silently mixed with OpenAlex, so it is off. The code supports it (`--sources openalex,arxiv`, same tokens space-joined,
RRF k=60 fusion, loud failure instead of fallback) but it was not run and these numbers do not include it.

Ranking: OpenAlex relevance order, deduped by arXiv id, DOI or normalized title, top 100 (OpenAlex returned 69 to 100
unique per task; 3811 candidates in total).

## Reproducibility

- Seeds file meta records the query rule, date, git HEAD, dirty flag and HTTP counters.
- API calls for the committed seeds: **40 OpenAlex, 0 arXiv**, 0 cache hits (keyed, fresh cache).
- Determinism check: two independent live runs (two empty cache dirs, 40 calls each) gave **identical** queries and
  rankings on all 40 tasks (`mechbench.py compare`: 0 differing tasks). A third run from cache (0 API calls, 40 cache
  hits) was also identical. OpenAlex responses are cached in `data/mechbench_cache*/` (gitignored; 7-day TTL in lit_search).
  OpenAlex's index changes over time, so a fresh run months later can differ: the committed seeds file is the baseline,
  not a re-run.
- Scorer sanity: searching a gold title directly puts gold at rank 1 through the same scoring path (checked on
  arb-deep-001..003); `test_mechbench.py` covers the scorer with injected gold.

## Numbers

Recall@k = distinct gold papers matched in the top k (1-to-1 greedy, `papers_match`) / gold count, averaged over answerable
tasks (the 2 Deep `None` tasks have no gold and are excluded from recall; they count 0 in Deep Acc@1 because plain search
never abstains). Official metric if the top-k were submitted: Deep Acc@1 on the top-1; Wide IoU on the top-k with
k = number of gold papers.

| split | tasks | R@10 | R@25 | R@50 | R@100 | MRR | any-gold@100 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| deep | 18+2 none | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0/18 |
| wide | 20+0 none | 0.021 | 0.028 | 0.053 | 0.064 | 0.164 | 9/20 |
| all | 38+2 none | 0.011 | 0.015 | 0.028 | 0.034 | 0.086 | 9/38 |

| official metric if top-k submitted | value |
| --- | --- |
| Deep Acc@1 (all 20, none tasks count 0) | 0.000 |
| Deep Acc@1 (18 answerable only) | 0.000 |
| Deep hit@1 / hit@10 (answerable) | 0.000 / 0.000 |
| Wide IoU of top-k, k = gold count | 0.011 |

| task | type | gold | R@10 | R@25 | R@50 | R@100 | 1st hit | official |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| arb-deep-001 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-002 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-003 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-004 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-005 | deep | none | - | - | - | - | - | 0.000 |
| arb-deep-006 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-007 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-008 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-009 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-010 | deep | none | - | - | - | - | - | 0.000 |
| arb-deep-011 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-012 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-013 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-014 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-015 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-016 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-017 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-018 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-019 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-deep-020 | deep | 1 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-wide-001 | wide | 6 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-wide-002 | wide | 21 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-wide-003 | wide | 2 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-wide-004 | wide | 9 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-wide-005 | wide | 20 | 0.000 | 0.000 | 0.050 | 0.050 | 35 | 0.000 |
| arb-wide-006 | wide | 6 | 0.167 | 0.167 | 0.333 | 0.333 | 2 | 0.091 |
| arb-wide-007 | wide | 8 | 0.125 | 0.125 | 0.250 | 0.375 | 1 | 0.067 |
| arb-wide-008 | wide | 4 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-wide-009 | wide | 9 | 0.000 | 0.000 | 0.111 | 0.111 | 50 | 0.000 |
| arb-wide-010 | wide | 19 | 0.053 | 0.053 | 0.053 | 0.053 | 1 | 0.027 |
| arb-wide-011 | wide | 3 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-wide-012 | wide | 8 | 0.000 | 0.125 | 0.125 | 0.125 | 12 | 0.000 |
| arb-wide-013 | wide | 4 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-wide-014 | wide | 7 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-wide-015 | wide | 8 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-wide-016 | wide | 26 | 0.038 | 0.038 | 0.038 | 0.038 | 2 | 0.020 |
| arb-wide-017 | wide | 18 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-wide-018 | wide | 3 | 0.000 | 0.000 | 0.000 | 0.000 | - | 0.000 |
| arb-wide-019 | wide | 16 | 0.000 | 0.000 | 0.000 | 0.062 | 74 | 0.000 |
| arb-wide-020 | wide | 22 | 0.045 | 0.045 | 0.091 | 0.136 | 7 | 0.023 |

Reading it:

- **Deep is 0 on every metric (0/18 answerable tasks have the gold paper anywhere in the top 100).** Deep questions are
  multi-hop and deliberately obfuscated (the target is described through other papers), so the question's words do not
  retrieve it. This is a floor, not a defect of the scorer (see sanity check). It leaves Deep no headroom to show a
  *decrease* and every Deep gain will be paired against zero.
- Wide: 9/20 tasks have any gold in the top 100; R@100 0.0642; official IoU 0.0114.
- Recall@100 is the ceiling for any mechanism that only re-ranks the seeds (TH-115, rerank); mechanisms that expand
  the pool (TH-111 snowball, TH-112 co-citation, TH-113 lineage) are measured on whether gold enters the pool at all.

## How mechanism arms will be compared

Every arm starts from the same `data/mechbench_seeds.json` and returns its own ranked list per task, scored with the
same `score_ranking`. The comparison is paired per task on the same seeds: for each metric (recall@10/25/50/100, MRR,
Deep hit@1/hit@10, official metric), the per-task difference arm minus CONTROL, then the mean difference with a
bootstrap 90% CI over tasks (10,000 resamples, seed 20261207, as in `Q4_FAIR_DESIGN.md`). Deep and Wide are reported
separately; the 2 None tasks are excluded from recall differences. An arm that cannot beat CONTROL's paired difference
CI on the metric its theory names has not shown an effect. Arms must record their own API-call counts so cost is
comparable.

## In Theorycraft

Recorded as autoresearch-bench CONTROL under model label **`no-llm-openalex-v1`** (run
`arb-mechbench-control-no-llm-openalex-v1`, N=1: it is deterministic). It is never filed under a Claude model:
Theorycraft compares within a model label, so the Sonnet agent CONTROL stays separate.
Outcomes come from `record_nollm_control.py`: a gold-blind submission (Deep top-1, Wide top-10) scored by
`eval_submission`, so the official numbers here differ slightly from the oracle-k table above.
lit_discovery_eval = 0.0056; 0/40 tasks passed; Wide IoU 0.011.
