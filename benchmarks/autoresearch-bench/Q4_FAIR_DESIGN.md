# Q4 fair-test design: TH-111..TH-115 re-test on autoresearch-bench

Task `Q4-T7-METHOD-AUDIT` (initiative `Q4-LIT-DISCOVERY`). Written 2026-12-06 against `drive/q4-lit-discovery` at
`de7d956e3`. This document does two things:

1. It audits the Q4 run (`LOG.md` "Queued: Q4 methodology audit", lines 2367-2387). Each concern is confirmed or
   refuted against code lines and run artifacts.
2. It fixes the design of the re-test. That covers one deterministic mechanism per theory, a fidelity check per task,
   the cross-cutting protocol, the budget, and the analysis. The analysis is pre-registered here, before any full run.

**Budget ruling (Duane, 2026-12-06):** the whole re-test is capped at about **$150**. It runs as a 3-task fidelity
smoke per arm (under $15), then the full run: N=4 per arm for CONTROL plus 5 arms, 24 runs at about $5.50 each. Local
models on devhost are allowed. Paid services beyond the agent itself are not. Each mechanism below says how it fits the
budget, and where the faithful version does not fit it says so and names the cheapest faithful version.

Evidence sources:

- Code: `lit_search.py`, `run_bench.py` and `results-db/agent_cli.py`, all at `de7d956e3`.
- Run artifacts: `results/*.json` and `*_analysis.md` on both benchmarks.
- Per-task workspaces from the counted runs: `/tmp/emcp-lit26-q4g/*`, `/tmp/emcp-arb-q4/*` and
  `/tmp/emcp-arb-q4g-*/*`. Each holds `.lit_search_log.jsonl` (every CLI call) and `agent_stream.jsonl` (the full
  transcript). These live in `/tmp` and will not survive a reboot. The numbers below were computed from them on
  2026-12-06 by `audit/q4_audit_calls.py` and `audit/q4_audit_discards.py`, both committed alongside this file.
- Theory Cards. TH-111..TH-115 have **no Theory Card in `LOG.md`**: `LOG.md` carries only the Q4 verdict section. The
  cards live in Theorycraft (`GET :4190/api/v1/theories`, read-only here), which supplies the hypothesis, the
  `reference_citation` and the `reference_url`. Each source paper was read through
  `lit_search.py get-work <arxiv_id>`.

## 1. Source-paper check (theory card vs the paper it cites)

| theory | card's reference_url | what that arXiv ID actually is | match |
|---|---|---|---|
| TH-111 | 2604.25256 | AutoResearchBench (the benchmark) | **no** |
| TH-112 | 2601.03260 | SciNet, a relation-aware retrieval benchmark | partial |
| TH-113 | 2605.29234 | Sahu et al., bibliography-expansion search | **no** |
| TH-114 | 2409.13740 | PaperQA2 (FutureHouse) | yes |
| TH-115 | 2411.14199 | OpenScholar (AI2/UW, Nature 2026) | yes |

- **TH-111 and TH-113 have misattributed sources.** TH-111's URL is the benchmark paper itself. The paper that tests
  the TH-111 mechanism is the one filed under TH-113: 2605.29234 (Sahu, Charlin, Pal, "Rethinking Literature Search
  Evaluation"). Its Deep Research pipeline expands retrieved results breadth-first along their bibliographies and
  raises RollingEval recall from below 20% to above 80%. That is the snowball mechanism plus an AI re-ranker.
- **TH-113 has no real source paper.** "Academic Genealogy & Stylometric Lineage Discovery (2026)" does not resolve.
  The nearest real evidence is Sahu et al.'s co-authorship finding: human reference lists are 2.5x more likely than
  AI re-rankers to cite a direct collaborator. That supports co-author/lab expansion as a way to reach
  human-curated paper sets.
- **TH-112's source is a benchmark, not a method.** SciNet evaluates relation-aware retrieval agents. The card's
  mechanism (bibliographic coupling plus co-citation personalised PageRank fused with semantic embeddings) is
  classical bibliometrics: Kessler coupling, Small co-citation, and PageRank with a personalisation vector. The design
  below implements it from those definitions.
- **Recommendation (not applied; Theorycraft is read-only for this task):** set TH-111's `reference_url` to
  2605.29234, and mark TH-113 as having no direct source paper.

## 2. Audit of the queued concerns

Verdict key: **confirmed**, **refuted**, or **partly** (part confirmed, part refuted). Evidence is listed under each table.

### 2.1 Cross-cutting

| # | concern | verdict |
|---|---|---|
| C1 | Theories tested as prompts to Sonnet, not as published systems | confirmed |
| C2 | Gate checks only that calls happened | confirmed, and worse |
| C3 | Same 15-min wall limit squeezed heavy protocols | **refuted** |
| C4 | Power: N=4 vs N=3 | confirmed |
| C5 | CONTROL not interleaved with treatments | confirmed |
| C6 | frontier saturated; ARB arms picked by rank on it | confirmed |
| C7 | log_gap_score coarse; pooled CI is normal-z on a clamped logit | confirmed |

- **C1.**
  - The whole treatment is a prompt block (`autoresearch-bench/run_bench.py:139-203`) over seven API commands
    (`lit_search.py:506-535`: search-arxiv, search-openalex, get-work, citations, related, author-works, verify-id).
  - No graph algorithm, full-text index or rerank model exists anywhere in the harness.
- **C2.**
  - `PROTOCOL_RULES` (`lit_search.py:407-413`) and `check_protocol` (`lit_search.py:436-499`) count logged calls
    only. They never check that a call's output reached the agent.
  - Agents ran the required calls with their output thrown away (`> /dev/null`) and then ran `protocol-check`
    straight after. Example: `/tmp/emcp-lit26-q4g/th111_snowball-s1/rl-dapo-offpolicy`, where the hop-2 calls on
    2610.20814 and 2603.01162 went to `/dev/null` immediately before `protocol-check`.
  - The gate-satisfying calls were made in the same sessions as real work. This is the shortest route through a gate
    that asks for a count, not deliberate deception, and it means compliance 1.00 does not show that the mechanism
    shaped the answer. The table below counts tasks with at least one discarded lit_search call:

| run set (gated q4g) | tasks | tasks with discarded call | discarded calls |
|---|---|---|---|
| frontier TH-111 | 72 | 19 | 25 |
| frontier TH-112 | 72 | 38 | 71 |
| frontier TH-113 | 72 | 16 | 31 |
| frontier TH-114 | 72 | 5 | 11 |
| frontier TH-115 | 72 | 0 | 0 |
| ARB TH-112 | 160 | 71 | 162 |
| ARB TH-113 | 160 | 37 | 59 |
| ARB TH-115 | 160 | 30 | 87 |
| ARB CONTROL (q4) | 154 | 27 | 109 |

  - CONTROL discards outputs too (mostly piped search loops). A discard is harmless for a search but fatal for a
    mechanism step.
  - Real two-hop expansion, meaning a hop-2 call on a paper that appeared in a hop-1 output, could be traced in only
    1 of 72 frontier TH-111 tasks. Hop-1 outputs were mostly filtered through `grep`/`head`/inline Python, so this is
    a lower bound. Still, "2-hop" was not verifiably executed.
- **C3, refuted.**
  - The limit is **900 s per task (per topic)**, not per run: `autoresearch-bench/run_bench.py:524`,
    `frontier-ai-lit-2026/run_bench.py:512`.
  - No arm came near it. Frontier q4g topic agents averaged 28-51 s (max 189.5 s, TH-115-s4). ARB q4g tasks averaged
    53-79 s (max 439.7 s, TH-113-s3). Every counted run had 0 timeouts (`topic_timeouts`/`task_timeouts` in
    `results/q4g_treatments.json` and `results/q4_control.json`).
  - The agents stopped on their own, far inside the limit. TH-111's HARM is **not** a time squeeze. Its token ratio
    (1.12-1.36x) reflects longer citation lists, which the wall limit never cut off.
- **C4.**
  - ARB CONTROL s1 is `invalid` (Theorycraft run `arb-q4-control-s1-claude-sonnet-5-5`: a 400 misread as an outage),
    which leaves 3 CONTROL runs.
  - CONTROL composites are 0.2263, 0.1961 and 0.2282 (SD about 0.018). TH-115's spread (0.123-0.231) is three times
    that.
- **C5.**
  - ARB CONTROL sample dirs were last written 18:57-19:23; the q4g treatments ran 19:47-20:13 (`/tmp/emcp-arb-q4*`
    mtimes).
  - Frontier CONTROL ran 18:37-18:46; q4g ran around 19:18.
  - CONTROL also ran as 1 process x 6 workers, against 3 x 6 for the treatments (`q4g_arb_analysis.md`, Concurrency).
- **C6.**
  - Frontier CONTROL pass rate was 17/18 with precision 1.0. ARB received only TH-112, TH-113 and TH-115
    (`autoresearch-bench/results/`), so TH-111 and TH-114 never ran on ARB.
  - ARB has headroom: CONTROL passes 7/40, 6/40 and 7/40 (`results/q4_control.json`, `passed_tasks`), composite
    about 0.22.
- **C7.**
  - `logitClamped` clamps to [0.005, 0.995] (`results-db/ui/app.js:697-700`). The pooled verdict is DerSimonian-Laird
    with a normal-z interval, `delta ± 1.6449·se` (`app.js:715-740`).
  - `log_gap_score` is not the official scorer and is excluded from this design.

### 2.2 Per theory

| theory | concern | verdict | Q4 fair-test status |
|---|---|---|---|
| TH-111 | gate weak; HARM may be time squeeze | gate: confirmed; squeeze: refuted | not tested |
| TH-112 | no PPR computed | confirmed | not tested |
| TH-113 | closest to its card | **partly refuted** | partial |
| TH-114 | no full-text retrieval | confirmed | not tested |
| TH-115 | rerank left to agent; audit can't show | confirmed | partial (audit only) |

- **TH-111.**
  - The gate needs only `citations --direction both` on 2 seeds plus 4 distinct ids in total (`lit_search.py:408`,
    `:452-457`). Agents averaged 6.4-6.8 distinct citation ids per topic, so the count was always met while hop 2
    stayed untraceable (see C2).
  - `citations` returns at most 25 references per direction. Forward citations come back sorted by `cited_by_count`
    (`lit_search.py:327`), with no relevance ranking, and nothing ranks the pool afterwards. Sahu et al.'s pipeline
    re-ranks the expanded pool, which is where its recall gain comes from.
  - The frontier HARM (-0.047) is a verdict on unranked raw citation dumps handed to the agent, not on BFS expansion
    with reranking.
- **TH-112.**
  - No PageRank, coupling count or co-citation count is computed anywhere.
  - `related` returns OpenAlex `related_works` (`lit_search.py:334-345`), which OpenAlex computes from concepts, not
    from co-citation. The ranking was "left to the agent" (`run_bench.py:166-167`).
- **TH-113, partly refuted.**
  - `author-works` exists, but it sorts an author's works by `cited_by_count:desc` (`lit_search.py:362`). The
    hypothesis is about finding work "before it accumulates citations", so the tool surfaces the old, famous papers
    and hides exactly the recent ones the theory targets.
  - Author resolution takes the first search hit with no disambiguation (`lit_search.py:354-360`).
  - There is no co-author or institution expansion, so no lab tree was ever built.
- **TH-114.**
  - No full-text access exists in lit_search. Abstracts are cut to 1200 characters (`lit_search.py:223`, `:262`), and
    citation, related and author results carry none (`:316-367`).
  - The gate checks only for at least 6 queries including one contrast query (`:411`), which is the query-refinement
    half alone.
  - Every arm, CONTROL included, had `WebFetch` (`agent_cli.py:26`). CONTROL fetched PDFs or arXiv HTML in 6-10 of
    its 40 tasks per run. So full text was available ad hoc in **every** arm, and it was never the treatment.
- **TH-115.**
  - The rerank step is a prompt line ("explicitly score and rerank", `run_bench.py:196`) with no model behind it.
  - The audit ran: verify-id was called 295-313 times per ARB run.
  - CONTROL never hallucinated: `verified_id_rate` is 1.0 in every ARB CONTROL run (`results/q4_control.json`), and
    the frontier `mean_hallucination_rate` is 0.0. The audit's headline claim, eliminating hallucinated citations,
    therefore has nothing to remove on either benchmark.

**Net:** no Q4 verdict is a fair test of its theory. TH-111's "rejected" status rests on a mechanism that never ran
and should be reopened as untested. TH-113 and TH-115 were partly tested.

## 3. Cross-cutting design (fixed)

1. **Benchmark.** Use autoresearch-bench `tasks.jsonl` (40 tasks: 20 Deep, 20 Wide, seed 42), unchanged.
   frontier-ai-lit-2026 is dropped as saturated.
2. **Scorer.**
   - Official `lit_discovery_eval` (`results-db/scorers/lit_discovery_eval.mjs`) over `eval_submission.py`
     outcomes: composite = 0.5·Deep Acc@1 + 0.5·Wide IoU.
   - Two harness fixes come first. Persist `per_task_score`, which is null in every row of `results/q4_control.json`
     today. And record the per-task mechanism trace.
3. **Arms are CONTROL plus a mechanism.** Every arm gets the identical CONTROL prompt and the identical tool set,
   WebFetch included as before. A treatment adds exactly one deterministic `lit_search.py` subcommand and one
   instruction to run it on its own seeds and use its output. Nothing else in the prompt changes.
4. **Same wave, interleaved and randomised.**
   - One wave, `q5`, holds 6 arms x 4 samples = 24 runs in **4 blocks**. Each block runs all 6 arms concurrently,
     1 run each, with `--workers 3` (18 agents in flight, within the 3x6 load that showed no `arxiv_busy`).
   - Within a block, the assignment of arms to process slots is shuffled with seed `20261207 + block`. Blocks run in
     sequence.
   - Every arm therefore sees the same API state and cache warmth in every block.
   - If the budget runs out mid-wave, the run stops at a block boundary, which leaves a balanced N=k.
5. **Compute, matched where possible and recorded always.**
   - All arms keep the same 900 s per-task limit. It never bound in Q4 (C3).
   - Mechanism tools return a compact top-K list, so agent tokens stay near CONTROL.
   - Each run records `tokens`, `cost_usd` and `num_turns` as before, plus, per task, the mechanism's OpenAlex call
     count and its local GPU-seconds (in the trace).
   - Pre-declared cost knob: if an arm's smoke cost per task exceeds 1.25x CONTROL's, lower that tool's printed top-K
     (25 → 15) **before** the full run. After the full run starts, nothing is tuned.
6. **Fidelity is checked per task.** The tool writes `.mechanism/<cmd>-<n>.json` (inputs, parameters, intermediate
   counts, ranked output) and prints `MECHANISM_OUTPUT <sha8>` with its top-K. A task is *mechanism-executed* when
   both of the following hold:
   - the trace meets the arm's structural check (below);
   - the `MECHANISM_OUTPUT <sha8>` line appears inside a `tool_result` in `agent_stream.jsonl`, which shows the output
     reached the agent and was not sent to `/dev/null`. This is an ordinary consistency check against the C2 shortcut.

   The run-level fidelity rate is reported for every run. In-run, `protocol-check` reports missing steps exactly as
   today.
7. **Exclusions** are limited to the existing harness validity rules: outage markers, leak suspects, and harness or
   runner errors. Low fidelity does **not** exclude a run from the primary analysis (intention-to-treat). It is
   reported, and it drives the per-protocol secondary analysis.

## 4. Per-theory mechanisms

Shared, deterministic, local:

- OpenAlex through the existing keyed, cached client.
- Embeddings: `nomic-ai/nomic-embed-text-v1.5`, already in the devhost HF cache.
- GPU: one RTX 4090 (24 GB, about 4 GB in use).

New Python dependencies go in a benchmark venv (gitignored): `sentence-transformers`, `networkx` (already present),
`paper-qa`, `pypdf`.

### TH-111: 2-hop citation snowball with reranking (after Sahu et al. 2605.29234)

- **Mechanism that must run.** Breadth-first expansion along bibliographies for two hops, starting from the agent's
  seeds, with the expanded pool ranked against the task question.
- **Tool:** `lit_search.py snowball --seeds <id,...>`, taking 2-5 seeds. Hops and widths are hard-coded so the agent
  cannot run a shallower version.
  - Hop 1: references plus forward citations of each seed, up to 50 each. Forward citations are requested by
    publication date, not `cited_by_count`.
  - Embed title and abstract for every hop-1 node, score by cosine similarity to `TASK.json.question`, and take the
    top 10 as the hop-2 frontier.
  - Hop 2: references plus citations of those 10, up to 50 each.
  - Pool = hop 1 ∪ hop 2 minus seeds, ranked by similarity. Print the top 25 (title, year, id, hop, score).
- **Fidelity:** the trace shows ≥2 seeds, ≥8 hop-2 expansions (or every hop-1 node if fewer exist), a hop-2 pool of
  at least 1, and the sentinel present in the transcript.
- **Faithfulness gap.** Sahu et al. expand from a full query paper and rerank with an LLM. ARB gives a text question,
  so seeds come from the agent's search, and the reranker is a local embedding (the same fit as TH-115). The
  published code is not on PyPI, so this is a faithful reimplementation of the BFS plus rerank.
- **Budget.** About 30 OpenAlex calls per call. At the measured ~$0.0004 per keyed call, that is under $0.01 per task,
  under $0.40 per run and $0 for GPU. Agent tokens: one 25-row list replaces several 50-row `citations` dumps, so
  ≤1.0x CONTROL tokens is expected.

### TH-112: Bibliographic coupling + co-citation personalised PageRank

- **Mechanism that must run.** A citation graph around the anchors. PPR personalised on the anchors is computed over
  it and fused with semantic similarity.
- **Tool:** `lit_search.py cocite-ppr --anchors <id,...>`, taking 3-5 anchors.
  - Graph = anchors + their references + their citers (up to 100 per anchor, with `select=referenced_works`, so the
    citers' own reference lists arrive in the same call).
  - Edges are citations, made symmetric.
  - Scores per candidate:
    - `networkx.pagerank(alpha=0.85, personalization=uniform over anchors)`;
    - the bibliographic-coupling count (shared references with the anchors);
    - the co-citation count (papers citing both the candidate and an anchor).
  - Final rank = reciprocal-rank fusion of PPR, coupling, co-citation and nomic similarity to the question. Print the
    top 25 with all four components.
- **Fidelity:** the trace shows ≥3 anchors, ≥200 graph nodes (or all available), PPR converged (iterations < 100),
  non-zero co-citation for at least one candidate, and the sentinel present.
- **Faithfulness gap.** None for the mechanism as the card states it. SciNet provides the task framing, not code.
- **Budget.** About 3 OpenAlex calls per anchor, under $0.01 per task. PPR on a few thousand nodes takes under 1 s on
  CPU. About 1.0x CONTROL tokens.

### TH-113: Author / lab tree (co-authorship and institution lineage)

- **Mechanism that must run.** From the seed papers' authors, expand to their works sorted by **recency**, then to
  their frequent co-authors and their shared institution, and rank the resulting tree against the question.
- **Tool:** `lit_search.py lineage --seeds <id,...>`, taking 1-3 seed papers.
  - Authors of the seeds are resolved by OpenAlex author id from the work record. There is no name search, which
    fixes the first-hit problem at `lit_search.py:354-360`.
  - Each author's works come back sorted by `publication_date:desc`, up to 50.
  - Take the top 5 co-authors by co-occurrence and fetch their works (up to 30 each, by date).
  - Add works from the seeds' `last_known_institutions`, filtered to the seed's primary topic (up to 50).
  - Rank by nomic similarity, keep the author path for each node, and print the top 25 with path and year.
- **Fidelity:** the trace shows ≥2 resolved author ids, ≥3 co-author expansions, a recency-sorted fetch, and the
  sentinel present.
- **Faithfulness gap.** Advisor/student edges have no open data source for ML: OpenAlex has no advisor relation, and
  Mathematics Genealogy covers almost no ML. Co-authorship plus institution is the cheapest faithful lab tree. This is
  stated as a limit of the test.
- **Budget.** About 12 OpenAlex calls per task, under $0.01 per task. About 1.0-1.2x CONTROL tokens (Q4 TH-113 ran at
  1.19x).

### TH-114: Full-text RAG with query refinement (PaperQA2, published implementation)

- **Mechanism that must run.** Full-text chunk retrieval over candidate papers, using PaperQA2's evidence step
  (`gather_evidence`): embed the chunks, take the top-k, then run an LLM relevance-scored contextual summary (RCS) on
  each chunk. The candidates come from the agent's refined queries.
- **Tool:** `lit_search.py fulltext-rag --papers <id,...> --question-file TASK.json`, taking up to 12 candidates and
  run at most 3 times per task.
  - Downloads each arXiv PDF (rate-paced, cached and shared).
  - Runs `paperqa` (PyPI `paper-qa` 2026.8.12) `Docs.aadd` plus `Docs.aget_evidence` with settings `embedding =
    st-nomic-ai/nomic-embed-text-v1.5`, `summary_llm = openai/qwen3.5-9b`, and `evidence_k = 10`.
  - The `summary_llm` is served by a local `llama-server` (Qwen3.5-9B GGUF, already cached; `-np 6`, temperature 0).
  - Prints per paper: max RCS score, best evidence snippet with page, and a matched-constraint list.
- **Fidelity:** the trace shows ≥3 PDFs parsed into ≥1 chunk each, ≥10 RCS calls with scores, and the sentinel
  present. The query-refinement half keeps the existing rule (`lit_search.py:411`).
- **Faithfulness gap, and why.** Published PaperQA2 runs RCS on a frontier LLM. At Sonnet prices that is roughly
  10-30 summary calls per question, about $0.3-1 per task or $12-40 per run, and it does not fit $150. The cheapest
  faithful version keeps the PaperQA2 pipeline and code and swaps only the summary model to local Qwen3.5-9B. A
  negative result is then about "PaperQA2 with a 9B summariser", and the write-up must say so.
- **Budget.** $0 API. GPU is about 10-40 s per call (12 PDFs x ~30 chunks embedded, plus 10 RCS calls of ~1k tokens).
  Under 18 concurrent agents, `llama-server` queues, so wall time rises but stays far inside 900 s. Agent tokens:
  the printed digest is about 3k tokens, so 1.0-1.1x CONTROL is expected.

### TH-115: Retrieve, rerank with OpenScholar's reranker, then API audit

- **Mechanism that must run.** A cross-encoder rerank of the full candidate pool against the question, followed by
  verify-id on every submitted paper (the existing audit).
- **Tool:** `lit_search.py rerank --candidates-from-log`. It takes every paper returned by this task's earlier search
  calls (≥30 required) and scores (question, title + abstract) with `OpenSciLM/OpenScholar_Reranker`, the
  bge-reranker-large fine-tune that ships with OpenScholar, locally in fp16. It prints the top 25 with scores.
  `verify-id` stays mandatory (`lit_search.py:412`).
- **Fidelity:** the trace shows ≥30 candidates scored and the model id; every submitted id appears in the rerank
  trace or in a later verify-id; the sentinel is present.
- **Faithfulness gap.** OpenScholar's 45M-paper peS2o datastore and its self-feedback generation loop do not fit and
  are out of scope. The test covers OpenScholar's rerank stage over API retrieval. **The audit half cannot be tested
  on ARB at any budget:** CONTROL's `verified_id_rate` is already 1.0. The cheapest test that could show it is a
  closed-book or no-verify CONTROL variant that does hallucinate. That variant is not in this $150 wave; it is a
  separate proposal.
- **Budget.** Reranker inference takes about 1-2 s per task on the 4090; $0 API. About 1.0x CONTROL tokens.

## 5. Budget

| item | runs | est. $ |
|---|---|---|
| fidelity smoke (3 tasks x 6 arms) | 6 | 3-5 |
| one smoke re-run after fixes | 6 | 3-5 |
| full wave q5 (4 blocks x 6 arms) | 24 | 130-136 |
| **total** | 36 | **136-146** |

- The per-run estimate comes from ARB CONTROL `cost_usd`: 5.39, 5.69, 5.81 and about 5.6 (`results/q4_control.json`),
  so about $0.14 per task. The Q4 treatment cost ratios were 0.92-1.07 (`q4g_arb_analysis.md`).
- **Smoke.** Use the first two Deep-positive tasks and the first Wide task in `tasks.jsonl`. Each arm must reach 3/3
  mechanism-executed tasks and stay at or under 1.25x CONTROL's smoke cost per task before the wave starts. Smoke
  runs are written to the ledger as `invalid` (`failure_category=smoke`) and never scored.
- **Hard stop.** The runner sums `cost_usd` across the wave and halts at the next block boundary once the total would
  pass $150.

## 6. Pre-registered analysis (fixed before any full run)

- **Primary.** For each of TH-111..TH-115 vs CONTROL, compute the Theorycraft `score_runs` verdict on
  `lit_discovery_eval`, model `claude-sonnet-5-5`, Welch CI90, wave `q5` only (N=4 vs 4).
  - SIGNIFICANT_GAIN (CI90 lower bound > 0) confirms.
  - SIGNIFICANT_HARM (upper bound < 0) rejects.
  - NOISE is inconclusive. The house CI90 rule applies with no multiplicity correction, and with 5 comparisons this
    is stated next to every verdict.
- **Expected resolution.** With CONTROL SD about 0.018 (Q4), the CI90 half-width at 4 vs 4 is about 0.025-0.03. If an
  arm is as noisy as Q4 TH-115 (SD about 0.05), it rises to about 0.06. Effects smaller than that are reported as
  NOISE, not as "no effect".
- **Secondary, reported but not decisive:**
  - a task-paired delta, meaning the per-task mean over samples, arm minus CONTROL, across 40 tasks, with a bootstrap
    CI90 (10,000 resamples, seed 20261207);
  - Deep Acc@1 and Wide IoU separately;
  - **mechanism recall**, the fraction of gold papers present in the mechanism's ranked output (from the trace,
    scored offline). It separates "the mechanism did not surface it" from "the agent did not pick it";
  - fidelity rate;
  - token, cost and GPU-second ratios;
  - a per-protocol re-score restricted to mechanism-executed tasks.
- **No peeking.** Nothing is scored in Theorycraft until all completed blocks are in. Neither the smoke results nor
  any partial block change a mechanism parameter.
- **Theory status updates** follow only the primary verdict. TH-111's Q4 "rejected" is reopened as *untested* before
  the wave, because the Q4 mechanism never ran (section 2.2).

## 7. Work before the wave

1. Fix the TH-111 and TH-113 references in Theorycraft (section 1). This needs write access, so it is not done here.
2. Implement `snowball`, `cocite-ppr`, `lineage`, `fulltext-rag` and `rerank` in `lit_search.py`, each with
   `.mechanism/` traces and the stdout sentinel. Extend `check_protocol` with the per-arm structural checks, and add
   unit tests.
3. Add the transcript sentinel check and `per_task_score` persistence to `run_bench.py`, and add the block-randomised
   wave mode with the cost stop.
4. Start `llama-server` (Qwen3.5-9B) for TH-114, and download `OpenScholar_Reranker`.
5. Run the smoke, then the wave, then the analysis exactly as in section 6.
