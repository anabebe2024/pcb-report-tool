"""One publication policy; numeric evidence and user confirmation stay separate."""
import math
from copy import deepcopy
from statistics import median

VERSION=1
LEGACY_STATUS={'candidate':'candidate','仅候选':'candidate','pixels_only':'candidate','仅像素':'candidate',
               'excluded':'excluded','拍摄不全，已排除':'excluded'}
MESSAGES={
    'few_pairs':'有效成对边界点数不足','pair_coverage':'有效边界覆盖率不足',
    'scan_coverage':'首次扫描保留比例不足','normal_coverage':'法向测量覆盖率不足',
    'nonparallel':'不适用平行模型','residual':'边界拟合残差过大',
    'supported_shape':'存在持续台阶、弯曲或厚度变化','level_difference':'局部厚度差异尚未排除轮廓干扰','direction':'局部方向与参考线不一致',
    'boundary_order':'上下边界顺序或距离无效','no_estimate':'没有可靠配对边界可计算推荐值',
    'partial':'采样边界不完整','shape_subset':'局部区域不能代替已经观测到的整体厚度变化',
    'calibration':'仅有像素尺寸，尚未建立可靠校准','annotation':'尺寸标注未能可靠读取或归属',
    'legacy_candidate':'旧结果仅作推荐，重新识别后按新规则评定',
    'sequence_excluded':'该区域已从层序候选中排除',
}


def positive(value):
    return bool(isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>0)


def reason(code,scope='round',observed=None,limit=None):
    return dict(code=code,scope=scope,observed=observed,limit=limit)


def describe(decision):
    return '；'.join(MESSAGES.get(r['code'],r['code']) for r in decision.get('reasons',[]))


def geometry(result,config,minimum=None,scan_fraction=None,scan_required=None,whole_shape=None):
    """Evaluate this attempt; a failed earlier parallel fit is never an inherited veto."""
    q=result.get('quality',{});joint=result.get('joint_fit',{})
    minimum=config['min_points'] if minimum is None else minimum
    pairs=q.get('effective_pair_count',sum(result.get('effective_mask',[])))
    samples=[s for s in result.get('profile',[]) if positive(s.get('thickness_px')) and positive(s.get('weight',1))]
    estimate=joint.get('representative_px')
    invalid_order=estimate is not None and not positive(estimate)
    if not positive(estimate):estimate=median([s['thickness_px'] for s in samples]) if samples else None
    thickness=estimate or 0.
    variation_limit=max(config['variation_floor_px'],config['variation_ratio']*thickness)
    residual_limit=max(config['residual_floor_px'],config['residual_ratio']*thickness)
    pair_coverage=q.get('joint_pair_coverage',q.get('valid_pair_fraction',0))
    normal_coverage=q.get('valid_normal_fraction',0)
    reasons=[]
    if invalid_order:reasons.append(reason('boundary_order'))
    if pairs<minimum:reasons.append(reason('few_pairs',observed=pairs,limit=minimum))
    if pair_coverage<config['min_coverage']:reasons.append(reason('pair_coverage',observed=pair_coverage,limit=config['min_coverage']))
    if scan_fraction is not None and scan_fraction<scan_required:reasons.append(reason('scan_coverage',observed=scan_fraction,limit=scan_required))
    retained=q.get('filter_retained_fraction')
    if retained is not None and retained<config.get('retained_scan_min',config['min_coverage']):
        reasons.append(reason('scan_coverage',observed=retained,limit=config.get('retained_scan_min',config['min_coverage'])))
    if not positive(estimate):reasons.append(reason('no_estimate','observation'))
    variation=joint.get('predicted_variation_px',float('inf'))
    residual=joint.get('residual_mad_px',float('inf'))
    levels=joint.get('local_level_spread_px',0.)
    drift=joint.get('local_direction_drift_px',0.)
    level_change=levels>variation_limit
    structural=level_change and not result.get('noise_exclusions')
    # A smooth wedge is real variation when its actual profiles are supported;
    # nonparallel reference fits alone are not evidence of a real structural step.
    trend=0.
    for segment in {s.get('segment',0) for s in samples}:
        values=[s['thickness_px'] for s in samples if s.get('segment',0)==segment]
        if len(values)<minimum:continue
        smoothed=[median(values[max(0,i-4):i+5]) for i in range(len(values))]
        changes=[b-a for a,b in zip(smoothed,smoothed[1:]) if abs(b-a)>1e-6]
        fraction=max(sum(v>0 for v in changes),sum(v<0 for v in changes))/max(1,len(changes))
        if abs(smoothed[-1]-smoothed[0])>variation_limit:trend=max(trend,fraction)
    smooth_variable=(variation>variation_limit and result.get('profile_model')=='variable' and
                     normal_coverage>=config['min_coverage'] and trend>=config['direction_monotonic_fraction'])
    shape=bool(structural or smooth_variable)
    model_reasons=[]
    if variation>variation_limit:model_reasons.append(reason('nonparallel','model',variation,variation_limit))
    if residual>residual_limit:model_reasons.append(reason('residual','model',residual,residual_limit))
    if level_change:model_reasons.append(reason('supported_shape' if structural else 'level_difference','model',levels,variation_limit))
    if drift>variation_limit:model_reasons.append(reason('direction','model',drift,variation_limit))
    parallel=not model_reasons and positive(joint.get('representative_px'))
    if not parallel and normal_coverage<config['min_coverage']:
        reasons.append(reason('normal_coverage',observed=normal_coverage,limit=config['min_coverage']))
    profile_ok=(len(samples)>=minimum and q.get('accepted_segment_coverage',0)>=config['min_coverage']
                and normal_coverage>=config['min_coverage'])
    # Local normals can describe smooth bending or actual varying thickness,
    # but disconnected shifted faces cannot become a fictitious parallel band.
    values=sorted(s['thickness_px'] for s in samples)
    profile_spread=values[int((len(values)-1)*.95)]-values[int((len(values)-1)*.05)] if values else float('inf')
    variable=profile_ok and (shape or (result.get('profile_model')=='variable' and profile_spread<=2*variation_limit) or
                            (not structural and variation<=variation_limit and residual<=residual_limit and drift>variation_limit))
    if whole_shape and not shape:
        reasons.append(reason('shape_subset','observation'))
    if parallel:
        model='parallel';value=joint['representative_px']
    elif variable:
        total=sum(s.get('weight',1) for s in samples)
        value=result.get('profile_representative_px')
        if not positive(value):value=sum(s['thickness_px']*s.get('weight',1) for s in samples)/total
        model='variable'
    else:
        model='candidate';value=None;reasons.extend(model_reasons)
    accepted=not reasons and positive(value)
    recommended=value if positive(value) else estimate
    if invalid_order:recommended=None
    return dict(version=VERSION,status='accepted' if accepted else 'candidate' if positive(recommended) else 'unavailable',
                value=value if accepted else None,recommended_value=recommended,unit='px',model=model,
                reasons=reasons,model_reasons=model_reasons,structural_evidence=shape,
                pair_count=pairs,scan_fraction=scan_fraction,profile_monotonic_fraction=trend)


def attach_geometry(result,decision):
    result['decision']=decision
    result['representative_px']=decision['value']
    result['model']=decision['model'] if decision['status']=='accepted' else 'candidate'
    result['quality']['accepted']=decision['status']=='accepted'
    return result


def for_item(item,calibration=None):
    """Translate an observation's decision without overwriting geometry or annotations."""
    scale=(calibration or {}).get('um_per_pixel')
    hard_excluded=item.get('sequence_excluded') or item.get('frame_clipping',{}).get('excluded')
    result=item.get('contour_measurement',{})
    d=dict(result.get('decision',{}))
    if hard_excluded or item.get('method')=='excluded':
        return dict(version=VERSION,status='excluded',value=None,recommended_value=None,
                    unit='um' if positive(scale) else 'px',model='candidate',reasons=[reason('sequence_excluded','group') if item.get('sequence_excluded') else reason('partial','observation')])
    if item.get('method')=='annotation' and positive(item.get('measured')):
        return dict(version=VERSION,status='accepted',value=item['measured'],recommended_value=item['measured'],unit='um',model='annotation',reasons=[])
    if d:
        if positive(scale):
            d={**d,'unit':'um','value':d['value']*scale if positive(d.get('value')) else None,
               'recommended_value':d['recommended_value']*scale if positive(d.get('recommended_value')) else None}
        elif d['status']=='accepted':
            d={**d,'status':'candidate','value':None,'reasons':d['reasons']+[reason('calibration','unit')]}
        return d
    label=item.get('annotation',{})
    if label.get('owner_item_id')==item.get('item_id') and positive(label.get('annotated_um')) and label.get('validation_code') in ('low_confidence','scale_mismatch'):
        from measurement_units import normalize
        if normalize(label.get('raw_unit')):
            return dict(version=VERSION,status='candidate',value=None,recommended_value=label['annotated_um'],unit='um',
                        model='annotation',reasons=[reason('annotation','observation')])
    # Legacy observations remain usable without an automatic recomputation.
    if positive(item.get('measured')) and item.get('method') not in ('candidate','excluded','仅候选'):
        return dict(version=VERSION,status='accepted',value=item['measured'],recommended_value=item['measured'],unit='um',model=item.get('method','geometry'),reasons=[])
    if result and item.get('method') in ('candidate','仅候选'):
        attempts=result.get('resampling',{}).get('attempts',[])
        options=[a['result'] for a in attempts]+[result]
        options=[r for r in options if positive(r.get('joint_fit',{}).get('representative_px'))]
        if options:
            best=max(enumerate(options),key=lambda pair:(bool(pair[1].get('joint_fit',{}).get('accepted')),pair[0]))[1]
            value=best['joint_fit']['representative_px']
            return dict(version=VERSION,status='candidate',value=None,recommended_value=value*scale if positive(scale) else value,
                        unit='um' if positive(scale) else 'px',model='candidate',reasons=[reason('legacy_candidate','observation')])
    return dict(version=VERSION,status='unavailable',value=None,recommended_value=None,unit='um' if positive(scale) or item.get('fixed_slot') else 'px',model='candidate',
                reasons=[reason('annotation' if item.get('annotation_only') else 'no_estimate','observation')])


def recommendation(item,calibration=None):
    d=item.get('decision') or for_item(item,calibration)
    return d.get('recommended_value'),d.get('unit',item.get('unit',''))


def manual_entry(entry):
    if not entry:return False
    try:value=float(entry.get('value'))
    except (TypeError,ValueError,OverflowError):return False
    return math.isfinite(value) and value>=0


def confirmation_entry(previous,value,unit,decision,source,accept=False):
    from datetime import datetime
    return {**previous,'value':value,'locked':True,'source_unit':unit,
            'confirmation_type':'candidate_accept' if accept else 'manual_edit',
            'confirmed_at':datetime.now().isoformat(timespec='seconds'),
            'candidate_snapshot':deepcopy(decision),**source}


def pending(item,entry=None):
    state=item.get('decision',{}).get('status',LEGACY_STATUS.get(item.get('method'),'accepted'))
    return not item.get('manual') and not manual_entry(entry) and state in ('candidate','unavailable','excluded')
