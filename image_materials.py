"""Single-image dielectric faces, conservative surface-mask evidence and rule policy."""
import math
import copy
from slice_vision import stable, vision_modules, runs, copper_mask, read_image
from contour_metrology import analyze_pairs, attach_result, parameters

RETAKE='图片样品不合格，需重新拍摄'
DEFAULT_MASK_RULE={'minimum_um':0.,'maximum_um':50.,'replacement_um':25.,'version':1}
MATERIALS={'metal':'金属','dielectric':'介质','solder_mask':'阻焊'}


def layer_name(item):
    category=item.get('category');n=item.get('layer_number')
    if category=='solder_mask':return 'SolderMask-'+item.get('surface','Top')
    if category in ('metal','dielectric'):
        return ('Metal-' if category=='metal' else 'Dielectric-')+(str(n) if n else '未定位')
    return {'left_wall':'左孔壁','right_wall':'右孔壁','visible_diameter':'截面孔径','wall_unlocated':'孔壁-未定位'}.get(category,category or '')


def mask_rule(value=None):
    rule={**DEFAULT_MASK_RULE,**(value or {})}
    for key in ('minimum_um','maximum_um'):
        rule[key]=float(rule[key])
        if not math.isfinite(rule[key]):raise ValueError('阻焊范围必须为有限数值')
    if not 0<=rule['minimum_um']<rule['maximum_um']:raise ValueError('范围应满足0≤下限＜上限')
    rule['replacement_um']=25.
    return rule


def effective_mask(value,rule=None):
    rule=mask_rule(rule)
    if value is None:return None,False
    value=float(value)
    if not math.isfinite(value) or value<=0:return None,False
    abnormal=not rule['minimum_um']<value<=rule['maximum_um']
    return (25. if abnormal else value),abnormal


def mask_fallback_allowed(item,result=None):
    if result and 'layer_matching' in result:
        from layer_sequence import admission
        return admission(result)['statistics_allowed']
    return item.get('mask_fallback_allowed')


def mask_display(item,rule=None,result=None):
    value=item.get('raw_measured_um',item.get('geometry_um'))
    allowed=mask_fallback_allowed(item,result)
    if allowed is False:
        return value,False
    if value is None and allowed:
        return 25.,True
    return effective_mask(value,rule)


def placeholder(image,category,number,center,reason,surface=None,neighbors=()):
    identity=stable(image['image_id'],category,number,surface,neighbors)
    item=dict(item_id=identity,category=category,local_index=number or 0,layer_number=number,
                annotation_only=bool(image.get('annotation_only')),center=list(center),lines=[],mean_px=None,min_px=None,max_px=None,geometry_um=None,
                min_um=None,max_um=None,measured=None,method='candidate',partial=True,warnings=[reason],
                acquisition_eligible=False,acquisition_status=reason,surface=surface,
                adjacent_metal_ids=list(neighbors),source_image=image['file_name'],
                contour_measurement={} if image.get('annotation_only') else analyze_pairs([],[],[],'x'))
    if image.get('annotation_only'):item.pop('contour_measurement')
    return item


def facing_boundaries(image,item,mask,obscured,side):
    """One face can be usable even when the opposite face was cropped out."""
    _,np=vision_modules();h,w=mask.shape;x0,_,x1,_=image['roi']
    from contour_resampling import original_interfaces
    output={};blocked=set();existing=original_interfaces(item.get('contour_measurement',{}))
    faces=existing.get('independent_faces')
    if faces:
        for t,edge,state in zip(faces['positions'],faces[side],faces[side+'_validity']):
            if state=='valid':output[int(t)]=edge
            elif state=='annotation':blocked.add(int(t))
    edge_index=0 if side=='upper' else 1
    for point,state in zip((existing.get('raw_boundaries') or [[],[]])[edge_index],existing.get('validity',[])):
        if state=='valid' and point and point[1] is not None and 1<=point[1]<h-1:
            if existing.get('quality',{}).get('accepted') or int(point[0]) not in output:output[int(point[0])]=float(point[1])
        elif point and state in ('annotation','manual_exclusion','gap_margin','gap_endcap','gap_endcap_monotonic','edge_turn'):
            blocked.add(int(point[0]))
    seeds=item.get('localization_lines') or item.get('legacy_measurement',{}).get('lines') or item.get('lines',[])
    if not seeds:return output
    top=float(np.median([line[1] for line in seeds]));bottom=float(np.median([line[3] for line in seeds]))
    lo=max(0,int(top-max(6,(bottom-top)*.25)));hi=min(h,int(bottom+max(6,(bottom-top)*.25)))
    for x in range(x0,x1):
        if x in output or x in blocked:continue
        candidates=[(a+lo,b+lo) for a,b in runs(mask[lo:hi,x]) if b-a>=3 and a+lo<bottom and b+lo>top]
        if not candidates:continue
        a,b=min(candidates,key=lambda z:abs((z[0]+z[1]-top-bottom)/2))
        edge=a if side=='upper' else b
        if edge<=1 or edge>=h-1 or (side=='upper' and a==lo and lo>0) or (side=='lower' and b==hi and hi<h):continue
        # Require actual copper/background contrast outside this particular face.
        inside=mask[max(a,a if side=='upper' else b-3):min(b,a+3 if side=='upper' else b),x]
        outside=mask[max(0,a-2):a,x] if side=='upper' else mask[b:min(h,b+2),x]
        if not len(outside) or outside.mean()>.5 or not len(inside) or inside.mean()<.6:continue
        if obscured[max(0,edge-2):min(h,edge+2),x].any():continue
        output[x]=float(edge)-.5
    return output


def from_faces(image,category,number,upper,lower,reason_map=None,config=None,surface=None,neighbors=(),exclusions=()):
    _,np=vision_modules();x0,_,x1,_=image['roi'];ts=list(range(x0,x1));a=[];b=[];states=[]
    for x in ts:
        u=upper.get(x);v=lower.get(x);valid=u is not None and v is not None and v>u
        a.append(u if u is not None else np.nan);b.append(v if v is not None else np.nan)
        states.append('valid' if valid else (reason_map or {}).get(x,'unknown'))
        if valid and any(box[0]<=x<=box[2] and v>=box[1] and u<=box[3] for box in exclusions):states[-1]='manual_exclusion'
    valid=[i for i,s in enumerate(states) if s=='valid'];p=parameters(config)
    item=placeholder(image,category,number,[(x0+x1)/2,float(np.median([(a[i]+b[i])/2 for i in valid])) if valid else image['height']/2],
                     '边界识别不足',surface,neighbors)
    item['local_index']=number or 0
    # Eligibility precedes fitting: require two independently observed interior faces.
    if len(valid)<p['min_points']:return item
    item.update(acquisition_eligible=True,partial=False,warnings=[],acquisition_status='边界完整')
    result=analyze_pairs(ts,a,b,'x',config,states)
    result['edge_extraction']={'source':'observed_facing_material_boundaries','cross_image_measurement':False,
                               'source_metal_ids':list(neighbors)}
    attach_result(item,result,image['calibration'].get('um_per_pixel'))
    return item


def extend_annotations(result,image):
    from slice_text import assign_annotations
    metals=sorted((i for i in image['items'] if i['category']=='metal'),key=lambda i:i['center'][1])
    additions=[]
    for local,(above,below) in enumerate(zip(metals,metals[1:]),1):
        na=above.get('layer_number');nb=below.get('layer_number')
        number=na if na and nb==na+1 else None
        item=placeholder(image,'dielectric',number,[(above['center'][0]+below['center'][0])/2,(above['center'][1]+below['center'][1])/2],
                         '仅识别尺寸标注，未获得唯一归属',neighbors=(above['item_id'],below['item_id']))
        item.update(local_index=local,annotation_only=True,geometry_px=None)
        if above.get('material_extent') and below.get('material_extent') and not (na and nb and nb!=na+1):
            item['material_extent']=[above['material_extent'][1],below['material_extent'][0]]
            upper={line[0]:line[3] for line in above.get('localization_lines',[])}
            lower={line[0]:line[1] for line in below.get('localization_lines',[])}
            item['localization_lines']=[[x,upper[x],x,lower[x]] for x in sorted(upper.keys() & lower.keys()) if lower[x]>upper[x]]
        neighbors=[m.get('physical_layer_id',m['item_id']) for m in (above,below)]
        item['adjacent_metal_physical_ids']=neighbors
        item['physical_layer_id']=stable(result['pcb_code'],result['letter'],'dielectric',number,None) if number else stable(result['pcb_code'],result['letter'],'dielectric',*neighbors)
        item['display_name']=layer_name(item);additions.append(item)
    # Resolve copper and dielectric together so a dimension can never be reused.
    for item in metals:
        item.pop('annotation',None);item.pop('annotated_um',None)
        item.update(measured=None,method='excluded' if item.get('sequence_excluded') or item.get('frame_clipping',{}).get('excluded') else 'candidate')
    assign_annotations(metals+additions,image.get('annotations',[]),scale=image['calibration'].get('um_per_pixel'),extent_px=image['height'])
    for item in additions:item['raw_measured_um']=item.get('measured')
    image['items'].extend(additions)


def extend_group(result,paths):
    """Run only after global metal sequence is resolved. Never alter metal observations."""
    if result['kind']!='image_stack':return result
    cv,np=vision_modules();count=result['expected_layers'];paths={p.name:p for p in paths}
    for image in result['images']:
        if image.get('annotation_only'):
            extend_annotations(result,image);continue
        pixels=read_image(paths[image['file_name']]);mask,obscured=copper_mask(pixels,close=False,include_dark=True)
        # Exclude whole opaque OCR labels, including their white characters.
        blue=(pixels[:,:,0]>110)&(pixels[:,:,0]>pixels[:,:,2].astype(float)*1.5)
        n,labels,stats,_=cv.connectedComponentsWithStats(blue.astype('uint8'),8)
        for x,y,w,h,area in stats[1:]:
            if area>=30 and area/(w*h)>.3:obscured[y:y+h,x:x+w]=True
        from sampling_policy import image_guides
        config=image_guides(result.get('guides',{}),image['file_name'])['measurement_parameters']
        exclusions=result.get('guides',{}).get(image['file_name'],{}).get('exclusions',[])
        metals=sorted([i for i in image['items'] if i['category']=='metal'],key=lambda i:i['center'][1])
        faces={i['item_id']:{side:facing_boundaries(image,i,mask,obscured,side) for side in ('upper','lower')} for i in metals}
        additions=[]
        for local,(above,below) in enumerate(zip(metals,metals[1:]),1):
            na=above.get('layer_number');nb=below.get('layer_number')
            number=na if na and nb==na+1 else None
            if na and nb and nb!=na+1:
                additions.append(placeholder(image,'dielectric',None,[(above['center'][0]+below['center'][0])/2,(above['center'][1]+below['center'][1])/2],
                                            '层序不连续，不能关联介质',neighbors=(above['item_id'],below['item_id'])));continue
            reasons={}
            for metal in (above,below):
                from contour_resampling import original_interfaces
                contour=original_interfaces(metal.get('contour_measurement',{}))
                for point,state in zip((contour.get('raw_boundaries') or [[],[]])[0],contour.get('validity',[])):
                    if state in ('no_metal','manual_exclusion','gap_margin','gap_endcap','gap_endcap_monotonic','annotation','interior_edge_noise'):
                        reasons[int(point[0])]=state
            uf=dict(faces[above['item_id']]['lower']);lf=dict(faces[below['item_id']]['upper'])
            for x in reasons:uf.pop(x,None);lf.pop(x,None)
            item=from_faces(image,'dielectric',number,uf,lf,reasons,
                            config=config,neighbors=(above['item_id'],below['item_id']),exclusions=exclusions)
            item['local_index']=local;additions.append(item)
        # Half-visible dielectric observations are evidence, not thickness samples.
        if metals:
            for metal,direction in ((metals[0],-1),(metals[-1],1)):
                num=metal.get('layer_number');k=(num-1 if direction<0 else num) if num else None
                if k and 1<=k<count:
                    facing=faces[metal['item_id']]['upper' if direction<0 else 'lower'];supported=0;tested=0
                    for x,edge in list(facing.items())[::4]:
                        boundary=int(edge)
                        tail=mask[:max(0,boundary-3),x] if direction<0 else mask[min(image['height'],boundary+3):,x]
                        hidden=obscured[:max(0,boundary-3),x] if direction<0 else obscured[min(image['height'],boundary+3):,x]
                        if len(tail)<3 or hidden.mean()>.3:continue
                        tested+=1
                        if not any(b-a>=3 for a,b in runs(tail & ~hidden)):supported+=1
                    reason=RETAKE if tested>=10 and supported/tested>=.8 else '相邻铜面未识别或不在测量区域，需审查'
                    if 'layer_matching' in result and not result['layer_matching']['statistics_allowed']:
                        reason='层序未闭合，尚不能区分边界缺拍与识别不足；请先审查层号和候选区域'
                    additions.append(placeholder(image,'dielectric',k,[metal['center'][0],0 if direction<0 else image['height']-1],
                        reason,neighbors=(metal['item_id'],)))
        # Conservative green-mask evidence: position alone is not a material label.
        for metal in metals:
            num=metal.get('layer_number')
            if num not in (1,count):continue
            surface='Top' if num==1 else 'Bottom';side='upper' if num==1 else 'lower';direction=-1 if num==1 else 1
            inner=faces[metal['item_id']][side];outer={};known={}
            green=(pixels[:,:,1].astype(float)>pixels[:,:,2]*1.08)&(pixels[:,:,1].astype(float)>pixels[:,:,0]*1.1)
            for x,edge in inner.items():
                y=int(edge)+(0 if direction<0 else 1);ys=[]
                while 0<=y<image['height'] and green[y,x] and not obscured[y,x]:ys.append(y);y+=direction
                if len(ys)>=3 and 1<=y<image['height']-1:
                    outer[x]=float(y);known[x]='valid'
            upper,lower=(outer,inner) if direction<0 else (inner,outer)
            item=from_faces(image,'solder_mask',num,upper,lower,config=config,surface=surface,neighbors=(metal['item_id'],),exclusions=exclusions)
            if not item['acquisition_eligible']:item['warnings']=['未能区分阻焊与包埋树脂，或阻焊边界不完整'];item['acquisition_status']=item['warnings'][0]
            item['material_evidence']={'kind':'surface_green_chromatic_band','supported_columns':len(outer),
                                       'limitation':'非绿色阻焊、同色树脂及不足3像素的薄层不自动测量'}
            additions.append(item)
        for item in additions:
            num=item.get('layer_number')
            physical={m['item_id']:m.get('physical_layer_id',m['item_id']) for m in metals}
            neighbors=[physical[mid] for mid in item.get('adjacent_metal_ids',[]) if mid in physical]
            item['adjacent_metal_physical_ids']=neighbors
            item['physical_layer_id']=(stable(result['pcb_code'],result['letter'],item['category'],num,item.get('surface')) if num else
                stable(result['pcb_code'],result['letter'],item['category'],*neighbors) if len(neighbors)==2 else stable(image['image_id'],item['item_id']))
            item['display_name']=layer_name(item)
        from slice_text import assign_annotations
        for item in metals+additions:
            lines=item.get('localization_lines') or item.get('lines',[])
            if lines and 'material_extent' not in item:
                item['material_extent']=[float(np.median([line[1] for line in lines])),float(np.median([line[3] for line in lines]))]
        assign_annotations(metals+additions,image.get('annotations',[]),scale=image['calibration'].get('um_per_pixel'),extent_px=image['height'])
        for item in additions:item['raw_measured_um']=item.get('measured')
        image['items'].extend(additions)
    # All observations are retained. Only absence of any complete observation creates a retake row.
    by_key={}
    for image in result['images']:
        for item in image['items']:
            if item['category']=='metal':item['display_name']=layer_name(item)
            else:by_key.setdefault(item['physical_layer_id'],[]).append(item)
    for observations in by_key.values():
        if any(i.get('acquisition_eligible') for i in observations):continue
        if any(RETAKE in i['warnings'] for i in observations):
            for item in observations:item['group_status']=RETAKE
    # Always expose both surfaces, even when sequence or material evidence is incomplete.
    if 'layer_matching' in result:
        allowed=result['layer_matching']['statistics_allowed']
        for surface,index,number in (('Top',0,1),('Bottom',-1,count)):
            observations=[item for im in result['images'] for item in im['items']
                          if item['category']=='solder_mask' and item.get('surface')==surface]
            if not observations:
                image=result['images'][index]
                item=placeholder(image,'solder_mask',number,[image['width']/2,0 if surface=='Top' else image['height']-1],
                                 '未获得可信阻焊测量',surface)
                item['physical_layer_id']=stable(result['pcb_code'],result['letter'],'solder_mask',surface)
                image['items'].append(item);observations=[item]
            for item in observations:
                item['mask_fallback_allowed']=allowed
                item['raw_measured_um']=item.get('measured')
                if not allowed and item.get('measured') is None:item['group_status']='层序未闭合，暂不生成阻焊替代值'
    return result
