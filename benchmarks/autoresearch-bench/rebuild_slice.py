#!/usr/bin/env python3
"""Rebuild tasks.jsonl (the 40-task seed-42 slice) from the fetched upstream set by task id.

slice_ids.json lists each task_id with its source_index (line index in the decrypted data/AutoResearchBench.jsonl);
each record is formatted with build_slice.format_task, exactly as build_slice.py wrote it. The slice itself is not
shipped because it is decrypted upstream content. Run fetch_data.sh first (it calls this script).
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from build_slice import format_task  # noqa: E402


def main() -> int:
    ids = json.loads((ROOT / "slice_ids.json").read_text(encoding="utf-8"))
    rows: dict[int, dict] = {}
    with (ROOT / "data" / "AutoResearchBench.jsonl").open("r", encoding="utf-8") as fh:
        for i, line in enumerate(fh):
            s = line.strip()
            if s:
                rows[i] = json.loads(s)
    out = ROOT / "tasks.jsonl"
    with out.open("w", encoding="utf-8") as fh:
        for t in ids["tasks"]:
            fh.write(json.dumps(format_task(t["task_id"], t["source_index"], rows[t["source_index"]]), ensure_ascii=False) + "\n")
    got = hashlib.sha256(out.read_bytes()).hexdigest()
    want = ids["tasks_jsonl_sha256"]
    print(f"wrote {len(ids['tasks'])} tasks to {out}; sha256 {got} ({'matches' if got == want else 'DIFFERS from'} the recorded {want})")
    return 0 if got == want else 1


if __name__ == "__main__":
    raise SystemExit(main())
