"""Unwired contour proposal: compare observed gradient paths without altering app code."""
import json,sqlite3,time
from pathlib import Path
from collections import Counter
from inspect_dark_faces import ROOT,STORE,OUT
from slice_vision import vision_modules,copper_mask
from contour_metrology import analyze_pairs


def proposal(image,item):
    cv,np=vision_modules();h,w=image.shape[:2]
    contour=item['contour_measurement'];faces=contour.get('independent_faces',{})
    raw=contour['raw_boundaries'];ts=np.array([p[0] for p in raw[0]],int)
    if not len(ts):return None
    edges=[]
    for n in range(2):
        vals=[p[1] for p in raw[n] if p[1] is not None]
        if not vals:return None
        edges.append(float(np.median(vals)))
    thickness=edges[1]-edges[0]
    if thickness<4:return None
    lab=cv.cvtColor(image,cv.COLOR_BGR2LAB).astype('float32')
    sm=cv.GaussianBlur(cv.medianBlur(lab.astype('uint8'),3).astype('float32'),(9,3),2,sigmaY=.7)
    _,hidden=copper_mask(image,False)
    paths=[];support=[]
    depth=max(2,min(8,int(thickness*.18)))
    for edge in edges:
        ys=np.arange(max(depth,int(edge-thickness*.45)),min(h-depth,int(edge+thickness*.45)+1))
        diff=sm[ys[:,None]+depth,ts]-sm[ys[:,None]-depth,ts]
        # Normal colour contrast, not the absolute brightness of the copper.
        score=np.sqrt((diff*diff*np.array([.35,1.,1.])).sum(axis=2))
        score=np.minimum(score,70.)
        obscured=np.array([hidden[y-depth:y+depth+1,ts].any(axis=0) for y in ys])
        score[obscured]=0
        cost=-score/15.;dp=cost[:,0].copy();back=np.zeros_like(score,dtype='int16')
        for x in range(1,len(ts)):
            candidates=np.full((5,len(ys)),np.inf)
            for j,d in enumerate(range(-2,3)):
                a=max(0,-d);b=min(len(ys),len(ys)-d)
                candidates[j,a:b]=dp[a+d:b+d]+abs(d)*.35
            best=np.argmin(candidates,axis=0);back[:,x]=best-2
            dp=cost[:,x]+candidates[best,np.arange(len(ys))]
        indices=np.empty(len(ts),int);indices[-1]=int(np.argmin(dp))
        for x in range(len(ts)-1,0,-1):indices[x-1]=indices[x]+int(back[indices[x],x])
        paths.append(ys[indices].astype(float)-.5)
        support.append((score[indices,np.arange(len(ts))]>=15)&~obscured[indices,np.arange(len(ts))])
    states=[]
    original=contour.get('original_validity',contour['validity'])
    for n,(t,a,b,good1,good2) in enumerate(zip(ts,*paths,*support)):
        state='valid' if good1 and good2 and b>a else 'no_edge'
        if b>a:
            interior=lab[int(a)+depth:max(int(a)+depth+1,int(b)-depth),max(0,t-2):min(w,t+3)]
            outer=np.concatenate([lab[max(0,int(a)-depth*2):int(a),max(0,t-2):min(w,t+3)].reshape(-1,3),lab[int(b)+1:min(h,int(b)+depth*2),max(0,t-2):min(w,t+3)].reshape(-1,3)])
            if len(outer) and interior.size and np.linalg.norm(np.median(interior.reshape(-1,3),axis=0)-np.median(outer,axis=0))<15:state='no_edge'
            if hidden[max(0,int(a)):min(h,int(b)+1),t].any():state='annotation'
        if n<len(original) and original[n]=='manual_exclusion':state='manual_exclusion'
        # No absence-of-copper claim is inferred from a failed colour/gradient test.
        states.append(state)
    result=analyze_pairs(ts.tolist(),paths[0].tolist(),paths[1].tolist(),validity=states)
    return dict(result=result,positions=ts.tolist(),paths=[p.tolist() for p in paths],states=states)


def main():
    cv,np=vision_modules();OUT.mkdir(exist_ok=True)
    conn=sqlite3.connect((STORE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True)
    targets={('GC202609-3093','B',7),('GC202609-3093','A',7),('GC202508-2718','A',4),('GC202606-3028','B',4),('GC202609-3093','B',3)}
    results=[];start=time.perf_counter()
    for sn,raw in conn.execute("SELECT json_extract(r.data,'$.sn_code'),json_remove(t.value,'$.history') FROM reports r,json_each(r.data,'$.image_stack_tables') t WHERE r.deleted IS NULL"):
        table=json.loads(raw);letter=table['result']['letter']
        for im in table['result']['images']:
            for item in im['items']:
                if item['category']!='metal' or (sn,letter,item.get('layer_number')) not in targets:continue
                source=STORE/table['files'][im['file_name']]['path'];image=cv.imdecode(np.fromfile(str(source),np.uint8),cv.IMREAD_COLOR)
                answer=proposal(image,item)
                if not answer:continue
                c=item['contour_measurement'];r=answer['result'];scale=im['calibration'].get('um_per_pixel')
                entry=dict(sn=sn,group=letter,file=im['file_name'],layer=item['layer_number'],
                    before=dict(value=item.get('geometry_um'),quality=c['quality'],reasons=c.get('joint_fit',{}).get('reasons')),
                    experiment=dict(value=r['representative_px']*scale if r['representative_px'] is not None and scale else None,
                         model=r['model'],quality=r['quality'],reasons=r.get('joint_fit',{}).get('reasons'),states=dict(Counter(answer['states']))))
                results.append(entry)
                name=sn+'_'+letter+'_'+str(item['layer_number'])+'_'+str(len(results))
                (OUT/(name+'.json')).write_text(json.dumps(answer,ensure_ascii=False),encoding='utf-8')
                y1=max(0,int(min(min(p) for p in answer['paths']))-40);y2=min(image.shape[0],int(max(max(p) for p in answer['paths']))+40)
                overlay=image.copy()
                for n,path in enumerate(answer['paths']):
                    for x,y,state in zip(answer['positions'],path,answer['states']):
                        if state=='valid':cv.circle(overlay,(int(x),int(y)),1,(0,255,0) if n==0 else (255,255,0),-1)
                # Compare original pixels with the unaccepted proposal; no image is written to the library.
                panel=np.vstack([image[y1:y2],overlay[y1:y2]])
                cv.imencode('.png',panel)[1].tofile(str(OUT/(name+'.png')))
                print(sn,letter,item['layer_number'],entry['before']['value'],entry['experiment']['value'],entry['experiment']['reasons'],flush=True)
    conn.close()
    assert any(x['sn']=='GC202609-3093' and x['group']=='B' and x['layer']==7 for x in results)
    (OUT/'独立实验结果.json').write_text(json.dumps(dict(seconds=time.perf_counter()-start,cases=results),ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':main()
