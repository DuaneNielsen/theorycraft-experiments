#!/usr/bin/env python3
"""Generate split.json: 40 PUBLIC tests stratified across tiers T1..T6 (fixed seed), rest HIDDEN.

Public ids are used ONLY by the harness (TH-116 argmax / public score). Agents never see any test.
Allocation is proportional to tier size (largest remainder, ties to the lower tier), then each tier's
public ids are drawn with random.Random(SEED).sample over the sorted tier ids.
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = 20261207
N_PUBLIC = 40


def make_split(suite: dict, seed: int = SEED, n_public: int = N_PUBLIC) -> dict:
    by_tier: dict[str, list[str]] = {}
    for c in suite["cases"]:
        by_tier.setdefault(c["tier"], []).append(c["id"])
    tiers = sorted(by_tier)
    total = sum(len(v) for v in by_tier.values())
    raw = {t: n_public * len(by_tier[t]) / total for t in tiers}
    alloc = {t: int(raw[t]) for t in tiers}
    left = n_public - sum(alloc.values())
    for t in sorted(tiers, key=lambda t: (-(raw[t] - alloc[t]), t))[:left]:
        alloc[t] += 1
    rng = random.Random(seed)
    public: list[str] = []
    for t in tiers:
        ids = sorted(by_tier[t])
        public.extend(sorted(rng.sample(ids, alloc[t])))
    pub = set(public)
    hidden = sorted(c["id"] for c in suite["cases"] if c["id"] not in pub)
    return {
        "benchmark": "bitemp-policy",
        "seed": seed,
        "method": "per-tier proportional allocation (largest remainder), random.Random(seed).sample over sorted tier ids",
        "public_count": len(public),
        "hidden_count": len(hidden),
        "public_by_tier": {t: alloc[t] for t in tiers},
        "public": public,
        "hidden": hidden,
    }


def main() -> int:
    suite = json.loads((HERE / "suite.json").read_text())
    out = make_split(suite)
    (HERE / "split.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"public={out['public_count']} hidden={out['hidden_count']} by_tier={out['public_by_tier']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
