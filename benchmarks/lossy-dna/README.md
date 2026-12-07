# `lossy-dna`

- **Version:** `v1`
- **Status:** `active` (8/8 valid on held-out NCBI RefSeq DNA; 1.6% CV on Hydrogen.)
- **Type:** `continuous_opt`
- **Official Scorer:** `bpb_weighted_eval`

## What It Measures

Build a C++20 lossy DNA compressor/decompressor evaluated on 8 held-out real NCBI RefSeq multi-species FASTA genomes under strict biological fidelity constraints (GC-content, k-mer, and edit tolerances). Scored by bpb_weighted_eval: weighted bits-per-base (lower is better; raw DNA is 2.0 bpb).

## Directory Contents

Harness, task specification, scorer glue, and reference/gold artifacts for this benchmark.
Raw run outputs and evidence are archived on archive-disk (`/data/archive/research-evidence/`), not committed to git.
Scored run records live in Theorycraft (`http://devhost:4190/`).
