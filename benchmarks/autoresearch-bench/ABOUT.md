# autoresearch-bench: AutoResearchBench slice (scientific literature discovery) (superseded id)

The **autoresearch-bench** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

Agents answer AutoResearchBench literature-discovery tasks. Deep tasks ask for the single paper that matches a description (or an explicit "None"). Wide tasks ask for the full set of matching papers. The benchmark runs a fixed stratified 40-task slice (`tasks.jsonl`, 20 Deep + 20 Wide, chosen by `build_slice.py --seed 42`; rebuilt locally by `fetch_data.sh` from the task ids in `slice_ids.json`) and compares a CONTROL search arm with mechanism arms TH-111..TH-118 (snowballing, co-citation PPR, lineage, full-text RAG, rerank, `th117.py`).

Ledger ids `autoresearch-bench` (superseded) and `autoresearch-bench-s42` both used this directory; `benchmarks/autoresearch-bench-s42/ABOUT.md` points here.

## How to run it

```bash
cd benchmarks/autoresearch-bench
./fetch_data.sh                                  # downloads + decrypts the upstream set, rebuilds tasks.jsonl (neither shipped)
python3 eval_submission.py --tasks tasks.jsonl --submission preds.jsonl --json
python3 run_bench.py --arms control --samples 1 --limit 4 --workers 2   # needs an agent CLI
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

`eval_submission.py` is a deterministic offline scorer that follows AutoResearchBench's official rules: Deep tasks use Accuracy@1 with exact "None" abstention, and Wide tasks use IoU/Jaccard, recall, precision and F1 over canonical arXiv ids.

**Data and licences.**
- **Not included.** The upstream set (Apache-2.0, [Lk123/AutoResearchBench](https://huggingface.co/datasets/Lk123/AutoResearchBench)) is distributed obfuscated to limit training contamination, so it is not shipped here, neither decrypted nor obfuscated, and neither is the 40-task slice built from it (`tasks.jsonl`). `slice_ids.json` lists the slice by task id and upstream line index, and `fetch_data.sh` rebuilds it byte-for-byte (sha256 checked against the slice the recorded runs used). Upstream's reference code ([CherYou/AutoResearchBench](https://github.com/CherYou/AutoResearchBench)) is not shipped either. `fetch_data.sh` fetches both at pinned revisions and decrypts the set.
- **Removed from all history.** The PDF full-text chunks (`data/bakeoff/judge_chunks.json`) are third-party paper text and were removed. Rebuild them with `python3 build_bakeoff_data.py chunks`.
- **Included.** The task-id list `slice_ids.json` and derived files from our own runs: candidate pools, seed sets and tool-call captures. These hold paper titles and abstracts from OpenAlex/arXiv metadata. The question text of the 40 slice tasks, and the QR1 keyword queries derived from it, was removed from them across all history (`question`, `query` and `openalex_query` are null); `fetch_data.sh` fills it back in by task id with `rebuild_derived.py` and checks each file's sha256 against `derived_sha256.json`.

Hidden tests and gold sets are included. This folder contains the full scoring material, so the benchmark is not contamination-protected.

## Wave runners

None: the runs on this benchmark were driven from the benchmark directory itself.
