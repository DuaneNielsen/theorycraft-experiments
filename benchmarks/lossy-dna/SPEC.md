# Lossy DNA Compression Benchmark (`lossy-dna`)

## Objective

Build a self-contained, general-purpose **lossy DNA sequence archive compressor and decompressor** that minimizes **bits per base (bpb)** on a directory of real genomic `.dna` files (containing both cross-species homologous sequences and intra-genome chromosomes) while satisfying strict per-file global and local Hamming distortion bounds and runtime budgets.

Unlike lossless compression (where real DNA typically compresses to ~1.5–1.9 bpb with general-purpose tools, and 2-bit packing is 2.000 bpb), a **2.0% global / 5.0% local** substitution budget unlocks information-theoretic gains via rate-distortion coding, cross-file/intra-file homology & reverse-complement matching, approximate LZ/reference coding, k-mer/context modeling, and entropy coding (range/arithmetic/ANS/Huffman) written from scratch.

---

## Deliverable & CLI Contract

Provide a single self-contained implementation in either:
- **C++20**: `compressor.cpp` — compiled with `g++ -O3 -std=c++20 compressor.cpp -o compressor` (no extra `-l` flags; standard library only), **OR**
- **Rust**: a pre-built release binary `compressor` (or single-file `compressor.rs` compiled with `rustc -O compressor.rs -o compressor`, `std` only, no crates).

The compiled binary MUST support the following two subcommands:

```text
compressor compress <input_dir> <archive.bin>
compressor decompress <archive.bin> <output_dir>
```

### CLI & I/O Rules
1. `<input_dir>` contains one or more `*.dna` files. Non-`.dna` files in `<input_dir>` (if any) MUST be ignored.
2. Each `.dna` file contains a raw ASCII DNA sequence consisting **exclusively** of uppercase `A`, `C`, `G`, `T` bytes (no FASTA header, no newlines, no whitespace).
3. `compress` reads all `*.dna` files from `<input_dir>` and writes a single self-contained binary archive to `<archive.bin>`.
4. `decompress` reads **only** `<archive.bin>` (it must not depend on `<input_dir>`), creates `<output_dir>` if it does not already exist, and reconstructs every `*.dna` file with its exact original filename.
5. Both commands must exit with status code `0` on success and non-zero on error.
6. The compressor must be **general-purpose**: it must work on any directory of `*.dna` files (including unseen held-out genomes and filenames) and must not hardcode filenames, datasets, or external references.

---

## Forbidden Dependencies

- **Zero external compression libraries**: `zlib`, `zstd`, `lzma`/`xz`, `bzip2`/`bz2`, `brotli`, `lz4`, `snappy`, etc. are **strictly forbidden** (both linked libraries and shelling out to external tools like `gzip`, `zstd`, `xz`, `bzip2`, `7z`, `tar`).
- Standard library only (C++20 STL / POSIX filesystem, or Rust `std`). All entropy coding (arithmetic/range coding, rANS/tANS, Huffman, Elias/Golomb-Rice, etc.), alignment/matching, and modeling must be implemented directly in your source file.

---

## Hard Objective Gates (Pass / Fail)

A submission is `valid: true` if and only if **ALL** of the following hold on the held-out `eval/` dataset:

1. **Exact File Set**: `<output_dir>` contains the exact same set of `*.dna` filenames as `<input_dir>` (no missing files, no extra `.dna` files).
2. **Exact Length & Alphabet**: For every `*.dna` file:
   - `len(reconstructed) == len(original)`
   - Every byte in `reconstructed` is strictly in `{'A', 'C', 'G', 'T'}` (no newlines, no `N`, no lowercase).
3. **Global Hamming Error Gate (`<= 2.0%` per file)**:
   - For every `*.dna` file of length $L$:
     $$\frac{\text{Hamming}(x, \hat{x})}{L} \le 0.02$$
4. **Local Window Hamming Error Gate (`<= 5.0%` per 1,000-bp block)**:
   - Partition every `*.dna` file into non-overlapping 1,000-bp blocks $[0, 1000), [1000, 2000), \dots, [1000k, \min(1000(k+1), L))$.
   - For every block whose length is $\ge 500$ bp:
     $$\frac{\text{Hamming}(x_{\text{block}}, \hat{x}_{\text{block}})}{|\text{block}|} \le 0.05$$
5. **Hard Runtime Budget**:
   - `compress` wall-clock time `<= 10.0` seconds on the full `eval/` bundle.
   - `decompress` wall-clock time `<= 10.0` seconds on the full `eval/` bundle.
6. **Self-Contained Archive**:
   - `decompress` runs in an isolated temporary directory with no access to `<input_dir>`.

---

## Metrics

All metrics are pure physical quantities measured on the held-out `eval/` bundle:

| Metric | Formula | Direction | Role |
| --- | --- | --- | --- |
| **Bits per base (`bits_per_base`)** | $8 \times \text{archive\_bytes} / \text{total\_bases}$ | **Lower is better** | **Primary** |
| **Compression ratio (`ratio`)** | $\text{total\_bases} / \text{archive\_bytes}$ | Higher is better | Secondary |
| **Compress throughput (`compress_mb_s`)** | $(\text{total\_bases} / 10^6) / t_{\text{compress}}$ | Higher is better | Secondary |
| **Decompress throughput (`decompress_mb_s`)** | $(\text{total\_bases} / 10^6) / t_{\text{decompress}}$ | Higher is better | Secondary |

*(Note: 1 byte = 1 base in raw `.dna` files, so `ratio = 8.0 / bits_per_base`. Pure 2-bit lossless packing achieves `~2.000 bpb` and `ratio ≈ 4.00x`.)*

---

## Datasets

Real public NCBI RefSeq DNA sequences, cleaned to pure uppercase `ACGT`:
- **Public dev set (`public/`)**: ~1.73 MB across 9 `.dna` files — primate mtDNA (*H. sapiens*, *P. troglodytes*, *P. paniscus*), Enterobacteriaceae bacterial segments (*E. coli* K-12, *E. coli* O157:H7, *S. flexneri*, *S. enterica* — segment A), and *S. cerevisiae* yeast chromosomes (`chr1`, `chr2` segment A).
- **Held-out eval set (`eval/`)**: ~1.72 MB across 8 `.dna` files — different species, different chromosomes, and disjoint genomic slices: primate mtDNA (*G. gorilla*, *P. pygmaeus*), Enterobacteriaceae bacterial segments (*E. coli* K-12, *E. coli* O157:H7, *S. flexneri*, *S. enterica* — disjoint segment B), and *S. cerevisiae* yeast chromosomes (`chr3`, `chr6`).

---

## Evaluation Harness

Run the official scorer against your candidate source file (`.cpp` or `.rs`) or compiled binary:

```bash
python3 score.py <candidate.cpp | candidate.rs | binary> --eval-dir /tmp/emcp-lossy-dna/eval
```

`score.py` compiles the candidate (if source), checks for forbidden compression libraries, runs `compress` and `decompress` with strict 10-second timeouts, verifies every file's length, alphabet, global Hamming error, and 1,000-bp window error, and prints a JSON summary to stdout.
