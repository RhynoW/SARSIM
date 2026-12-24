import csv,json,numpy as np,cv2
rng=np.random.default_rng(20261224)
a={r['id']:r for r in csv.DictReader(open('readings_s2.csv',encoding='utf-8'))}
b={r['id']:r for r in csv.DictReader(open('readings_sar.csv',encoding='utf-8'))}
rows=[]
for k in a:
    if a[k]['e'] and b[k]['e']:
        de,dn=float(b[k]['e'])-float(a[k]['e']),float(b[k]['n'])-float(a[k]['n'])
        rows.append((k,a[k]['feature'],de,dn,np.hypot(de,dn),np.hypot(float(a[k]['u']),float(b[k]['u']))))
D=np.array([r[2:] for r in rows]); d=D[:,2]
with open('manual_points.csv','w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f); w.writerow(['id','feature','dE_m','dN_m','distance_m','reading_uncertainty_m']); w.writerows([[*r[:4],round(r[4],1),round(r[5],1)] for r in rows])
B=rng.integers(0,len(d),(20000,len(d))); q=lambda f:[round(float(v),1) for v in np.percentile(f,[2.5,97.5])]
out={'manual':dict(n=len(d),candidates=len(a),excluded=len(a)-len(d),median=round(float(np.median(d)),1),median_ci95=q(np.median(d[B],1)),
 p95=round(float(np.percentile(d,95)),1),max=round(float(d.max()),1),mean_dE=round(float(D[:,0].mean()),1),mean_dE_ci95=q(D[:,0][B].mean(1)),mean_dN=round(float(D[:,1].mean()),1),mean_dN_ci95=q(D[:,1][B].mean(1)),
 sd_dE=round(float(D[:,0].std(ddof=1)),1),sd_dN=round(float(D[:,1].std(ddof=1)),1),median_reading_u=round(float(np.median(D[:,3])),1))}
# ---- 自動比對：兩圖取梯度強度，在 500 m 區塊內做正規化互相關 ----
z=np.load('data.npz'); W,S,E,N=z['extent']; F=2.5; ny,nx=z['sar'].shape
def grad(v):
    v=cv2.GaussianBlur(v,(0,0),2.4); g=np.hypot(cv2.Sobel(v,cv2.CV_32F,1,0),cv2.Sobel(v,cv2.CV_32F,0,1)); return np.minimum(g,np.percentile(g,97))
# 10 m 像元中心對齊 2.5 m 網格：cv2.resize 以像素外緣對齊，兩者一致
opt=[grad(cv2.resize(np.log(i.astype('float32')+1),(nx,ny),interpolation=cv2.INTER_CUBIC)) for i in z['s2']]
L=cv2.GaussianBlur(np.log(z['sar']+1),(0,0),2.0); rad=grad(L); ok=z['ok']
def match(ref,img,mask,half=100,search=24,step=80):
    """回傳各區塊 (列, 行, dE, dN, 峰值, 峰值與次峰差)。img 相對 ref 的位移。"""
    o=[]
    for r in range(half+search,ny-half-search,step):
        for c in range(half+search,nx-half-search,step):
            if mask is not None and not mask[r-half-search:r+half+search,c-half-search:c+half+search].all(): continue
            t=ref[r-half:r+half,c-half:c+half]; s=img[r-half-search:r+half+search,c-half-search:c+half+search]
            m=cv2.matchTemplate(s,t,cv2.TM_CCOEFF_NORMED); i,j=np.unravel_index(m.argmax(),m.shape); p=m[i,j]
            if not(0<i<m.shape[0]-1 and 0<j<m.shape[1]-1): continue
            m2=m.copy(); m2[max(0,i-6):i+7,max(0,j-6):j+7]=-1
            sub=lambda l,c_,h:(l-h)/(2*(l-2*c_+h))
            o.append((r,c,(j-search+sub(m[i,j-1],p,m[i,j+1]))*F,-(i-search+sub(m[i-1,j],p,m[i+1,j]))*F,p,p-m2.max()))
    return np.array(o)
land=cv2.boxFilter((z['s2'][0]>np.percentile(z['s2'][0],45)).astype('float32'),-1,(5,5)); 
def summary(m,good):
    g=m[good]; h=np.hypot(g[:,2],g[:,3])
    return dict(blocks=len(m),accepted=int(good.sum()),median_dE=round(float(np.median(g[:,2])),1),median_dN=round(float(np.median(g[:,3])),1),
      median_dist=round(float(np.median(h)),1),p95_dist=round(float(np.percentile(h,95)),1),max_dist=round(float(h.max()),1))
acc=lambda m:(m[:,4]>.25)&(m[:,5]>.05)
out['auto_vs_dates']=[]; meta=json.load(open('reference_images.json'))
for i,g in enumerate(opt):
    m=match(g,rad,ok); out['auto_vs_dates'].append(dict(ref=meta[i]['id'],**summary(m,acc(m))))
    if i==0:
        np.savetxt('auto_blocks.csv',np.c_[W+m[:,1]*F,N-m[:,0]*F,m[:,2:],acc(m)],delimiter=',',fmt='%.3f',header='e,n,dE_m,dN_m,ncc,peak_margin,accepted',comments='')
out['s2_vs_s2']=[dict(ref=meta[i]['id'],**summary(m,acc(m))) for i in range(1,len(opt)) for m in [match(opt[0],opt[i],None)]]
# 控制組：把雷達影像額外平移 (+15 m E, -10 m N)，方法應量到同樣的變化
sh=cv2.warpAffine(L,np.float32([[1,0,6],[0,1,4]]),(nx,ny),borderMode=cv2.BORDER_REPLICATE)
m=match(opt[0],grad(sh),cv2.erode(ok.astype('uint8'),np.ones((15,15)))>0); out['control_shift_E15_N-10']=summary(m,acc(m))
json.dump(out,open('results.json','w'),ensure_ascii=False,indent=1); print(json.dumps(out,ensure_ascii=False,indent=0))
for r in rows: print(r[0],r[1],*[round(v,1) for v in r[2:]])
