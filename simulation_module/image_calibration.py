# Observed ruler, explicit units and independent FOV validation.
import math
import re
from slice_text import dimension


def calibration(image,manual=None):
    from slice_vision import vision_modules,ocr
    cv,np=vision_modules();h,w=image.shape[:2]
    if manual:
        x1,y1,x2,y2,value=manual;length=math.hypot(x2-x1,y2-y1)
        if not math.isfinite(length) or not math.isfinite(value) or length<=0 or value<=0:raise ValueError('比例尺长度和像素距离必须为正有限数')
        return dict(um_per_pixel=value/length,source='manual',status='calibrated',line=[x1,y1,x2,y2],value_um=value,warnings=[],attempts=[])
    b,g,r=cv.split(image)
    # A coloured dimension line must not join a differently coloured scale bar.
    red=((r>150)&(g<110)&(b<110)).astype('uint8')*255
    white=((r>160)&(g>160)&(b>160)).astype('uint8')*255
    candidates=[]
    for mask in (red,white):
        mask[:int(h*.91),:]=0;mask[:,:int(w*.53)]=0
        opened=cv.morphologyEx(mask,cv.MORPH_OPEN,np.ones((1,71),np.uint8))
        contours,_=cv.findContours(opened,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
        for c in contours:
            x,y,ww,hh=cv.boundingRect(c)
            if ww>w*.16 and x+ww>w*.94 and hh<8:
                candidates.append((x,y,ww,hh))
                if mask is red:
                    ticks=[]
                    for xx in range(x,x+ww):
                        if red[max(0,y-8):min(h,y+9),xx].sum()/255>=8:ticks.append(xx)
                    tick_groups=[]
                    for xx in ticks:
                        if tick_groups and xx-tick_groups[-1][-1]<=1:tick_groups[-1].append(xx)
                        else:tick_groups.append([xx])
                    centers=[int(round(sum(g)/len(g))) for g in tick_groups]
                    for a in centers:
                        for b in centers:
                            if b-a>w*.16 and b>w*.94:candidates.append((a,y,b-a+1,hh))
    if not candidates:return dict(um_per_pixel=None,source='none',status='uncalibrated',attempts=[],warnings=['未找到可靠比例尺，请人工两点校准'])
    fov_text,_=ocr(cv.resize(image[int(h*.865):int(h*.95),int(w*.77):],None,fx=3,fy=3),6)
    fovs=re.findall(r'(?:FOV|FOV\(H\)).*?(\d{2,4}\.\d+)',fov_text,re.I)
    fov=float(fovs[0]) if fovs else None
    results=[];cache={};attempts=[]
    for x,y,length,hh in sorted(set(candidates),key=lambda a:-a[1]):
        box=(max(x,x+length-100),min(h-1,y+hh+2),min(w,x+length+10),h)
        if box not in cache:
            xa,ya,xb,yb=box;crop=image[ya:yb,xa:xb];alternatives=[]
            if crop.size==0:continue
            blue,green,red=cv.split(crop)
            label=((blue>120)&(blue>red.astype(float)*1.8)&(blue>green.astype(float)*1.6)).astype('uint8')
            regions,_=cv.findContours(label,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
            labels=[cv.boundingRect(c) for c in regions if cv.boundingRect(c)[2]>25 and cv.boundingRect(c)[3]>8]
            gray=cv.cvtColor(crop,cv.COLOR_BGR2GRAY)
            frames,_=cv.findContours((gray>180).astype('uint8')*255,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
            boxes=[cv.boundingRect(c) for c in frames if cv.boundingRect(c)[2]>32 and cv.boundingRect(c)[3]>10]
            if labels:
                xx,yy,ww,hh2=max(labels,key=lambda b:b[2]*b[3]);crop=crop[yy:yy+hh2,xx:xx+ww]
            elif boxes:
                xx,yy,ww,hh2=max(boxes,key=lambda b:b[2]*b[3]);crop=crop[yy+2:yy+hh2-2,xx+2:xx+ww-2]
            for threshold in (190,150,None):
                gray=cv.cvtColor(crop,cv.COLOR_BGR2GRAY)
                binary=cv.copyMakeBorder(255-(gray>threshold).astype('uint8')*255,8,8,8,8,cv.BORDER_CONSTANT,value=255) if threshold else crop
                text,_=ocr(cv.resize(binary if threshold else crop,None,fx=4,fy=4),6 if threshold else 7)
                parsed=dimension(text)
                if not parsed and fov:
                    corrected=re.sub(r'(?<=\d)\s*p[mn]\b',' um',text,flags=re.I)
                    parsed=dimension(corrected)
                    if parsed and abs(parsed['annotated_um']/(length-1)*w/fov-1)>.04:parsed=None
                attempts.append(dict(label_roi=list(box),threshold=threshold,raw_text=text,
                    parsed_um=parsed['annotated_um'] if parsed else None))
                if parsed:alternatives.append((parsed,text))
                if parsed and (not fov or abs(parsed['annotated_um']/(length-1)*w/fov-1)<=.04):break
            cache[box]=alternatives
        for parsed,text in cache[box]:
            value=parsed['annotated_um'];scale=value/(length-1)
            if value>10000:continue
            error=abs(scale*w/fov-1) if fov else 0.
            results.append(dict(um_per_pixel=scale if error<=.04 else None,source='scale_bar',line=[x,y,x+length-1,y],value_um=value,raw_text=text,fov_text=fov_text,fov_relative_error=error))
        if results and results[-1]['um_per_pixel'] is not None:break
    good=[r for r in results if r['um_per_pixel'] is not None]
    if not results:return dict(um_per_pixel=None,source='none',status='uncalibrated',attempts=attempts,
        raw_text=' | '.join(a['raw_text'] for a in attempts),fov_text=fov_text,
        warnings=['比例尺数字识别失败：仅保留像素尺寸，不能换算微米；请使用两点比例尺校准'])
    chosen=min(good or results,key=lambda r:r['fov_relative_error'])
    chosen['warnings']=['像素测量按等比例原图处理；非等比例缩放或斜切会引入误差']
    if not good:chosen['warnings'].append('比例尺与FOV不一致，不输出微米值，请校准')
    chosen['candidates']=[dict(line=r['line'],value_um=r['value_um'],fov_relative_error=r['fov_relative_error']) for r in results]
    chosen['status']='calibrated' if good else 'conflict';chosen['attempts']=attempts
    return chosen
