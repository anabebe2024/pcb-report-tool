"""At most two additional LS sampling passes; never shrink the coverage denominator."""
from contour_metrology import analyze_pairs,extract_contours,parameters,prepare_contour_image,stretches,modules


def refine(image,seed,base,mask,overlay,config=None,prepared=None,exclusions=()):
    _,np=modules();p=parameters(config);raw=base['raw_boundaries']
    t=np.array([point[0] for point in raw[0]],float);n=len(t)
    scan=np.ones(n,bool)
    seeds=seed.get('localization_lines') or seed.get('legacy_measurement',{}).get('lines') or seed.get('lines',[])
    if seeds:
        start=min(line[0] for line in seeds);end=max(line[0] for line in seeds)
        scan=(t>=start)&(t<=end)
    denominator=max(1,int(scan.sum()))
    from sampling_policy import final_fraction
    from measurement_decision import geometry,attach_geometry
    minimum=max(40,p['min_points']);coverage=max(.6,p['min_coverage']);last_coverage=final_fraction(p.get('third_round_fraction',.2))
    whole_shape=base.get('decision',{}).get('structural_evidence',False)
    first_fraction=float((np.asarray(base.get('effective_mask',[]),bool)&scan).sum()/denominator)
    def attempt(number,result,keep,regions):
        effective=np.asarray(result.get('effective_mask',[]),bool)&scan
        fraction=float(effective.sum()/denominator)
        threshold=last_coverage if number==3 else coverage
        decision=geometry(result,{**p,'retained_scan_min':threshold},minimum,fraction,threshold,
                          whole_shape=number>1 and whole_shape and fraction<first_fraction*.95)
        decision['sampling_round']=number
        result=attach_geometry({**result,'quality':dict(result['quality'])},decision)
        return dict(round=number,accepted=decision['status']=='accepted',original_scan_coverage=fraction,regions=regions,
                    minimum_scan_fraction=threshold,selected_points=int(keep.sum()),supported_variation_requires_review=any(r['code']=='shape_subset' for r in decision['reasons']),result=result)
    attempts=[attempt(1,base,np.ones(n,bool),[[float(t[0]),float(t[-1])]] if n else [])]
    if attempts[0]['accepted']:return attempts[0]['result']
    uncertain_partial=seed.get('partial') and 'excluded' not in seed.get('frame_clipping',{})
    if not n or not seed.get('acquisition_eligible',True) or seed.get('frame_clipping',{}).get('excluded') or uncertain_partial:
        return attempts[0]['result']
    a=np.array([point[1] for point in raw[0]],float);b=np.array([point[1] for point in raw[1]],float)
    states=base['validity']
    allowed=np.isfinite(a)&np.isfinite(b)&(b>a)&np.array([s=='valid' for s in states],bool)
    prepared=prepared if prepared is not None else prepare_contour_image(image,overlay)
    original=dict(seed);original.update(seed.get('legacy_measurement',{}))
    original['lines']=seed.get('localization_lines') or original.get('lines',[])
    indices={int(x):i for i,x in enumerate(t)}
    for number,span,guard in [(2,40,3),(3,40,9)]:
        keep=np.zeros(n,bool);regions=[]
        support=allowed.copy()
        # A retry ROI may contain rejected noise, but those locations are never
        # measurements. Physical gaps, unknown faces and annotations stay split.
        for left,right in stretches(~support):
            if left and right<n and right-left<=p['window']+2*p['gap_guard_px'] and all(s=='interior_edge_noise' for s in states[left:right]):
                support[left:right]=True
        for left,right in stretches(support):
            left+=guard;right-=guard
            if right-left<max(span,minimum):continue
            keep[left:right]=True;regions.append((left,right))
        aa=np.full(n,np.nan);bb=np.full(n,np.nan);states=['resampling_excluded']*n
        round_config={**p,'retained_scan_min':last_coverage if number==3 else coverage}
        for left,right in regions:
            lo=int(t[left]);hi=int(t[right-1])+1
            local={**original,'lines':[line for line in original['lines'] if lo<=line[0]<hi]}
            if len(local['lines'])<2:continue
            result=extract_contours(image,mask,overlay,local,'x',round_config,[lo,0,hi,image.shape[0]],exclusions,prepared)
            for upper,lower,state in zip(*result['raw_boundaries'],result['validity']):
                i=indices.get(int(upper[0]))
                if i is not None and keep[i]:aa[i]=upper[1];bb[i]=lower[1];states[i]=state
        result=analyze_pairs(t,aa,bb,config=round_config,validity=states)
        attempts.append(attempt(number,result,keep,[[float(t[l]),float(t[r-1])] for l,r in regions]))
        if attempts[-1]['accepted']:break
        allowed=keep&np.array(result['effective_mask'],bool)
    chosen=next((a for a in attempts[1:] if a['accepted']),None)
    candidates=[a for a in attempts if a['result']['decision'].get('recommended_value') is not None]
    best=chosen or max(candidates,key=lambda a:(a['result'].get('joint_fit',{}).get('accepted',False),a['result']['decision'].get('pair_count',0),a['round']),default=attempts[0])
    result=dict(best['result'])
    result['resampling']={'version':3,'maximum_rounds':3,'third_round_fraction':last_coverage,'selected_round':best['round'],
                          'published':bool(chosen),'original_scan_points':denominator,
                          'original_scan_range':[float(t[scan][0]),float(t[scan][-1])] if scan.any() else [],'attempts':attempts}
    if chosen:
        result['edge_extraction']={**base.get('edge_extraction',{}),'selected_source':'bounded_roi_resampling'}
    return result


def original_interfaces(contour):
    """Adjacent dielectric eligibility is independent of a metal's reduced measurement ROI."""
    attempts=contour.get('resampling',{}).get('attempts',[])
    return attempts[0]['result'] if attempts else contour


def review_item(item,round_number):
    result=item.get('contour_measurement',{});attempts=result.get('resampling',{}).get('attempts',[])
    if not attempts:return item
    chosen=next((a for a in attempts if a['round']==round_number),None)
    if not chosen:return item
    view=dict(item);view['contour_measurement']={**chosen['result'],'resampling':result['resampling']}
    view['review_sampling_round']=round_number
    return view
