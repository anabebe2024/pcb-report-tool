"""Independent observed copper faces; no fitted line is used as a material boundary."""
import math


def observed_faces(image,seed,axis,bounds,prepared):
    from slice_vision import vision_modules,runs
    cv,np=vision_modules();vertical=axis=='x';h,w=image.shape[:2]
    if 'lab' not in prepared:prepared['lab']=cv.cvtColor(image,cv.COLOR_BGR2LAB).astype('float32')
    if 'face_lab' not in prepared:
        median=cv.medianBlur(prepared['lab'].astype('uint8'),9).astype('float32')
        prepared['face_lab']=cv.GaussianBlur(median,(25,3),5,sigmaY=.8)
    lab=prepared['lab'] if vertical else prepared['lab'].transpose(1,0,2)
    smooth=prepared['face_lab'] if vertical else prepared['face_lab'].transpose(1,0,2)
    hidden=prepared['obscured'] if vertical else prepared['obscured'].T
    lines=np.asarray(seed['lines'],dtype=float)
    if not vertical:lines=lines[:,[1,0,3,2]]
    nmax,tmax=lab.shape[:2];width=float(np.median(lines[:,3]-lines[:,1]))
    lo,hi=(int(bounds[0]),int(bounds[2])) if vertical else (int(bounds[1]),int(bounds[3]))
    radius=max(12,int(width*.65))
    background_rows=(int(lines[:,1].min())-radius,int(lines[:,3].max())+radius)
    cu=[];background=[];background_material=[]
    material=prepared.get('dark_mask',prepared['mask']) if vertical else prepared.get('dark_mask',prepared['mask']).T
    for t,a,_,b in lines:
        t=int(t);mid=int((a+b)/2)
        if 0<=mid<nmax and not hidden[mid,t]:cu.append(lab[mid,t])
        # Grain-sized seeds are not full copper bands; their immediate neighbours
        # can still be copper and must never train the substrate colour model.
        for y in background_rows:
            if 0<=y<nmax and not hidden[y,t]:
                background.append(lab[y,t]);background_material.append(bool(material[y,t]))
    result=dict(source='local_lab_material_contrast',positions=list(range(lo,hi)),upper=[],lower=[],
                upper_validity=[],lower_validity=[],contrast=None)
    if len(cu)<8 or len(background)<8:return result
    result['background_material_fraction']=float(np.mean(background_material))
    if result['background_material_fraction']>=.6:
        result['rejection_reason']='background_samples_intersect_copper';return result
    copper=np.median(cu,axis=0);bg=np.median(background,axis=0);direction=copper-bg
    contrast=float(np.linalg.norm(direction));result['contrast']=contrast
    if contrast<15:return result
    spread=np.maximum(3.,1.4826*np.median(abs(np.asarray(background)-bg),axis=0))
    normal=direction/(spread*spread)
    normal/=max(1.,float(normal@direction))
    result['background_mad_lab']=spread.tolist()
    limits=seed.get('normal_limits',[0,nmax])
    result['background_rows']=list(background_rows)
    depth=max(2,min(6,int(width/4)))
    result['filter_parameters']=dict(median_kernel=9,longitudinal_kernel=25,probe_depth_px=depth,minimum_contrast=15)
    start=max(0,int(lines[:,1].min())-radius,int(math.ceil(limits[0])))
    end=min(nmax,int(lines[:,3].max())+radius,int(math.floor(limits[1])))
    if end-start<3:return result
    field=(smooth[start:end,lo:hi]-bg)@normal
    encoded=np.clip((field+.5)*127.5,0,255).astype('uint8')
    threshold,_=cv.threshold(encoded,0,255,cv.THRESH_BINARY|cv.THRESH_OTSU)
    threshold=float(np.clip(threshold/127.5-.5,.15,.65))
    region=(field>threshold).astype('uint8')
    luminosity=float(copper[0]-bg[0])
    if luminosity>25:
        region|=(smooth[start:end,lo:hi,0]>bg[0]+luminosity*.65).astype('uint8')
    region=cv.morphologyEx(region,cv.MORPH_CLOSE,np.ones((3,3),np.uint8))
    count,labels,stats,_=cv.connectedComponentsWithStats(region,8)
    keep=set()
    for t,a,_,b in lines:
        x=int(t)-lo;y=int((a+b)/2)-start
        if 0<=x<hi-lo and 0<=y<end-start:
            label=int(labels[y,x])
            if label and stats[label,cv.CC_STAT_AREA]>=max(20,width*3):keep.add(label)
    connected=np.isin(labels,list(keep)).astype('uint8')
    contours,_=cv.findContours(connected,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
    region=np.zeros_like(connected);cv.drawContours(region,contours,-1,1,-1)
    spans=[b-a for x in range(region.shape[1]) for a,b in runs(region[:,x]>0)]
    body_width=float(np.median(spans)) if spans else width
    depth=max(2,min(12,int(body_width*.25)))
    result['filter_parameters']['probe_depth_px']=depth
    end_guards=set();guard=max(9,int(body_width*.35))
    for a,b in runs(region.any(axis=0)):
        if a>0 and float(np.percentile(field[:,a-1],95))<.15:
            end_guards.update(range(a,min(b,a+guard)))
        if b<hi-lo and float(np.percentile(field[:,b],95))<.15:
            end_guards.update(range(max(a,b-guard),b))
    result['end_guard_positions']=[lo+x for x in sorted(end_guards)]
    result['region_parameters']=dict(threshold=threshold,source='seed_connected_local_lab_otsu',
        components=len(keep),holes='envelope_only_original_pixels_unchanged',close_kernel=3)
    for t in range(lo,hi):
        nearest=int(np.argmin(abs(lines[:,0]-t)));pa,pb=lines[nearest,[1,3]]
        z=(smooth[start:end,t]-bg)@normal
        intervals=[(a+start,b+start) for a,b in runs(region[:,t-lo]>0) if b-a>=3 and a+start<pb+width*.25 and b+start>pa-width*.25]
        if intervals:
            a,b=min(intervals,key=lambda ab:abs((ab[0]+ab[1]-pa-pb)/2)+.15*abs(ab[1]-ab[0]-width))
        else:a=b=None
        projection=(smooth[:,t]-bg)@normal
        for side,edge,sign in (('upper',a,1),('lower',b,-1)):
            state='no_metal' if not intervals and len(z) and float(np.percentile(z,95))<.15 and not hidden[start:end,t].any() else 'no_edge';value=None
            if edge is not None:
                supported=False
                if start<edge<end:
                    candidates=range(max(start+1,int(edge)-3),min(end-1,int(edge)+4))
                    def step(y):
                        probe=min(depth,y,nmax-1-y)
                        if probe<=0:return -1.
                        colour=(projection[y+probe]-projection[y-probe])*sign
                        light=(smooth[y+probe,t,0]-smooth[y-probe,t,0])*sign/max(25.,luminosity)
                        return max(float(colour),float(light) if luminosity>25 else -1.)
                    refined=max(candidates,key=lambda y:(step(y),-abs(y-edge))) if candidates else int(edge)
                    probe=min(depth,refined,nmax-1-refined)
                    light_step=(smooth[min(nmax-1,refined+probe),t,0]-smooth[max(0,refined-probe),t,0])*sign
                    if start<refined<end and probe>0 and ((projection[refined+probe]-projection[refined-probe])*sign>=.3 or luminosity>25 and light_step>=15):
                        edge=refined;supported=True
                if edge<=0 or edge>=nmax:state='frame_clipped'
                elif edge<=start or edge>=end:state='search_clipped'
                else:
                    evidence_depth=max(2,min(12,int(body_width*.25)))
                    inside=slice(edge,min(end,edge+evidence_depth)) if sign==1 else slice(max(start,edge-evidence_depth),edge)
                    outside=slice(max(start,edge-evidence_depth),edge) if sign==1 else slice(edge,min(end,edge+evidence_depth))
                    # Compare actual neighbourhood pixels, not a single reflective grain.
                    ci=lab[inside,max(0,t-8):min(tmax,t+9)].reshape(-1,3)
                    co=lab[outside,max(0,t-8):min(tmax,t+9)].reshape(-1,3)
                    # Real colours on both sides are mandatory, even next to the camera frame.
                    delta=float(np.linalg.norm(np.median(ci,axis=0)-np.median(co,axis=0)))
                    expected=pa if sign==1 else pb
                    if hidden[max(0,min(int(expected),edge)-3):min(nmax,max(int(expected),edge)+4),t].any():state='annotation'
                    dy=float(np.linalg.norm(smooth[min(nmax-1,edge+depth),t]-smooth[max(0,edge-depth),t]))
                    dx=float(np.linalg.norm(smooth[edge,min(tmax-1,t+depth)]-smooth[edge,max(0,t-depth)]))
                    if state!='annotation':
                        if not supported:state='weak_step'
                        elif delta<15:state='weak_contrast'
                        elif dy<dx*.7:state='tangential_interface'
                        else:value=float(edge)-.5;state='valid'
            result[side].append(value);result[side+'_validity'].append(state)
            if t-lo in end_guards:result[side+'_validity'][-1]='gap_margin'
    return result


def paired_faces(faces,previous,exclusions=(),axis='x'):
    """Pair only actual faces at the same position; keep unknown locations in coverage."""
    if not faces['upper']:return None
    states=[];old=dict(zip(previous['positions'],previous['validity']))
    protected={'manual_exclusion','annotation'}
    for t,a,b,sa,sb in zip(faces['positions'],faces['upper'],faces['lower'],faces['upper_validity'],faces['lower_validity']):
        state='valid' if sa==sb=='valid' and b>a else 'no_edge'
        if sa==sb=='no_metal':state='no_metal'
        if sa==sb=='gap_margin':state='gap_margin'
        if old.get(t) in protected:state=old[t]
        if a is not None and b is not None:
            for box in exclusions:
                if (box[0]<=t<=box[2] and b>=box[1] and a<=box[3]) if axis=='x' else (box[1]<=t<=box[3] and b>=box[0] and a<=box[2]):state='manual_exclusion'
        states.append(state)
    return dict(positions=faces['positions'],a=faces['upper'],b=faces['lower'],validity=states)
