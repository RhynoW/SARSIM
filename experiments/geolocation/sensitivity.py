"""事後（探索性）分析：參考影像偏差的影響，以及整區單一位移的互相關。"""
import csv,json,numpy as np,cv2
from scipy.signal import fftconvolve
R=json.load(open('results.json',encoding='utf-8')); rows=list(csv.DictReader(open('manual_points.csv',encoding='utf-8-sig')))
P=np.array([[float(r['dE_m']),float(r['dN_m'])] for r in rows]); st=lambda q:dict(mean_dE=round(float(q[:,0].mean()),1),mean_dN=round(float(q[:,1].mean()),1),**{k:round(float(f(np.hypot(*q.T))),1) for k,f in (('median',np.median),('p95',lambda v:np.percentile(v,95)),('max',np.max))})
S=[(0.,0.)]+[(s['median_dE'],s['median_dN']) for s in R['s2_vs_s2'] if '20251210_2' not in s['ref']]   # 12-10 有兩個處理版本，只計一次
S=np.array(S); out={'s2_dates_used':len(S),'s2_offsets_vs_reference':S.tolist(),'s2_mean':S.mean(0).round(1).tolist(),'s2_sd':S.std(0,ddof=1).round(1).tolist(),
 'raw':st(P),'relative_to_s2_date_mean':st(P-S.mean(0)),'leave_out_ramp_Q1Q2':st(P[[r['id'] not in('Q1','Q2') for r in rows]]),
 'scatter_after_removing_own_mean':st(P-P.mean(0))}
z=np.load('data.npz'); ny,nx=z['sar'].shape; ok=cv2.erode(z['ok'].astype('uint8'),np.ones((81,81)),borderValue=0)>0
def g(v,s=3.0):
    v=cv2.GaussianBlur(v,(0,0),s); m=np.hypot(cv2.Sobel(v,cv2.CV_32F,1,0),cv2.Sobel(v,cv2.CV_32F,0,1)); return np.minimum(m,np.percentile(m,95))
rad=g(cv2.GaussianBlur(np.log(z['sar']+1),(0,0),2.)).astype(float); K=24; OFF=1
def whole(o,mask):
    # 遮罩式正規化互相關，以 FFT 計算
    n=mask.sum(); a=np.where(mask,o-o[mask].mean(),0)/o[mask].std()
    cc=lambda x,y:fftconvolve(y,x[::-1,::-1],mode='same')[(ny-1)//2-K+OFF:(ny-1)//2+K+1+OFF,(nx-1)//2-K+OFF:(nx-1)//2+K+1+OFF]/n
    w=mask.astype(float); mean=cc(w,rad); m=cc(a,rad)/np.sqrt(cc(w,rad*rad)-mean**2)
    i,j=np.unravel_index(m.argmax(),m.shape); return (j-K)*2.5,-(i-K)*2.5,round(float(m.max()),3),round(float(m.max()-np.median(m)),3)
def check():
    # 自我檢驗：雷達影像相對自身平移 (+15 m E, -10 m N) 應被量回
    global rad
    keep=rad; ref=rad.copy(); rad=np.roll(rad,(4,6),(0,1)); q=whole(ref,ok); rad=keep; return q
out['self_check_expected_E15_N-10']=check()
meta=json.load(open('reference_images.json')); out['whole_area_ncc']=[]
for k,im in enumerate(z['s2']):
    o=g(cv2.resize(np.log(im.astype('float32')+1),(nx,ny),interpolation=cv2.INTER_CUBIC))
    q=[whole(o,ok&m) for m in (np.ones_like(ok),np.indices(ok.shape)[1]<nx//2,np.indices(ok.shape)[1]>=nx//2)]
    out['whole_area_ncc'].append(dict(ref=meta[k]['id'],all=q[0],west_half=q[1],east_half=q[2]))
json.dump(out,open('sensitivity.json','w'),indent=1); print(json.dumps(out,indent=0))
