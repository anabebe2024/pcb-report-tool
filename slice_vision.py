"""Offline calibrated section metrology. Measurements are candidates, not certified values."""
from __future__ import annotations
import csv
import copy
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from functools import lru_cache

ENGINE_VERSION=22


@lru_cache(maxsize=1)
def vision_modules():
    if not getattr(sys,'frozen',False):
        reusable=Path(r'D:\AI_Application\venvs\pdf2zh_next\Lib\site-packages')
        if reusable.is_dir() and str(reusable) not in sys.path:sys.path.append(str(reusable))
    import cv2
    import numpy as np
    # Desktop recognition must leave CPU capacity for Tk and other applications.
    cv2.setNumThreads(max(1,min(2,int(os.environ.get('PCB_VISION_THREADS','2')))))
    return cv2,np


def stable(*parts):return hashlib.sha256('|'.join(map(str,parts)).encode()).hexdigest()[:24]


def parse_name(path):
    name=Path(path).stem
    m=re.fullmatch(r'(.+)-(LS-L(\d+)|Via)-([A-Za-z]+)(\d+)',name,re.I)
    if not m:raise ValueError('文件名须以 -LS-L层数-组字母序号 或 -Via-组字母序号 结尾')
    if m[3] and int(m[3])<1:raise ValueError('预期金属层数必须大于零')
    from excel_dataset_builder import extract_sn_code
    return {'pcb_code':m[1],'pcb_key':extract_sn_code(m[1]),
            'kind':'image_stack' if m[3] else 'image_via','expected_layers':int(m[3]) if m[3] else None,
            'letter':m[4].upper(),'sequence':int(m[5])}


def ocr(image,psm=7):
    cv,np=vision_modules()
    root=Path(sys.executable).parent if getattr(sys,'frozen',False) else Path(r'D:\AI_Application')
    folder=root/'ocr' if getattr(sys,'frozen',False) else root/'Tesseract-OCR'
    exe=folder/'tesseract.exe'
    if not exe.is_file():return '',[]
    scratch=Path(os.environ.get('PCB_IMAGE_TEMP',r'E:\AI_TempFile\pcb_slice_ocr'))
    if getattr(sys,'frozen',False):scratch=root/'data'/'.work'/'pcb_slice_ocr'
    scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        path=Path(tmp)/'ocr.png';cv.imencode('.png',image)[1].tofile(str(path))
        result=subprocess.run([str(exe),str(path),'stdout','--tessdata-dir',str(folder/'tessdata'),'-l','eng','--psm',str(psm),'-c','tessedit_create_tsv=1'],capture_output=True,timeout=35,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),env={**os.environ,'OMP_THREAD_LIMIT':'1'})
    if result.returncode:raise RuntimeError('本地OCR失败：'+result.stderr.decode('utf-8',errors='replace')[:500])
    if not result.stdout.startswith(b'level\tpage_num'):raise RuntimeError('本地OCR未返回TSV，需检查离线OCR运行资源')
    words=list(csv.DictReader(io.StringIO(result.stdout.decode('utf-8',errors='replace')),delimiter='\t'))
    words=[w for w in words if w.get('text','').strip()]
    return ' '.join(w['text'] for w in words),words


def read_image(path):
    cv,np=vision_modules()
    image=cv.imdecode(np.fromfile(str(path),np.uint8),cv.IMREAD_COLOR)
    if image is None:raise ValueError('图片无法解码')
    return image


def calibration(image,manual=None):
    from slice_text import calibration as read
    return read(image,manual)


def material_gate(image,via=False):
    """Reject tinted neutral mounting material without using brightness as copper identity."""
    cv,np=vision_modules();lab=cv.cvtColor(image,cv.COLOR_BGR2LAB)
    sample=lab[::8,::8];a=float(np.median(sample[:,:,1]));b=float(np.median(sample[:,:,2]))
    if (a<127 or via and a<=128) and b>140:
        return (((lab[:,:,1]>=max(127,a+4))&(lab[:,:,2]>=b+5))|(lab[:,:,2]>=b+15)).astype('float32')
    return np.ones(image.shape[:2],dtype='float32')


def copper_mask(image,close=True,include_dark=False,via=False):
    cv,np=vision_modules();b,g,r=cv.split(image)
    hsv=cv.cvtColor(image,cv.COLOR_BGR2HSV)
    gold=(r.astype(float)>b*1.08)&(g.astype(float)>b*1.05)&(r>150)&(hsv[:,:,1]>20)&(hsv[:,:,0]>6)&(hsv[:,:,0]<48)
    bright=(r>205)&(g>195)&(b>170)&(hsv[:,:,1]<65)&(r.astype(float)-b>20)&(g.astype(float)-b>12)
    # Dark/tarnished copper can lose luminance while retaining red/green chromatic separation.
    mask=(gold|bright).astype('uint8')
    gate=material_gate(image,via).astype('uint8')
    if include_dark or not gate.all():mask|=(copper_chroma(image)>.3).astype('uint8')
    mask*=gate
    if close:mask=cv.morphologyEx(mask,cv.MORPH_CLOSE,np.ones((5,5),np.uint8))
    blue=(b>r.astype(float)*1.5)&(b>110)
    red=(r>150)&(g<100)&(b<100)
    hidden=blue|red
    _,_,boxes,_=cv.connectedComponentsWithStats(blue.astype('uint8'),8)
    for x,y,ww,hh,area in boxes[1:]:
        if area>=40 and area/(ww*hh)>=.35:hidden[max(0,y-2):y+hh+2,max(0,x-2):x+ww+2]=True
    mask[hidden]=0
    return mask,hidden


def copper_chroma(image):
    cv,np=vision_modules();b,g,r=cv.split(image.astype('float32'))
    red=np.clip(((r-g)/np.maximum(r+g,1)-.13)/.22,0,1)
    green=np.clip(((g-b)/np.maximum(g+b,1)-.12)/.22,0,1)
    chroma=red*green
    chroma[((b>r*1.5)&(b>110))|((r>150)&(g<100)&(b<100))]=0
    return chroma


def annotations(image):
    from slice_text import annotations as read
    return read(image)


def runs(values):
    start=None;result=[]
    for i,value in enumerate(list(values)+[False]):
        if value and start is None:start=i
        elif not value and start is not None:result.append((start,i));start=None
    return result


def frame_clip_evidence(mask,lines,axis,roi,border_mask=None):
    """Verify a normal boundary on the original image, not just on the measurement crop."""
    h,w=mask.shape;vertical=axis=='x';limit=h if vertical else w
    crop_lo,crop_hi=(roi[1],roi[3]) if vertical else (roi[0],roi[2])
    evidence=[];border_mask=mask if border_mask is None else border_mask
    for x0,y0,x1,y1 in lines:
        t=int(x0 if vertical else y0);a,b=(y0,y1) if vertical else (x0,x1)
        midpoint=(a+b)/2
        vector=mask[:,t] if vertical else mask[t,:]
        for lo,hi in runs(vector>0):
            if not lo<=midpoint<hi:continue
            # A junction far outside the seed crop is not a missing layer boundary.
            raw_upper=border_mask[0,t] if vertical else border_mask[t,0]
            raw_lower=border_mask[-1,t] if vertical else border_mask[t,-1]
            if lo==0 and a<=crop_lo+1 and raw_upper:
                evidence.append({'side':'upper' if vertical else 'left','position_px':t,'boundary_px':0})
            if hi==limit and b>=crop_hi-1 and raw_lower:
                evidence.append({'side':'lower' if vertical else 'right','position_px':t,'boundary_px':limit-1})
            break
    return {'excluded':bool(evidence),'reason':'frame_clipped' if evidence else '',
            'normal_axis':'y' if vertical else 'x','image_normal_size_px':limit,
            'source':'original_image_colour_runs','border_tolerance_px':0,'evidence':evidence}


def measure_image(path,info,guides=None,candidate_only=False,prepared=None):
    cv,np=vision_modules();image=read_image(path);h,w=image.shape[:2];guides=guides or {}
    via=info['kind']=='image_via'
    mask,overlay=copper_mask(image,via=via);border_mask,_=copper_mask(image,close=False,via=via)
    scale=prepared['calibration'] if prepared else calibration(image,guides.get('calibration'))
    labels=prepared['annotations'] if prepared else annotations(image);items=[];s=scale['um_per_pixel']
    from slice_text import dimension_evidence,assign_annotations
    annotation_only=any(dimension_evidence(label,'y' if via else 'x') for label in labels) and guides.get('geometry_supplement') is not True
    def located(local,category,lines,partial):
        if not annotation_only:return make_measurement(path,local,category,lines,s,partial)
        normal=1 if info['kind']=='image_stack' else 0
        extent=[float(np.median([line[normal] for line in lines])),float(np.median([line[normal+2] for line in lines]))]
        center=[float(np.mean([(a+c)/2 for a,b,c,d in lines])),float(np.mean([(b+d)/2 for a,b,c,d in lines]))]
        return dict(item_id=stable(Path(path).name,category,local),category=category,local_index=local,layer_number=None,center=center,material_extent=extent,localization_width=extent[1]-extent[0],localization_lines=lines,lines=[],mean_px=None,min_px=None,max_px=None,geometry_um=None,geometry_px=None,min_um=None,max_um=None,measured=None,method='candidate',partial=partial,warnings=[],annotation_only=True,acquisition_eligible=False)
    roi=guides.get('roi',[int(w*.02),0,int(w*.98),h])
    x0,y0,x1,y1=map(int,roi);x0=max(0,min(w-1,x0));x1=max(x0+1,min(w,x1));y0=max(0,min(h-1,y0));y1=max(y0+1,min(h,y1))
    reuse=not annotation_only and not candidate_only and prepared and any(i.get('_prepared_contours') for i in prepared.get('items',[]))
    if reuse:
        items=copy.deepcopy([{k:v for k,v in item.items() if k!='_prepared_contours'} for item in prepared['items']])
        x0,y0,x1,y1=prepared['roi']
    elif info['kind']=='image_stack':
        proposal=mask.copy();proposal[int(h*.865):,int(w*.77):]=0
        continuity=cv.morphologyEx(proposal,cv.MORPH_CLOSE,np.ones((9,1),np.uint8))
        vertical=cv.morphologyEx(continuity,cv.MORPH_OPEN,np.ones((max(40,h//3),1),np.uint8))
        walls=[(a,b) for a,b in runs(vertical.mean(axis=0)>.5) if 8<=b-a<w*.12]
        if 'roi' not in guides:
            left=[b for a,b in walls if (a+b)/2<w*.45];right=[a for a,b in walls if (a+b)/2>w*.55]
            candidate_x0=max([x0]+left);candidate_x1=min([x1]+right)
            if candidate_x1-candidate_x0>=40:x0,x1=candidate_x0,candidate_x1
        for a,b in runs(vertical.mean(axis=0)>.25):
            if b-a<w*.12:proposal[:,a:b]=0
        proposal=cv.morphologyEx(proposal,cv.MORPH_OPEN,np.ones((1,max(12,w//40)),np.uint8))
        profile=proposal[y0:y1,x0:x1].mean(axis=1)
        profile=cv.GaussianBlur(profile.reshape(-1,1),(1,5),0).ravel()
        bands=[]
        for a,b in runs(profile>.04):
            gap=bands[-1][1] if bands else a
            hidden_gap=bool(a>gap and overlay[y0+gap:y0+a,x0:x1].mean()>.2)
            material_gap=bool(a>gap and mask[y0+gap:y0+a,x0:x1].mean()>.04)
            if bands and (a-gap<=3 or a-gap<=12 and (hidden_gap or material_gap)):bands[-1]=(bands[-1][0],b)
            else:bands.append((a,b))
        for local,(top,bottom) in enumerate(bands,1):
            top+=y0;bottom+=y0
            if bottom-top<4:continue
            lines=[]
            for x in range(x0,x1,max(1,(x1-x0)//200)):
                intervals=runs(mask[max(y0,top-12):min(y1,bottom+12),x])
                choices=[(a+max(y0,top-12),b+max(y0,top-12)) for a,b in intervals if min(b+max(y0,top-12),bottom)>max(a+max(y0,top-12),top)]
                if not choices:continue
                a,b=(min(p[0] for p in choices),max(p[1] for p in choices)) if annotation_only else max(choices,key=lambda p:p[1]-p[0])
                if b-a>=max(3,(bottom-top)*.4) and b-a<max(12,(bottom-top)*1.7):lines.append([x,a,x,b])
            if len(lines)<8:continue
            from slice_candidates import horizontal_support
            support=horizontal_support(image,lines,(y0,y1))
            if support<.35:continue
            items.append(located(local,'metal',lines,top==y0 or bottom==y1))
            items[-1]['material_evidence']={'horizontal_interface_support':support,'source':'paired_lab_gradient_orientation'}
    else:
        # Locate the two sustained vertical copper walls; omit horizontal layer junctions.
        walls=runs(mask[max(y0,int(h*.18)):min(y1,int(h*.82))].mean(axis=0)>.45)
        walls=[(a,b) for a,b in walls if b-a>7 and b>x0 and a<x1]
        pairs=[(a,b) for a in walls for b in walls if a[1]<b[0] and b[0]-a[1]>w*.04]
        fallback=None
        if not pairs or any(b-a>w*.15 for a,b in walls):
            from slice_candidates import via_lines
            fallback=via_lines(image,mask,[x0,max(y0,int(h*.2)),x1,min(y1,int(h*.82))])
        if fallback:
            for local,(name,lines) in enumerate(zip(('left_wall','right_wall','visible_diameter'),fallback),1):
                if lines:items.append(located(local,name,lines,False))
        elif pairs:
            left,right=min(pairs,key=lambda p:abs((p[0][1]+p[1][0])/2-w/2))
            wall_lines=[[],[]];diameter=[]
            for y in range(max(y0,int(h*.2)),min(y1,int(h*.82)),max(1,h//90)):
                row_runs=runs(mask[y]);matches=[]
                for a,b in (left,right):
                    match=next(((aa,bb) for aa,bb in row_runs if aa<=((a+b)//2)<bb and (b-a)*.6<bb-aa<(b-a)*1.7),None)
                    matches.append(match)
                for i,match in enumerate(matches):
                    if match is not None:
                        a,b=match;wall_lines[i].append([a,y,b,y])
                if all(match is not None for match in matches):
                    diameter.append([matches[0][1],y,matches[1][0],y])
            for local,(name,lines) in enumerate(zip(('left_wall','right_wall','visible_diameter'),wall_lines+[diameter]),1):
                if lines:items.append(located(local,name,lines,False))
            if all(wall_lines) and not diameter:
                items.append({'item_id':stable(Path(path).name,'visible_diameter',3),'category':'visible_diameter','local_index':3,
                    'layer_number':None,'mean_px':None,'min_px':None,'max_px':None,'geometry_um':None,'measured':None,
                    'min_um':None,'max_um':None,'lines':[],'center':[(left[1]+right[0])/2,(y0+y1)/2],
                    'method':'candidate','partial':False,'warnings':['粗定位孔壁测厚没有共同测线，孔径采用独立内壁证据']})
        elif walls:
            thin=[band for band in walls if band[1]-band[0]<w*.15]
            if len(thin)==1:
                a,b=thin[0];lines=[]
                for y in range(max(y0,int(h*.2)),min(y1,int(h*.82)),max(1,h//90)):
                    match=next(((aa,bb) for aa,bb in runs(mask[y]) if aa<=(a+b)/2<bb and bb-aa<w*.15),None)
                    if match:lines.append([match[0],y,match[1],y])
                if len(lines)>=8:
                    item=located(1,'wall_unlocated',lines,False)
                    item['warnings'].append('仅识别单侧孔壁，未确定左右归属；不生成孔径，不进入左右孔壁统计');items.append(item)
    region_events=[]
    if annotation_only and not via:
        from annotation_regions import reconcile
        items,region_events=reconcile(items,labels,s,h,info.get('expected_layers'))
    from contour_metrology import apply_to_item,analyze_pairs,attach_result,prepare_contour_image,extract_contours,fit_extracted
    config=guides.get('measurement_parameters',{})
    contour_image=None
    via_seeds={item['category']:{'lines':[list(line) for line in item['lines']]} for item in items if item['category'] in ('left_wall','right_wall')}
    if info['kind']=='image_stack':
        for index,item in enumerate(items):
            item['normal_limits']=[(items[index-1]['center'][1]+item['center'][1])/2 if index else 0,
                (items[index+1]['center'][1]+item['center'][1])/2 if index+1<len(items) else h]
    else:
        walls_only=[item for item in items if item['category']!='visible_diameter']
        for index,item in enumerate(walls_only):
            item['normal_limits']=[(walls_only[index-1]['center'][0]+item['center'][0])/2 if index else 0,
                (walls_only[index+1]['center'][0]+item['center'][0])/2 if index+1<len(walls_only) else w]
    for item in items:
        if annotation_only:
            axis='y' if via else 'x'
            clipping=frame_clip_evidence(mask,item.get('localization_lines',[]),axis,[x0,y0,x1,y1],border_mask)
            item['frame_clipping']=clipping
            if clipping['excluded']:
                item.update(method='excluded')
            continue
        if item['category']!='visible_diameter':
            bounds=[x0,y0,x1,y1] if info['kind']=='image_stack' else [x0,max(y0,int(h*.2)),x1,min(y1,int(h*.82))]
            axis='x' if info['kind']=='image_stack' else 'y'
            clipping=frame_clip_evidence(mask,item['lines'],axis,bounds,border_mask)
            item['frame_clipping']=clipping;item['acquisition_eligible']=not clipping['excluded']
            if candidate_only:
                if contour_image is None:contour_image=prepare_contour_image(image,overlay,via=via)
                extracted=extract_contours(image,mask,overlay,item,axis,config,bounds,guides.get('exclusions',[]),contour_image,defer_fit=True)
                item['_prepared_contours']=extracted
                if not clipping['excluded']:
                    item['_prepared_fit']=fit_extracted(extracted,axis,config)
                independent=extracted.get('independent_faces',{})
                item['localization_faces']={side:[[t,value] for t,value,state in zip(independent.get('positions',[]),independent.get(side,[]),independent.get(side+'_validity',[])) if state=='valid'] for side in ('upper','lower')}
                paired=extracted['_paired_contours']
                accepted=('valid','junction_or_clipped') if clipping['excluded'] else ('valid',)
                lines=[[t,a,t,b] for t,a,b,state in zip(paired['positions'],paired['a'],paired['b'],paired['validity']) if state in accepted and math.isfinite(a) and math.isfinite(b)]
                if lines:item['localization_lines']=lines
                continue
            if clipping['excluded']:
                item['localization_lines']=item['lines']
                item['legacy_measurement']={k:item[k] for k in ('mean_px','min_px','max_px','geometry_um','lines')}
                item.update(contour_measurement=analyze_pairs([],[],[],axis,config),method='excluded',
                    measured=None,geometry_um=None,geometry_px=None,min_um=None,max_um=None,lines=[])
                item['contour_measurement']['quality'].update(acquisition_eligible=False,exclusion_reason='frame_clipped')
                cached=next((i.get('_prepared_contours') for i in (prepared or {}).get('items',[]) if i['item_id']==item['item_id']),None)
                if cached and cached.get('independent_faces'):
                    item['contour_measurement']['independent_faces']=cached['independent_faces']
                item['warnings'].append('拍摄不全：法向边界被原图边缘截断，整层不进入自动采样；不以图像边缘代替铜面')
            else:
                cached=next((i.get('_prepared_contours') for i in (prepared or {}).get('items',[]) if i['item_id']==item['item_id']),None)
                fitted=next((i.get('_prepared_fit') for i in (prepared or {}).get('items',[]) if i['item_id']==item['item_id']),None)
                if cached:result=fitted or fit_extracted(cached,axis,config)
                else:
                    if contour_image is None:contour_image=prepare_contour_image(image,overlay,via=via)
                    result=extract_contours(image,mask,overlay,item,axis,config,bounds,guides.get('exclusions',[]),contour_image)
                if info['kind']=='image_stack' and item['category']=='metal':
                    from contour_resampling import refine
                    result=refine(image,item,result,mask,overlay,config,contour_image,guides.get('exclusions',[]))
                attach_result(item,result,s)
    if not annotation_only and not candidate_only and info['kind']=='image_via' and [item['category'] for item in items]==['left_wall','right_wall','visible_diameter']:
        left,right,diameter=items
        from via_diameter import measure_inner_faces
        bounds=[x0,max(y0,int(h*.2)),x1,min(y1,int(h*.82))]
        attach_result(diameter,measure_inner_faces(image,via_seeds['left_wall'],via_seeds['right_wall'],bounds,config,guides.get('exclusions',[])),s)
    for item in items:
        seeds=item.get('localization_lines') or item.get('lines',[])
        if seeds and 'material_extent' not in item:
            normal=0 if via else 1
            item['material_extent']=[float(np.median([line[normal] for line in seeds])),float(np.median([line[normal+2] for line in seeds]))]
    assign_annotations(items,labels,'x' if not via else 'y',s,h if not via else w)
    for item in items:
        guide=guides.get('layers',{}).get(item['item_id'])
        if guide:item['layer_number']=int(guide);item['layer_source']='manual'
        item['source_image']=Path(path).name
    numbered=[a for a in labels if a['label_index'] is not None]
    if info['kind']=='image_stack' and numbered:
        matched=[]
        for label in numbered:
            y=label['bbox'][1]+label['bbox'][3]/2
            item=min(items,key=lambda i:abs(i['center'][1]-y)) if items else None
            if item and abs(item['center'][1]-y)<max(35,(item.get('mean_px') or 0)*.6+20):matched.append((label,item))
        all_layers=any(a['label_index']>info['expected_layers'] for a in numbered) or len(numbered)-len(matched)>=2
        for label,item in matched:
            index=label['label_index']
            if all_layers and index%2==0:continue
            if item.get('layer_source')=='manual':continue
            number=(index+1)//2 if all_layers else index
            if number<=info['expected_layers']:
                item['layer_number']=number;item['layer_source']='image_all_layer_label' if all_layers else 'image_metal_label'
    for anchor in guides.get('anchors',[]):
        if not items:raise ValueError('标记位置没有识别到金属区域，请先调整ROI或使用手动测量')
        item=min(items,key=lambda i:abs(i['center'][1]-anchor['y']))
        if abs(item['center'][1]-anchor['y'])>max(25,(item.get('mean_px') or 0)/2):raise ValueError('层号标记未落在可识别的金属区域')
        item['layer_number']=int(anchor['layer']);item['layer_source']='manual'
    manual=[i['layer_number'] for i in items if i.get('layer_source')=='manual']
    if manual and (any(n<1 or n>info['expected_layers'] for n in manual) or any(a>=b for a,b in zip(manual,manual[1:]))):
        raise ValueError('人工层号超出预期范围或不符合自上而下的顺序')
    return {'file_name':Path(path).name,'width':w,'height':h,'calibration':scale,'roi':[x0,y0,x1,y1],'annotations':labels,'items':items,'annotation_only':annotation_only,'annotation_region_events':region_events,
            'warnings':scale['warnings']+([] if items else ['未找到可可靠测量的区域，请调整ROI或手工测量'])}


def make_measurement(path,local,category,lines,scale,partial):
    cv,np=vision_modules();lengths=np.array([((c-a)**2+(d-b)**2)**.5 for a,b,c,d in lines])
    mean=float(lengths.mean());center=[float(np.mean([(a+c)/2 for a,b,c,d in lines])),float(np.mean([(b+d)/2 for a,b,c,d in lines]))]
    return {'item_id':stable(Path(path).name,category,local),'category':category,'local_index':local,'layer_number':None,
            'mean_px':mean,'min_px':float(lengths.min()),'max_px':float(lengths.max()),'center':center,'lines':lines,
            'geometry_um':mean*scale if scale else None,'min_um':float(lengths.min())*scale if scale else None,
            'max_um':float(lengths.max())*scale if scale else None,'measured':mean*scale if scale else None,
            'method':'geometry' if scale else 'pixels_only','partial':partial,'warnings':['边界触及ROI，可能为不完整层'] if partial else []}


def align_images(previous,current):
    cv,np=vision_modules();a=read_image(previous);b=read_image(current)
    detector=cv.SIFT_create(nfeatures=8000,contrastThreshold=.015)
    def features(image):
        gray=cv.cvtColor(image,cv.COLOR_BGR2GRAY);h,w=gray.shape
        valid=np.zeros_like(gray);valid[:,int(w*.08):int(w*.92)]=255
        _,annotations_mask=copper_mask(image)
        # Remove the actual opaque label boxes, not the entire overlap near the bottom.
        blue=((image[:,:,0]>110)&(image[:,:,0]>image[:,:,2].astype(float)*1.5)).astype('uint8')
        _,_,stats,_=cv.connectedComponentsWithStats(blue,8)
        for x,y,ww,hh,area in stats[1:]:
            if area>=30 and area/(ww*hh)>.3:valid[max(0,y-3):y+hh+3,max(0,x-3):x+ww+3]=0
        valid[annotations_mask]=0
        valid[int(h*.865):,int(w*.77):]=0
        return detector.detectAndCompute(gray,valid)
    ka,da=features(a);kb,db=features(b)
    if da is None or db is None:return None
    pairs=cv.BFMatcher().knnMatch(da,db,k=2)
    good=[p[0] for p in pairs if len(p)==2 and p[0].distance<.78*p[1].distance]
    if len(good)<12:return None
    matrix,inliers=cv.estimateAffinePartial2D(np.float32([ka[m.queryIdx].pt for m in good]),np.float32([kb[m.trainIdx].pt for m in good]),method=cv.RANSAC,ransacReprojThreshold=3)
    if matrix is None or int(inliers.sum())<12 or inliers.mean()<.32:return None
    support=np.float32([ka[m.queryIdx].pt for m,ok in zip(good,inliers.ravel()) if ok])
    if np.ptp(support[:,0])<a.shape[1]*.12 or np.ptp(support[:,1])<20:return None
    scale=float(np.linalg.norm(matrix[0,:2]));rotation=abs(float(np.arctan2(matrix[1,0],matrix[0,0])))
    if not .94<scale<1.06 or rotation>.06 or matrix[1,2]>-25:return None
    return {'matrix':matrix.tolist(),'inliers':int(inliers.sum()),'ratio':float(inliers.mean()),
            'source':'specimen_texture','support_span':np.ptp(support,axis=0).tolist()}


def process_group(paths,guides=None):
    cv,np=vision_modules();paths=sorted(map(Path,paths),key=lambda p:parse_name(p)['sequence'])
    if not paths:raise ValueError('图片组为空')
    info=parse_name(paths[0]);guides=guides or {};results=[];transforms=[];cumulative=np.eye(3);component=0
    if any((parse_name(p)['pcb_code'],parse_name(p)['kind'],parse_name(p)['letter'],parse_name(p)['expected_layers']) != (info['pcb_code'],info['kind'],info['letter'],info['expected_layers']) for p in paths):
        raise ValueError('一次仅能处理同一PCB、类别、字母和层数的图片组')
    check=None
    if info['kind']=='image_stack':
        from stack_templates import preflight,annotated_group
        check=guides.get('_stack_preflight') or preflight(paths,guides)
        if check['mode']!='geometry':return annotated_group(info,check,{k:v for k,v in guides.items() if k!='_stack_preflight'},paths)
        guides={k:v for k,v in guides.items() if k!='_stack_preflight'}
    for index,path in enumerate(paths):
        from sampling_policy import image_guides as resolve_guides
        image_guides=resolve_guides(guides,path.name)
        prepared=next((im for im in check['images'] if im['file_name']==path.name),None) if check else None
        result=measure_image(path,parse_name(path),image_guides,candidate_only=info['kind']=='image_stack',prepared=prepared);result['image_id']=hashlib.sha256(path.read_bytes()).hexdigest()
        if index:
            match=align_images(paths[index-1],path);transforms.append(match)
            reference=index-1
            if match is None:
                for earlier in range(index-2,-1,-1):
                    match=align_images(paths[earlier],path)
                    if match and results[earlier]['registration_component']==0:
                        reference=earlier;transforms[-1]=dict(match,reference_index=earlier);break
                    match=None
            if match:
                affine=np.vstack([np.array(match['matrix']),[0,0,1]])
                component=results[reference]['registration_component']
                cumulative=np.array(results[reference]['to_component_image'])@np.linalg.inv(affine)
            else:component=max(r['registration_component'] for r in results)+1;cumulative=np.eye(3)
        result['registration_component']=component
        result['to_component_image']=cumulative.tolist()
        result['to_first_image']=cumulative.tolist() if component==0 else None
        results.append(result)
    output={**info,'engine_version':ENGINE_VERSION,'images':results,'registrations':transforms,'guides':guides,
            'physical_layers_found':0,'warnings':[]}
    if info['kind']=='image_stack':
        from layer_sequence import match_layers
        match_layers(output)
        for path,result in zip(paths,results):
            image_guides=resolve_guides(guides,path.name)
            measured=measure_image(path,parse_name(path),image_guides,prepared=result)
            sequence={item['item_id']:item for item in result['items']}
            for item in measured['items']:
                matched=sequence.get(item['item_id'],{})
                for key in ('physical_layer_id','layer_number','layer_source','sequence_excluded','localization_faces','layer_label_confidence','candidate_layer_number'):
                    if key in matched:item[key]=matched[key]
                if matched.get('sequence_excluded'):
                    item.update(acquisition_eligible=False,measured=None,geometry_um=None,method='excluded')
            result['items']=measured['items']
    from image_materials import extend_group
    output=extend_group(output,paths)
    from annotation_regions import validate_group
    return validate_group(output)
