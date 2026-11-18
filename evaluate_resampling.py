"""Bounded ROI resampling experiment. Not imported by the application."""
import copy,hashlib,html,json,sqlite3,time
from pathlib import Path
from collections import Counter
from inspect_dark_faces import ROOT,STORE
from slice_vision import vision_modules,copper_mask
from contour_metrology import analyze_pairs,extract_contours,prepare_contour_image,stretches

OUT=ROOT/'数据处理工具/样本评估/20261107_三轮重采样评估'


def resample(image,item):
    cv,np=vision_modules();base=item['contour_measurement'];raw=base['raw_boundaries']
    t=np.array([p[0] for p in raw[0]],float)
    a=np.array([p[1] for p in raw[0]],float);b=np.array([p[1] for p in raw[1]],float)
    states=base.get('original_validity',base['validity'])
    initial=np.isfinite(a)&np.isfinite(b)&(b>a)&np.array([s=='valid' for s in states])
    protected_variation=any(reason in ('两侧边界不平行','存在受支持的台阶、弯曲或局部厚度差异')
                            for reason in base.get('joint_fit',{}).get('reasons',[]))
    # Use the unchanged full scan length, so shrinking cannot improve the denominator.
    n=len(t);denominator=max(1,n)
    eligible=bool(item.get('acquisition_eligible',True)) and not item.get('partial',False)
    def record(round_id,result,mask,regions,extra=None):
        effective=np.array(result.get('effective_mask',[False]*n),bool)
        retained=float(effective.sum()/denominator)
        block=round_id>1 and protected_variation
        accept=eligible and not block and result.get('representative_px') is not None and effective.sum()>=40 and retained>=.6
        return dict(round=round_id,accepted=accept,model=result['model'],representative_px=result['representative_px'],
            initial_range_fraction=float(mask.sum()/max(1,n)),original_scan_coverage=retained,
            current_quality=result['quality'],reasons=result.get('joint_fit',{}).get('reasons',[]),regions=regions,
            extra={**(extra or {}),'supported_variation_requires_review':block},result=result)
    rounds=[record(1,base,np.ones(n,bool),[[float(t[0]),float(t[-1])]] if n else [])]
    if rounds[-1]['accepted'] or not eligible or not n:return rounds
    mask,hidden=copper_mask(image,False);prepared=prepare_contour_image(image,hidden)
    original_seed=copy.deepcopy(item)
    original_seed.update(item.get('legacy_measurement',{}))
    original_seed['lines']=item.get('localization_lines') or original_seed.get('lines',[])
    allowed=initial.copy()
    for round_id,min_span,guard in [(2,40,3),(3,80,9)]:
        keep=np.zeros(n,bool);regions=[]
        for start,end in stretches(allowed):
            left=start+guard;right=end-guard
            if right-left<min_span:continue
            keep[left:right]=True;regions.append((left,right))
        na=np.full(n,np.nan);nb=np.full(n,np.nan);ns=['manual_exclusion']*n
        failures=[]
        for left,right in regions:
            lo=int(t[left]);hi=int(t[right-1])+1
            seed=copy.deepcopy(original_seed)
            seed['lines']=[line for line in seed['lines'] if lo<=line[0]<hi]
            if len(seed['lines'])<2:
                failures.append([lo,hi,'原粗定位测线不足，未生成新测点']);continue
            result=extract_contours(image,mask,hidden,seed,'x',roi=[lo,0,hi,image.shape[0]],prepared=prepared)
            xs={int(x):i for i,x in enumerate(t)}
            for p,q,state in zip(*result['raw_boundaries'],result.get('original_validity',result['validity'])):
                index=xs.get(int(p[0]))
                if index is not None and keep[index]:na[index]=p[1];nb[index]=q[1];ns[index]=state
        result=analyze_pairs(t,na,nb,validity=ns)
        entry=record(round_id,result,keep,[[float(t[l]),float(t[r-1])] for l,r in regions],dict(extraction_failures=failures,minimum_contiguous_span_px=min_span,edge_guard_px=guard))
        rounds.append(entry)
        if entry['accepted']:break
        allowed=keep&np.isfinite(na)&np.isfinite(nb)&(nb>na)&np.array([s=='valid' for s in ns])
    return rounds


def synthetic_cases(localized_scan=False):
    cv,np=vision_modules();cases=[]
    for name in ['平直','倾斜','暗区','真实断口','真实台阶','楔形','标注遮挡','照片截断','低置信度','少量可靠铜面','真实台阶与断口','少数真实台阶与断口']:
        image=np.full((220,700,3),[45,55,65],np.uint8)
        seed=[]
        for x in range(700):
            y=60+int(.035*x) if name=='倾斜' else 70
            thickness=30+(12 if name in ('真实台阶','真实台阶与断口') and x>=420 else 0)+(int(x*.035) if name=='楔形' else 0)
            if name=='少数真实台阶与断口' and x<60:thickness+=12
            if name=='照片截断':y=0
            image[y:y+thickness,x]=[60,180,230]
            if x%4==0 and 15<=x<685:seed.append([x,y,x,y+thickness])
        if name=='暗区':image[70:100,100:180]=[35,65,90]
        if name=='真实断口':image[70:100,260:360]=[45,55,65];seed=[s for s in seed if not 260<=s[0]<360]
        if name=='真实台阶与断口':image[70:100,260:360]=[45,55,65];seed=[s for s in seed if not 260<=s[0]<360]
        if name=='少数真实台阶与断口':image[70:112,60:180]=[45,55,65];seed=[s for s in seed if not 60<=s[0]<180]
        if name=='低置信度':image[:]=[45,55,65]
        if name=='少量可靠铜面':image[:,:100]=[45,55,65];image[:,280:]=[45,55,65];seed=[s for s in seed if 100<=s[0]<280]
        if name=='标注遮挡':image[50:120,180:230]=[255,0,0];seed=[s for s in seed if not 180<=s[0]<230]
        mask,hidden=copper_mask(image,False)
        seed={'lines':seed,'normal_limits':[0,220]}
        c=extract_contours(image,mask,hidden,seed,'x',roi=[15,0,685,220])
        if name=='少量可靠铜面':
            # This fixture models a failed first pass; retry coverage must not
            # turn its short, otherwise measurable copper fragment into a whole-layer result.
            c={**c,'representative_px':None,'model':'candidate'}
        item=dict(contour_measurement=c,localization_lines=seed['lines'],normal_limits=seed['normal_limits'],acquisition_eligible=name!='照片截断',partial=name=='照片截断')
        rounds=resample(image,item);last=rounds[-1]
        # Acceptance is not equivalent to a single parallel model.
        if name in ('真实台阶','楔形','真实台阶与断口','少数真实台阶与断口'):assert not last['accepted'] or last['model']!='parallel',(name,last)
        if name in ('照片截断','低置信度') or name=='少量可靠铜面' and not localized_scan:assert not last['accepted'],name
        if name=='低置信度' or name=='少量可靠铜面' and not localized_scan:assert len(rounds)==3
        if name in ('平直','倾斜'):
            assert last['accepted']
            assert abs(last['representative_px']-30)<=1
        if name=='真实断口':
            for r in rounds:
                assert not any(270<x['position_px']<350 for x in r['result']['profile'])
        cases.append(dict(name=name,rounds=rounds))
    return cases


def brief(round):return {k:v for k,v in round.items() if k!='result'}

def main():
    cv,np=vision_modules();OUT.mkdir(exist_ok=True)
    working=ROOT/'数据处理工具/data/pcb_library.sqlite'
    checks={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in [working,STORE/'data/pcb_library.sqlite']}
    algorithms=['material_faces.py','contour_metrology.py','slice_vision.py','layer_sequence.py','slice_library.py']
    hashes={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in algorithms}
    conn=sqlite3.connect((STORE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True)
    targets={('GC202609-3093','B',7),('GC202609-3093','A',7),('GC202508-2718','A',4),('GC202606-3028','B',4),('GC202609-3093','B',3)}
    cases=[];start=time.perf_counter()
    for sn,raw in conn.execute("SELECT json_extract(r.data,'$.sn_code'),json_remove(t.value,'$.history') FROM reports r,json_each(r.data,'$.image_stack_tables') t WHERE r.deleted IS NULL"):
        table=json.loads(raw);group=table['result']['letter']
        for im in table['result']['images']:
            for item in im['items']:
                if item['category']!='metal' or (sn,group,item.get('layer_number')) not in targets:continue
                file=STORE/table['files'][im['file_name']]['path']
                image=cv.imdecode(np.fromfile(str(file),np.uint8),cv.IMREAD_COLOR)
                rounds=resample(image,item);scale=im['calibration'].get('um_per_pixel')
                name=f"{sn}_{group}_{item['layer_number']}_{len(cases)+1}"
                entry=dict(sn=sn,group=group,file=im['file_name'],layer=item['layer_number'],scale=scale,rounds=[brief(r) for r in rounds])
                cases.append(entry)
                (OUT/(name+'.json')).write_text(json.dumps(rounds,ensure_ascii=False),encoding='utf-8')
                raw_b=item['contour_measurement']['raw_boundaries'];ys=[p[1] for edge in raw_b for p in edge if p[1] is not None]
                ylo=max(0,int(min(ys))-25);yhi=min(image.shape[0],int(max(ys))+25)
                panels=[image[ylo:yhi].copy()]
                for r in rounds:
                    panel=image.copy();c=r['result']
                    for edge,color in zip(c['raw_boundaries'],[(0,255,0),(255,255,0)]):
                        for p,good in zip(edge,c.get('effective_mask',[])):
                            if good and p[1] is not None:cv.circle(panel,(int(p[0]),int(p[1])),1,color,-1)
                    panels.append(panel[ylo:yhi])
                cv.imencode('.png',np.vstack(panels))[1].tofile(str(OUT/(name+'.png')))
                print(name,[(r['round'],r['accepted'],r['representative_px'],round(r['original_scan_coverage'],3)) for r in rounds],flush=True)
    conn.close();synthetic=synthetic_cases()
    assert len(cases)==6
    assert all(len(c['rounds'])<=3 for c in cases+synthetic)
    assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==v for p,v in checks.items())
    assert all(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==v for n,v in hashes.items())
    evidence=dict(seconds=time.perf_counter()-start,cases=cases,synthetic=[dict(name=c['name'],rounds=[brief(r) for r in c['rounds']]) for c in synthetic],unchanged_databases=checks,unchanged_production_modules=hashes)
    (OUT/'三轮评估结果.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    print('DONE',OUT,flush=True)

if __name__=='__main__':main()
