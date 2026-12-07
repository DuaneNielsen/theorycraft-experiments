#!/usr/bin/env python3
"""Fetch and prepare real NCBI RefSeq DNA datasets for the lossy-dna benchmark.

Downloads public NCBI RefSeq sequences with polite rate limiting (0.5s delay
between requests + exponential backoff on HTTP 429/5xx), cleans all sequences
to pure uppercase ACGT (no headers, no newlines, no ambiguous bases), caches
them in <out_dir>/raw/, and builds disjoint public/ and eval/ splits.
"""

import argparse
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

EFETCH_URL = (
    "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
    "?db=nuccore&id={acc}&rettype=fasta&retmode=text"
)

# Raw sequences to ensure exist in <out_dir>/raw/<name>.dna
# (name, accession, seq_start_or_None, seq_stop_or_None)
RAW_SPECS = [
    # Primate mtDNA (cross-species homologous)
    ("mt_human", "NC_012920.1", None, None),
    ("mt_chimp", "NC_001643.1", None, None),
    ("mt_bonobo", "NC_001644.1", None, None),
    ("mt_gorilla", "NC_001645.1", None, None),
    ("mt_orangutan", "NC_001646.1", None, None),
    # Related Enterobacteriaceae bacterial genomes (first 650 kb covers two 275 kb disjoint slices cleanly)
    ("ecoli_k12_650k", "NC_000913.3", 1, 650000),
    ("ecoli_o157_650k", "NC_002695.2", 1, 650000),
    ("shigella_650k", "NC_004337.2", 1, 650000),
    ("salmonella_650k", "NC_003197.2", 1, 650000),
    # S. cerevisiae (yeast) intra-genome chromosomes
    ("yeast_chr1", "NC_001133.9", None, None),
    ("yeast_chr2", "NC_001134.8", None, None),
    ("yeast_chr3", "NC_001135.5", None, None),
    ("yeast_chr6", "NC_001138.5", None, None),
]

NON_ACGT_RE = re.compile(r"[^ACGT]")


def fetch_fasta(acc: str, seq_start: int | None, seq_stop: int | None) -> str:
    url = EFETCH_URL.format(acc=acc)
    if seq_start is not None and seq_stop is not None:
        url += f"&seq_start={seq_start}&seq_stop={seq_stop}"

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "emcp-lossy-dna-benchmark/1.0 (research)"},
    )
    backoff = 2.0
    for attempt in range(1, 8):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read().decode("ascii", errors="ignore")
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < 7:
                wait = backoff * (2 ** (attempt - 1))
                print(
                    f"  [retry {attempt}] HTTP {e.code} for {acc}, sleeping {wait:.1f}s...",
                    file=sys.stderr,
                )
                time.sleep(wait)
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < 7:
                wait = backoff * (2 ** (attempt - 1))
                print(
                    f"  [retry {attempt}] network error for {acc}: {e}, sleeping {wait:.1f}s...",
                    file=sys.stderr,
                )
                time.sleep(wait)
                continue
            raise
    raise RuntimeError(f"Failed to fetch {acc}")


def clean_fasta_to_acgt(fasta_text: str) -> str:
    parts = []
    for line in fasta_text.splitlines():
        if not line or line.startswith(">"):
            continue
        cleaned = NON_ACGT_RE.sub("", line.upper())
        if cleaned:
            parts.append(cleaned)
    return "".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch NCBI RefSeq DNA benchmark sets.")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("/tmp/emcp-lossy-dna"),
        help="Root output directory (default: /tmp/emcp-lossy-dna)",
    )
    args = parser.parse_args()

    raw_dir = args.out_dir / "raw"
    pub_dir = args.out_dir / "public"
    eval_dir = args.out_dir / "eval"
    for d in (raw_dir, pub_dir, eval_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Fetch/load raw sequences
    seqs: dict[str, str] = {}
    fetched_any = False
    for name, acc, start, stop in RAW_SPECS:
        path = raw_dir / f"{name}.dna"
        if path.exists() and path.stat().st_size > 0:
            raw_text = path.read_text(encoding="ascii")
            cleaned = NON_ACGT_RE.sub("", raw_text.upper())
            if cleaned != raw_text:
                path.write_text(cleaned, encoding="ascii")
            seqs[name] = cleaned
            print(f"[cached] {name}: {len(cleaned):,} bp")
            continue

        if fetched_any:
            time.sleep(0.5)
        print(f"[fetch]  {name} ({acc}, {start}..{stop})...", flush=True)
        fasta = fetch_fasta(acc, start, stop)
        cleaned = clean_fasta_to_acgt(fasta)
        if len(cleaned) < 1000:
            raise RuntimeError(f"Fetched sequence for {name} ({acc}) too short: {len(cleaned)}")
        path.write_text(cleaned, encoding="ascii")
        seqs[name] = cleaned
        fetched_any = True
        print(f"         -> {len(cleaned):,} bp saved to {path}")
        time.sleep(0.5)

    # 2. Build disjoint public/ and eval/ splits
    # Clean any stale .dna files in public/ and eval/
    for d in (pub_dir, eval_dir):
        for old in d.glob("*.dna"):
            old.unlink()

    public_files = {
        "mt_human.dna": seqs["mt_human"],
        "mt_chimp.dna": seqs["mt_chimp"],
        "mt_bonobo.dna": seqs["mt_bonobo"],
        "ecoli_k12_segA.dna": seqs["ecoli_k12_650k"][:275000],
        "ecoli_o157_segA.dna": seqs["ecoli_o157_650k"][:275000],
        "shigella_segA.dna": seqs["shigella_650k"][:275000],
        "salmonella_segA.dna": seqs["salmonella_650k"][:275000],
        "yeast_chr1.dna": seqs["yeast_chr1"],
        "yeast_chr2_segA.dna": seqs["yeast_chr2"][:350000],
    }

    eval_files = {
        "mt_gorilla.dna": seqs["mt_gorilla"],
        "mt_orangutan.dna": seqs["mt_orangutan"],
        "ecoli_k12_segB.dna": seqs["ecoli_k12_650k"][300000:575000],
        "ecoli_o157_segB.dna": seqs["ecoli_o157_650k"][300000:575000],
        "shigella_segB.dna": seqs["shigella_650k"][300000:575000],
        "salmonella_segB.dna": seqs["salmonella_650k"][300000:575000],
        "yeast_chr3.dna": seqs["yeast_chr3"],
        "yeast_chr6.dna": seqs["yeast_chr6"],
    }

    for label, target_dir, mapping in (
        ("public", pub_dir, public_files),
        ("eval", eval_dir, eval_files),
    ):
        total = 0
        print(f"\n=== {label}/ ({len(mapping)} files) ===")
        for fname, data in sorted(mapping.items()):
            assert len(data) > 0, f"Empty sequence {fname}"
            assert not NON_ACGT_RE.search(data), f"Non-ACGT char in {fname}"
            (target_dir / fname).write_text(data, encoding="ascii")
            total += len(data)
            print(f"  {fname:24s} {len(data):>10,} bp")
        print(f"  TOTAL:                   {total:>10,} bp ({total / 1e6:.3f} MB)")


if __name__ == "__main__":
    main()
