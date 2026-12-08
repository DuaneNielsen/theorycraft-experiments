#!/usr/bin/env python3
"""Seeded stratified public/hidden split of the mvcc-ssi suite (PREREG: Public/hidden split).

About 10 percent of every category is public (floor 2 per category), drawn with a fixed seed, so the public set
includes SSI and conflict-free tests (the natural split protocol/SI/liveness saturates as public: the naive-SI stub
passes all of it). Hidden is every other test. Drawn once and committed before any scored run; never changed after a
result is seen. Usage: python3 split.py [--check]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parents[1] / "benchmarks" / "mvcc-ssi" / "suite.json"
OUT = HERE / "split.json"
SEED = 20261208
FRACTION = 0.10
FLOOR = 2


def build(suite_path: Path = SUITE, seed: int = SEED) -> dict:
    raw = suite_path.read_bytes()
    tests = json.loads(raw)["tests"]
    by_cat: dict[str, list[str]] = {}
    for t in tests:
        by_cat.setdefault(t["category"], []).append(t["id"])
    rng = random.Random(seed)
    public: list[str] = []
    counts = {}
    for cat in sorted(by_cat):
        ids = sorted(by_cat[cat])
        k = max(FLOOR, round(len(ids) * FRACTION))
        pick = sorted(rng.sample(ids, k))
        public += pick
        counts[cat] = {"total": len(ids), "public": k, "hidden": len(ids) - k}
    pub = set(public)
    hidden = sorted(t["id"] for t in tests if t["id"] not in pub)
    return {
        "benchmark": "mvcc-ssi",
        "method": f"seeded stratified sample, per category max({FLOOR}, round({FRACTION} * n)), random.Random(seed).sample over sorted ids",
        "seed": seed,
        "suite_sha256": hashlib.sha256(raw).hexdigest(),
        "counts": counts,
        "public": sorted(public),
        "hidden": hidden,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    doc = build()
    text = json.dumps(doc, indent=1) + "\n"
    if args.check:
        if not OUT.is_file() or OUT.read_text(encoding="utf-8") != text:
            print("split.json is stale or missing", file=sys.stderr)
            return 1
        return 0
    if OUT.exists():
        print("refusing to overwrite split.json: the split is frozen once drawn (delete deliberately to redraw before any scored run)", file=sys.stderr)
        return 2
    OUT.write_text(text, encoding="utf-8")
    print(json.dumps(doc["counts"]), len(doc["public"]), len(doc["hidden"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
