
import json, sys, re, glob, os, statistics as st
from collections import Counter, defaultdict
ARXIV=re.compile(r'\b(\d{4}\.\d{4,5})\b')
def tool_events(path):
    uses=[]; results=[]; dur=None; cost=None
    with open(path, errors='replace') as fh:
        for line in fh:
            line=line.strip()
            if not line.startswith('{'): continue
            try: ev=json.loads(line)
            except Exception: continue
            if ev.get('type')=='result':
                dur=ev.get('duration_ms'); cost=ev.get('total_cost_usd')
            msg=ev.get('message') or {}
            for c in (msg.get('content') or []) if isinstance(msg.get('content'),list) else []:
                if c.get('type')=='tool_use': uses.append((c.get('name'), json.dumps(c.get('input'))))
                if c.get('type')=='tool_result':
                    cc=c.get('content'); 
                    if isinstance(cc,list): cc=' '.join(x.get('text','') for x in cc if isinstance(x,dict))
                    results.append(str(cc))
    return uses, results, dur, cost
def task(d, arm):
    calls=[]
    try:
        calls=[json.loads(l) for l in open(os.path.join(d,'.lit_search_log.jsonl')) if l.strip()]
    except Exception: pass
    cmds=Counter(c['cmd'] for c in calls)
    uses, results, dur, cost = tool_events(os.path.join(d,'agent_stream.jsonl')) if os.path.exists(os.path.join(d,'agent_stream.jsonl')) else ([],[],None,None)
    tn=Counter(u[0] for u in uses)
    bash=[u[1] for u in uses if u[0]=='Bash']
    bypass=sum(1 for b in bash if ('lit_search.py' not in b) and re.search(r'curl|wget|urllib|requests|api\.openalex|export\.arxiv', b))
    pdf=sum(1 for u in uses if re.search(r'arxiv\.org/(pdf|html)|\.pdf', u[1]))
    # hop-2: citations identifiers that appear inside a citations output (not as its seed)
    cit_out=[r for r in results if '"backward"' in r and '"forward"' in r]
    cit_ids=[c.get('identifier','') for c in calls if c['cmd']=='citations']
    seen=set(); hop2=set()
    srch_txt=' '.join(r for r in results if '"backward"' not in r)
    for cid in cit_ids:
        m=ARXIV.search(cid or ''); k=m.group(1) if m else (cid or '').lower()
        if not k: continue
        if any(k in r and not re.search(r'"seed"\s*:\s*\{[^}]*'+re.escape(k), r) for r in cit_out):
            hop2.add(k)
    rel_ids={c.get('identifier') for c in calls if c['cmd']=='related'}
    ts=[c['ts'] for c in calls]
    return dict(calls=len(calls), cmds=dict(cmds), tools=dict(tn), bypass=bypass, pdf=pdf, hop2=len(hop2),
                cit_distinct=len(set(cit_ids)), rel=len(rel_ids), dur_s=(dur or 0)/1000, cost=cost)
out={}
for root in sys.argv[1:]:
    for run in sorted(glob.glob(root+'/*-s[0-9]*')):
        arm=os.path.basename(run).rsplit('-s',1)[0]
        tasks=[d for d in sorted(glob.glob(run+'/*')) if os.path.isdir(d)]
        rows=[task(d,arm) for d in tasks]
        if not rows: continue
        key=os.path.basename(root)+'/'+os.path.basename(run)
        agg=lambda f: round(st.mean(r[f] for r in rows),2)
        cmdsum=Counter(); toolsum=Counter()
        for r in rows: cmdsum.update(r['cmds']); toolsum.update(r['tools'])
        out[key]=dict(n=len(rows), mean_calls=agg('calls'), mean_cit_distinct=agg('cit_distinct'), mean_hop2=agg('hop2'),
            frac_hop2_ge1=round(sum(1 for r in rows if r['hop2']>=1)/len(rows),2), frac_hop2_ge3=round(sum(1 for r in rows if r['hop2']>=3)/len(rows),2),
            mean_rel=agg('rel'), bypass_tasks=sum(1 for r in rows if r['bypass']), pdf_tasks=sum(1 for r in rows if r['pdf']),
            websearch_tasks=sum(1 for r in rows if r['tools'].get('WebSearch')), webfetch_tasks=sum(1 for r in rows if r['tools'].get('WebFetch')),
            mean_dur_s=agg('dur_s'), max_dur_s=round(max(r['dur_s'] for r in rows),1), cmds=dict(cmdsum))
for k,v in out.items(): print(k, json.dumps(v))
