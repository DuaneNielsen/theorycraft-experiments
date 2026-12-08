
import json,sys,re,glob,os
from collections import defaultdict
pat=re.compile(r'lit_search\.py\s+(citations|related|author-works|verify-id|search-arxiv|search-openalex)\b[^;&|\n]*?(>\s*/dev/null|\|\s*head\b|\|\s*wc\b|\|\s*grep\s+-c)')
res=defaultdict(lambda: [0,0,0])  # tasks, tasks_with_discard, discarded_calls
examples={}
for root in sys.argv[1:]:
  for st in glob.glob(root+'/*/*/agent_stream.jsonl'):
    run=st.split('/')[-3]; arm=root.split('/')[-1]+'/'+run.rsplit('-s',1)[0]
    n=0
    for line in open(st, errors='replace'):
        try: ev=json.loads(line)
        except: continue
        msg=ev.get('message') or {}
        for c in (msg.get('content') if isinstance(msg.get('content'),list) else []):
            if c.get('type')=='tool_use' and c.get('name')=='Bash':
                cmd=c['input'].get('command','')
                hits=[m.group(1) for m in pat.finditer(cmd) if m.group(2).strip().startswith('>')]
                n+=len(hits)
                if hits and arm not in examples: examples[arm]=(st, cmd[:300])
    r=res[arm]; r[0]+=1; r[1]+= 1 if n else 0; r[2]+=n
for k,v in sorted(res.items()): print(k, 'tasks=%d tasks_with_devnull_call=%d devnull_calls=%d'%tuple(v))
for k,v in examples.items(): print('EX',k,v)
