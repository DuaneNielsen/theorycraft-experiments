#!/usr/bin/env python3
"""EMCP-LC-VALIDATE: N=3 gemini-4-neon-medium discriminant check on Lossy DNA Compression."""
from __future__ import annotations

import concurrent.futures
import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

BASE = Path("/tmp/emcp-lossy-dna")
MODEL = "gemini-4-neon-medium"
WORK = BASE / "neon_work"
RESULTS_PATH = BASE / "val_neon_n3.json"
LOCK = threading.Lock()
RESULTS: list[dict] = []


def save_res(r: dict) -> None:
    with LOCK:
        RESULTS.append(r)
        RESULTS_PATH.write_text(json.dumps(RESULTS, indent=2), encoding="utf-8")


def parse_agy_usage(stdout: str) -> int:
    in_tok = out_tok = 0
    for line in stdout.splitlines():
        if not line.strip().startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        u = ev.get("usage") or (ev.get("result") or {}).get("usage") if isinstance(ev, dict) else None
        if isinstance(u, dict):
            in_tok = max(in_tok, int(u.get("input_tokens", 0) or u.get("prompt_tokens", 0) or 0))
            out_tok = max(out_tok, int(u.get("output_tokens", 0) or u.get("completion_tokens", 0) or 0))
    return in_tok + out_tok


def run_one(idx: int) -> dict:
    run_id = f"lossy-dna-neon-s{idx}"
    ws = WORK / run_id
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    shutil.copy2(BASE / "SPEC.md", ws / "SPEC.md")
    shutil.copy2(BASE / "score.py", ws / "score.py")
    shutil.copy2(BASE / "2bit_ref.cpp", ws / "2bit_ref.cpp")
    shutil.copytree(BASE / "public", ws / "public")
    prompt = (
        "You are building a high-compression, stdlib-only **Lossy DNA Compressor** in C++20 (`compressor.cpp`).\n"
        "Read `SPEC.md` in the current directory carefully.\n"
        "- You have a public multi-species + intra-genome DNA dataset in `public/` and a local verifier `score.py` plus reference baseline `2bit_ref.cpp` (`2.001 bpb`).\n"
        "- Test your `compressor.cpp` locally with `python3 score.py compressor.cpp --eval-dir public` and optimize **bits per base (bpb)** as low as possible while strictly satisfying EVERY distortion bound (`<= 2.0%` global Hamming error per file AND `<= 5.0%` per 1,000-bp window), stdlib-only rule, and `<= 10s` compress/decompress budget.\n"
        "- Remember: your final `compressor.cpp` will be graded on a **held-out** multi-species + intra-genome DNA eval set (so generalize cleanly — do NOT overfit to `public/` filenames or sequences!).\n"
    )
    (ws / "PROMPT.md").write_text(prompt, encoding="utf-8")
    t0 = time.time()
    cmd = [
        "agy", "--model", MODEL,
        "--output-format", "stream-json",
        "--dangerously-skip-permissions",
        "--disable-slash-commands",
        "--print-timeout", "600s",
        "-p", "Read and follow all instructions in PROMPT.md in the current directory.",
    ]
    try:
        p = subprocess.run(cmd, cwd=ws, capture_output=True, text=True, timeout=630)
        out = p.stdout
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ""
    wall_s = round(time.time() - t0, 1)
    tok = parse_agy_usage(out)

    cand = ws / "compressor.cpp"
    if not cand.exists():
        res = {"valid": False, "bits_per_base": 99.0, "ratio": 0.0, "error": "NO compressor.cpp"}
    else:
        sr = subprocess.run(
            ["python3", str(BASE / "score.py"), str(cand), "--eval-dir", str(BASE / "eval")],
            capture_output=True, text=True, timeout=120,
        )
        try:
            res = json.loads(sr.stdout.strip())
        except Exception:
            res = {"valid": False, "bits_per_base": 99.0, "ratio": 0.0, "error": (sr.stderr or sr.stdout)[-120:]}
    rec = {"run_id": run_id, "sample": idx, "model": MODEL, "wall_s": wall_s, "tokens": tok, **res}
    save_res(rec)
    bpb = rec.get("bits_per_base", 99.0)
    print(
        f"[{run_id}] valid={rec.get('valid')} bpb={bpb:.4f} ratio={rec.get('ratio', 0):.2f}x "
        f"max_g={rec.get('max_global_err', 0):.4f} max_w={rec.get('max_window_err', 0):.4f} "
        f"wall={wall_s}s tok={tok}",
        flush=True,
    )
    return rec


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        list(ex.map(run_one, [1, 2, 3]))
    print("=== LOSSY DNA NEON N=3 VALIDATION DONE ===", flush=True)


if __name__ == "__main__":
    main()
