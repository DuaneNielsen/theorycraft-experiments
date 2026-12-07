#!/usr/bin/env python3
"""Generate a deterministic stratified 40-task slice (20 Deep + 20 Wide) of AutoResearchBench.

Reads data/AutoResearchBench.jsonl (decrypted from Lk123/AutoResearchBench) and writes
tasks.jsonl with:
  - 20 Deep tasks (18 positive + 2 unanswerable/None, matching the 10% None rate),
    stratified across all 8 domain categories.
  - 20 Wide tasks (all positive, clean aligned answer/arxiv_id pairs),
    stratified across all 8 domain categories.

Usage:
  python3 build_slice.py [--seed 42] [--deep 20] [--wide 20] [--out tasks.jsonl]
"""
from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_INPUT = ROOT / "data" / "AutoResearchBench.jsonl"
DEFAULT_OUTPUT = ROOT / "tasks.jsonl"


def is_none_task(row: dict[str, Any]) -> bool:
    answers = [str(a).strip().lower() for a in (row.get("answer") or []) if str(a).strip()]
    return bool(answers) and all(a == "none" for a in answers)


def allocate_quotas(counts: dict[str, int], target: int) -> dict[str, int]:
    """Largest-remainder proportional allocation with minimum 1 per non-empty category."""
    cats = sorted(k for k, v in counts.items() if v > 0)
    if target < len(cats):
        raise ValueError(f"target {target} < number of categories {len(cats)}")

    total = sum(counts[c] for c in cats)
    quotas = {c: 1 for c in cats}
    remaining = target - len(cats)
    if remaining <= 0:
        return quotas

    # Distribute remaining proportionally to (count - 1)
    weights = {c: max(0, counts[c] - 1) for c in cats}
    w_sum = sum(weights.values())
    if w_sum == 0:
        return quotas

    raw = {c: remaining * weights[c] / w_sum for c in cats}
    floors = {c: min(counts[c] - quotas[c], int(raw[c])) for c in cats}
    for c in cats:
        quotas[c] += floors[c]

    leftover = target - sum(quotas.values())
    remainders = sorted(
        cats,
        key=lambda c: (raw[c] - int(raw[c]), counts[c], c),
        reverse=True,
    )
    for c in remainders:
        if leftover <= 0:
            break
        if quotas[c] < counts[c]:
            quotas[c] += 1
            leftover -= 1

    return quotas


def stratified_sample_deep(
    rows: list[tuple[int, dict[str, Any]]],
    n_total: int,
    n_none: int,
    rng: random.Random,
) -> list[tuple[int, dict[str, Any]]]:
    pos_by_cat: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    none_by_cat: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)

    for idx, row in rows:
        cat = str(row.get("category") or "Unknown")
        if is_none_task(row):
            none_by_cat[cat].append((idx, row))
        else:
            pos_by_cat[cat].append((idx, row))

    all_counts = {
        c: len(pos_by_cat[c]) + len(none_by_cat[c])
        for c in set(pos_by_cat) | set(none_by_cat)
    }
    quotas = allocate_quotas(all_counts, n_total)

    # Pick n_none categories that have None tasks and quota >= 1 (preferring larger quotas)
    none_cats_avail = sorted(
        [c for c in none_by_cat if none_by_cat[c] and quotas.get(c, 0) >= 1],
        key=lambda c: (quotas[c], len(none_by_cat[c]), c),
        reverse=True,
    )
    rng.shuffle(none_cats_avail)
    # Sort again stably so high-quota categories get None slots first, deterministic under seed
    none_cats_chosen = sorted(none_cats_avail, key=lambda c: quotas[c], reverse=True)[:n_none]

    selected: list[tuple[int, dict[str, Any]]] = []
    for cat in sorted(quotas):
        q = quotas[cat]
        take_none = 1 if cat in none_cats_chosen else 0
        take_pos = q - take_none

        if take_none:
            pool_none = list(none_by_cat[cat])
            rng.shuffle(pool_none)
            selected.extend(pool_none[:take_none])

        pool_pos = list(pos_by_cat[cat])
        rng.shuffle(pool_pos)
        selected.extend(pool_pos[:take_pos])

    return selected


def stratified_sample_wide(
    rows: list[tuple[int, dict[str, Any]]],
    n_total: int,
    rng: random.Random,
) -> list[tuple[int, dict[str, Any]]]:
    by_cat: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for idx, row in rows:
        answers = row.get("answer") or []
        arxiv_ids = row.get("arxiv_id") or []
        # Skip rows with misaligned/empty titles so ground truth is clean
        if len(answers) != len(arxiv_ids) or not answers:
            continue
        if any(not str(a).strip() for a in answers):
            continue
        cat = str(row.get("category") or "Unknown")
        by_cat[cat].append((idx, row))

    counts = {c: len(v) for c, v in by_cat.items()}
    quotas = allocate_quotas(counts, n_total)

    selected: list[tuple[int, dict[str, Any]]] = []
    for cat in sorted(quotas):
        q = quotas[cat]
        # Sort by answer set size then pick evenly across size quantiles (with seeded jitter)
        pool = sorted(by_cat[cat], key=lambda item: (len(item[1].get("answer") or []), item[0]))
        if q >= len(pool):
            chosen = list(pool)
        else:
            # Divide into q buckets to cover small/medium/large paper sets
            chosen = []
            for b in range(q):
                lo = int(b * len(pool) / q)
                hi = max(lo + 1, int((b + 1) * len(pool) / q))
                bucket = pool[lo:hi]
                chosen.append(rng.choice(bucket))
        selected.extend(chosen)

    return selected


def format_task(task_id: str, source_index: int, row: dict[str, Any]) -> dict[str, Any]:
    task_type = str(row.get("type") or "").strip().lower()
    answers = [str(a).strip() for a in (row.get("answer") or [])]
    arxiv_ids = [str(a).strip() for a in (row.get("arxiv_id") or [])]
    none_flag = is_none_task(row)
    record: dict[str, Any] = {
        "task_id": task_id,
        "source_index": source_index,
        "type": task_type,
        "category": str(row.get("category") or "Unknown"),
        "question": str(row.get("question") or "").strip(),
        "answer": answers,
        "arxiv_id": arxiv_ids,
        "is_none": none_flag,
    }
    if row.get("topic"):
        record["topic"] = str(row["topic"]).strip()
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description="Build stratified AutoResearchBench task slice.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--deep", type=int, default=20)
    parser.add_argument("--wide", type=int, default=20)
    parser.add_argument("--deep-none", type=int, default=2, help="Number of unanswerable (None) Deep tasks.")
    args = parser.parse_args()

    raw_rows: list[tuple[int, dict[str, Any]]] = []
    with args.input.open("r", encoding="utf-8") as fh:
        for i, line in enumerate(fh):
            s = line.strip()
            if s:
                raw_rows.append((i, json.loads(s)))

    deep_rows = [(i, r) for i, r in raw_rows if r.get("type") == "deep"]
    wide_rows = [(i, r) for i, r in raw_rows if r.get("type") == "wide"]

    rng = random.Random(args.seed)
    deep_sel = stratified_sample_deep(deep_rows, args.deep, args.deep_none, rng)
    wide_sel = stratified_sample_wide(wide_rows, args.wide, rng)

    tasks: list[dict[str, Any]] = []
    for k, (src_idx, row) in enumerate(deep_sel, start=1):
        tasks.append(format_task(f"arb-deep-{k:03d}", src_idx, row))
    for k, (src_idx, row) in enumerate(wide_sel, start=1):
        tasks.append(format_task(f"arb-wide-{k:03d}", src_idx, row))

    with args.out.open("w", encoding="utf-8") as fh:
        for t in tasks:
            fh.write(json.dumps(t, ensure_ascii=False) + "\n")

    deep_none_cnt = sum(1 for t in tasks if t["type"] == "deep" and t["is_none"])
    wide_sizes = [len(t["answer"]) for t in tasks if t["type"] == "wide"]
    print(
        f"Wrote {len(tasks)} tasks to {args.out} "
        f"(deep={len(deep_sel)} [{deep_none_cnt} None], wide={len(wide_sel)} "
        f"[papers/task min={min(wide_sizes)}, med={sorted(wide_sizes)[len(wide_sizes)//2]}, max={max(wide_sizes)}])"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
