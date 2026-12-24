import csv,json,collections,urllib.request,time
from concurrent.futures import ThreadPoolExecutor as T
R=list(csv.DictReader(open('C:/codex/SARSIM/data/iceye_scene_locations.csv',encoding='utf-8-sig')))
def f(r):
    if not r['grd-json']: return r['成像模式'],'no-json',None,None
    u=r['grd-json']
    if u.startswith('s3://'): b,k=u[5:].split('/',1); u=f'https://{b}.s3.amazonaws.com/{k}'
    for i in range(4):
        try: p=json.load(urllib.request.urlopen(u,timeout=20))['properties'];break
        except Exception as e: err=repr(e); time.sleep(1)
    else: return r['成像模式'],'ERR '+err[:60],None,None
    m=p.get('iceye:amplitude_mapping') or {}
    return r['成像模式'],m.get('function'),bool(p.get('iceye:calibration_factor')),json.dumps(m.get('parameters'))[:60]
with T(16) as e: C=collections.Counter(e.map(f,R))
for k,v in sorted(C.items(),key=str): print(v,k)
