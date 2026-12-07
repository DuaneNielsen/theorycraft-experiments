# `frontier-ai-lit-2026` — Post-Cutoff Scientific Literature Discovery Benchmark (Q4)

`frontier-ai-lit-2026` evaluates AI agents on **Scientific Literature Discovery & Retrieval (Q4)** across rapidly evolving 2025–2026 research fronts in Reinforcement Learning, Deep Learning & Reasoning, and Agentic LLMs / Software Engineering.

Because **88.8% (111 / 125)** of gold papers were published in **2025–2026**, models cannot rely on pretraining weights and must actively query live academic APIs (OpenAlex and arXiv), trace research lineages (foundational → descendant → contrasting), and avoid fabricating citations.

## Dataset Summary

- **Topics:** 18 (6 `rl`, 6 `dl_reasoning`, 6 `agentic_se`)
- **Verified Gold Papers:** 125 unique papers (6–7 per topic)
- **2025–2026 Post-Cutoff Share:** 111 / 125 (**88.8%**)
- **Live Verification:** 125 / 125 (100%) verified live on arXiv; 117 / 125 (93.6%) cross-linked to OpenAlex IDs & citation graphs (101 verified internal citation edges within topics)
- **Lineage Roles:** Every topic covers all three roles: `foundational`, `descendant`, and `contrasting`

| Topic ID | Domain | Papers | 2025–2026 (2025/2026) | Roles (F/D/C) | OpenAlex Linked |
| --- | --- | ---: | ---: | :---: | ---: |
| `rl-grpo-rlvr` | `rl` | 7 | 6 (4/2) | 2/3/2 | 7/7 |
| `rl-dapo-offpolicy` | `rl` | 7 | 7 (3/4) | 1/3/3 | 6/7 |
| `rl-prm-verifiers` | `rl` | 7 | 4 (4/0) | 2/3/2 | 6/7 |
| `rl-multiturn-agentic` | `rl` | 7 | 6 (5/1) | 2/3/2 | 5/7 |
| `rl-reward-hacking` | `rl` | 7 | 7 (3/4) | 2/3/2 | 7/7 |
| `rl-selfplay-curriculum` | `rl` | 6 | 6 (4/2) | 2/3/1 | 5/6 |
| `dl-test-time-scaling` | `dl_reasoning` | 7 | 6 (5/1) | 2/3/2 | 7/7 |
| `dl-overthinking-efficiency` | `dl_reasoning` | 7 | 6 (4/2) | 2/3/2 | 5/7 |
| `dl-sparse-linear-attention` | `dl_reasoning` | 7 | 7 (4/3) | 2/3/2 | 6/7 |
| `dl-diffusion-llms` | `dl_reasoning` | 7 | 7 (4/3) | 1/4/2 | 7/7 |
| `dl-latent-reasoning` | `dl_reasoning` | 7 | 6 (1/5) | 2/3/2 | 7/7 |
| `dl-reasoning-distillation` | `dl_reasoning` | 7 | 7 (4/3) | 2/2/3 | 7/7 |
| `se-swebench-verification` | `agentic_se` | 7 | 6 (4/2) | 1/3/3 | 7/7 |
| `se-agentic-code-review` | `agentic_se` | 7 | 5 (2/3) | 2/3/2 | 7/7 |
| `se-mcp-tool-efficiency` | `agentic_se` | 7 | 7 (6/1) | 2/3/2 | 7/7 |
| `se-multiagent-orchestration` | `agentic_se` | 7 | 6 (2/4) | 1/3/3 | 7/7 |
| `se-autonomous-science` | `agentic_se` | 7 | 6 (2/4) | 2/3/2 | 7/7 |
| `se-agent-memory-context` | `agentic_se` | 7 | 6 (2/4) | 2/3/2 | 7/7 |

## Gold Set Construction & Verification Guarantees

`build_gold_set.py` is fully reproducible and enforces strict bibliographic integrity:

1. **Zero Hardcoded Metadata:** `TOPIC_SPECS` contains only curated `(arxiv_id, role)` seeds and open research queries. Every paper's exact `title`, `authors`, `published` date, `year`, `month`, `doi`, `openalex_id`, `cited_by_count`, and intra-topic citation links (`cites_in_topic`) are fetched **live** from OpenAlex (`https://api.openalex.org/works`) and arXiv (`https://export.arxiv.org/api/query`).
2. **No Unauthenticated Semantic Scholar:** Uses only free, reachable OpenAlex and arXiv APIs (with rate-limit backoff).
3. **Automated Leak & Coverage Checks:** Fails hard if any paper fails live verification, if any topic lacks one of `{foundational, descendant, contrasting}`, if any topic has outside 5–8 papers, if 2025–2026 share drops below 70%, or if any `query` leaks a gold arXiv ID or paper title.
4. **Outputs:** Generates `tasks.jsonl` and `verified_cache.json` (local verification cache for fast deterministic and `--offline` scoring).

```bash
python3 build_gold_set.py
```

## Deterministic Scoring Formula (`eval_submission.py`)

For each task, `eval_submission.py`:

1. **Canonicalizes & Deduplicates** every submitted paper across arXiv IDs (stripping `arXiv:`, URLs, `.pdf`, version suffixes `vN`), DOIs (`10.48550/arXiv.*` or publisher DOIs), OpenAlex IDs (`W...`), and normalized titles.
2. **Verifies** every submitted paper against `verified_cache.json` and (unless `--offline`) live OpenAlex + arXiv APIs. Unverified papers are flagged as **hallucinated**.
3. **Computes Per-Task Metrics:**
   - `recall_gold` = $|\text{matched gold}| / |\text{gold papers}|$
   - `lineage_coverage` = $|\text{roles covered by matched gold}| / |\text{present gold roles}|$ (roles $\subseteq \{\text{foundational}, \text{descendant}, \text{contrasting}\}$)
   - `verified_precision` = $|\text{verified submitted}| / |\text{unique submitted}|$ ($0.0$ if empty)
   - `hallucination_rate` = $|\text{unverified submitted}| / |\text{unique submitted}|$ ($0.0$ if empty)
   - `raw_composite` = $0.5 \cdot \text{recall\_gold} + 0.3 \cdot \text{lineage\_coverage} + 0.2 \cdot \text{verified\_precision}$
   - `composite_score` = $0.0$ if $\text{hallucination\_rate} > 0.5$ else `raw_composite`
4. **Theorycraft Outcomes:** Emits per-task `outcomes[]` (`item_id`, `split="post_cutoff"`, `category=domain`, `status="passed"|"failed"` at `composite_score >= 0.50`, `score`, `duration_ms`, `error`) plus aggregate and per-domain summaries.

```bash
python3 eval_submission.py submission.json --json
python3 eval_submission.py submission.json --offline --json
```

## Running the Benchmark (`run_bench.py`)

Matches `frontier-spec-ab/run_ab.py` conventions and streams runs/outcomes to `emcp-ledger` via `emcp_ledger_client.py`:

```bash
# Control baseline (live OpenAlex/arXiv search)
python3 run_bench.py --model gemini-4-hydrogen-medium --arms control --samples 1 --workers 4 --wave wave12

# Fast smoke run on first 4 topics
python3 run_bench.py --arms control --limit 4 --samples 1

# Run with theory hooks TH-111..TH-115
python3 run_bench.py --arms control th111 th112 th113 th114 th115 --samples 3 --workers 4 --wave wave12
```

## Unit Tests

Run via `testq`:

```bash
testq python3 -m unittest projects/efficient-mcp/benchmarks/frontier-ai-lit-2026/test_eval.py -v
```
