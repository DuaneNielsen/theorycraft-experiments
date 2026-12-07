
import json,glob,math,itertools,statistics as st,collections,sys
R='/tmp/emcp-q1w1-bitemp/results/'
runs={}
for f in sorted(glob.glob(R+'*.json')):
    d=json.load(open(f)); runs[d['run_id']]=d
def arm(ids): return [runs[i] for i in ids]
A={
 'prose-full':['q1w1-smoke-control_prose-s1']+['q1w1-control_prose-s%d'%i for i in (2,3,4)],
 'toml-full':['q1w1-smoke-th093_toml-s1']+['q1w1-th093_toml-s%d'%i for i in (2,3,4)],
 'prose-degraded':['q1w1-control_degraded-s%d'%i for i in (1,2,3,4)],
 'toml-degraded':['q1w1-th093_toml_degraded-s%d'%i for i in (1,2,3,4)],
 'th101-degraded':['q1w1-th101_degraded-s%d'%i for i in (1,2,3,4)],
 'prose-degraded-smoke':['q1w1-smoke-control_degraded-s%d'%i for i in (1,2,3)],
}
for k,v in A.items():
    for i in v: assert i in runs,(k,i)
def q(xs,p):
    xs=sorted(xs);n=len(xs);h=(n-1)*p;l=int(math.floor(h));u=min(l+1,n-1);return xs[l]+(xs[u]-xs[l])*(h-l)
def lbeta(a,b): return math.lgamma(a)+math.lgamma(b)-math.lgamma(a+b)
def betacf(a,b,x):
    qab=a+b;qap=a+1;qam=a-1;c=1;d=1-qab*x/qap
    d=1e-30 if abs(d)<1e-30 else d;d=1/d;h=d
    for m in range(1,300):
        m2=2*m;aa=m*(b-m)*x/((qam+m2)*(a+m2));d=1+aa*d;d=1e-30 if abs(d)<1e-30 else d;c=1+aa/c;c=1e-30 if abs(c)<1e-30 else c;d=1/d;h*=d*c
        aa=-(a+m)*(qab+m)*x/((a+m2)*(qap+m2));d=1+aa*d;d=1e-30 if abs(d)<1e-30 else d;c=1+aa/c;c=1e-30 if abs(c)<1e-30 else c;d=1/d;de=d*c;h*=de
        if abs(de-1)<1e-12:break
    return h
def ibeta(a,b,x):
    if x<=0:return 0.0
    if x>=1:return 1.0
    bt=math.exp(-lbeta(a,b)+a*math.log(x)+b*math.log(1-x))
    return bt*betacf(a,b,x)/a if x<(a+1)/(a+b+2) else 1-bt*betacf(b,a,1-x)/b
def tcdf(t,df):
    x=df/(df+t*t);p=0.5*ibeta(df/2,0.5,x);return 1-p if t>0 else p
def tq(p,df):
    lo,hi=0,100
    for _ in range(200):
        mid=(lo+hi)/2
        if tcdf(mid,df)<p:lo=mid
        else:hi=mid
    return (lo+hi)/2
def welch(a,b):
    ma,mb=st.mean(a),st.mean(b);va,vb=st.variance(a),st.variance(b);na,nb=len(a),len(b)
    se2=va/na+vb/nb;diff=ma-mb
    if se2==0: return diff,diff,diff,None
    se=math.sqrt(se2);df=se2**2/((va/na)**2/(na-1)+(vb/nb)**2/(nb-1)) if se2>0 else 1
    t=tq(0.95,df);return diff,diff-t*se,diff+t*se,df
def mwu(a,b):
    na,nb=len(a),len(b);allv=a+b;n=na+nb
    def U(idx):
        s=0.0
        for i in idx:
            for j in range(n):
                if j in idx: continue
                s+= 1 if allv[i]>allv[j] else (0.5 if allv[i]==allv[j] else 0)
        return s
    u0=U(set(range(na)));mu=na*nb/2;cnt=0;tot=0
    for c in itertools.combinations(range(n),na):
        tot+=1
        if abs(U(set(c))-mu)>=abs(u0-mu)-1e-12: cnt+=1
    return u0,cnt/tot
def cliff(a,b):
    return sum((x>y)-(x<y) for x in a for y in b)/(len(a)*len(b))
def classify(diff,lo,hi,dmin=0.05):
    if lo>0 and diff>=dmin: return 'SIGNIFICANT_GAIN'
    if hi<0 and diff<=-dmin: return 'SIGNIFICANT_HARM'
    if lo>0: return 'NOISE (CI>0 but below delta_min)'
    if hi<0: return 'NOISE (CI<0 but below delta_min)'
    return 'NOISE'
V={k:[r['s_test'] for r in arm(v)] for k,v in A.items()}
out=[]
P=lambda *a: out.append(' '.join(str(x) for x in a))
P('## arms')
for k,v in A.items():
    rs=arm(v);x=V[k];tok=[r['tokens'] for r in rs];w=[r['wall_s'] for r in rs];c=[r['cost_usd'] for r in rs]
    P(k,'hidden=',[r['hidden_passed'] for r in rs],'s_test=',x,'median=%.4f'%st.median(x),'IQR=[%.4f,%.4f]'%(q(x,.25),q(x,.75)),'mean=%.4f'%st.mean(x),
      'sval=',[r['s_val'] for r in rs],'tok_med=%d'%st.median(tok),'tok=',tok,'wall_med=%.1f'%st.median(w),'wall=',w,'cost_med=%.3f'%st.median(c))
base='prose-degraded'
P('## ratios vs prose-degraded (median/median)')
for k in A:
    rs=arm(A[k]);b=arm(A[base])
    P(k,'tok x%.2f'%(st.median([r['tokens'] for r in rs])/st.median([r['tokens'] for r in b])),'wall x%.2f'%(st.median([r['wall_s'] for r in rs])/st.median([r['wall_s'] for r in b])),
      'cost x%.2f'%(st.median([r['cost_usd'] for r in rs])/st.median([r['cost_usd'] for r in b])))
P('## ratios vs prose-full')
for k in ('toml-full',):
    rs=arm(A[k]);b=arm(A['prose-full'])
    P(k,'tok x%.2f'%(st.median([r['tokens'] for r in rs])/st.median([r['tokens'] for r in b])),'wall x%.2f'%(st.median([r['wall_s'] for r in rs])/st.median([r['wall_s'] for r in b])))
C=[('1 format@degraded: toml-degraded vs prose-degraded','toml-degraded','prose-degraded'),
   ('2 information: prose-full vs prose-degraded','prose-full','prose-degraded'),
   ('3 format@full: toml-full vs prose-full','toml-full','prose-full'),
   ('4 th101-degraded vs prose-degraded','th101-degraded','prose-degraded'),
   ('4b th101-degraded vs toml-degraded','th101-degraded','toml-degraded'),
   ('robustness: toml-degraded vs prose-degraded SMOKE(n=3)','toml-degraded','prose-degraded-smoke'),
   ('robustness: toml-degraded vs prose-degraded pooled (n=7)','toml-degraded','POOL'),
   ('robustness: prose-full vs prose-degraded pooled (n=7)','prose-full','POOL'),
   ('robustness: th101 vs prose-degraded pooled (n=7)','th101-degraded','POOL')]
V['POOL']=V['prose-degraded']+V['prose-degraded-smoke']
P('## contrasts (diff in s_test, CI90 Welch, exact MWU two-sided, Cliff)')
for name,a,b in C:
    d,lo,hi,df=welch(V[a],V[b]);u,p=mwu(V[a],V[b])
    P(name,'| diff=%+.4f CI90=[%+.4f,%+.4f] df=%s'%(d,lo,hi,None if df is None else round(df,2)),'| U=%.1f p=%.4f'%(u,p),'| cliff=%+.3f'%cliff(V[a],V[b]),'|',classify(d,lo,hi))
# interaction
a,b,c,d_=V['toml-degraded'],V['prose-degraded'],V['toml-full'],V['prose-full']
ig=(st.mean(a)-st.mean(b))-(st.mean(c)-st.mean(d_))
vs=[st.variance(x)/len(x) for x in (a,b,c,d_)]
se=math.sqrt(sum(vs));df=sum(vs)**2/sum(v*v/(len(x)-1) for v,x in zip(vs,(a,b,c,d_)))
t=tq(.95,df);P('## 5 interaction (format effect at degraded minus format effect at full): %+.4f CI90=[%+.4f,%+.4f] df=%.2f'%(ig,ig-t*se,ig+t*se,df),classify(ig,ig-t*se,ig+t*se))
# interaction via median-of-differences exact permutation (label permutation of format within info level)
import random
cells=[a,b,c,d_]
def stat(a,b,c,d_): return (st.mean(a)-st.mean(b))-(st.mean(c)-st.mean(d_))
obs=stat(a,b,c,d_)
# exact permutation within each info level (format labels permuted within level): 70*70 combos
def splits(x,y):
    z=x+y;n=len(z);k=len(x)
    for ci in itertools.combinations(range(n),k):
        s=set(ci);yield [z[i] for i in ci],[z[i] for i in range(n) if i not in s]
cnt=tot=0
L1=list(splits(a,b));L2=list(splits(c,d_))
for x1,y1 in L1:
    e1=st.mean(x1)-st.mean(y1)
    for x2,y2 in L2:
        tot+=1
        if abs(e1-(st.mean(x2)-st.mean(y2)))>=abs(obs)-1e-12: cnt+=1
P('interaction exact permutation p=%.4f (n perms=%d)'%(cnt/tot,tot))
# power: detectable diff at prose-degraded variance
P('## power')
sd=st.stdev(V['prose-degraded']+V['toml-degraded'])
P('pooled sd(prose-deg,toml-deg)=%.4f; headroom above prose-deg median=%.4f; min possible exact MWU p at 4v4=%.4f'%(sd,1-st.median(V['prose-degraded']),2/70))
# failures
P('## failing hidden tests')
def fails(r): return sorted(o['item_id'] for o in r['outcomes'] if o['status']!='passed' and o['split']!='visible')
splits_seen=collections.Counter((o['split']) for r in runs.values() for o in r['outcomes']);P('splits',dict(splits_seen))
F={}
for k,v in A.items():
    P('--',k)
    for i in v:
        r=runs[i];f=fails(r);F.setdefault(k,[]).append(set(f))
        P(' ',i,'hidden_failed=%d'%(r['hidden_total']-r['hidden_passed']),'tiers_failed=',{t:x['total']-x['passed'] for t,x in r['tiers'].items() if x['total']!=x['passed']},'ids=',f)
P('## per-arm fail frequency (hidden)')
for k,sets in F.items():
    cn=collections.Counter(i for s in sets for i in s)
    P(k,'n_runs=%d'%len(sets),dict(sorted(cn.items(),key=lambda t:(-t[1],t[0]))))
P('## jaccard between arm failure unions / intersections')
def un(k):return set().union(*F[k])
def it(k):return set.intersection(*F[k]) if F[k] else set()
for x,y in [('toml-degraded','prose-degraded'),('toml-degraded','prose-degraded-smoke'),('th101-degraded','prose-degraded'),('th101-degraded','toml-degraded'),('toml-full','prose-full'),('prose-full','prose-degraded')]:
    U,W=un(x),un(y);P(x,'vs',y,'union_sizes',len(U),len(W),'shared',len(U&W),'only_first',sorted(U-W),'only_second',sorted(W-U),'always-fail(first)',sorted(it(x)),'always-fail(second)',sorted(it(y)))
# failure messages for ids in prose-degraded
P('## error messages for commonly failing ids')
common=set()
for k in ('prose-degraded','toml-degraded','th101-degraded'):
    cn=collections.Counter(i for s in F[k] for i in s);common|={i for i,c in cn.items() if c>=2}
for i in sorted(common):
    msgs=collections.defaultdict(list)
    for k,v in A.items():
        for rid in v:
            for o in runs[rid]['outcomes']:
                if o['item_id']==i and o['status']!='passed': msgs[k].append((rid.split('-')[-1],(o['error'] or '')[:110]))
    P(i,{k:v[:1] for k,v in msgs.items()})

P('## DL random-effects meta (TH-093 TOML vs prose, mean diff in hidden s_test, 90% CI)')
FS_D=0.2206;FS_CI=(0.1711,0.2701);FS_DF=3.6585  # Theorycraft get_theory_results TH-093 claude-sonnet-5-5 frontier-spec-ab (welch_t, N=4v4)
FS_SE=(FS_CI[1]-FS_CI[0])/2/tq(.95,FS_DF)
def dl(st_):
    w=[1/s[1]**2 for s in st_];y=[s[0] for s in st_];fe=sum(a*b for a,b in zip(w,y))/sum(w);Q=sum(a*(b-fe)**2 for a,b in zip(w,y));k=len(y)
    tau2=max(0,(Q-(k-1))/(sum(w)-sum(a*a for a in w)/sum(w)));ws=[1/(s[1]**2+tau2) for s in st_];re=sum(a*b for a,b in zip(ws,y))/sum(ws);se=1/math.sqrt(sum(ws))
    return dict(fixed=round(fe,4),Q=round(Q,3),tau2=round(tau2,5),I2=round(max(0,(Q-(k-1))/Q),3) if Q>0 else 0,RE=round(re,4),se=round(se,4),ci90=(round(re-1.6449*se,4),round(re+1.6449*se,4)))
d1,l1,h1,_=welch(V['toml-degraded'],V['prose-degraded']);se1=(h1-l1)/2/tq(.95,4.37)
d7,l7,h7,df7=welch(V['toml-degraded'],V['POOL']);se7=(h7-l7)/2/tq(.95,df7)
P('frontier-spec-ab Sonnet (Theorycraft): d=%.4f SE=%.4f'%(FS_D,FS_SE));P('bitemp degraded (N4v4): d=%.4f SE=%.4f'%(d1,se1));P('bitemp degraded pooled (N4v7): d=%.4f SE=%.4f'%(d7,se7))
P('DL k=2 (frontier + bitemp degraded N4v4):',dl([(FS_D,FS_SE),(d1,se1)]))
P('DL k=2 (frontier + bitemp degraded pooled N4v7):',dl([(FS_D,FS_SE),(d7,se7)]))
P('note: bitemp TOML-full vs prose-full has zero variance in both arms (SE=0): excluded from DL (infinite weight); diff=-0.005')
print('\n'.join(out))
