"""Independent, observed inner faces; outer-wall thickness quality is irrelevant."""
import math


def measure_inner_faces(image,left,right,bounds,config=None,exclusions=None):
    from slice_vision import vision_modules,copper_mask,copper_chroma
    from contour_metrology import analyze_pairs,stretches
    cv,np=vision_modules();h,w=image.shape[:2]
    mask,overlay=copper_mask(image,close=False,via=True)
    blue=(image[:,:,0]>120)&(image[:,:,0]>image[:,:,2].astype(float)*1.5)
    b,g,r=cv.split(image.astype(float))
    red=(r>150)&(r>2*g)&(r>2*b)
    overlay=blue|red
    mask|=(copper_chroma(image)>.3).astype('uint8');mask[overlay]=0
    _,_,boxes,_=cv.connectedComponentsWithStats(blue.astype('uint8'),8)
    hidden=cv.dilate(overlay.astype('uint8'),np.ones((5,5),np.uint8))>0
    for x,y,ww,hh,area in boxes[1:]:
        if area>=40 and area/(ww*hh)>=.35:hidden[max(0,y-2):y+hh+2,max(0,x-2):x+ww+2]=True
    lab=cv.cvtColor(image,cv.COLOR_BGR2LAB).astype(float)
    x0,y0,x1,y1=map(int,bounds);positions=np.arange(max(0,y0),min(h,y1),dtype=float)
    edges=[];states=[];details=[]
    for side,seed in (('left',left),('right',right)):
        lines=np.asarray(seed['lines'],dtype=float)
        prior=np.median(lines[:,2 if side=='left' else 0]);wall_width=float(np.median(lines[:,2]-lines[:,0]))
        radius=max(12,int(wall_width*.7));points=[];validity=[];evidence=[]
        for t in positions.astype(int):
            near=lines[int(np.argmin(abs(lines[:,1]-t)))];expected=float(near[2 if side=='left' else 0])
            lo=max(x0,1,int(min(prior,expected)-radius));hi=min(x1,w-1,int(max(prior,expected)+radius))
            candidates=[]
            for edge in range(lo+3,hi-3):
                inside=range(max(0,edge-8),edge) if side=='left' else range(edge,min(w,edge+8))
                outside=range(edge,min(w,edge+8)) if side=='left' else range(max(0,edge-8),edge)
                inside=[x for x in inside if not hidden[t,x]];outside=[x for x in outside if not hidden[t,x]]
                if len(inside)<3 or len(outside)<3 or overlay[t,max(0,edge-1):min(w,edge+1)].any():continue
                foreground=float(mask[t,inside].mean());background=float(mask[t,outside].mean())
                contrast=float(np.linalg.norm(np.median(lab[t,inside],axis=0)-np.median(lab[t,outside],axis=0)))
                luminance=float(np.median(lab[t,inside,0])-np.median(lab[t,outside,0]))
                if foreground>=.6 and contrast>=15 and (background<=.4 or luminance>=12):
                    candidates.append((abs(edge-expected)-contrast*.5,float(edge)-.5,contrast))
            state='no_edge';value=float('nan');contrast=None
            if candidates:
                _,value,contrast=min(candidates)
                state='valid'
                if any(a<=value<=c and b<=t<=d for a,b,c,d in exclusions or []):state='manual_exclusion'
            elif hidden[t,lo:hi].any():state='annotation'
            points.append(value);validity.append(state)
            evidence.append({'position_px':int(t),'coordinate_px':value if math.isfinite(value) else None,'status':state,'lab_contrast':contrast})
        edges.append(points);states.append(validity);details.append({'side':side,'evidence':evidence})
    paired=[]
    for a,b,sa,sb in zip(*edges,*states):
        paired.append('manual_exclusion' if 'manual_exclusion' in (sa,sb) else 'valid' if sa==sb=='valid' and b>a else 'inner_edge_unknown')
    result=analyze_pairs(positions,edges[0],edges[1],'y',config,paired)
    result['inner_face_evidence']={'source':'independent_copper_cavity_contrast','sides':details,
        'minimum_lab_contrast':15,'minimum_inside_fraction':.6,'minimum_lab_lightness_drop':12,
        'minimum_visible_probe_pixels':3,'annotation_red_ratio':2.,
        'wall_thickness_masks_used':False}
    return result
