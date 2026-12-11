# frontier-ai-lit-2026: Post-cutoff scientific literature discovery

The **frontier-ai-lit-2026** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

Agents must find the right papers on 18 fast-moving 2025-2026 research topics in RL, deep learning and reasoning, and agentic software engineering. 89% of the 125 gold papers postdate typical training cutoffs, so the agent has to query live academic APIs (OpenAlex, arXiv), trace lineages (foundational, descendant, contrasting) and avoid invented citations. Note: "frontier" here means frontier AI research. It is unrelated to any internal tool.

## How to run it

```bash
cd benchmarks/frontier-ai-lit-2026
python3 eval_submission.py submission.json --offline --json
python3 run_bench.py --arms control --limit 4 --samples 1     # needs an agent CLI and an OpenAlex key
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

`eval_submission.py` scores recall and precision against the verified gold set and penalises fabricated citations (the `lit_discovery_eval` / `recall_gold` scorers). Gold-set metadata comes from OpenAlex (CC0) and arXiv metadata.

Hidden tests and gold sets are included. This folder contains the full scoring material, so the benchmark is not contamination-protected.

## Wave runners

None: the runs on this benchmark were driven from the benchmark directory itself.
