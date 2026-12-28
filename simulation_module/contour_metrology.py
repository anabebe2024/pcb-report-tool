"""Dense paired contours and robust, auditable section thickness models."""
import math

DEFAULTS={'window':9,'mad_factor':3.,'spike_floor_px':2.,'min_points':40,'min_coverage':.6,
          'variation_ratio':.10,'variation_floor_px':2.,'residual_ratio':.10,'residual_floor_px':1.,
          'corner_angle_deg':35.,'corner_min_run':5,'inner_gap_ratio':.20,'gap_guard_px':9,'gap_guard_ratio':.35,
          'gap_search_ratio':2.,'gap_resume_ratio':.25,'direction_monotonic_fraction':.8}


def modules():
    from slice_vision import vision_modules
    return vision_modules()


def parameters(changes=None):
    values={**DEFAULTS,**(changes or {})}
    for key in ('window','min_points','corner_min_run','gap_guard_px'):
        n=float(values[key])
        if not math.isfinite(n) or not n.is_integer():raise ValueError(key+'必须为整数')
        values[key]=int(n)
    if not 3<=values['window']<=51 or values['window']%2==0:raise ValueError('窗口须为3至51的奇数')
    if values['min_points']<8:raise ValueError('有效点数至少8')
    if values['corner_min_run']<2:raise ValueError('转角连续点数至少2')
    if values['gap_guard_px']<1:raise ValueError('断口排除距离至少1像素')
    for key in DEFAULTS.keys()-{'window','min_points','corner_min_run','gap_guard_px'}:
        values[key]=float(values[key])
        if not math.isfinite(values[key]) or values[key]<=0:raise ValueError(key+'必须为正有限数')
    if values['min_coverage']>1:raise ValueError('覆盖率不能超过1')
    if values['direction_monotonic_fraction']>1:raise ValueError('方向趋势同向比例不能超过1')
    if values['corner_angle_deg']>=90 or values['inner_gap_ratio']>.5:raise ValueError('转角角度须小于90，内部间断比例不能超过0.5')
    return values


def stretches(valid):
    start=None
    for i,yes in enumerate(list(valid)+[False]):
        if yes and start is None:start=i
        elif not yes and start is not None:yield start,i;start=None


def median_filter(values,window):
    _,np=modules();r=window//2
    return np.median(np.lib.stride_tricks.sliding_window_view(np.pad(values,(r,r),mode='edge'),window),axis=1)


def spike_filter(values,p):
    _,np=modules();median=median_filter(values,p['window'])
    deviation=np.abs(values-median);scale=1.4826*median_filter(deviation,p['window'])
    candidates=deviation>np.maximum(p['spike_floor_px'],p['mad_factor']*scale)
    weights=np.ones(len(values));processed=values.copy()
    for a,b in stretches(candidates):
        if b-a<=3:
            weights[a:b]=.05;processed[a:b]=median[a:b]
    return processed,weights


def robust_location(values,weights):
    _,np=modules();location=float(np.median(values));s=max(.25,1.4826*float(np.median(abs(values-location))))
    for _ in range(20):
        w=weights*np.minimum(1,1.345*s/np.maximum(abs(values-location),1e-12))
        updated=float(np.sum(w*values)/np.sum(w))
        if abs(updated-location)<1e-6:break
        location=updated
    return updated


def line_fit(t,y):
    cv,np=modules();vx,vy,x0,y0=map(float,cv.fitLine(np.column_stack((t,y)).astype('float32'),cv.DIST_HUBER,0,.001,.001).ravel())
    if vx<0:vx,vy=-vx,-vy
    return vx,vy,x0,y0


def to_image(point,axis):return [float(point[0]),float(point[1])] if axis=='x' else [float(point[1]),float(point[0])]


def normal_samples(t,upper,lower,center):
    """Intersect actual edge polylines with the local midpoint normal; no gap interpolation."""
    cv,np=modules();smooth=cv.GaussianBlur(center.reshape(-1,1),(1,9),2).ravel()
    slopes=np.gradient(smooth,t);rows=[]
    for j,(x,a,b,m) in enumerate(zip(t,upper,lower,slopes)):
        c=center[j];radius=max(5,int(abs(m)*(b-a))+5)
        lo=max(0,j-radius);hi=min(len(t),j+radius+1)
        def intersect(edge):
            xx=t[lo:hi];yy=edge[lo:hi];f=xx-x+m*(yy-c)
            roots=[]
            for k in np.flatnonzero(f[:-1]*f[1:]<=0):
                fraction=float(-f[k]/(f[k+1]-f[k])) if abs(f[k+1]-f[k])>1e-10 else 0.
                roots.append([float(xx[k]+fraction*(xx[k+1]-xx[k])),float(yy[k]+fraction*(yy[k+1]-yy[k]))])
            return min(roots,key=lambda p:abs(p[0]-x)) if roots else None
        pa,pb=intersect(upper),intersect(lower)
        if pa is None or pb is None:continue
        thickness=((pb[1]-pa[1])-m*(pb[0]-pa[0]))/math.sqrt(1+m*m)
        if thickness>0:rows.append((j,float(thickness),pa+pb))
    return rows


def _analyze_segments(t,upper,lower,axis='x',config=None,validity=None):
    cv,np=modules();p=parameters(config)
    t=np.asarray(t,dtype=float);a=np.asarray(upper,dtype=float);b=np.asarray(lower,dtype=float)
    if not(len(t)==len(a)==len(b)) or len(t)>1 and np.any(np.diff(t)<=0):raise ValueError('轮廓参数须等长且严格递增')
    reasons=list(validity) if validity is not None else ['valid']*len(t)
    valid=np.isfinite(a)&np.isfinite(b)&(b>a)&np.array([s=='valid' for s in reasons],dtype=bool)
    original_valid=valid.copy()
    for start,end in stretches(valid):
        if end-start<9:continue
        slope_a=np.gradient(median_filter(a[start:end],p['window']),t[start:end])
        slope_b=np.gradient(median_filter(b[start:end],p['window']),t[start:end])
        turns=abs(np.arctan(slope_a)-np.arctan(slope_b))>math.radians(p['corner_angle_deg'])
        for left,right in stretches(turns):
            if right-left>=p['corner_min_run']:
                valid[start+left:start+right]=False
                for j in range(start+left,start+right):reasons[j]='edge_turn'
    processed_a=a.copy();processed_b=b.copy();weights=np.zeros(len(t));segments=[];samples=[]
    for start,end in stretches(valid):
        # A physical gap always ends a segment. Median filtering only helps detect persistent steps.
        aa,wa=spike_filter(a[start:end],p);bb,wb=spike_filter(b[start:end],p)
        processed_a[start:end]=aa;processed_b[start:end]=bb;weights[start:end]=np.minimum(wa,wb)
        limit=max(3.,float(np.median(bb-aa))*.15)
        proposals=np.flatnonzero((np.abs(np.diff(median_filter(aa,p['window'])))>limit)|
                                 (np.abs(np.diff(median_filter(bb,p['window'])))>limit))+1
        jumps=[]
        for j in proposals:
            for edge in (aa,bb):
                before=edge[max(0,j-15):j];after=edge[j:min(len(edge),j+15)]
                if min(len(before),len(after))<9:continue
                med1,med2=float(np.median(before)),float(np.median(after));tolerance=max(1.5,float(np.median(bb-aa))*.03)
                # A real step has two supported levels, not just a roughness fluctuation.
                if abs(med2-med1)>limit and min(float(np.mean(abs(before-med1)<=tolerance)),float(np.mean(abs(after-med2)<=tolerance)))>=.75:
                    if not jumps or j-jumps[-1]>3:jumps.append(int(j))
                    break
        cuts=[start]+[start+int(j) for j in jumps]+[end]
        for left,right in zip(cuts,cuts[1:]):
            if right-left<2:continue
            tt=t[left:right];u=processed_a[left:right];v=processed_b[left:right];center=(u+v)/2
            normal=normal_samples(tt,a[left:right],b[left:right],center)
            coverage=len(normal)/len(tt);median=float(np.median(v-u))
            segment={'start':left,'end':right,'coverage':coverage,'status':'candidate','reasons':[]}
            if right-left<p['min_points']:segment['reasons'].append('有效点数不足')
            if coverage<p['min_coverage']:segment['reasons'].append('法向有效覆盖率不足')
            vx,vy,x0,y0=line_fit(tt,center);n=np.array([-vy,vx]);n/=np.linalg.norm(n)
            offset_a=robust_location(n[0]*tt+n[1]*u,weights[left:right])
            offset_b=robust_location(n[0]*tt+n[1]*v,weights[left:right])
            residuals=[n[0]*tt+n[1]*edge-offset for edge,offset in ((u,offset_a),(v,offset_b))]
            mad=max(float(1.4826*np.median(abs(r-np.median(r)))) for r in residuals)
            fits=[line_fit(tt,edge) for edge in (u,v)]
            def predict(fit,x):
                dx,dy,cx,cy=fit
                return cy+(x-cx)*dy/max(abs(dx),1e-9)
            gaps=[(predict(fits[1],x)-predict(fits[0],x))*n[1] for x in (tt[0],tt[-1])]
            variation=abs(gaps[1]-gaps[0])
            parallel=variation<=max(p['variation_floor_px'],p['variation_ratio']*median) and mad<=max(p['residual_floor_px'],p['residual_ratio']*median)
            representative=abs(float(offset_b-offset_a))
            length=float(np.hypot(np.diff(tt),np.diff(center)).sum())
            if not segment['reasons']:
                segment['status']='parallel' if parallel else 'variable'
                if not parallel:
                    # Arc weights account for uneven spacing on curved edges, not just sample count.
                    idx=np.array([s[0] for s in normal]);steps=np.hypot(np.diff(tt),np.diff(center))
                    arc=np.r_[steps[0]/2,(steps[:-1]+steps[1:])/2,steps[-1]/2]
                    representative=float(np.average([s[1] for s in normal],weights=arc[idx]))
            fit_lines=[]
            for offset in (offset_a,offset_b):
                pts=[to_image([float(x),float((offset-n[0]*x)/max(n[1],1e-9))],axis) for x in (tt[0],tt[-1])]
                fit_lines.append(pts[0]+pts[1])
            segment.update(representative_px=representative,length_px=length,residual_mad_px=mad,
                           predicted_variation_px=variation,fit_lines=fit_lines,normal=n.tolist(),offsets=[offset_a,offset_b])
            segment['normal_image']=to_image(n,axis)
            segments.append(segment)
            for j,thickness,line in normal:
                pa=to_image(line[:2],axis);pb=to_image(line[2:],axis)
                samples.append({'index':left+j,'position_px':float(tt[j]),'thickness_px':thickness,
                                'line':pa+pb,'weight':float(weights[left+j]),'segment':len(segments)-1})
    accepted=[s for s in segments if s['status']!='candidate']
    lengths=[s['length_px'] for s in accepted]
    rep=float(np.average([s['representative_px'] for s in accepted],weights=lengths)) if sum(lengths)>0 else None
    accepted_length=sum(lengths);all_length=sum(s['length_px'] for s in segments)
    coverage=accepted_length/all_length if all_length else 0.
    if coverage<p['min_coverage']:rep=None
    method='candidate'
    if rep is not None:
        spread=max(s['representative_px'] for s in accepted)-min(s['representative_px'] for s in accepted)
        method='parallel' if all(s['status']=='parallel' for s in accepted) and spread<=max(p['variation_floor_px'],p['variation_ratio']*rep) else 'variable'
    thickness=np.array([s['thickness_px'] for s in samples]);stats={}
    if len(thickness):
        stats={'count':len(thickness),'mean_px':float(thickness.mean()),'median_px':float(np.median(thickness)),
               'std_px':float(thickness.std(ddof=1)) if len(thickness)>1 else 0.,'min_px':float(thickness.min()),
               'max_px':float(thickness.max()),'p5_px':float(np.percentile(thickness,5)),'p95_px':float(np.percentile(thickness,95))}
    axis_values=(b-a)[original_valid]
    axis_stats={'count':len(axis_values),'min_px':float(axis_values.min()),'max_px':float(axis_values.max()),'mean_px':float(axis_values.mean())} if len(axis_values) else {}
    def contour(edge):return [to_image([x,y],axis) if math.isfinite(y) else [float(x),None] if axis=='x' else [None,float(x)] for x,y in zip(t,edge)]
    return {'version':1,'parameters':p,'axis':axis,'representative_px':rep,'model':method,
            'raw_boundaries':[contour(a),contour(b)],'processed_boundaries':[contour(processed_a),contour(processed_b)],
            'validity':reasons,'weights':weights.tolist(),'segments':segments,'profile':samples,'statistics':stats,
            'raw_axis_profile':[[float(x),float(y)] for x,y in zip(t[original_valid],axis_values)],'axis_statistics':axis_stats,
            'quality':{'accepted':rep is not None,'accepted_segment_coverage':coverage,'valid_pair_fraction':float(valid.mean()) if len(valid) else 0.,
                       'valid_normal_fraction':len(samples)/max(1,int(valid.sum())),'low_weight_count':int(np.sum((weights>0)&(weights<1))),
                       'segment_count':len(segments),'accepted_segment_count':len(accepted)}}


def recover_gap_faces(t,a,b,original,reasons,p,width):
    """Walk outward from confirmed gaps to supported copper faces, never from a failed fit."""
    cv,np=modules();paired=np.isfinite(a)&np.isfinite(b)&(b>a)&np.array([s=='valid' for s in original],dtype=bool)
    records=[]
    if paired.sum()<p['window']:return records
    vx,vy,_,_=line_fit(t[paired],((a+b)/2)[paired]);direction=math.atan2(vy,vx)
    span=max(p['window'],int(math.ceil(width*p['gap_resume_ratio'])))
    radius=max(p['gap_guard_px'],width*p['gap_search_ratio'])
    core_min=max(p['window'],width*.2)
    def monotonic_trends(begin,finish,side):
        trends=[]
        for lo,hi in stretches(paired[begin:finish]):
            lo+=begin;hi+=begin
            if hi-lo<p['window']:continue
            edges=[cv.GaussianBlur(median_filter(edge[lo:hi],p['window']).reshape(-1,1),
                                  (1,p['window']),2).ravel() for edge in (a,b)]
            thickness=edges[1]-edges[0];size=min(span,len(thickness));toward=1 if side=='left' else -1
            hits=[]
            for j in range(len(thickness)-size+1):
                values=thickness[j:j+size];delta=(values[0]-values[-1])*toward
                slopes=-np.diff(values)*toward;moving=abs(slopes)>.05
                if delta<=max(3.,width*p['variation_ratio']) or moving.mean()<.5:continue
                agreement=float(np.mean(slopes[moving]>0))
                if agreement>=.8:hits.append((lo+j,lo+j+size,agreement))
            for left,right in stretches([any(s<=i<e for s,e,_ in hits) for i in range(lo,hi)]):
                start,end=lo+left,lo+right
                for j in range(start,end):
                    if reasons[j] in ('valid','gap_endcap','gap_margin'):reasons[j]='gap_endcap_monotonic'
                trends.append({'span_px':[float(t[start]),float(t[end-1])],'classification':'converging_toward_confirmed_gap',
                               'minimum_sign_agreement':.8,'minimum_moving_fraction':.5,
                               'median_window':p['window'],'gaussian_window':p['window'],'gaussian_sigma':2,
                               'slope_deadband_px':.05,'measurement_policy':'exclude_not_smooth_into_fit'})
        return trends
    def stable(left,right):
        keep=paired[left:right]
        if keep.sum()<max(3,math.ceil(span*.8)):return False
        tt=t[left:right][keep];edges=[edge[left:right][keep] for edge in (a,b)]
        fits=[line_fit(tt,edge) for edge in edges]
        for edge,fit in zip(edges,fits):
            dx,dy,x,y=fit
            if abs(math.atan2(dy,dx)-direction)>math.radians(p['corner_angle_deg']):return False
            residual=dx*(edge-y)-dy*(tt-x)
            mad=1.4826*float(np.median(abs(residual-np.median(residual))))
            if mad>max(p['residual_floor_px'],width*.03):return False
        def height(fit,x):
            dx,dy,cx,cy=fit
            return cy+(x-cx)*dy/max(dx,1e-9)
        gaps=[height(fits[1],x)-height(fits[0],x) for x in (tt[0],tt[-1])]
        return min(gaps)>0 and abs(gaps[1]-gaps[0])<=max(p['variation_floor_px'],width*p['variation_ratio'])
    cores=[]
    for lo,hi in stretches([s=='no_metal' for s in original]):
        if cores and t[lo]-t[cores[-1][1]-1]<=p['gap_guard_px']+1 and not paired[cores[-1][1]:lo].any():
            cores[-1]=(cores[-1][0],hi)
        else:cores.append((lo,hi))
    for lo,hi in cores:
        if t[hi-1]-t[lo]+1<core_min:continue
        for side in ('left','right'):
            recovered=None
            candidates=range(lo-span,-1,-1) if side=='left' else range(hi,len(t)-span+1)
            edge_position=t[lo] if side=='left' else t[hi-1]
            for start in candidates:
                end=start+span
                far=t[start] if side=='left' else t[end-1]
                if abs(far-edge_position)>radius:break
                if any(s in ('no_metal','manual_exclusion') for s in original[start:end]):continue
                if stable(start,end):recovered=(start,end);break
            record={'gap_start_px':float(t[lo]),'gap_end_px':float(t[hi-1]),'side':side,
                    'search_limit_px':radius,'resume_window_points':span,'status':'no_stable_face'}
            if recovered:
                start,end=recovered
                begin,finish=(end,lo) if side=='left' else (hi,start)
                count=sum(reasons[j]=='valid' for j in range(begin,finish))
                trends=monotonic_trends(begin,finish,side)
                for j in range(begin,finish):
                    if reasons[j]=='valid':reasons[j]='gap_endcap'
                record.update(status='resumed',resume_span_px=[float(t[start]),float(t[end-1])],excluded_points=count,
                              monotonic_endcap_trends=trends)
            records.append(record)
    return records


def analyze_pairs(t,upper,lower,axis='x',config=None,validity=None):
    """Fit one layer in original coordinates; gaps supply neither points nor zero thickness."""
    _,np=modules();p=parameters(config)
    t=np.asarray(t,dtype=float);a=np.asarray(upper,dtype=float);b=np.asarray(lower,dtype=float)
    if not(len(t)==len(a)==len(b)) or not np.isfinite(t).all() or len(t)>1 and np.any(np.diff(t)<=0):
        raise ValueError('轮廓参数须等长且严格递增')
    reasons=list(validity) if validity is not None else [
        'valid' if math.isfinite(u) and math.isfinite(v) else 'no_metal' for u,v in zip(a,b)]
    if len(reasons)!=len(t):raise ValueError('有效性标记须与轮廓等长')
    original_reasons=reasons.copy()
    paired=np.isfinite(a)&np.isfinite(b)&(b>a)&np.array([s=='valid' for s in reasons],dtype=bool)
    median_width=float(np.median((b-a)[paired])) if paired.any() else 0.
    adaptive_distance=max(p['gap_guard_px'],median_width*p['gap_guard_ratio'])
    # Trim only real gap endcaps, not every short OCR/contrast interruption.
    for start,end in stretches(np.array([s=='no_metal' for s in reasons])):
        for j in range(start-1,-1,-1):
            if t[start]-t[j]>p['gap_guard_px']:break
            if reasons[j]=='valid':reasons[j]='gap_margin'
        for j in range(end,len(t)):
            if t[j]-t[end-1]>p['gap_guard_px']:break
            if reasons[j]=='valid':reasons[j]='gap_margin'
    # Expand the guard only where nearby edges are unstable, not across supported plateaus.
    for start,end in stretches(paired):
        if end-start<3:continue
        aa=median_filter(a[start:end],p['window']);bb=median_filter(b[start:end],p['window'])
        radius=p['window']//2
        unstable=np.zeros(end-start,dtype=bool)
        for j in range(end-start):
            lo=max(0,j-radius);hi=min(end-start,j+radius+1)
            unstable[j]=max(float(np.ptp(aa[lo:hi])),float(np.ptp(bb[lo:hi])))>max(p['variation_floor_px'],median_width*p['variation_ratio'])
        for lo,hi in stretches(np.array([s=='no_metal' for s in original_reasons])):
            left=[start+j for j in np.flatnonzero(unstable) if 0<t[lo]-t[start+j]<=adaptive_distance]
            right=[start+j for j in np.flatnonzero(unstable) if 0<t[start+j]-t[hi-1]<=adaptive_distance]
            for begin,finish in ((min(left),lo) if left else (0,0),(hi,max(right)+1) if right else (0,0)):
                for k in range(begin,finish):
                    if reasons[k]=='valid':reasons[k]='gap_margin'
    recovery=recover_gap_faces(t,a,b,original_reasons,reasons,p,median_width)
    from contour_noise import unreliable_spans
    noisy,noise_evidence=unreliable_spans(t,a,b,reasons,p)
    for j in np.flatnonzero(noisy):
        if reasons[j]=='valid':reasons[j]='interior_edge_noise'
    result=_analyze_segments(t,a,b,axis,p,reasons)
    reasons=result['validity'];weights=np.asarray(result['weights'])
    valid=np.array([s=='valid' for s in reasons],dtype=bool) & np.isfinite(a)&np.isfinite(b)&(b>a)
    excluded={'no_metal','gap_margin','gap_endcap','gap_endcap_monotonic','manual_exclusion','resampling_excluded','edge_turn','junction_or_clipped','interior_edge_noise'}
    eligible=np.array([s not in excluded for s in reasons])
    coverage=float(valid.sum()/max(1,eligible.sum()))
    raw_a=result['raw_boundaries'][0];raw_b=result['raw_boundaries'][1]
    u=np.array([point[1 if axis=='x' else 0] for point in result['processed_boundaries'][0]],dtype=float)
    v=np.array([point[1 if axis=='x' else 0] for point in result['processed_boundaries'][1]],dtype=float)
    joint={'accepted':False,'fit_lines':[],'reasons':[]}
    if valid.sum()<p['min_points']:joint['reasons'].append('整层有效点数不足')
    if coverage<p['min_coverage']:joint['reasons'].append('整层有效成对边界覆盖率不足')
    noise_coverage=float(valid.sum()/max(1,int(paired.sum())))
    if noise_evidence and noise_coverage<float(p.get('retained_scan_min',p['min_coverage'])):
        joint['reasons'].append('过滤后原始采样保留比例不足')
    if valid.sum()>=2:
        tt=t[valid];uu=u[valid];vv=v[valid];ww=weights[valid]
        vx,vy,_,_=line_fit(tt,(uu+vv)/2);normal=np.array([-vy,vx]);normal/=np.linalg.norm(normal)
        projections=[normal[0]*tt+normal[1]*edge for edge in (uu,vv)]
        offsets=[robust_location(edge,ww) for edge in projections]
        residuals=[edge-offset for edge,offset in zip(projections,offsets)]
        mad=max(float(1.4826*np.median(abs(r-np.median(r)))) for r in residuals)
        representative=float(offsets[1]-offsets[0]);median=float(np.median((vv-uu)*normal[1]))
        fits=[line_fit(tt,edge) for edge in (uu,vv)]
        def predict(fit,x):
            dx,dy,cx,cy=fit
            return cy+(x-cx)*dy/max(abs(dx),1e-9)
        gaps=[(predict(fits[1],x)-predict(fits[0],x))*normal[1] for x in (tt[0],tt[-1])]
        variation=abs(gaps[1]-gaps[0]);levels=[[],[]];direction_drift=0.;raw_direction_drift=0.
        # Local supported levels prevent Huber/MAD from hiding a genuine minority step.
        for segment in result['segments']:
            left,right=segment['start'],segment['end']
            minimum=9 if 'no_metal' in original_reasons else p['min_points']
            if right-left<minimum:continue
            if segment['coverage']<p['min_coverage']:continue
            for k,edge in enumerate((u,v)):
                local=normal[0]*t[left:right]+normal[1]*edge[left:right]
                level=float(np.median(local));flat_tolerance=max(1.5,median*.03)
                if float(np.mean(abs(local-level)<=flat_tolerance))>=.75:
                    levels[k].append(level)
                fit=line_fit(t[left:right],edge[left:right])
                drift=abs(normal[0]*(t[right-1]-t[left])+normal[1]*(predict(fit,t[right-1])-predict(fit,t[left])))
                raw_direction_drift=max(raw_direction_drift,float(drift))
                smoothed=median_filter(local,p['window']);slope=np.diff(smoothed)
                moving=abs(slope)>1e-6
                fraction=max(float(np.mean(slope[moving]>0)),float(np.mean(slope[moving]<0))) if moving.any() else 0.
                if fraction>=p['direction_monotonic_fraction']:direction_drift=max(direction_drift,float(drift))
        level_spread=max((max(z)-min(z) for z in levels if z),default=0.)
        tolerance=max(p['variation_floor_px'],p['variation_ratio']*median)
        if variation>tolerance:joint['reasons'].append('两侧边界不平行')
        if mad>max(p['residual_floor_px'],p['residual_ratio']*median):joint['reasons'].append('边界残差过大')
        if level_spread>tolerance:joint['reasons'].append('存在受支持的台阶、弯曲或局部厚度差异')
        if direction_drift>tolerance:joint['reasons'].append('局部铜面方向与联合参考线不一致')
        if representative<=0:joint['reasons'].append('边界法向顺序无效')
        joint.update(representative_px=representative,normal=normal.tolist(),offsets=offsets,
                     residual_mad_px=mad,predicted_variation_px=variation,local_level_spread_px=level_spread,
                     local_direction_drift_px=direction_drift,raw_local_direction_drift_px=raw_direction_drift)
        joint['normal_image']=to_image(normal,axis)
        if not joint['reasons']:
            joint['accepted']=True
            for offset in offsets:
                pts=[to_image([float(x),float((offset-normal[0]*x)/normal[1])],axis) for x in (tt[0],tt[-1])]
                joint['fit_lines'].append(pts[0]+pts[1])
    result['profile_model']=result['model']
    result['profile_representative_px']=result['representative_px']
    result.update(version=5,joint_fit=joint,gap_recovery=recovery,noise_exclusions=noise_evidence,original_validity=original_reasons,effective_mask=valid.tolist(),
                  excluded_mask=[s in excluded for s in reasons],
                  processed_boundaries=[[point if yes else None for point,yes in zip(edge,valid)]
                                        for edge in result['processed_boundaries']])
    result['quality'].update(accepted=result['representative_px'] is not None,joint_pair_coverage=coverage,
        eligible_pair_count=int(eligible.sum()),effective_pair_count=int(valid.sum()),
        no_metal_count=sum(s=='no_metal' for s in reasons),excluded_count=sum(s in excluded and s!='no_metal' for s in reasons),
        unknown_count=sum(s not in excluded and s!='valid' for s in reasons),
        filter_retained_fraction=noise_coverage if noise_evidence else None)
    # Raw values remain untouched, including endcap points, for audit and extrema.
    result['raw_boundaries']=[raw_a,raw_b]
    original_valid=np.isfinite(a)&np.isfinite(b)&(b>a)&np.array([s=='valid' for s in original_reasons],dtype=bool)
    values=(b-a)[original_valid]
    result['raw_axis_profile']=[[float(x),float(y)] for x,y in zip(t[original_valid],values)]
    result['axis_statistics']={'count':len(values),'min_px':float(values.min()),'max_px':float(values.max()),
                               'mean_px':float(values.mean())} if len(values) else {}
    from measurement_decision import geometry,attach_geometry
    return attach_geometry(result,geometry(result,p))


def material_envelope(score,lines,lo,hi,limits=None,percentile=95):
    """Use supported transverse material occupancy, not the longest bright grain, as a band prior."""
    cv,np=modules();a=lines[:,1];b=lines[:,3];span=max(float(np.median(b-a)),float(b.max()-a.min()))
    margin=max(12,int(span*.5));start=max(0,int(a.min())-margin);end=min(score.shape[0],int(b.max())+margin)
    if limits:start=max(start,int(math.ceil(limits[0])));end=min(end,int(math.floor(limits[1])))
    if end-start<3:return None
    center=float(np.median((a+b)/2));floor=math.ceil(limits[0]) if limits else 0;ceiling=math.floor(limits[1]) if limits else score.shape[0]
    for _ in range(8):
        profile=np.percentile(score[start:end,lo:hi],percentile,axis=1)
        profile=cv.GaussianBlur(profile.reshape(-1,1),(1,5),.8).ravel();candidates=[]
        for left,right in stretches(profile>.18):
            if candidates and left-candidates[-1][1]<=3:candidates[-1]=(candidates[-1][0],right)
            else:candidates.append((left,right))
        candidates=[(x+start,y+start) for x,y in candidates if y-x>=3]
        overlap=[(x,y) for x,y in candidates if x<=center<=y]
        if not overlap:return None
        upper,lower=max(overlap,key=lambda v:v[1]-v[0])
        if upper>start and lower<end:break
        next_start=max(floor,start-margin) if upper<=start else start
        next_end=min(ceiling,end+margin) if lower>=end else end
        if (next_start,next_end)==(start,end):return None
        start,end=next_start,next_end
    else:return None
    return {'upper_px':upper,'lower_px':lower,'height_px':lower-upper,'search_limits_px':[start,end],
            'source':'transverse_material_p'+str(percentile),'occupancy_threshold':.18,'merge_normal_gap_px':3}


def near_frame_contrast(image,mask,overlay,lines,axis):
    """Verify observed paired interfaces and their outside material, never synthesize image padding."""
    cv,np=modules();vertical=axis=='x';limit=mask.shape[0 if vertical else 1]
    aa=lines[:,1] if vertical else lines[:,0];bb=lines[:,3] if vertical else lines[:,2]
    width=float(np.median(bb-aa));distance=min(float(np.median(aa)),limit-float(np.median(bb)))
    evidence={'near_frame':distance<=max(32,width*.75),'complete':False,
              'source':'original_unclosed_material_and_lab_contrast','minimum_support_fraction':.6,
              'minimum_lab_distance':15.,'probe_depth_px':3,'near_distance_threshold_px':max(32,width*.75),'pairs':[]}
    if not evidence['near_frame']:return evidence
    lab=cv.cvtColor(image,cv.COLOR_BGR2LAB).astype(float)
    for line in lines:
        t=int(line[0] if vertical else line[1]);a,b=(line[1],line[3]) if vertical else (line[0],line[2])
        vec=mask[:,t] if vertical else mask[t,:];hidden=overlay[:,t] if vertical else overlay[t,:]
        colour=lab[:,t] if vertical else lab[t,:]
        run=next(((lo,hi) for lo,hi in stretches(vec>0) if lo<=(a+b)/2<hi),None)
        if not run:continue
        lo,hi=run
        if lo<=0 or hi>=limit or hi-lo<max(3,(b-a)*.6):continue
        contrasts=[]
        for inside,outside in ((np.arange(lo,min(hi,lo+3)),np.arange(max(0,lo-3),lo)),
                               (np.arange(max(lo,hi-3),hi),np.arange(hi,min(limit,hi+3)))):
            inside=inside[~hidden[inside]];outside=outside[(~hidden[outside])&(vec[outside]==0)]
            if not len(inside) or not len(outside):break
            contrasts.append(float(np.linalg.norm(np.median(colour[inside],axis=0)-np.median(colour[outside],axis=0))))
        if len(contrasts)==2 and min(contrasts)>=15:
            evidence['pairs'].append({'position_px':t,'upper_px':int(lo),'lower_px':int(hi),
                'outside_margin_px':[int(lo),int(limit-hi)],'lab_contrast':contrasts})
    evidence['support_fraction']=len(evidence['pairs'])/max(1,len(lines))
    evidence['complete']=evidence['support_fraction']>=.6
    return evidence


def prepare_contour_image(image,overlay,via=False):
    """Image-only evidence is shared by layers; layer-specific gates remain independent."""
    cv,np=modules();h,w=image.shape[:2]
    from slice_vision import copper_mask,copper_chroma,material_gate
    mask,_=copper_mask(image,close=False,via=via)
    b,g,r=cv.split(image.astype('float32'))
    gold=np.minimum(r-b,g-b);score=np.clip((gold-8)/35,0,1)*np.clip((r-110)/80,0,1)
    neutral=np.clip((np.minimum(r,g)-170)/55,0,1)*np.clip((b-140)/65,0,1)*((r-b>20)&(g-b>12))
    gate=material_gate(image,via)
    score=cv.GaussianBlur(np.maximum(score,neutral)*gate,(3,3),.6)
    chroma=copper_chroma(image)*gate
    dark_score=np.maximum(score,cv.GaussianBlur(chroma,(3,3),.6));dark_score[overlay]=0
    blue=(image[:,:,0]>120)&(image[:,:,0]>image[:,:,2].astype(float)*1.5)
    obscured=cv.dilate(blue.astype('uint8'),np.ones((5,5),np.uint8))>0
    _,_,boxes,_=cv.connectedComponentsWithStats(blue.astype('uint8'),8)
    for x,y,ww,hh,area in boxes[1:]:
        if area>=40 and area/(ww*hh)>=.35:
            obscured[max(0,y-2):min(h,y+hh+2),max(0,x-2):min(w,x+ww+2)]=True
    gap_obscured=cv.dilate(overlay.astype('uint8'),np.ones((5,5),np.uint8))>0
    gap_obscured|=obscured
    return dict(mask=mask,score=score,chroma=chroma,dark_score=dark_score,obscured=obscured,gap_obscured=gap_obscured)


def extract_contours(image,mask,overlay,seed,axis,config=None,roi=None,exclusions=None,prepared=None,defer_fit=False):
    """Use coarse colour runs only as seeds; refine each boundary by local colour/gradient evidence."""
    cv,np=modules();p=parameters(config);h,w=mask.shape
    from slice_vision import copper_mask
    prepared=prepare_contour_image(image,overlay,via=axis=='y') if prepared is None else prepared
    mask=prepared['mask'];score=prepared['score']
    lines=np.asarray(seed['lines']);vertical=axis=='x'
    tcoord=lines[:,0] if vertical else lines[:,1]
    edges_a=lines[:,1] if vertical else lines[:,0];edges_b=lines[:,3] if vertical else lines[:,2]
    thickness=float(np.median(edges_b-edges_a));lo=int(tcoord.min());hi=int(tcoord.max())+1
    if roi:
        lo,hi=(int(roi[0]),int(roi[2])) if vertical else (int(roi[1]),int(roi[3]))
    # Continuous colour contrast supplies edge gradients without treating every bright pixel as copper.
    canonical_lines=lines if vertical else lines[:,[1,0,3,2]]
    # Via seeds already omit layer junctions; their transverse evidence must do so too.
    def envelope_for(values,percentile=95):
        plane=values if vertical else values.T[:,tcoord.astype(int)]
        return material_envelope(plane,canonical_lines,lo if vertical else 0,hi if vertical else len(lines),seed.get('normal_limits'),percentile)
    envelope=envelope_for(score)
    def supported_envelope(candidate,material):
        if not vertical or not candidate:return 1.
        positions=tcoord[::max(1,len(tcoord)//60)]
        votes=[]
        for t in positions.astype(int):
            faces=[]
            for edge,sign in ((candidate['upper_px'],1),(candidate['lower_px'],-1)):
                supported=False
                for y in range(max(3,int(edge)-3),min(h-3,int(edge)+4)):
                    inside=material[y:y+3,t] if sign==1 else material[y-3:y,t]
                    outside=material[y-3:y,t] if sign==1 else material[y:y+3,t]
                    if inside.mean()>=.6 and outside.mean()<=.4:supported=True;break
                faces.append(supported)
            votes.append(all(faces))
        return float(np.mean(votes)) if votes else 0.
    envelope_support=supported_envelope(envelope,mask)
    if envelope_support<.6:envelope=None
    # If rare connected layers prevent closure, require majority support across the wall.
    if not vertical and envelope is None:envelope=envelope_for(score,40)
    frame_contrast=near_frame_contrast(image,mask,overlay,lines,axis)
    # Only a fragmented seed band needs dark-material recovery; do not broaden unrelated walls/layers.
    dark_score=prepared['dark_score'];chroma=prepared['chroma']
    dark_envelope=envelope_for(dark_score,95 if vertical else 40)
    if dark_envelope and 'dark_mask' not in prepared:prepared['dark_mask']=copper_mask(image,close=False,include_dark=True,via=axis=='y')[0]
    dark_support=supported_envelope(dark_envelope,prepared.get('dark_mask',mask))
    recover_dark=bool(dark_envelope and dark_support>=.6 and dark_envelope['height_px']>thickness*1.5 and not frame_contrast['complete'])
    if recover_dark:
        if 'dark_mask' not in prepared:prepared['dark_mask']=copper_mask(image,close=False,include_dark=True)[0]
        mask=prepared['dark_mask']
        score=dark_score;envelope=dark_envelope
    # A Via wall can drift laterally: a global envelope must not widen its local
    # junction gate. Only supported dark-fragment recovery replaces local seeds.
    use_envelope_prior=bool(envelope and (vertical or recover_dark))
    if use_envelope_prior:
        thickness=float(envelope['height_px'])
    obscured=prepared['obscured']
    sampling_mask=mask.copy();sampling_mask[obscured]=0
    gap_obscured=prepared['gap_obscured']
    gap_evidence=[]
    a=[];c=[];validity=[];ts=np.arange(lo,hi,dtype=float);outer_proposals=[]
    def excluded(t,aa,bb):
        for box in exclusions or []:
            if vertical and box[0]<=t<=box[2] and max(aa,box[1])<=min(bb,box[3]):return True
            if not vertical and box[1]<=t<=box[3] and max(aa,box[0])<=min(bb,box[2]):return True
        return False
    for t in ts.astype(int):
        closest=int(np.argmin(abs(tcoord-t)));pa=float(edges_a[closest]);pb=float(edges_b[closest]);middle=(pa+pb)/2
        if use_envelope_prior:pa=float(envelope['upper_px']);pb=float(envelope['lower_px']);middle=(pa+pb)/2
        margin=max(12,int(thickness*.35));start=max(0,int(min(edges_a.min(),pa))-margin);end=min(h if vertical else w,int(max(edges_b.max(),pb))+margin)
        if seed.get('normal_limits'):
            start=max(start,int(math.ceil(seed['normal_limits'][0])));end=min(end,int(math.floor(seed['normal_limits'][1])))
        vec=sampling_mask[start:end,t] if vertical else sampling_mask[t,start:end]
        candidates=[];raw_runs=[]
        for x,y in stretches(vec>0):
            x+=start;y+=start
            if raw_runs and x-raw_runs[-1][1]<=max(3,thickness*p['inner_gap_ratio']):raw_runs[-1]=(raw_runs[-1][0],y)
            else:raw_runs.append((x,y))
        for x,y in raw_runs:
            if y-x>=max(3,thickness*.15) and x<(pb if use_envelope_prior else max(edges_b)) and y>(pa if use_envelope_prior else min(edges_a)):
                candidates.append((x,y))
        if envelope and len(raw_runs)>1:
            tolerance=max(4,thickness*.25)
            upper=[run for run in raw_runs if abs(run[0]-pa)<=tolerance]
            lower=[run for run in raw_runs if abs(run[1]-pb)<=tolerance]
            if upper and lower:
                first=min(upper,key=lambda run:abs(run[0]-pa))[0];last=min(lower,key=lambda run:abs(run[1]-pb))[1]
                if last>first:
                    support=float(np.mean(vec[first-start:last-start]>0))
                    if support>=.45:
                        candidates.append((first,last))
                        outer_proposals.append({'position_px':int(t),'upper_px':first,'lower_px':last,
                            'foreground_fraction':support,'internal_missing_px':int(np.sum(vec[first-start:last-start]==0))})
        if not candidates:
            status='no_edge'
            ga=max(start,int(math.floor(pa)));gb=min(end,int(math.ceil(pb)))
            visible=~(gap_obscured[ga:gb,t] if vertical else gap_obscured[t,ga:gb])
            material=np.maximum(score[ga:gb,t],chroma[ga:gb,t]) if vertical else np.maximum(score[t,ga:gb],chroma[t,ga:gb])
            foreground=((sampling_mask[ga:gb,t] if vertical else sampling_mask[t,ga:gb])>0)&visible
            longest=max((b-a for a,b in stretches(foreground)),default=0)
            fraction=float(visible.mean()) if len(visible) else 0.
            q95=float(np.percentile(material[visible],95)) if visible.any() else None
            if fraction>=.6 and q95 is not None and q95<.15 and longest<3:
                status='no_metal'
                gap_evidence.append({'position_px':int(t),'visible_fraction':fraction,
                    'material_p95':q95,'longest_foreground_run_px':longest})
            if excluded(t,pa,pb):status='manual_exclusion'
            a.append(float('nan'));c.append(float('nan'));validity.append(status);continue
        x,y=min(candidates,key=lambda xy:abs((xy[0]+xy[1])/2-middle)+.2*abs(xy[1]-xy[0]-thickness))
        status='valid'
        if x==start or y==end or y-x>thickness*1.7:status='junction_or_clipped'
        def refine(edge,sign):
            z=score[:,t] if vertical else score[t,:]
            left=max(start+1,int(edge)-3);right=min(end-2,int(edge)+3)
            if right<left:return float(edge)
            gradient=(z[left+1:right+2]-z[left-1:right])/2*sign
            k=int(np.argmax(gradient))+left
            # Do not chase an unrelated texture edge when its colour contrast is weak.
            return float(k)+.5 if gradient.max()>.08 else float(edge)-.5
        aa=refine(x,1);bb=refine(y,-1)
        yy=int(np.clip(aa,0,h-1 if vertical else w-1));zz=int(np.clip(bb,0,h-1 if vertical else w-1))
        if (obscured[yy,t] or obscured[zz,t]) if vertical else (obscured[t,yy] or obscured[t,zz]):status='annotation'
        if bb<=aa:status='crossed'
        if excluded(t,aa,bb):status='manual_exclusion'
        a.append(aa);c.append(bb);validity.append(status)
    result={'_paired_contours':dict(positions=ts.tolist(),a=a,b=c,validity=validity)}
    result['edge_extraction']={'source':'unclosed_colour_mask_and_original_colour_gradient','short_internal_gap_px':max(3,thickness*p['inner_gap_ratio']),
                               'internal_gaps_policy':'outer_envelope_only_not_a_material_continuity_or_void_test',
                               'gradient_blur_kernel':3,'gradient_search_radius_px':3,'sampling_step_px':1}
    result['edge_extraction']['material_envelope']=envelope
    result['edge_extraction']['band_prior']='material_envelope' if use_envelope_prior else 'local_seed'
    result['edge_extraction']['gap_background_evidence']={'minimum_visible_fraction':.6,'material_p95_max':.15,
        'foreground_run_limit_px':3,'source':'observed_background_excluding_annotations',
        'opaque_blue_min_area_px':40,'opaque_blue_min_fill_fraction':.35,'positions':gap_evidence}
    result['edge_extraction']['near_frame_contrast']=frame_contrast
    result['edge_extraction']['chromatic_support']={'red_ratio_floor':.13,'green_ratio_floor':.12,
        'ratio_range':.22,'support_threshold':.3,'annotation_colours_excluded':True,
        'enabled':recover_dark,'trigger':'supported_envelope_height_over_seed_median','minimum_height_ratio':1.5}
    result['edge_extraction']['interface_support']={'normal_envelope':envelope_support,'dark_envelope':dark_support,'minimum':.6}
    result['edge_extraction']['paired_outer_faces']={'minimum_foreground_fraction':.45,'proposals':outer_proposals,
        'policy':'observed_outer_boundaries_not_solid_copper_or_void_free_claim'}
    if vertical:
        from material_faces import observed_faces
        result['independent_faces']=observed_faces(image,seed,axis,roi or [lo,0,hi,h],prepared)
    return result if defer_fit else fit_extracted(result,axis,p)


def fit_extracted(extracted,axis,config=None):
    paired=extracted['_paired_contours']
    result=analyze_pairs(paired['positions'],paired['a'],paired['b'],axis,config,paired['validity'])
    result['edge_extraction']=extracted['edge_extraction']
    faces=extracted.get('independent_faces')
    if faces:
        result['independent_faces']=faces
        if faces.get('upper'):
            from material_faces import paired_faces
            observed=paired_faces(faces,paired)
            if observed:
                alternative=analyze_pairs(observed['positions'],observed['a'],observed['b'],axis,config,observed['validity'])
                old_mad=result.get('joint_fit',{}).get('residual_mad_px',float('inf'))
                new_mad=alternative.get('joint_fit',{}).get('residual_mad_px',float('inf'))
                better_candidate=(result['representative_px'] is None and alternative['quality'].get('effective_pair_count',0)>=parameters(config)['min_points'] and new_mad<old_mad*.7)
                old_good=result.get('joint_fit',{}).get('accepted')
                new_value=alternative['representative_px'];old_value=result['representative_px']
                better_outer=(old_good and alternative.get('joint_fit',{}).get('accepted') and old_value and new_value
                    and .75<=new_value/old_value<=1.33 and new_mad<old_mad*.7
                    and alternative['quality'].get('joint_pair_coverage',0)>=result['quality'].get('joint_pair_coverage',0)*.85)
                if (not old_good and new_value is not None) or better_outer or better_candidate:
                    alternative['prior_boundary_candidate']={k:result[k] for k in ('raw_boundaries','validity','quality','joint_fit','axis_statistics','raw_axis_profile') if k in result}
                    alternative['edge_extraction']={**extracted['edge_extraction'],'selected_source':'independent_local_lab_faces'}
                    alternative['independent_faces']=faces
                    result=alternative
    return result


def apply_to_item(image,mask,overlay,item,scale,axis,config=None,roi=None,exclusions=None,prepared=None):
    result=extract_contours(image,mask,overlay,item,axis,config,roi,exclusions,prepared)
    return attach_result(item,result,scale)


def attach_result(item,result,scale):
    item['legacy_measurement']={k:item[k] for k in ('mean_px','min_px','max_px','geometry_um','lines')}
    item['contour_measurement']=result;item['geometry_px']=result['representative_px']
    if result.get('edge_extraction',{}).get('near_frame_contrast',{}).get('complete'):
        item['warnings']=[w for w in item['warnings'] if w!='边界触及ROI，可能为不完整层']
        item['warnings'].append('靠近图边：已在原图上下铜面外侧检出对比背景，不按距离判作拍摄截断')
    item['geometry_um']=result['representative_px']*scale if result['representative_px'] is not None and scale else None
    item['measured']=item['geometry_um']
    item['method']={'parallel':'geometry_parallel','variable':'geometry_profile','candidate':'candidate'}[result['model']]
    stats=result['statistics']
    if stats:
        for name in ('mean_px','min_px','max_px'):item[name]=stats[name]
        item['min_um']=stats['min_px']*scale if scale else None;item['max_um']=stats['max_px']*scale if scale else None
        item['lines']=[sample['line'] for sample in result['profile']]
    if result['axis_statistics']:
        for key in ('min_px','max_px'):item[key]=result['axis_statistics'][key]
        item['min_um']=item['min_px']*scale if scale else None;item['max_um']=item['max_px']*scale if scale else None
    if result['model']=='candidate':item['warnings'].append('轮廓质量未通过，仅保留候选，不输出可信几何代表厚度')
    elif result['model']=='variable':item['warnings'].append('非单一平行等厚层，采用分段法向变厚度均值')
    sampling=result.get('resampling',{})
    if sampling.get('published'):
        chosen=next(a for a in sampling['attempts'] if a['round']==sampling['selected_round'])
        item['warnings'].append(f"第{chosen['round']}轮重采样：有效区域代表厚度；原始扫描覆盖{chosen['original_scan_coverage']:.1%}，不代表排除区域")
    elif sampling:item['warnings'].append('三轮重采样未通过，保留首次候选；未以缩小区域绕过真实变化保护')
    if result['quality']['low_weight_count']:item['warnings'].append('短促可疑点仅降低拟合权重，原始厚度及极值仍保留')
    if result.get('joint_fit'):
        item['warnings'].extend(result['joint_fit']['reasons'])
        if result['quality']['no_metal_count']:item['warnings'].append('断口不采点；有效铜面在原图坐标系联合拟合，不生成缺口厚度')
        if any(r.get('excluded_points',0) for r in result.get('gap_recovery',[])):
            item['warnings'].append('已从确认断口向外搜索稳定铜面，跳过端面及过渡轮廓后恢复采样')
    elif result['quality']['accepted_segment_count']<result['quality']['segment_count']:
        item['warnings'].append(f"仅{result['quality']['accepted_segment_count']}/{result['quality']['segment_count']}个测量段通过质量检查；其余段及原始数据仍保留")
    from measurement_decision import for_item,describe
    item['decision']=for_item(item,{'um_per_pixel':scale})
    if item['decision']['status']!='accepted':item['warnings'].append(describe(item['decision']))
    return item
