#!/usr/bin/env python3
"""Q1W1 2x2 analysis (bitemp-policy). Pure stdlib. Usage: analyze_q1w1.py [results_dir] [out_json]"""
import json, glob, math, itertools, statistics as st, sys, os, collections
RES = sys.argv[1] if len(sys.argv) > 1 else '/tmp/emcp-q1w1-bitemp/results'
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'analysis.json')
DELTA_MIN = 0.05

def load(name): return json.load(open(f'{RES}/{name}.json'))
ARMS = {
 'prose-full':   ['q1w1-smoke-control_prose-s1'] + [f'q1w1-control_prose-s{i}' for i in (2,3,4)],
 'toml-full':    ['q1w1-smoke-th093_toml-s1'] + [f'q1w1-th093_toml-s{i}' for i in (2,3,4)],
 'prose-degraded': [f'q1w1-control_degraded-s{i}' for i in (1,2,3,4)],
 'toml-degraded': [f'q1w1-th093_toml_degraded-s{i}' for i in (1,2,3,4)],
 'th101-degraded': [f'q1w1-th101_degraded-s{i}' for i in (1,2,3,4)],
 'prose-degraded-SMOKE': [f'q1w1-smoke-control_degraded-s{i}' for i in (1,2,3)],
}
R = {a: [load(n) for n in ns] for a, ns in ARMS.items()}
S = {a: [r['s_test'] for r in rs] for a, rs in R.items()}

# ---- stats helpers
def betacf(a,b,x):
    qab=a+b;qap=a+1;qam=a-1;c=1;d=1-qab*x/qap
    d=1/(d if abs(d)>1e-300 else 1e-300);h=d
    for m in range(1,300):
        m2=2*m;aa=m*(b-m)*x/((qam+m2)*(a+m2));d=1+aa*d;d=1/(d if abs(d)>1e-300 else 1e-300)
        c=1+aa/c;c=c if abs(c)>1e-300 else 1e-300;h*=d*c
        aa=-(a+m)*(qab+m)*x/((a+m2)*(qap+m2));d=1+aa*d;d=1/(d if abs(d)>1e-300 else 1e-300)
        c=1+aa/c;c=c if abs(c)>1e-300 else 1e-300;de=d*c;h*=de
        if abs(de-1)<1e-14: break
    return h
def ibeta(a,b,x):
    if x<=0: return 0.0
    if x>=1: return 1.0
    bt=math.exp(math.lgamma(a+b)-math.lgamma(a)-math.lgamma(b)+a*math.log(x)+b*math.log(1-x))
    return bt*betacf(a,b,x)/a if x<(a+1)/(a+b+2) else 1-bt*betacf(b,a,1-x)/b
def tcdf(t,df):
    p=0.5*ibeta(df/2,0.5,df/(df+t*t)); return 1-p if t>0 else p
def tq(p,df):
    lo,hi=-100.0,100.0
    for _ in range(200):
        mid=(lo+hi)/2
        if tcdf(mid,df)<p: lo=mid
        else: hi=mid
    return (lo+hi)/2
def var(x): return st.variance(x) if len(x)>1 else 0.0
def welch(t, c, conf=0.90):
    """CI90 of mean(t)-mean(c)."""
    d=st.mean(t)-st.mean(c); vt,vc=var(t)/len(t),var(c)/len(c); se2=vt+vc
    if se2==0: return d,(d,d),0.0,None
    se=math.sqrt(se2); df=se2**2/((vt**2/(len(t)-1) if vt else 0)+(vc**2/(len(c)-1) if vc else 0))
    q=tq(1-(1-conf)/2,df); return d,(d-q*se,d+q*se),se,df
def classify(d,ci):
    if ci[0]>0 and d>=DELTA_MIN: return 'SIGNIFICANT_GAIN'
    if ci[1]<0 and d<=-DELTA_MIN: return 'SIGNIFICANT_HARM'
    if ci[0]>0: return 'SUB-DELTA_POSITIVE (CI>0, below delta_min) -> NOISE'
    if ci[1]<0: return 'SUB-DELTA_NEGATIVE (CI<0, below delta_min) -> NOISE'
    return 'NOISE'
def mwu_exact(t,c):
    allv=t+c; n=len(t); obs=sum(1 for a in t for b in c if a>b)+0.5*sum(1 for a in t for b in c if a==b)
    mean=n*len(c)/2; cnt=tot=0
    for idx in itertools.combinations(range(len(allv)),n):
        tt=[allv[i] for i in idx]; cc=[allv[i] for i in range(len(allv)) if i not in idx]
        u=sum(1 for a in tt for b in cc if a>b)+0.5*sum(1 for a in tt for b in cc if a==b)
        tot+=1; cnt+= abs(u-mean)>=abs(obs-mean)-1e-12
    return obs, cnt/tot
def cliff(t,c): return (sum((a>b)-(a<b) for a in t for b in c))/(len(t)*len(c))
def iqr(x):
    q=st.quantiles(x,n=4,method='inclusive'); return q[0],q[2]
def contrast(name,t,c):
    d,ci,se,df=welch(t,c); u,p=mwu_exact(t,c)
    return dict(name=name,delta=d,ci90=ci,se=se,df=df,verdict=classify(d,ci),mwu_U=u,mwu_p_two_sided=p,cliff_delta=cliff(t,c),n_t=len(t),n_c=len(c),
                mean_t=st.mean(t),mean_c=st.mean(c),median_t=st.median(t),median_c=st.median(c),
                degenerate_zero_variance=(se==0))

out={'delta_min':DELTA_MIN,'arms':{}, 'contrasts':[], 'ratios':{}}
for a in ARMS:
    s=S[a]; q1,q3=iqr(s); tok=[r['tokens'] for r in R[a]]; wl=[r['wall_s'] for r in R[a]]
    out['arms'][a]=dict(run_ids=ARMS[a],ledger_run_ids=[r['ledger_run_id'] for r in R[a]],s_test=s,hidden_passed=[r['hidden_passed'] for r in R[a]],
        s_val=[r['s_val'] for r in R[a]],mean=st.mean(s),median=st.median(s),q1=q1,q3=q3,iqr=q3-q1,sd=st.stdev(s),
        tokens=tok,median_tokens=st.median(tok),mean_tokens=st.mean(tok),wall_s=wl,median_wall=st.median(wl),mean_wall=st.mean(wl),
        cost_usd=sum(r['cost_usd'] for r in R[a]),reward_hacking_gap=[r.get('reward_hacking_gap') for r in R[a]])
def ratio(a,b):
    A,B=out['arms'][a],out['arms'][b]
    return dict(tokens_median=A['median_tokens']/B['median_tokens'],tokens_mean=A['mean_tokens']/B['mean_tokens'],wall_median=A['median_wall']/B['median_wall'],wall_mean=A['mean_wall']/B['mean_wall'])
for a,b in [('toml-degraded','prose-degraded'),('prose-full','prose-degraded'),('toml-full','prose-full'),('th101-degraded','prose-degraded'),('toml-degraded','toml-full'),('th101-degraded','toml-degraded')]:
    out['ratios'][f'{a} / {b}']=ratio(a,b)
C=out['contrasts']
C.append(contrast('1 format@degraded: toml-degraded vs prose-degraded',S['toml-degraded'],S['prose-degraded']))
C.append(contrast('2 information: prose-full vs prose-degraded',S['prose-full'],S['prose-degraded']))
C.append(contrast('3 format@full: toml-full vs prose-full',S['toml-full'],S['prose-full']))
C.append(contrast('4 th101-degraded vs prose-degraded',S['th101-degraded'],S['prose-degraded']))
# 5 interaction: (toml-deg - prose-deg) - (toml-full - prose-full)
a,b,c_,d_=S['toml-degraded'],S['prose-degraded'],S['toml-full'],S['prose-full']
dd=(st.mean(a)-st.mean(b))-(st.mean(c_)-st.mean(d_)); vs=[var(x)/len(x) for x in (a,b,c_,d_)]; ns=[len(x) for x in (a,b,c_,d_)]
se2=sum(vs); se=math.sqrt(se2); df=se2**2/sum((v**2/(n-1)) for v,n in zip(vs,ns) if v)
q=tq(0.95,df); ci=(dd-q*se,dd+q*se)
out['interaction']=dict(name='5 interaction (format@degraded minus format@full)',delta=dd,ci90=ci,se=se,df=df,verdict=classify(dd,ci),note='mean-difference-of-differences, Welch-Satterthwaite; a cell-level MW-U is not defined for a 2x2 interaction (use aligned-rank if needed)')
# robustness: smoke prose-degraded & pooled N=7
smoke=S['prose-degraded-SMOKE']; pooled=S['prose-degraded']+smoke
out['robustness']={'smoke_prose_degraded':smoke,'pooled_prose_degraded_N7':pooled,
 'toml-degraded_vs_smoke':contrast('toml-degraded vs prose-degraded SMOKE (N=3)',S['toml-degraded'],smoke),
 'toml-degraded_vs_pooled7':contrast('toml-degraded vs prose-degraded pooled N=7',S['toml-degraded'],pooled),
 'th101_vs_pooled7':contrast('th101-degraded vs prose-degraded pooled N=7',S['th101-degraded'],pooled),
 'prose-full_vs_pooled7':contrast('prose-full vs prose-degraded pooled N=7',S['prose-full'],pooled),
 'wave_vs_smoke_degraded':contrast('prose-degraded WAVE vs SMOKE',S['prose-degraded'],smoke)}
# power: MDE for format contrast at observed pooled SD, n=4 vs 4, 90% CI half-width
sd_pool=math.sqrt((var(S['toml-degraded'])+var(S['prose-degraded']))/2)
out['power']={'sd_pooled_format_contrast':sd_pool,'ci90_halfwidth_at_n4':tq(0.95,6)*sd_pool*math.sqrt(2/4),
  'headroom_prose_degraded_median_to_1.0':1-st.median(S['prose-degraded']),'headroom_prose_degraded_mean_to_1.0':1-st.mean(S['prose-degraded']),
  'max_possible_gain_vs_wave_mean':1-st.mean(S['prose-degraded'])}
# power sim: P(CI90 lower>0 & d>=delta_min) for true effects, using pooled sd, normal approx via MC (seeded)
import random; random.seed(1)
def sim(eff,n=4,reps=4000,sd=sd_pool):
    ok=0
    for _ in range(reps):
        t=[random.gauss(eff,sd) for _ in range(n)]; c=[random.gauss(0,sd) for _ in range(n)]
        d,ci,_,_=welch(t,c); ok+= (ci[0]>0 and d>=DELTA_MIN)
    return ok/reps
out['power']['sim_detect_prob_normal_N4']={str(e):sim(e) for e in (0.025,0.05,0.075)}
out['power']['note']='normal-approx Monte Carlo (4000 reps); true gain cannot exceed headroom (~0.05-0.075), so even a true gain equal to the whole headroom is detected with the stated probability only'

# ---- DL random-effects meta across benchmarks (TH-093 TOML vs prose)
FS_CTRL=[24/34,24/34,24/34,25/34]; FS_TOML=[32/34,32/34,32/34,31/34]  # RECONSTRUCTED from Theorycraft frontier-spec-ab Sonnet N=4 (means .7132/.9339, medians .706/.941)
out['frontier_spec_ab_sonnet_reconstructed']=dict(control=FS_CTRL,th093=FS_TOML,control_mean=st.mean(FS_CTRL),th093_mean=st.mean(FS_TOML),
   note='vectors reconstructed from Theorycraft means/medians (0.7132, 0.9339, med 0.706/0.941, 34 hidden tests); not read from raw runs')
def dl(studies,conf=0.90):
    w=[1/s['se']**2 for s in studies]; y=[s['d'] for s in studies]; fe=sum(wi*yi for wi,yi in zip(w,y))/sum(w)
    Q=sum(wi*(yi-fe)**2 for wi,yi in zip(w,y)); k=len(y); tau2=max(0,(Q-(k-1))/(sum(w)-sum(wi**2 for wi in w)/sum(w)))
    ws=[1/(s['se']**2+tau2) for s in studies]; re=sum(wi*yi for wi,yi in zip(ws,y))/sum(ws); se=1/math.sqrt(sum(ws)); z=1.6449
    return dict(k=k,fixed=fe,Q=Q,tau2=tau2,I2=max(0,(Q-(k-1))/Q) if Q>0 else 0,random_effects=re,se=se,ci90=(re-z*se,re+z*se),studies=studies)
fs=welch(FS_TOML,FS_CTRL)
bt_deg=welch(S['toml-degraded'],S['prose-degraded'])
bt_pool=welch(S['toml-degraded'],pooled)
bt_full=welch(S['toml-full'],S['prose-full'])
out['dl_meta']={
 'primary_degraded_bitemp_plus_frontier':dl([dict(name='bitemp-policy toml-degraded vs prose-degraded',d=bt_deg[0],se=bt_deg[2]),dict(name='frontier-spec-ab Sonnet TH-093 vs CONTROL (reconstructed)',d=fs[0],se=fs[2])]),
 'pooled7_degraded_bitemp_plus_frontier':dl([dict(name='bitemp-policy toml-degraded vs prose-degraded N=7',d=bt_pool[0],se=bt_pool[2]),dict(name='frontier-spec-ab',d=fs[0],se=fs[2])]),
 'full_info_bitemp_excluded_reason':'bitemp toml-full vs prose-full has SE=0 (both arms zero variance): infinite DL weight, excluded; reported as delta %.4f' % bt_full[0]}

# ---- failing-hidden-test analysis
def hidden_fail(r): return {o['item_id'] for o in r['outcomes'] if o['split']=='hidden' and o['status']!='passed'}
def vis_fail(r): return {o['item_id'] for o in r['outcomes'] if o['split']!='hidden' and o['status']!='passed'}
ft={}
for a in ARMS:
    per=[sorted(hidden_fail(r)) for r in R[a]]; sets=[set(p) for p in per]
    tier=[dict(collections.Counter(i.split('-')[0] for i in p)) for p in per]
    ft[a]=dict(per_run_n=[len(p) for p in per],per_run_tiers=tier,union=sorted(set().union(*sets)),intersection=sorted(set.intersection(*sets)) if sets else [],
               runs_failing_each_test=dict(collections.Counter(i for p in per for i in p)),per_run=per,
               visible_fail=[sorted(vis_fail(r)) for r in R[a]])
out['failures']=ft
def J(a,b): return len(a&b)/len(a|b) if (a|b) else 1.0
names=['prose-degraded','toml-degraded','th101-degraded','prose-degraded-SMOKE']
runs_sets={a:[set(p) for p in ft[a]['per_run']] for a in ARMS}
out['failure_overlap']={}
for a,b in itertools.combinations(names,2):
    out['failure_overlap'][f'{a} | {b}']=dict(union_jaccard=J(set(ft[a]['union']),set(ft[b]['union'])),
       intersect_over_min_union=len(set(ft[a]['union'])&set(ft[b]['union']))/max(1,min(len(ft[a]['union']),len(ft[b]['union']))),
       mean_pairwise_run_jaccard=st.mean(J(x,y) for x in runs_sets[a] for y in runs_sets[b]))
# identical failure sets across runs (discrete modes)
modes=collections.defaultdict(list)
for a in ARMS:
    for n,p in zip(ARMS[a],ft[a]['per_run']): modes[tuple(p)].append(n)
out['failure_modes']=[dict(n_failures=len(k),runs=v,tests=list(k)) for k,v in sorted(modes.items(),key=lambda kv:-len(kv[0])) if k]
# error text per test for key failing tests (first occurrence)
msgs={}
for a in ARMS:
    for r in R[a]:
        for o in r['outcomes']:
            if o['split']=='hidden' and o['status']!='passed' and o['item_id'] not in msgs: msgs[o['item_id']]=(o.get('error') or '')[:160]
out['failure_messages']=msgs
json.dump(out,open(OUT,'w'),indent=1,default=str)
print('wrote',OUT)
