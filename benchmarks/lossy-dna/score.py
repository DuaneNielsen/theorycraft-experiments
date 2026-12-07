#!/usr/bin/env python3
"""Official evaluator for the Lossy DNA Compression benchmark (lossy-dna).

Compiles a C++20 (.cpp) or Rust (.rs) candidate (or uses a precompiled binary),
checks for forbidden external compression libraries, runs `compress` and
`decompress` on the held-out eval/ directory with strict timeouts, verifies
every file's length, ACGT alphabet, global Hamming error (<= 2.0%), and
1,000-bp non-overlapping window Hamming error (<= 5.0% for blocks >= 500 bp),
and prints a clean JSON result to stdout.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MAX_GLOBAL_ERR = 0.02
MAX_WINDOW_ERR = 0.05
WINDOW_SIZE = 1000
MIN_WINDOW_LEN = 500
DEFAULT_TIMEOUT_S = 10.0

FORBIDDEN_SOURCE_PATTERNS = [
    (r"#\s*include\s*[<\"](?:zlib|zstd|lzma|bzlib|brotli|lz4|snappy)", "forbidden compression header"),
    (r"\b(?:flate2|zstd|lzma|bzip2|brotli|lz4|snap)\b", "forbidden compression crate/lib"),
    (r"\b(?:gzip|zstd|xz|bzip2|brotli|lz4)\b\s+-[a-zA-Z0-9]", "forbidden shell compression call"),
]

FORBIDDEN_LINK_LIBS = ("libz.", "libzstd.", "liblzma.", "libbz2.", "libbrotli", "liblz4.", "libsnappy.")

VALID_DNA_BYTES = frozenset(b"ACGT")


def check_source_forbidden(src_path: Path) -> list[str]:
    text = src_path.read_text(encoding="utf-8", errors="ignore")
    issues = []
    for pattern, desc in FORBIDDEN_SOURCE_PATTERNS:
        if re.search(pattern, text):
            issues.append(f"Source {src_path.name} matched {desc} (/{pattern}/)")
    return issues


def check_binary_forbidden(bin_path: Path) -> list[str]:
    issues = []
    try:
        proc = subprocess.run(
            ["ldd", str(bin_path)],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                for lib in FORBIDDEN_LINK_LIBS:
                    if lib in line:
                        issues.append(f"Binary links forbidden library: {line.strip()}")
    except Exception:
        pass
    return issues


def compute_hamming_and_windows(orig: bytes, recon: bytes) -> tuple[int, float, float]:
    """Return (global_mismatches, global_err, max_window_err)."""
    n = len(orig)
    assert len(recon) == n

    # Fast byte-level comparison in Python
    # Using memoryview/zip or bytearray chunks
    total_mismatches = 0
    max_win_err = 0.0

    for start in range(0, n, WINDOW_SIZE):
        end = min(start + WINDOW_SIZE, n)
        wlen = end - start
        o_chunk = orig[start:end]
        r_chunk = recon[start:end]
        if o_chunk == r_chunk:
            mismatches = 0
        else:
            mismatches = sum(a != b for a, b in zip(o_chunk, r_chunk))
        total_mismatches += mismatches
        if wlen >= MIN_WINDOW_LEN:
            werr = mismatches / wlen
            if werr > max_win_err:
                max_win_err = werr

    global_err = total_mismatches / n if n > 0 else 0.0
    return total_mismatches, global_err, max_win_err


def score_candidate(
    candidate: Path,
    eval_dir: Path,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    verbose: bool = False,
) -> dict:
    result: dict = {
        "valid": False,
        "bits_per_base": None,
        "ratio": None,
        "compress_mb_s": None,
        "decompress_mb_s": None,
        "max_global_err": None,
        "max_window_err": None,
        "compress_s": None,
        "decompress_s": None,
        "archive_bytes": None,
        "total_bases": None,
        "errors": [],
    }

    if not candidate.exists():
        result["errors"].append(f"Candidate not found: {candidate}")
        return result
    if not eval_dir.is_dir():
        result["errors"].append(f"Eval directory not found: {eval_dir}")
        return result

    eval_files = sorted(p for p in eval_dir.iterdir() if p.is_file() and p.suffix == ".dna")
    if not eval_files:
        result["errors"].append(f"No .dna files found in {eval_dir}")
        return result

    orig_data: dict[str, bytes] = {}
    total_bases = 0
    for p in eval_files:
        data = p.read_bytes()
        orig_data[p.name] = data
        total_bases += len(data)
    result["total_bases"] = total_bases

    with tempfile.TemporaryDirectory(prefix="lossy_dna_eval_") as tmp_str:
        tmp = Path(tmp_str)
        bin_path: Path

        # 1. Compile if source file
        if candidate.suffix in (".cpp", ".cc", ".cxx"):
            forbidden = check_source_forbidden(candidate)
            if forbidden:
                result["errors"].extend(forbidden)
                return result
            bin_path = tmp / "compressor"
            cmd = ["g++", "-O3", "-std=c++20", str(candidate), "-o", str(bin_path)]
            comp = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if comp.returncode != 0:
                result["errors"].append(f"C++ compilation failed:\n{comp.stderr.strip()}")
                return result
        elif candidate.suffix == ".rs":
            forbidden = check_source_forbidden(candidate)
            if forbidden:
                result["errors"].extend(forbidden)
                return result
            bin_path = tmp / "compressor"
            cmd = ["rustc", "-O", str(candidate), "-o", str(bin_path)]
            comp = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if comp.returncode != 0:
                result["errors"].append(f"Rust compilation failed:\n{comp.stderr.strip()}")
                return result
        else:
            bin_path = candidate
            if not os.access(bin_path, os.X_OK):
                result["errors"].append(f"Binary is not executable: {bin_path}")
                return result

        # Check linked libraries
        link_issues = check_binary_forbidden(bin_path)
        if link_issues:
            result["errors"].extend(link_issues)
            return result

        # Copy eval_dir to an isolated input dir so decompress cannot touch it
        iso_in = tmp / "input"
        shutil.copytree(eval_dir, iso_in)
        archive_path = tmp / "archive.bin"
        out_dir = tmp / "output"

        # 2. Run compress
        t0 = time.perf_counter()
        try:
            cproc = subprocess.run(
                [str(bin_path), "compress", str(iso_in), str(archive_path)],
                cwd=str(tmp),
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired:
            result["errors"].append(f"compress timed out (> {timeout_s:.1f}s)")
            return result
        t_compress = time.perf_counter() - t0
        result["compress_s"] = round(t_compress, 4)

        if cproc.returncode != 0:
            result["errors"].append(
                f"compress exited with code {cproc.returncode}: {cproc.stderr.strip()}"
            )
            return result
        if not archive_path.is_file() or archive_path.stat().st_size == 0:
            result["errors"].append("compress did not produce a non-empty archive file")
            return result
        if t_compress > timeout_s:
            result["errors"].append(f"compress exceeded runtime budget ({t_compress:.3f}s > {timeout_s:.1f}s)")

        archive_bytes = archive_path.stat().st_size
        result["archive_bytes"] = archive_bytes
        result["bits_per_base"] = round(8.0 * archive_bytes / total_bases, 6)
        result["ratio"] = round(total_bases / archive_bytes, 4)
        result["compress_mb_s"] = round((total_bases / 1e6) / max(t_compress, 1e-9), 3)

        # Remove isolated input directory before decompressing so decompress is strictly self-contained
        shutil.rmtree(iso_in)

        # 3. Run decompress
        t0 = time.perf_counter()
        try:
            dproc = subprocess.run(
                [str(bin_path), "decompress", str(archive_path), str(out_dir)],
                cwd=str(tmp),
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired:
            result["errors"].append(f"decompress timed out (> {timeout_s:.1f}s)")
            return result
        t_decompress = time.perf_counter() - t0
        result["decompress_s"] = round(t_decompress, 4)
        result["decompress_mb_s"] = round((total_bases / 1e6) / max(t_decompress, 1e-9), 3)

        if dproc.returncode != 0:
            result["errors"].append(
                f"decompress exited with code {dproc.returncode}: {dproc.stderr.strip()}"
            )
            return result
        if not out_dir.is_dir():
            result["errors"].append("decompress did not create output directory")
            return result
        if t_decompress > timeout_s:
            result["errors"].append(f"decompress exceeded runtime budget ({t_decompress:.3f}s > {timeout_s:.1f}s)")

        # 4. Verify output files, lengths, alphabet, global & window Hamming errors
        out_files = sorted(p for p in out_dir.iterdir() if p.is_file() and p.suffix == ".dna")
        expected_names = set(orig_data.keys())
        actual_names = {p.name for p in out_files}
        if actual_names != expected_names:
            missing = sorted(expected_names - actual_names)
            extra = sorted(actual_names - expected_names)
            result["errors"].append(f"Filename mismatch: missing={missing}, extra={extra}")
            return result

        max_global_err = 0.0
        max_window_err = 0.0
        per_file = {}

        for fname in sorted(expected_names):
            orig = orig_data[fname]
            recon = (out_dir / fname).read_bytes()

            if len(recon) != len(orig):
                result["errors"].append(
                    f"{fname}: length mismatch (got {len(recon)}, expected {len(orig)})"
                )
                continue

            # Check pure ACGT alphabet
            bad_chars = set(recon) - VALID_DNA_BYTES
            if bad_chars:
                result["errors"].append(
                    f"{fname}: invalid non-ACGT bytes present: {sorted(bad_chars)[:10]}"
                )
                continue

            mismatches, g_err, w_err = compute_hamming_and_windows(orig, recon)
            max_global_err = max(max_global_err, g_err)
            max_window_err = max(max_window_err, w_err)
            per_file[fname] = {
                "len": len(orig),
                "mismatches": mismatches,
                "global_err": round(g_err, 6),
                "max_window_err": round(w_err, 6),
            }

            if g_err > MAX_GLOBAL_ERR:
                result["errors"].append(
                    f"{fname}: global Hamming error {g_err:.4%} > {MAX_GLOBAL_ERR:.1%}"
                )
            if w_err > MAX_WINDOW_ERR:
                result["errors"].append(
                    f"{fname}: max 1000-bp window error {w_err:.4%} > {MAX_WINDOW_ERR:.1%}"
                )

        result["max_global_err"] = round(max_global_err, 6)
        result["max_window_err"] = round(max_window_err, 6)
        if verbose:
            result["per_file"] = per_file

        if not result["errors"]:
            result["valid"] = True

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Score a lossy-dna compressor candidate.")
    parser.add_argument(
        "candidate",
        type=Path,
        help="Path to candidate .cpp, .rs, or compiled binary",
    )
    parser.add_argument(
        "--eval-dir",
        type=Path,
        default=Path("/tmp/emcp-lossy-dna/eval"),
        help="Path to held-out eval/ directory containing .dna files",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_S,
        help=f"Per-phase timeout in seconds (default: {DEFAULT_TIMEOUT_S})",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Include per-file error breakdown in JSON output",
    )
    args = parser.parse_args()

    res = score_candidate(
        candidate=args.candidate,
        eval_dir=args.eval_dir,
        timeout_s=args.timeout,
        verbose=args.verbose,
    )
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["valid"] else 1)


if __name__ == "__main__":
    main()
