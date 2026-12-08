
"""Turn the mechbench seeds into a gold-blind submission (Deep: top-1; Wide: top-10) and score it with
eval_submission, producing the outcomes recorded in Theorycraft as autoresearch-bench CONTROL under
model label no-llm-openalex-v1 (run arb-mechbench-control-no-llm-openalex-v1). No LLM involved."""
import json,sys
sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parent))
from eval_submission import evaluate_submissions, load_jsonl_or_json
from pathlib import Path
B=Path(__file__).resolve().parent
seeds=json.load(open(B/'data/mechbench_seeds.json'))
tasks=load_jsonl_or_json(B/'tasks.jsonl')
K_WIDE=10
subs=[]
first=None
for t in tasks:
    tid=t['task_id']; e=seeds['tasks'][tid]
    ranked=e.get('ranked') or e.get('papers') or e.get('candidates') or []
    if first is None: first={k:(v if k not in('ranked','papers','candidates') else v[:1]) for k,v in e.items()}
    k=1 if t.get('type')=='deep' else K_WIDE
    subs.append({'task_id':tid,'papers':ranked[:k]})
rep=evaluate_submissions(tasks,subs,verify_online=False)
o=rep['outcomes'] if 'outcomes' in rep else None
json.dump({'outcomes':o,'metrics':{k:v for k,v in rep.items() if k not in('outcomes','per_task')}},open(B/'results/nollm_control_run.json','w'))
print(json.dumps({'first':first,'metrics':{k:v for k,v in rep.items() if k not in('outcomes','per_task')},'n_out':len(o or [])})[:1500])
