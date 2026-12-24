import json,collections,numpy as np,csv,sys
rows=[json.loads(l) for l in open('raw.jsonl',encoding='utf-8')]; NAME={'10552272':'Stripmap','10574230':'Scan'}
fail=[r for r in rows if r.get('phase')=='run']; rows=[r for r in rows if r.get('phase')!='run']
g=collections.defaultdict(list)
for r in rows: g[r['scene'],r['state'],r['phase']].append(r)
out=[]
for (s,st,p),v in g.items():
    # settle：操作序列返回後（含最後一次 200 ms 等待）的剩餘等待；返回前已載完者為負值，以 0 計
    key='settle' if p=='fast_pan' else 'full'; bad=[r for r in v if r['timeout'] or r['errors'] or r[key] is None]
    ok=[r for r in v if r not in bad]; f=np.array([max(0,r[key]) for r in ok]); vis=np.array([r['visible'] for r in ok if r['visible'] is not None])
    if not len(f): continue
    out.append(dict(scene=NAME[s],state=st,phase=p,n=len(v),failed=len(bad),visible_median=round(float(np.median(vis)),2) if len(vis) else None,
        full_median=round(float(np.median(f)),2),full_p90=round(float(np.percentile(f,90)),2),full_max=round(float(f.max()),2),over_20s=int((f>20).sum()),MB_median=round(float(np.median([r['MB'] for r in ok])),1)))
with open('summary.csv','w',encoding='utf-8-sig',newline='') as h:
    w=csv.DictWriter(h,out[0]); w.writeheader(); w.writerows(out)
print('runs failed',len(fail),[r['error'][:120] for r in fail])
print(*out[0],sep=' | ')
for o in out: print(*o.values(),sep=' | ')
print('slow (>12 s):',[(NAME[r['scene']],r['run'],r['state'],r['phase'],r['full'],r['MB']) for r in rows if r['full'] and r['full']>12])
