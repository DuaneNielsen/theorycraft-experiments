# lossy-dna: Lossy DNA compression

The **lossy-dna** benchmark from the [Theorycraft](https://github.com/DuaneNielsen/theorycraft) research ledger.

## What it measures

An agent builds a C++20 lossy DNA compressor/decompressor. It is evaluated on 8 held-out NCBI RefSeq multi-species FASTA genomes under biological-fidelity constraints (GC content, k-mer and edit tolerances).

## How to run it

```bash
cd benchmarks/lossy-dna
python3 fetch_datasets.py            # downloads the evaluation genomes from NCBI (not redistributed here)
python3 score.py <candidate.cpp|binary>
```

The wave runners listed under "Wave runners" below produced the runs recorded in Theorycraft. They use the shared helpers in `lib/` (ledger client, sandbox, agent CLI, theory prompt catalog), and they assume a local sandbox plus a Theorycraft ledger at `EMCP_LEDGER_URL`. Host names and paths in this monorepo are placeholders (`devhost`, `ledger-host`, `/data/archive`, `/home/user`); set them for your machine.

## How scoring works

Weighted bits-per-base (bpb) over the evaluation genomes; lower is better, and raw DNA is 2.0 bpb. A candidate that breaks a fidelity constraint is invalid. In Theorycraft this is the `bpb_weighted_eval` scorer.

Hidden tests and gold sets are included. This folder contains the full scoring material, so the benchmark is not contamination-protected.

## Wave runners

Each wave directory below lives once in this monorepo; paths are from the repository root.

- [`benchmarks/lossy-dna/experiments/2026-12-07-wave16d-lossy-dna/`](../../benchmarks/lossy-dna/experiments/2026-12-07-wave16d-lossy-dna/)
- [`lib/experiments/2026-12-07-wave17-gated-repoaudit/`](../../lib/experiments/2026-12-07-wave17-gated-repoaudit/)
- [`theories/TH-121/experiments/2026-12-07-wave18-adaptive-gate/`](../../theories/TH-121/experiments/2026-12-07-wave18-adaptive-gate/)
