import sys,numpy as np,cv2
C={'P01':(265320,8667385),'P02':(265295,8667060),'P03':(265255,8666750),'P04':(265545,8666515),'P05':(265870,8666310),'P06':(266215,8668350),
'P07':(265965,8667855),'P08':(266335,8667660),'P09':(266485,8667795),'P10':(266280,8668195),'P11':(267665,8666840),'P12':(267850,8665940),
'P13':(267120,8666750),'P14':(265270,8665450),'P15':(267245,8668830),'P16':(267310,8668480),
'Q1':(265640,8665020),'Q2':(266020,8665030),'Q3':(267540,8667290),'Q4':(267830,8666290),'Q5':(264110,8665020),'Q6':(265870,8665930),'Q7':(267310,8668480),'Q8':(267690,8666840),'Q9':(266760,8665850)}
H=150; Z=1.0; SZ=600   # 300 m 視窗，0.5 m/px 顯示
d=np.load('data.npz'); W,S,E,N=d['extent']
def view(kind,p,shift=(0,0),idx=0):
    a,res=(np.log(d['s2'][idx].astype('float32')+1),10.) if kind=='s2' else (cv2.GaussianBlur(np.log(d['sar']+1),(0,0),.8),2.5)
    e,n=C[p][0]+shift[0],C[p][1]+shift[1]
    x=(e-H+(np.arange(SZ)+.5)*2*H/SZ-W)/res-.5; y=(N-(n+H-(np.arange(SZ)+.5)*2*H/SZ))/res-.5
    X,Y=np.meshgrid(x.astype('float32'),y.astype('float32')); v=cv2.remap(a,X,Y,cv2.INTER_CUBIC if kind=='s2' else cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    lo,hi=np.percentile(v,[1,99]); v=cv2.cvtColor(np.uint8(np.clip((v-lo)/(hi-lo+1e-6),0,1)*255),cv2.COLOR_GRAY2BGR)
    for k in range(int((e-H)//50+1)*50,int(e+H),50):
        q=int((k-e+H)*SZ/2/H); big=k%100==0; cv2.line(v,(q,0),(q,SZ),(0,170,220) if big else (120,90,0),1)
        if big: cv2.putText(v,str(k%10000),(q+2,SZ-5),0,.45,(0,255,255),1)
    for k in range(int((n-H)//50+1)*50,int(n+H),50):
        q=int((n+H-k)*SZ/2/H); big=k%100==0; cv2.line(v,(0,q),(SZ,q),(0,170,220) if big else (120,90,0),1)
        if big: cv2.putText(v,str(k%10000),(2,q-3),0,.45,(0,255,255),1)
    cv2.putText(v,p+' '+kind,(8,22),0,.7,(80,255,80),2); return v
if __name__=='__main__':
    kind,out=sys.argv[1:3]; ps=sys.argv[3:]
    v=[cv2.copyMakeBorder(view(kind,p),4,4,4,4,cv2.BORDER_CONSTANT,value=(255,255,255)) for p in ps]
    v+=[v[0]*0]*(-len(v)%3); cv2.imwrite(out,np.vstack([np.hstack(v[i:i+3]) for i in range(0,len(v),3)]))
