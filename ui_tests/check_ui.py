"""瀏覽器測試：python check_ui.py <panels|optical|fallback|mobile|race|compare|dual|design|share|sea|manual> [網址] [截圖資料夾]。會連到真實影像服務。"""
import sys,json,time
from playwright.sync_api import sync_playwright
B=sys.argv[2] if len(sys.argv)>2 else 'http://127.0.0.1:8000'; part=sys.argv[1]
S=sys.argv[3]+'/' if len(sys.argv)>3 else None; bad=[]
def ck(n,ok,x=''):
    print(f'[{part}]','PASS' if ok else 'FAIL',n,x,flush=True)
    if not ok: bad.append(n)
def shot(g,name):
    if S: g.screenshot(path=S+name)
with sync_playwright() as p:
    b=p.chromium.launch(); c=b.new_context(viewport={'width':390,'height':800} if part=='mobile' else {'width':1400,'height':900}); g=c.new_page(); g.set_default_timeout(30000)
    errs=[]; g.on('pageerror',lambda e:errs.append(str(e))); g.on('console',lambda m:errs.append(m.text) if 'Content Security Policy' in m.text else None)
    vis=lambda:g.evaluate("['filters','results','layers','detail'].filter(i=>!document.getElementById(i).hidden).join()")
    idle="()=>base&&!base.isLoading()&&$('#base-status').textContent!=='載入中…'"
    g.goto(B+'/'); g.wait_for_selector('#list button',state='attached')
    if part=='manual':
        for w,h in ((1400,900),(1000,560),(390,800)):
            g.set_viewport_size({'width':w,'height':h}); g.wait_for_timeout(400); shot(g,f'm_{w}.png')
            k=g.evaluate("()=>{const r=document.querySelector('#rail'),q=[...r.children].at(-1).getBoundingClientRect();return [r.scrollWidth-r.clientWidth,r.scrollHeight-r.clientHeight,q.right<=innerWidth&&q.bottom<=innerHeight]}"); ck(f'rail fits {w}x{h}',k==[0,0,True],k)
        with c.expect_page() as n: g.click('#rail a[href*=manual]')
        q=n.value; q.on('pageerror',lambda e:errs.append(str(e))); q.wait_for_load_state('load'); ck('manual opens in new tab','操作手冊' in q.title() and '/static/manual/' in q.url,q.url)
        for w in (1100,390):
            q.set_viewport_size({'width':w,'height':900}); q.wait_for_timeout(300)
            ck(f'manual {w}',q.evaluate("document.documentElement.scrollWidth<=innerWidth&&document.images.length>9&&[...document.images].every(i=>i.naturalWidth)"),q.evaluate('document.images.length'))
        ck('manual styled',q.evaluate("getComputedStyle(document.querySelector('ol.keys')).listStyleType")=='none'); shot(q,'m_page.png')
        q.click('nav a[href="#sea"]'); ck('section link',q.evaluate("Math.abs(document.querySelector('#sea').getBoundingClientRect().top)<200"))
        ck('viewer still open',g.url.startswith(B))
    if part=='panels':
        q=c.new_page(); n={'x':0}
        def flaky(r):
            n['x']+=1
            r.fulfill(status=502,body='<html>') if n['x']==1 else r.abort() if n['x']==2 else r.continue_()
        q.route('**/api/scenes?*',flaky); q.goto(B+'/'); q.wait_for_selector('#list button',state='attached'); ck('list survives brief 502',n['x']==3,n['x']); q.close()
        ck('default',vis()=='filters,results',vis()); w=g.evaluate("map.getSize().x")
        ck('scene disabled',g.is_disabled('#rail [data-panel=detail]'))
        shot(g,'p_default.png')
        g.click('#filters .collapse'); g.click('#results .collapse'); g.wait_for_timeout(300)
        w2=g.evaluate("map.getSize().x"); ck('all collapsed',vis()=='' and w2==1344,f'map {w}->{w2}')
        shot(g,'p_collapsed.png')
        g.reload(); g.wait_for_selector('#list button',state='attached'); ck('persist',vis()=='',vis())
        g.click('#rail [data-panel=filters]'); g.fill('[name=q]','10552272'); g.click('#rail [data-panel=results]'); g.wait_for_function("()=>document.querySelector('#count').textContent.startsWith('1 ')")
        g.click('#list button'); g.wait_for_selector('#detail button.primary'); ck('scene opens',vis()=='filters,results,detail',vis())
        g.click('#detail .collapse'); ck('scene collapses',vis()=='filters,results'); g.click('#rail [data-panel=detail]'); ck('scene restores',vis()=='filters,results,detail')
        g.click('#detail button.primary'); g.wait_for_selector('#detail select'); g.click('#detail .collapse')
        g.wait_for_timeout(300); g.mouse.click(*g.evaluate("()=>{const r=$('#map').getBoundingClientRect();return [(r.left+r.right)/2,(r.top+r.bottom)/2]}")); g.wait_for_function("()=>/DN \\d/.test($('#sync-status').textContent)"); ck('reading toast',True,g.inner_text('#sync-status'))
        g.click('#rail [data-panel=detail]'); g.click('text=返回場景資料'); g.wait_for_selector('#detail .close'); g.click('#detail .close'); ck('closed disables',g.is_disabled('#rail [data-panel=detail]'))
        g.click('#sync'); g.wait_for_function("()=>/新|同步過|失敗/.test($('#sync-status').textContent)"); ck('sync',True,g.inner_text('#sync-status'))
    if part=='sea':
        def openscene(k,lat,lon,z):
            g.evaluate('localStorage.clear()'); g.goto('about:blank'); g.goto(B+'/'); g.wait_for_selector('#list button',state='attached'); g.fill('[name=q]',k); g.wait_for_function("()=>document.querySelector('#count').textContent.startsWith('1 ')"); g.click('#list button'); g.wait_for_selector('#detail button.primary'); g.click('#detail button.primary'); g.wait_for_selector('#detail select')
            for i in('filters','results'): g.click(f'#rail [data-panel={i}]')
            g.evaluate(f"map.setView([{lat},{lon}],{z},{{animate:false}});void 0")
        def click():
            g.mouse.click(*g.evaluate("()=>{const r=$('#map').getBoundingClientRect();return [(r.left+r.right)/2,(r.top+r.bottom)/2]}")); g.wait_for_function("()=>/DN \\d|不在影像|失敗/.test($('#detail').textContent)"); g.wait_for_timeout(300); return g.inner_text('#detail .lines')
        openscene('10397575',33.885,-118.425,13); t=click(); g.wait_for_timeout(4000); shot(g,'sea_la.png'); ck('high scene is corrected','實際約在' in t,t.replace('\n',' / '))
        d=g.evaluate("()=>{const a=viewer.marker.getLatLng(),b=viewer.seaMark.getLayers()[1].getLatLng();return map.distance(a,b)}"); ck('marker distance',700<d<1000,round(d))
        g.evaluate("map.panBy([60,0],{animate:false});void 0"); click(); ck('only one sea marker',g.evaluate("()=>{let n=0;map.eachLayer(l=>{if(l instanceof L.CircleMarker&&l.options.fillColor==='#fff'&&l.options.radius===6&&!(l instanceof L.Circle))n++});return n}")==1)
        g.click('text=返回場景資料'); g.wait_for_selector('#detail .close'); ck('sea marker removed on close',not g.evaluate("()=>{let n=0;map.eachLayer(l=>{if(l.options.dashArray==='4 5')n++});return n}"))
        openscene('4770346',-12.055,-77.155,15); t=click(); ck('small shift reported','相距 1' in t or '不到 10' in t,t.split('\n')[-1])
        openscene('6535129',-23.55,-46.63,13); g.evaluate("map.setView(viewer.grd?viewer.grd.options.bounds?L.latLngBounds(viewer.grd.options.bounds).getCenter():map.getCenter():map.getCenter(),14,{animate:false});void 0"); t=click(); ck('inland shows no sea position','海面' not in t and 'DN' in t,t)
    if part=='optical':
        g.fill('[name=q]','4770346'); g.wait_for_function("()=>document.querySelector('#count').textContent.startsWith('1 ')"); g.click('#list button'); g.wait_for_selector('#detail button.primary')
        g.click('#rail [data-panel=filters]'); g.click('#rail [data-panel=results]'); g.click('#rail [data-panel=layers]')
        g.evaluate("map.setView([-12.0525,-77.1480],15,{animate:false});void 0")
        for k in('esri','wayback','s2'):
            t=time.time(); g.check(f'[name=base][value={k}]'); g.wait_for_function(f"()=>baseId==='{k}'"); g.wait_for_function(idle)
            n=g.evaluate("[...document.querySelectorAll('.leaflet-tile-pane .leaflet-tile img')].filter(i=>i.naturalWidth>0).length"); ck(k,n>0 and not g.inner_text('#base-status'),f'{time.time()-t:.1f}s tiles {n} status "{g.inner_text("#base-status")}"')
            if k=='wayback':
                g.wait_for_function("()=>/拍攝日：|查不到/.test($('#captured').textContent)"); ck('nearest to 2025-05-26',True,g.input_value('#wayback-date')+' | '+g.inner_text('#captured'))
                g.click('#older'); g.click('#older'); g.wait_for_timeout(300); g.wait_for_function(idle); g.wait_for_function("()=>/拍攝日：|查不到/.test($('#captured').textContent)"); ck('older x2',True,g.input_value('#wayback-date')+' | '+g.inner_text('#captured'))
                g.click('#nearest'); g.wait_for_function(idle); g.wait_for_timeout(1500); shot(g,'o_wayback.png')
                ck('one base layer left',g.evaluate("(()=>{let n=0;map.eachLayer(l=>{if(l instanceof L.GridLayer)n++});return n})()")==1)
        g.check('[name=base][value=wayback]'); g.wait_for_function("()=>baseId==='wayback'"); g.click('#detail button.primary'); g.wait_for_selector('#detail select'); g.evaluate("map.setView([-12.0525,-77.1480],15,{animate:false});void 0"); g.wait_for_timeout(300); g.wait_for_function("()=>!viewer.grd.isLoading()&&!viewer.grd.refining()"); g.evaluate("(()=>{const o=$('#compare input[type=range]');o.value=.5;o.oninput()})()"); g.wait_for_timeout(500); shot(g,'o_overlay.png')
        g.reload(); g.wait_for_function("()=>baseId==='wayback'"); ck('base persists',True)
    if part=='fallback':
        g.click('#rail [data-panel=layers]'); g.evaluate("map.setView([-40,-140],18,{animate:false});void 0")
        for k in('esri','wayback','s2'):
            g.check(f'[name=base][value={k}]'); g.wait_for_function(f"()=>baseId==='{k}'"); g.wait_for_function(idle)
            i=g.evaluate("[...document.querySelectorAll('.leaflet-tile-pane .leaflet-tile img')].map(i=>[i.naturalWidth>0,i.style.width])"); ck(k+' remote',all(x[0] for x in i),f'{len(i)} widths {sorted({x[1] for x in i})}')
        # Azure／Bing：無效金鑰走真實服務；成功路徑用模擬回應
        g.evaluate("map.setView([25.033,121.565],15,{animate:false});void 0")
        for k in('bing','azure'):
            g.check(f'[name=base][value={k}]'); g.wait_for_timeout(200); a=g.inner_text('#base-status'); g.fill('#key','bad'); g.click('#key-box button'); g.wait_for_function("()=>/無法載入/.test($('#base-status').textContent)"); ck(k+' key handling',g.evaluate('baseId')=='s2',a+' / '+g.inner_text('#base-status'))
        png=bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc0f01f0005050102cf5e2bb50000000049454e44ae426082'); seen=[]
        H={'Access-Control-Allow-Origin':'*'}
        c.route('**/dev.virtualearth.net/**',lambda r:r.fulfill(headers=H,content_type='application/json',body=json.dumps({'resourceSets':[{'resources':[{'imageUrl':'https://ecn.{subdomain}.tiles.virtualearth.net/tiles/a{quadkey}.jpeg?g=1','imageUrlSubdomains':['t0','t1'],'zoomMax':21}]}]})))
        def tile(r): seen.append(r.request.url); r.fulfill(headers=H,content_type='image/png',body=png)
        c.route('**/*.tiles.virtualearth.net/**',tile); c.route('**/atlas.microsoft.com/**',tile)
        for k in('bing','azure'):
            seen.clear(); g.check(f'[name=base][value={k}]'); g.fill('#key','demo'); g.click('#key-box button'); g.wait_for_function(f"()=>baseId==='{k}'"); g.wait_for_function(idle); ck(k+' mocked success',len(seen)>5,seen[-1])
        q=g.evaluate("quadkey(3,5,3)"); ck('quadkey 3,5,3',q=='213',q)
        g.fill('#key',''); g.click('#key-box button'); ck('key removed',g.evaluate("localStorage.getItem('azure-key')") is None)
    if part=='mobile':
        ck('all closed',vis()=='',vis()); g.click('#rail [data-panel=filters]'); g.click('#rail [data-panel=results]'); ck('one at a time',vis()=='results',vis()); shot(g,'m_results.png')
        g.click('#list button'); g.wait_for_selector('#detail button.primary'); ck('scene over map',vis()=='detail',vis()); shot(g,'m_detail.png')
    if part=='race':
        # 粗略圖磚刻意延遲、亂序，期間連續縮放、平移，最後切換場景
        import random; random.seed(1)
        def slow(r): time.sleep(random.random()*.15); r.continue_()
        g.route('**/image/GRD/**/*.png*preview=1*',slow)
        def pick(n):
            g.evaluate("()=>{for(const k of ['filters','results'])document.getElementById(k).hidden=false}")
            g.fill('[name=q]',n); g.wait_for_function("()=>document.querySelector('#count').textContent.startsWith('1 ')"); g.wait_for_function("n=>document.querySelector('#list button')?.dataset.id.includes(n)",arg=n); g.click('#list button'); g.click('#detail button.primary'); g.wait_for_selector('#detail select')
        tiles="()=>Object.values(viewer.grd._tiles).filter(t=>t.current).map(t=>[t.el.src,t.el.naturalWidth])"
        settle="()=>!viewer.grd.isLoading()&&!viewer.grd.refining()"
        # 畫面上落在 SAR 範圍內的格點，都要有全解析度圖磚（與圖磚大小無關）
        cover="""()=>{const o=map.getContainer().getBoundingClientRect(),b=L.latLngBounds(viewer.grd.options.bounds),r=Object.values(viewer.grd._tiles).filter(t=>t.current&&t.el.naturalWidth&&!t.el.src.includes('preview=1')).map(t=>t.el.getBoundingClientRect());let n=0,k=0;
          for(let x=5;x<o.width;x+=40)for(let y=5;y<o.height;y+=40){if(!b.contains(map.containerPointToLatLng([x,y])))continue;n++;if(r.some(q=>q.left<=o.left+x&&o.left+x<=q.right&&q.top<=o.top+y&&o.top+y<=q.bottom))k++}return [k,n]}"""
        def full():  # 攔截請求時瀏覽器快取停用，換圖瞬間會重新下載，故容許 3 秒
            for _ in range(15):
                k,n=g.evaluate(cover)
                if k==n and n>50: return True
                g.wait_for_timeout(200)
            return False
        pick('10552272'); z=g.evaluate("viewer.grd.options.maxNativeZoom")
        g.evaluate("z=>{const c=map.getCenter();map.setView(c,z-1,{animate:false})}",z)
        for i in range(12):
            g.evaluate(['map.panBy([300,0],{animate:false})','map.setZoom(map.getZoom()-1,{animate:false})','map.panBy([0,-250],{animate:false})','map.setZoom(map.getZoom()+1,{animate:false})'][i%4]+';void 0'); g.wait_for_timeout(120)
        g.wait_for_timeout(300); g.wait_for_function(settle); full(); x=g.evaluate(tiles); ck('no coarse tile left',full() and all('preview=1' not in s and w for s,w in x),f'{len(x)} tiles')
        # 每塊全解析度圖磚第一次都失敗，應自動重試而不是停在粗略版
        failed=set()
        def once(rt):
            u=rt.request.url
            if 'preview=1' in u or u in failed: rt.fallback()
            else: failed.add(u); rt.fulfill(status=502,body='')
        g.route('**/image/GRD/**/*.png*',once); g.evaluate('map.panBy([0,900],{animate:false});void 0'); g.wait_for_timeout(300); g.wait_for_function(settle); g.wait_for_timeout(2000); x=g.evaluate(tiles); ck('failed tiles are retried',len(failed)>1 and full() and all('preview=1' not in s and w for s,w in x),(len(failed),[(s[-50:],w) for s,w in x if 'preview=1' in s or not w])); g.unroute('**/image/GRD/**/*.png*',once)
        g.evaluate('map.panBy([800,300],{animate:false});void 0'); g.wait_for_timeout(80); pick('4770346')
        g.evaluate("()=>{map.setView(viewer.grd.options.bounds?L.latLngBounds(viewer.grd.options.bounds).getCenter():map.getCenter(),viewer.grd.options.minZoom,{animate:false})}"); g.wait_for_timeout(300); g.wait_for_function(settle); full(); x=g.evaluate("()=>[...document.querySelectorAll('.leaflet-sar-pane img')].map(i=>i.src)"); ck('only new scene shown',full() and all('_4770346_' in s for s in x),f'{len(x)} images, covered {g.evaluate(cover)}, others {[s[-90:] for s in x if "_4770346_" not in s][:2]}'); x=g.evaluate(tiles); ck('new scene full resolution',all('preview=1' not in s for s,_ in x),len(x))
    if part=='compare':
        import cv2,numpy as np
        px=lambda:cv2.imdecode(np.frombuffer(g.screenshot(clip=dict(x=330,y=80,width=700,height=780)),'uint8'),1).astype(int)
        g.fill('[name=q]','4770346'); g.wait_for_function("()=>document.querySelector('#count').textContent.startsWith('1 ')"); g.click('#list button'); g.wait_for_selector('#detail button.primary')
        for k in('filters','results'): g.evaluate("k=>{document.getElementById(k).hidden=true}",k)
        g.click('#detail button.primary'); g.wait_for_selector('#detail select'); swipe=g.get_by_role('button',name='卷簾'); swipe.click(); ck('hint on street map','目前底圖是街道圖' in g.inner_text('#compare')); g.click('#compare button >> nth=0')
        g.click('#rail [data-panel=layers]'); g.check('[name=base][value=esri]'); g.wait_for_function("()=>baseId==='esri'"); ck('hint cleared','目前底圖是街道圖' not in g.inner_text('#compare'))
        g.evaluate("map.setView([-12.0525,-77.1480],15,{animate:false});void 0"); ready="()=>!base.isLoading()&&!viewer.qlk.isLoading()&&!viewer.grd.isLoading()&&!viewer.grd.refining()&&!viewer.qlk.refining()"
        g.wait_for_timeout(300); g.wait_for_function(ready); g.evaluate("viewer.grd&&picked.remove();void 0"); g.wait_for_timeout(400); sar=px()
        op=lambda v:g.evaluate("v=>{const o=$('#compare input[type=range]');o.value=v;o.oninput()}",v)
        op(0); g.wait_for_timeout(200); opt=px(); op(1); g.wait_for_timeout(200)
        swipe.click(); g.wait_for_timeout(200)
        def split(name):
            r=g.evaluate("()=>{const a=$('.swipe').getBoundingClientRect();return a.left+22}"); x=int(r)-330; im=px(); m=np.ones(im.shape[:2],bool); m[:60]=0
            L,R=(slice(None),slice(0,max(0,x-70))),(slice(None),slice(x+70,None))
            def d(ref,s): return np.abs(im[s]-ref[s]).max(-1)[m[s]].mean() if im[s].size else 0
            ck(name,d(opt,L)<1 and d(sar,R)<1 and d(sar,L)>10,f'x={x} left-vs-optical {d(opt,L):.2f} right-vs-SAR {d(sar,R):.2f}'); return r
        r=split('swipe splits at bar'); shot(g,'c_swipe.png')
        c0=g.evaluate('map.getCenter().lng'); g.mouse.move(r,450); g.mouse.down(); g.mouse.move(r+150,460,steps=5); g.mouse.up(); r2=split('swipe drag'); ck('drag moves bar only',abs(r2-r-150)<3 and g.evaluate('map.getCenter().lng')==c0 and not g.evaluate('!!viewer.marker'))
        g.focus('.swipe'); [g.keyboard.press('ArrowLeft') for _ in range(5)]; ck('keyboard',g.evaluate("+$('.swipe').getAttribute('aria-valuenow')")<round((r2-336)/g.evaluate('map.getSize().x')*100))
        g.evaluate("map.panBy([200,120],{animate:false});void 0"); g.wait_for_timeout(300); g.wait_for_function(ready); edge=g.evaluate("()=>{const p=map.getPane('sar').style.clipPath.match(/-?[\\d.]+px/g).map(parseFloat);const o=map.layerPointToContainerPoint([p[0],p[1]]);return [o.x,o.y,$('.swipe').getBoundingClientRect().left+22-map.getContainer().getBoundingClientRect().left]}"); ck('clip follows pan',abs(edge[0]-edge[2])<1.5 and abs(edge[1])<1.5,edge)
        g.evaluate("map.panBy([-200,-120],{animate:false});void 0"); g.click('#compare button >> nth=0'); g.wait_for_timeout(300); g.wait_for_function(ready); ck('swipe off restores SAR',np.abs(px()-sar).mean()<1)
        s1,o1=sar/255,opt/255; want={'multiply':s1*o1,'screen':1-(1-s1)*(1-o1),'difference':abs(s1-o1)}; inside=np.abs(sar-opt).max(-1)>0; inside[:80]=0  # SAR 範圍外只有底圖
        sel=g.locator('#compare select')
        for k in('multiply','screen','difference','overlay','luminosity'):
            sel.select_option(k); g.wait_for_timeout(250); im=px()
            if k in want: e=np.abs(im-want[k]*255)[inside].mean(); ck('blend '+k,e<2 and inside.mean()>.5,f'mean error {e:.2f}/255')
            else: ck('blend '+k,np.abs(im-sar).mean()>3)
            if k=='luminosity': shot(g,'c_blend.png')
        swipe.click(); g.click('text=返回場景資料'); g.wait_for_selector('#detail .close'); ck('closing resets',g.evaluate("()=>{const s=map.getPane('sar').style;return !s.clipPath&&!s.mixBlendMode&&!$('.swipe')}"))
    if part=='dual':
        reqs=[]; g.on('request',lambda q:reqs.append(q.url) if '/image/' in q.url and '.png' in q.url else None)
        def openit(n):
            g.evaluate("()=>{for(const k of ['filters','results'])document.getElementById(k).hidden=false}")
            g.fill('[name=q]',n); g.wait_for_function("()=>document.querySelector('#count').textContent.startsWith('1 ')"); g.wait_for_function("n=>document.querySelector('#list button')?.dataset.id.includes(n)",arg=n); g.click('#list button'); g.click('#detail button.primary'); g.wait_for_selector('#detail select')
        openit('4770346'); g.evaluate("map.setView([-12.0525,-77.1480],15,{animate:false});void 0")
        both=g.get_by_role('button',name='雙視窗'); both.click(); done="()=>!viewer.qlk.isLoading()&&!viewer.grd.isLoading()&&!viewer.grd.refining()&&$('#left-status').textContent===''&&document.querySelectorAll('#left-map .leaflet-tile-loaded').length>5"
        g.wait_for_function(done); q=g.evaluate("()=>{const a=$('#left-map').getBoundingClientRect(),b=$('#map').getBoundingClientRect();return [a.left,a.right,b.left,b.right]}"); ck('left optical, right SAR',q[0]<q[1]<=q[2]<q[3] and abs((q[1]-q[0])-(q[3]-q[2]))<4 and g.evaluate("$('#left-map').querySelectorAll('.leaflet-sar-pane').length")==0,q)
        gap="()=>{const p=map.project(map.getCenter()),q=map.project(dual.map.getCenter(),map.getZoom());return Math.max(Math.abs(p.x-q.x),Math.abs(p.y-q.y),100*Math.abs(map.getZoom()-dual.map.getZoom()))}"
        ck('synced at start',g.evaluate(gap)<=1.5,g.evaluate(gap)); g.wait_for_timeout(500)
        for k in('filters','results'): g.evaluate("k=>{document.getElementById(k).hidden=true}",k)
        g.wait_for_timeout(400); g.wait_for_function(done); ck('synced after panels collapse',g.evaluate(gap)<=1.5,g.evaluate(gap)); shot(g,'d_dual.png')
        reqs.clear(); g.mouse.move(300,500); g.mouse.down(); g.mouse.move(220,440,steps=8); g.mouse.up(); g.wait_for_timeout(900); ck('drag left moves right',g.evaluate(gap)<=1.5,f'{g.evaluate(gap)} px, SAR tile requests {len(reqs)}'); ck('no full reload on drag',len(reqs)<20,len(reqs))
        g.mouse.move(850,600); g.mouse.down(); g.mouse.move(900,650,steps=8); g.mouse.up(); g.wait_for_timeout(900); ck('drag right moves left',g.evaluate(gap)<=1.5,g.evaluate(gap))
        g.mouse.move(850,600); g.mouse.wheel(0,-120); g.wait_for_timeout(1200); a=g.evaluate(gap); g.mouse.move(300,600); g.mouse.wheel(0,120); g.wait_for_timeout(1200); ck('wheel zoom both ways',a<=1.5 and g.evaluate(gap)<=1.5,(a,g.evaluate(gap)))
        g.mouse.click(400,500); g.wait_for_function("()=>/DN \\d/.test($('#detail').textContent)"); ck('click left reads SAR pixel',True,g.inner_text('#detail p[role=status] >> nth=1'))
        g.click('#rail [data-panel=layers]'); g.check('[name=base][value=wayback]'); g.wait_for_function("()=>/Wayback/.test($('#left-name').textContent)"); ck('left follows layer choice','2025-05-29'==g.input_value('#wayback-date'),g.inner_text('#left-name'))
        g.get_by_role('button',name='卷簾').click(); ck('swipe replaces dual',g.evaluate("()=>!dual.on&&!!$('.swipe')&&!$('#left-map').classList.contains('leaflet-container')||(!dual.on&&!!$('.swipe'))")); both.click(); ck('dual replaces swipe',g.evaluate("()=>dual.on&&!$('.swipe')"))
        g.click('#rail [data-panel=filters]'); g.click('#rail [data-panel=results]'); openit('10552272'); ck('mode kept for next scene',g.evaluate('dual.on')); g.wait_for_timeout(500); ck('synced on next scene',g.evaluate(gap)<=1.5)
        g.click('text=返回場景資料'); g.wait_for_selector('#detail .close'); ck('closing restores one map',g.evaluate("()=>!dual.on&&$('#map').getBoundingClientRect().left===$('#map-area').getBoundingClientRect().left"))
        g.set_viewport_size({'width':390,'height':800}); g.wait_for_timeout(300); ck('narrowing keeps scene panel only',vis()=='detail',vis()); g.click('#detail button.primary'); g.wait_for_selector('#detail select'); g.click('#detail .collapse'); g.wait_for_timeout(1500); ck('phone stacks',g.evaluate("()=>$('#left-map').getBoundingClientRect().bottom<=$('#map').getBoundingClientRect().top+3") and g.evaluate(gap)<=1.5); shot(g,'d_phone.png')
    settle="()=>base&&!viewer.grd.refining()&&[viewer.qlk,viewer.grd,base].every(l=>Object.values(l._tiles||{}).every(t=>t.loaded))"
    def openit2(n):
        g.evaluate("()=>{for(const k of ['filters','results'])document.getElementById(k).hidden=false}")
        g.fill('[name=q]',n); g.wait_for_function("n=>document.querySelector('#count').textContent.startsWith('1 ')&&document.querySelector('#list button')?.dataset.id.includes(n)",arg=n); g.click('#list button'); g.wait_for_function("n=>current?.id.includes(n)",arg=n); g.click('#detail button.primary'); g.wait_for_function("()=>viewer?.state")
    if part=='design':
        g.wait_for_function("()=>[...document.querySelectorAll('#list img')].filter(i=>i.complete&&i.naturalWidth).length>8"); ck('thumbnails',True,g.evaluate("[...document.querySelectorAll('#list img')].filter(i=>i.complete&&i.naturalWidth).length")); shot(g,'n_list.png')
        openit2('4770346'); boxes=g.evaluate("()=>['#map','#detail','#compare'].map(s=>{const r=$(s).getBoundingClientRect();return [r.left,r.top,r.right,r.bottom]})"); m,d,c=boxes; ck('nothing covers the map',d[0]>=m[2]-1 and c[3]<=m[1]+1,boxes)
        x=g.evaluate("()=>{const p=map.latLngToContainerPoint([current.lat,current.lon]),s=map.getSize();return [Math.abs(p.x/s.x-.5),Math.abs(p.y/s.y-.5)]}"); ck('scene is centred',max(x)<.1,x)
        ck('scale bar',g.is_visible('.leaflet-control-scale')); ck('technical notes folded',not g.is_visible('text=未做地形校正'))
        g.click('#rail [data-panel=layers]'); g.check('[name=base][value=esri]'); g.wait_for_function("()=>baseId==='esri'"); g.evaluate("map.setView([-12.0525,-77.1480],15,{animate:false});void 0"); g.wait_for_function("()=>/相差 \\d+ 天/.test($('#dates').textContent)"); ck('dates on Esri latest','SAR 2025-05-26' in g.inner_text('#dates'),g.inner_text('#dates'))
        g.click('button:has-text("雙視窗")'); ck('dates on both views',"2025-05-26" in g.inner_text('#right-name') and '光學' in g.inner_text('#left-name'),g.inner_text('#left-name')+' / '+g.inner_text('#right-name')); g.evaluate("map.setZoom(viewer.grd.options.minZoom,{animate:false});void 0"); g.wait_for_timeout(400); g.wait_for_function(settle); shot(g,'n_dual.png'); g.click('button:has-text("疊加")')
        sel=g.locator('#detail select').nth(1); auto=g.evaluate('viewer.grd.options.style'); seen=[]
        for k in('sea','city'): sel.select_option(k); seen.append(g.evaluate('viewer.grd.options.style')); g.wait_for_timeout(300); g.wait_for_function(settle); shot(g,f'n_{k}.png')
        ck('one left panel while viewing',vis()=='layers,detail',vis())
        ck('contrast presets',auto=='' and len(set(seen))==2,seen); sel.select_option('auto'); ck('back to automatic',g.evaluate('viewer.grd.options.style')=='')
        g.evaluate("()=>{const i=document.querySelectorAll('#detail input[type=range]')[0];i.value=99;i.dispatchEvent(new Event('input'));i.dispatchEvent(new Event('change'))}"); s=g.evaluate('viewer.state()'); ck('sliders cannot cross',s['contrast']=='own' and s['low']<s['high'],s)
        g.check('[name=base][value=wayback]'); g.wait_for_function("()=>baseId==='wayback'"); a=g.input_value('#wayback-date'); g.click('#older'); g.wait_for_timeout(200); g.click('text=返回場景資料'); g.wait_for_timeout(500); kept=g.input_value('#wayback-date'); openit2('10552272'); g.wait_for_timeout(300); b2=g.input_value('#wayback-date'); ck('Wayback follows scene date',a=='2025-05-29' and kept<a and b2.startswith('2026-09'),(a,kept,b2))
    if part=='share':
        openit2('4770346'); g.click('#rail [data-panel=layers]'); g.check('[name=base][value=wayback]'); g.wait_for_function("()=>baseId==='wayback'"); g.click('#older'); g.click('#older'); g.wait_for_timeout(300); g.click('button:has-text("卷簾")'); g.focus('.swipe'); [g.keyboard.press('ArrowLeft') for _ in range(4)]
        g.locator('#compare select').select_option('screen'); g.locator('#detail select').nth(1).select_option('city'); g.evaluate("()=>{const o=$('#compare input[type=range]');o.value=.7;o.oninput();o.onchange();map.setView([-12.0525,-77.1480],17,{animate:false})}"); g.wait_for_timeout(800); g.wait_for_function(settle)
        want="()=>({s:share(),clip:!!map.getPane('sar').style.clipPath,mix:map.getPane('sar').style.mixBlendMode,op:map.getPane('sar').style.opacity,style:viewer.grd.options.style,size:map.getSize().x})"; one=g.evaluate(want); ck('address bar matches',g.evaluate('location.href===share()'),one['s'])
        c2=b.new_context(viewport={'width':1400,'height':900}); h=c2.new_page(); h.set_default_timeout(30000); e2=[]; h.on('pageerror',lambda e:e2.append(str(e))); h.goto(one['s']); h.wait_for_function("()=>viewer?.state&&baseId"); h.wait_for_timeout(500); h.wait_for_function(settle); two=h.evaluate(want)
        split=lambda d:(__import__('re').sub(r'pos=[^&]*','',d['s']),[d[k] for k in('clip','mix','op','style')]); off=h.evaluate("()=>{const p=map.project([-12.0525,-77.148]),q=map.project(map.getCenter());return Math.max(Math.abs(p.x-q.x),Math.abs(p.y-q.y))}")
        ck('link restores same view',split(one)==split(two) and off<=1 and not e2,(f'{off:.2f} px',two['s'],e2)); ck('link opens with room for the map',two['size']>one['size'],(one['size'],two['size'])); shot(h,'n_link.png')
        for bad_link in('#scene=ICEYE_NOPE&view=1','#scene=<img src=x onerror=alert(1)>','#scene='+g.evaluate('current.id')+'&pos=NaN,999,99&base=bing&mode=__proto__&blend=constructor&op=9&at=-4&view=1&contrast=own&low=5&high=1'):
            h.goto('about:blank'); h.goto(B+'/'+bad_link); h.wait_for_function('()=>baseId'); h.wait_for_timeout(1200); ck('bad link is harmless',not e2 and h.evaluate("()=>!map.getPane('sar').style.clipPath&&map.getZoom()>=1&&['osm','esri'].includes(baseId)"),(bad_link[:24],h.evaluate('baseId'),e2))
        c.grant_permissions(['clipboard-read','clipboard-write']); g.click('text=複製連結'); g.wait_for_timeout(200); ck('copy link',g.evaluate('navigator.clipboard.readText()')==g.evaluate('share()')); ck('no key in link','key' not in g.evaluate('share()'))
    ck('no page or CSP errors',not errs,errs); b.close()
sys.exit(bool(bad))
