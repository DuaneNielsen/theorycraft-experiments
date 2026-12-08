"""Stage 1 (Q4-M6) CONTROL: Sonnet 5.5's own Q4 CONTROL answers (control-s2..s4, data/sonnet_control_seeds.json),
rescored with eval_submission. Each TH-111..113/115 mechanism starts from these answers, so the paired difference
per (task, seed_run) is the mechanism's own contribution. Recorded in Theorycraft on autoresearch-bench-s42 under
model label stage1-sonnet-seeds-v1 (runs arbs42-stage1-control-<seed_run>)."""
import json, sys
from pathlib import Path
B = Path(__file__).resolve().parent
sys.path.insert(0, str(B))
from eval_submission import evaluate_submissions, load_jsonl_or_json

tasks = load_jsonl_or_json(B / "tasks.jsonl")
d = json.load(open(B / "data/sonnet_control_seeds.json"))
res = {}
for run in d["meta"]["runs"]:
    subs = [s for s in d["submissions"] if s["seed_run"] == run]
    rep = evaluate_submissions(tasks, subs, verify_online=False)
    res[run] = {"outcomes": rep["outcomes"], "metrics": rep["metrics"]}
json.dump(res, open(B / "results/stage1_sonnet_seed_control.json", "w"))
print({r: (v["metrics"]["composite_score"], v["metrics"]["deep_score"], v["metrics"]["wide_score"]) for r, v in res.items()})
