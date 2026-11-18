"""Local dimension text and scale evidence, shared by section image readers."""
import math
import re
from statistics import median
from measurement_units import convert, normalize


DIMENSION=re.compile(r'(?<![a-zµμ\d.−+/,\-])(\d+(?:[.,]\d+)?)\s*([a-zµμ]+|纳米|微米|毫米|厘米|英寸|微公尺|公尺|公分|公厘|米)(?![a-zµμ\d\u4e00-\u9fff])',re.I)


def dimension(text):
    text=re.split(r'[=＝]',text)[-1]
    matches=list(DIMENSION.finditer(text))
    if len(matches)!=1:return None
    match=matches[0];unit=normalize(match[2])
    following=re.match(r'\s*([a-zµμ]+|纳米|微米|毫米|厘米|英寸|米|公尺|公分|公厘)',text[match.end():],re.I)
    if following and normalize(following[1]):return None
    if not unit:return None
    value=float(convert(match[1].replace(',','.'),unit,'um'))
    return dict(raw_value=match[1],raw_unit=match[2],annotated_um=value) if math.isfinite(value) and value>0 else None


def dimension_evidence(label,axis=None):
    # Layer identifiers and scale captions alone do not enable annotation mode.
    text=label.get('text','')
    line=label.get('dimension_line')
    if axis and line and len(line)==4:
        normal=1 if axis=='x' else 0
        depth=abs(line[normal+2]-line[normal]);along=abs(line[3-normal]-line[1-normal])
        if depth<=0 or along>max(3.,depth*.1):return False
    caption=re.search(r'长度|厚度|直径|length|thickness|diameter|\bPL\d*\b',text,re.I)
    unreadable=caption and re.search(r'\d+[.,]\d+|[=＝]\s*\d+',text)
    return bool(label.get('annotated_um') is not None or unreadable or line and re.search(r'\d',text)) and not re.search(r'FOV|比例尺',text,re.I)


def assign_annotations(items,labels,axis='x',scale=None,extent_px=None):
    """Trust endpoints and material intervals; retain every rejected label as evidence."""
    assigned={}
    for item in items:
        item['annotation_diagnostics']=[]
        if item.get('annotation_only'):
            item.update(measured=None,acquisition_eligible=False,method='excluded' if item.get('sequence_excluded') or item.get('frame_clipping',{}).get('excluded') else 'candidate')
            item['acquisition_status']='尺寸标注尚未读取或归属；未执行几何测厚'
            if item.get('frame_clipping',{}).get('excluded'):item['acquisition_status']='拍摄不全：材料边界被照片截断'
            elif item.get('sequence_excluded'):item['acquisition_status']='层序候选已排除'
            item.pop('annotation',None);item.pop('annotated_um',None)
        elif item.get('method')=='annotation':
            item.update(measured=item.get('geometry_um'),method='geometry' if item.get('geometry_um') is not None else 'candidate')
            item.pop('annotation',None);item.pop('annotated_um',None)
    def reject(label,status,reason,owners=()):
        prior=label.get('validation_reason')
        label.update(assignment_status=status,validation_reason=reason if not prior or prior==reason else prior+'；'+reason)
        for item in owners:item['annotation_diagnostics'].append(dict(label))
    for label in labels:
        label.pop('validation_reason',None);label.pop('owner_item_id',None)
        if not dimension_evidence(label):
            reject(label,'not_dimension','非尺寸标注');continue
        line=label.get('dimension_line')
        if not line:
            reject(label,'no_line','缺少尺寸线，不能按文字中心猜测归属');continue
        if len(line)!=4 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in line):
            reject(label,'invalid_line','尺寸线端点无效');continue
        lo,hi=sorted((line[1],line[3]) if axis=='x' else (line[0],line[2]))
        cross=abs(line[2]-line[0]) if axis=='x' else abs(line[3]-line[1])
        if hi<=lo or cross>max(3.,(hi-lo)*.1):
            reject(label,'invalid_line','尺寸线方向与材料厚度方向不一致');continue
        annotation_usable(label,scale,extent_px)
        owners=[]
        for item in items:
            extent=item.get('material_extent')
            if not extent:continue
            a,b=extent
            seeds=item.get('localization_lines') or item.get('lines',[])
            if seeds:
                tangent=0 if axis=='x' else 1;normal=1-tangent
                position=(line[tangent]+line[tangent+2])/2
                nearby=[v for v in seeds if abs((v[tangent]+v[tangent+2])/2-position)<=max(40.,b-a)]
                if nearby:
                    # Fragmented colour runs still localize the same material's outer extent.
                    a=median(min(v[normal],v[normal+2]) for v in nearby)
                    b=median(max(v[normal],v[normal+2]) for v in nearby)
            overlap=max(0,min(hi,b)-max(lo,a))
            tolerance=max(4.,(b-a)*.15)
            if b>a and abs(lo-a)<=tolerance and abs(hi-b)<=tolerance and overlap/max(hi-lo,b-a)>=.7:owners.append(item)
        if len(owners)!=1:
            reject(label,'owner_conflict' if owners else 'no_owner','尺寸线对应多个材料区间' if owners else '尺寸线端点不匹配材料区间',owners);continue
        item=owners[0]
        if item.get('sequence_excluded') or item.get('frame_clipping',{}).get('excluded'):
            reject(label,'excluded','材料被裁边或层序规则排除',[item]);continue
        assigned.setdefault(item['item_id'],[]).append(label)
    for item in items:
        matches=assigned.get(item['item_id'],[])
        if len(matches)>1:
            for label in matches:reject(label,'label_conflict','同一材料存在多个尺寸标注，需人工确认',[item])
            continue
        if not matches:continue
        label=matches[0];label['owner_item_id']=item['item_id']
        if annotation_usable(label,scale,extent_px):
            label['assignment_status']='accepted'
            item.update(measured=label['annotated_um'],method='annotation',acquisition_eligible=True)
        else:reject(label,'rejected',label['validation_reason'],[item])
        item['annotation']=dict(label);item['annotated_um']=label.get('annotated_um')
        item['annotation_status']='原图尺寸标注，未执行几何测厚' if label['assignment_status']=='accepted' else '尺寸标注读取失败：'+label.get('validation_reason','标注未能读取')
        if item.get('annotation_only'):item['acquisition_status']=item['annotation_status']



def read_label(crop,vertical=False):
    from slice_vision import vision_modules,ocr
    cv,np=vision_modules();attempts=[]
    orientations=(cv.ROTATE_90_CLOCKWISE,cv.ROTATE_90_COUNTERCLOCKWISE) if vertical else (None,)
    for rotation in orientations:
        part=cv.rotate(crop,rotation) if rotation is not None else crop
        gray=cv.cvtColor(part,cv.COLOR_BGR2GRAY)
        if vertical or crop.shape[1]>max(120,crop.shape[0]*3):
            # White glyphs on blue labels need adaptive contrast; a fixed threshold loses decimal points.
            inner=gray[2:-2,2:-2] if min(gray.shape)>8 else gray
            binary=cv.threshold(cv.resize(inner,None,fx=4,fy=4),0,255,cv.THRESH_BINARY_INV+cv.THRESH_OTSU)[1]
            for fraction in (0,.5):
                part_binary=cv.copyMakeBorder(binary[:,int(binary.shape[1]*fraction):],16,16,16,16,cv.BORDER_CONSTANT,value=255)
                text,words=ocr(part_binary,7);parsed=dimension(text)
                conf=[float(w.get('conf',0)) for w in words if re.search(r'\d+[.,]\d+',w.get('text','')) and float(w.get('conf',0))>=0]
                confidence=min(conf) if conf else 0.
                attempts.append(dict(text=text,confidence=confidence,numeric_confidence=confidence,rotation=rotation,preprocessing='otsu',crop_fraction=fraction,**(parsed or {})))
                if parsed and confidence>=65:break
            if parsed and confidence>=65:break
        binary=255-(gray>150).astype('uint8')*255
        binary=cv.copyMakeBorder(binary,8,8,8,8,cv.BORDER_CONSTANT,value=255)
        text,words=ocr(cv.resize(binary,None,fx=3,fy=3),6)
        parsed=dimension(text)
        conf=[float(w.get('conf',0)) for w in words if float(w.get('conf',0))>=0]
        confidence=sum(conf)/len(conf) if conf else 0.
        numeric=[float(w.get('conf',0)) for w in words if re.search(r'\d+[.,]\d+',w.get('text','')) and float(w.get('conf',0))>=0]
        attempts.append(dict(text=text,confidence=confidence,numeric_confidence=min(numeric) if numeric else confidence,rotation=rotation,**(parsed or {})))
        if parsed and attempts[-1]['numeric_confidence']>=65:break
    chosen=max(attempts,key=lambda r:(r.get('annotated_um') is not None,r['numeric_confidence']))
    suspicious=chosen.get('raw_unit','').lower()=='mm' and not re.search(r'[.,]',chosen.get('raw_value',''))
    if not vertical and crop.shape[1]>max(120,crop.shape[0]*3) and (suspicious or chosen.get('numeric_confidence',0)<45):
        gray=cv.cvtColor(crop,cv.COLOR_BGR2GRAY)
        binary=cv.copyMakeBorder(255-(gray>200).astype('uint8')*255,8,8,8,8,cv.BORDER_CONSTANT,value=255)
        text,words=ocr(cv.resize(binary,None,fx=4,fy=4),7);parsed=dimension(text)
        if parsed:
            conf=[float(w.get('conf',0)) for w in words if re.search(r'\d+[.,]\d+',w.get('text','')) and float(w.get('conf',0))>=0]
            confidence=min(conf) if conf else 0.
            if confidence>chosen.get('numeric_confidence',0) or suspicious and re.search(r'[.,]',parsed['raw_value']):
                chosen=dict(text=text,confidence=confidence,numeric_confidence=confidence,rotation=None,**parsed)
    if vertical and (chosen.get('annotated_um') is None or chosen.get('numeric_confidence',0)<65):
        for rotation in orientations:
            oriented=cv.rotate(crop,rotation)
            # Isolate the numeric end; never repair a unit by guessing from calibration.
            for fraction in (.4,.55):
                part=oriented[:,int(oriented.shape[1]*fraction):]
                gray=cv.cvtColor(part,cv.COLOR_BGR2GRAY)
                binary=cv.copyMakeBorder(255-(gray>150).astype('uint8')*255,8,8,8,8,cv.BORDER_CONSTANT,value=255)
                text,words=ocr(cv.resize(binary,None,fx=4,fy=4),7);parsed=dimension(text)
                conf=[float(w.get('conf',0)) for w in words if re.search(r'\d',w.get('text','')) and float(w.get('conf',0))>=0]
                confidence=min(conf) if conf else 0.
                attempt=dict(text=text,confidence=confidence,numeric_confidence=confidence,rotation=rotation,**(parsed or {}))
                attempts.append(attempt)
                if parsed and (chosen.get('annotated_um') is None or confidence>chosen.get('numeric_confidence',0)):
                    chosen=dict(attempt,original_text=chosen.get('original_text',chosen['text']))
    if (vertical or crop.shape[1]>max(120,crop.shape[0]*3)) and (chosen.get('annotated_um') is None or chosen.get('numeric_confidence',0)<65):
        for rotation in orientations:
            oriented=cv.rotate(crop,rotation) if rotation is not None else crop
            inner=oriented[1:-1,1:-1] if min(oriented.shape[:2])>4 else oriented
            gray=cv.cvtColor(cv.resize(inner,None,fx=4,fy=4),cv.COLOR_BGR2GRAY)
            binary=cv.threshold(gray,0,255,cv.THRESH_BINARY_INV+cv.THRESH_OTSU)[1]
            part=cv.copyMakeBorder(binary[:,int(binary.shape[1]*.45):],16,16,16,16,cv.BORDER_CONSTANT,value=255)
            text,words=ocr(part,7);parsed=dimension(text)
            conf=[float(w.get('conf',0)) for w in words if re.search(r'\d+[.,]\d+',w.get('text','')) and float(w.get('conf',0))>=0]
            confidence=min(conf) if conf else 0.
            attempt=dict(text=text,confidence=confidence,numeric_confidence=confidence,rotation=rotation,preprocessing='otsu_colour_resize',crop_fraction=.45,**(parsed or {}));attempts.append(attempt)
            if parsed and (chosen.get('annotated_um') is None or confidence>chosen.get('numeric_confidence',0)):chosen=dict(attempt)
    chosen=dict(chosen,ocr_attempts=[dict(attempt) for attempt in attempts])
    if 'raw_value' not in chosen:
        raw_matches=list(re.finditer(r'(\d+(?:[.,]\d+)?)\s*([^\d]*)',chosen.get('text','')))
        raw=raw_matches[-1] if raw_matches else None
        if raw:chosen.update(raw_value=raw[1],raw_unit=raw[2].strip())
    return chosen


def annotation_position(label,axis):
    line=label.get('dimension_line')
    if line:return (line[1]+line[3])/2 if axis=='x' else (line[0]+line[2])/2
    x,y,w,h=label['bbox']
    return y+h/2 if axis=='x' else x+w/2


def annotation_usable(label,scale,extent_px=None):
    value=label.get('annotated_um')
    if value is None or not math.isfinite(value) or value<=0:
        label['validation_code']='invalid_dimension'
        label['validation_reason']='尺寸数值或单位不可读、未知或有歧义，保留原文待人工确认';return False
    if scale and extent_px and value>extent_px*scale*1.05:
        label.update(validation_code='outside_frame',visible_extent_um=extent_px*scale)
        label['validation_reason']='标注长度超过可见画幅，可能存在OCR小数点或单位误读';return False
    line=label.get('dimension_line')
    if line and scale:
        ratio=math.dist(line[:2],line[2:])*scale/value
        label.update(line_um=math.dist(line[:2],line[2:])*scale,line_to_label_ratio=ratio)
        if not .7<=ratio<=1.3:
            label['validation_code']='scale_mismatch'
            label['validation_reason']='标注与校准后的尺寸线长度不一致，需人工核对OCR、单位和尺寸线';return False
    if label.get('numeric_confidence',100)<45:
        label['validation_code']='low_confidence'
        label['validation_reason']='尺寸OCR置信度不足，需人工核对';return False
    label['validation_code']='accepted'
    return True


def annotations(image):
    from slice_vision import vision_modules
    cv,np=vision_modules();b,g,r=cv.split(image);h,w=image.shape[:2]
    blue=((b>120)&(b>r.astype(float)*1.8)&(b>g.astype(float)*1.6)).astype('uint8')*255
    contours,_=cv.findContours(blue,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE);results=[]
    red=((r>120)&(r>g.astype(float)*1.5)&(r>b.astype(float)*1.5)).astype('uint8')*255
    dimensions=[]
    for vertical in (True,False):
        joined=cv.morphologyEx(red,cv.MORPH_CLOSE,np.ones((5,1) if vertical else (1,5),np.uint8))
        # The longer opening removes arrow wings without shortening the dimension stem.
        for size in (9,15,21):
            opened=cv.morphologyEx(joined,cv.MORPH_OPEN,np.ones((size,1) if vertical else (1,size),np.uint8))
            lines,_=cv.findContours(opened,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
            for c in lines:
                xx,yy,ww2,hh2=cv.boundingRect(c)
                if (ww2<=6 and hh2>=8) if vertical else (hh2<=6 and ww2>=8):
                    dimensions.append((vertical,[xx+(ww2-1)/2,yy,xx+(ww2-1)/2,yy+hh2-1] if vertical else [xx,yy+(hh2-1)/2,xx+ww2-1,yy+(hh2-1)/2]))
                    continue
                # Arrow wings or copper pixels can widen a connected component.
                # Recover its sustained directional stem instead of rejecting its bounding box.
                if (hh2>=8 and hh2>ww2) if vertical else (ww2>=8 and ww2>hh2):
                    part=opened[yy:yy+hh2,xx:xx+ww2]
                    vectors=part.T if vertical else part
                    from slice_vision import runs
                    stems=[(b-a,i,a,b) for i,vector in enumerate(vectors) for a,b in runs(vector>0) if b-a>=8]
                    if stems:
                        length,i,a,b=max(stems,key=lambda v:(v[0],-abs(v[1]-(len(vectors)-1)/2)))
                        dimensions.append((vertical,[xx+i,yy+a,xx+i,yy+b-1] if vertical else [xx+a,yy+i,xx+b-1,yy+i]))
    witnesses=list(dimensions)
    guides=cv.HoughLinesP(red,1,np.pi/1800,threshold=40,minLineLength=max(40,min(h,w)//20),maxLineGap=20)
    if guides is not None:
        for a,b,c,d in guides.reshape(-1,4):
            dx=abs(int(c)-int(a));dy=abs(int(d)-int(b))
            if dy<=dx*.05:witnesses.append((False,[int(a),int(b),int(c),int(d)]))
            elif dx<=dy*.05:witnesses.append((True,[int(a),int(b),int(c),int(d)]))
    for contour in contours:
        x,y,ww,hh=cv.boundingRect(contour)
        if ww*hh<350 or (y>h*.86 and x>w*.7) or x>w*.78 and y>h*.7:continue
        label=read_label(image[y:y+hh,x:x+ww],hh>ww*1.5)
        match=re.search(r'[G6]\s*([\dIl]+)\s*[-–]\s*(\d+)',label['text'],re.I)
        results.append({'bbox':[x,y,ww,hh],'annotated_um':None,'label_index':None,'label_prefix':None,**label})
        if label.get('annotated_um') or re.search(r'\d',label.get('text','')) and not match:
            vertical=hh>ww*1.5
            near=[]
            for orientation,line in dimensions:
                if orientation!=vertical:continue
                cross=abs((line[0]+line[2])/2-(x+ww/2)) if vertical else abs((line[1]+line[3])/2-(y+hh/2))
                along=abs((line[1]+line[3])/2-(y+hh/2)) if vertical else abs((line[0]+line[2])/2-(x+ww/2))
                if cross<max(40,ww*2 if vertical else hh*2) and along<max(ww,hh)*.6:
                    near.append((cross+along*.2-math.dist(line[:2],line[2:])*.4,line))
            if near:
                line=min(near,key=lambda p:p[0])[1]
                results[-1]['raw_dimension_line']=list(line)
                results[-1]['dimension_line']=dimension_endpoints(line,vertical,witnesses)
        if match:results[-1].update(label_index=int(match[2]),label_prefix=match[1].replace('I','1').replace('l','1'))
    return sorted(results,key=lambda label:label['bbox'][1])


def dimension_endpoints(line,vertical,dimensions):
    """Witness lines locate endpoints; arrow wings are not part of the measured length."""
    normal=1 if vertical else 0;tangent=1-normal
    low,high=sorted((line[normal],line[normal+2]));position=(line[tangent]+line[tangent+2])/2
    radius=max(4.,min(12.,(high-low)*.35))
    witnesses=[w[normal]+(position-w[tangent])*(w[normal+2]-w[normal])/(w[tangent+2]-w[tangent]) for orientation,w in dimensions if orientation!=vertical
               and abs(w[tangent+2]-w[tangent])>=40 and min(w[tangent],w[tangent+2])-20<=position<=max(w[tangent],w[tangent+2])+20]
    ends=[min((v for v in witnesses if abs(v-end)<=radius),key=lambda v:abs(v-end),default=end) for end in (low,high)]
    if ends[1]<=ends[0]:return line
    fixed=list(line);fixed[normal],fixed[normal+2]=ends
    return fixed


def calibration(image,manual=None):
    from image_calibration import calibration as calibrate
    return calibrate(image,manual)


def measurement_value(item,calibration):
    """Physical annotation and geometric calibration are independent evidence."""
    if item.get('decision') or item.get('contour_measurement',{}).get('decision'):
        from measurement_decision import for_item
        d=for_item(item,calibration)
        return d['value'] if d['status']=='accepted' else None,d['unit']
    value=item.get('measured')
    if value is not None:return value,'um'
    unit='um' if calibration.get('um_per_pixel') else 'px'
    if item.get('annotation_only') or item.get('method') in ('candidate','excluded'):return None,unit
    if unit=='px':value=item.get('geometry_px')
    if value is None and 'contour_measurement' not in item:
        value=item.get('mean_px')
        if value is not None and unit=='um':value*=calibration['um_per_pixel']
    return value,unit


