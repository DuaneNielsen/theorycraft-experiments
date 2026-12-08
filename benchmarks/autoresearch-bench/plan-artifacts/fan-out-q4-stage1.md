# Q4 Stage 1 mechanism build: shared brief

Your parameter is ONE theory (TH-111, TH-112, TH-113, TH-114 or TH-115) and its Frontier task id
(Q4-T8-BUILD-TH-11x). Read the task with the Frontier render tool for its output contract.
Checkout: /home/user/monorepo-q4-lit-discovery, branch drive/q4-lit-discovery. Bench dir:
projects/efficient-mcp/benchmarks/autoresearch-bench (below: `B/`).

## Goal
The intent of Q4 is to find the best literature-discovery methodology. Your job: build your theory's
mechanism faithfully and measure what it adds on its own, with no Claude session in the measurement.

## 1. Build the mechanism
- Spec: B/Q4_FAIR_DESIGN.md section 4 (your theory). Stub: B/mechanisms/<module>.py (snowball, cocite_ppr,
  lineage, fulltext_rag, rerank), framework in B/mechanisms/__init__.py and trace.py, wired into
  `lit_search.py <subcommand>`. Implement run() and structural_check(); keep the agent-facing CLI working,
  because Stage 2 gives the same tool to a Sonnet agent.
- Unit tests in your own test file; run them through testq (`testq python3 -m pytest -q <your test file>`).
  The 5 strict xfails in the existing tests are the unbuilt mechanisms: yours must flip to passing; remove only
  your own xfail marker, never anyone else's. Report passed/failed/skipped/xfailed in full.

## 2. Stage 1 measurement (TH-111, 112, 113, 115; TH-114 skips this, see below)
- Seeds: B/data/sonnet_control_seeds.json: Sonnet 5.5's own answers from 3 Q4 CONTROL runs
  (seed_run = control-s2/s3/s4; 40 tasks each; produced blind to gold). Do not use mechbench_seeds.json.
- For every (task, seed_run): input = the task's public question + that run's submitted papers. Output = a
  revised ranked list from your mechanism. Turn it into a submission by a FIXED rule: Deep = top-1, or "none"
  only if the original answer was none; Wide = top-k with k = the length of the original answer. A mechanism
  may only reorder and add; it never sees gold.
- CORRECTION (coordinator): expansion mechanisms (TH-111/112/113) also report an "append" variant (Deep keeps Sonnet's answer; Wide = answer + top-m new candidates, m=5 and 10) and a rescue metric (gold found that Sonnet's answer lacked). "replace" alone measures ranker-vs-Sonnet, not the theory.
- Score with eval_submission.evaluate_submissions (same as B/stage1_seed_control.py). Also report Wide recall@k
  for k = 10/25/50 of your full ranked list (gold used ONLY in this scoring step).
- Paired comparison vs CONTROL = the same seed_run's original answer (B/results/stage1_sonnet_seed_control.json):
  per-task difference, mean over tasks per seed_run, and a paired bootstrap CI90 over tasks (pool the 3 seed_runs).
  Verdict rule: SIGNIFICANT_GAIN only if CI90 lower bound > 0; SIGNIFICANT_HARM only if upper bound < 0; else NOISE.
- Write your own runner B/stage1_<arm>.py (do NOT edit mechbench.py, stage1_seed_control.py or other theories'
  files) and results B/results/stage1_<arm>.json + .md (per-task table, aggregates, CI, API-call count, wall time).
- Record in Theorycraft (MCP tool record_run): benchmark_id autoresearch-bench-s42, benchmark_rev v1,
  model "stage1-sonnet-seeds-v1" (exact string; never a Claude model id), arm "<your TH id>", theory_id "<TH id>",
  run_id "arbs42-stage1-<th lower>-<seed_run>", paired_control_run_id "arbs42-stage1-control-<seed_run>",
  tokens 0, outcomes = eval_submission outcomes. One run per seed_run (3 runs).

## TH-114 (full-text RAG + query refinement)
This method needs an LLM to read and reformulate, so it is tested only in Stage 2 (agent with the tool).
Build the tool and its tests; add a small offline check that it extracts and ranks passages from a few fixed
papers. If you need the local summariser (llama-server, Qwen 9B on :8095), start it with the harness's
background mechanism (never nohup/&), check free GPU memory first (another tenant uses ~11 GB of the 24 GB),
and stop it when done. No Theorycraft records.

## Rules
- NO claude -p or other Claude/agent sessions, and no paid LLM APIs. Local models (embeddings, cross-encoder
  reranker, local llama-server) are fine.
- Never read verified_cache.json; tasks.jsonl gold fields only inside the scoring step.
- OpenAlex: export OPENALEX_API_KEY="$(secret get example.openalex-api-key)" inside the command; never echo it, never
  put the literal key on a command line, in a file, a log or a result. Cache responses under
  B/data/mechbench_cache/<your module>/ and be polite (<= 5 req/s): 4 builders share the key.
- Memory: your session has a 12 GB cgroup; exit 137 = run guard-why and shrink the job, don't rerun unchanged.
- Commit only your own paths, by explicit path, with a real message (no Co-Authored-By, no "Generated with").
  Do not push, rebase, stash or touch other theories' files. Other builders work in the same checkout at the same
  time: never `git add -A`/`git commit -a`.
- Done = mechanism + tests green + (except TH-114) Stage 1 results committed and recorded. Submit your Frontier
  task with the summary: verdict, mean paired diff and CI90 per metric, commit sha(s), test counts.
