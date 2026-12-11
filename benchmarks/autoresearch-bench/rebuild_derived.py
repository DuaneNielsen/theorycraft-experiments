#!/usr/bin/env python3
"""Fill the slice's question text back into the derived data files, from tasks.jsonl, by task id.

The question text of the 40 slice tasks is upstream content, so it is not shipped: in data/bakeoff/pools.json and
data/tool_canary_sets.json each task's "question" is null, and in data/mechbench_seeds.json each task's QR1 keyword
"query" and "openalex_query" (derived from the question) are null. Run fetch_data.sh first (it builds tasks.jsonl and
then calls this script). Each rebuilt file is checked against derived_sha256.json: the file the recorded runs used, as published here
(identical field by field except two strings where private host names and paths were replaced).
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from mechbench import build_query, openalex_query  # noqa: E402

FILES = {  # path: json.dumps keyword arguments that reproduce the original bytes
    "data/bakeoff/pools.json": {"separators": (",", ":")},
    "data/tool_canary_sets.json": {"indent": 1},
    "data/mechbench_seeds.json": {"indent": 1},
}


def main() -> int:
    questions = {}
    for line in (ROOT / "tasks.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            t = json.loads(line)
            questions[t["task_id"]] = t["question"]
    want = json.loads((ROOT / "derived_sha256.json").read_text(encoding="utf-8"))
    bad = 0
    for rel, kw in FILES.items():
        p = ROOT / rel
        d = json.loads(p.read_text(encoding="utf-8"))
        tokens = d.get("meta", {}).get("query_tokens")
        for tid, task in d["tasks"].items():
            q = questions[tid]
            if "question" in task and task["question"] is None:
                task["question"] = q
            if "query" in task and task["query"] is None:
                task["query"] = build_query(q, tokens) if tokens else build_query(q)
            if "openalex_query" in task and task["openalex_query"] is None:
                task["openalex_query"] = openalex_query(task["query"])
        out = (json.dumps(d, ensure_ascii=False, **kw) + "\n").encode("utf-8")
        p.write_bytes(out)
        got = hashlib.sha256(out).hexdigest()
        ok = got == want[rel]
        bad += not ok
        print(f"{rel}: sha256 {got} ({'matches' if ok else 'DIFFERS from'} the recorded {want[rel]})")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
