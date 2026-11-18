"""User-requested measurements. Coordinates always refer to the immutable original."""
import copy,math


def distance(points):
    if len(points)!=2 or math.dist(*points)<1:raise ValueError('请指定两个不同的点')
    return math.dist(*points)


def parallel(points):
    length=distance(points[:2]);a,b,p=points
    dx,dy=b[0]-a[0],b[1]-a[1]
    offset=((p[0]-a[0])*(-dy)+(p[1]-a[1])*dx)/length
    shift=(-dy/length*offset,dx/length*offset)
    return abs(offset),[a,b],[[a[0]+shift[0],a[1]+shift[1]],[b[0]+shift[0],b[1]+shift[1]]]


def automatic(path,image,kind,roi,category,exclusions,config=None,scale=None):
    from slice_vision import measure_image
    from image_materials import extend_group
    calibration=copy.deepcopy(image['calibration'])
    calibration['um_per_pixel']=scale
    info=dict(kind=kind,expected_layers=max([i.get('layer_number') or 0 for i in image['items']]+[2]))
    guides=dict(roi=roi,exclusions=exclusions,geometry_supplement=True,measurement_parameters=config or {})
    result=measure_image(path,info,guides,prepared={'calibration':calibration,'annotations':[]})
    result.update(image_id=image['image_id'],file_name=path.name,width=image['width'],height=image['height'])
    if kind=='image_stack':
        original=[i for i in image['items'] if i['category']=='metal']
        for item in result['items']:
            if original:
                near=min(original,key=lambda old:abs(old['center'][1]-item['center'][1]))
                if abs(near['center'][1]-item['center'][1])<max(30,item.get('mean_px') or 0):item['layer_number']=near.get('layer_number')
        extend_group(dict(kind=kind,pcb_code=image['image_id'],letter='user',expected_layers=info['expected_layers'],images=[result],guides={image['file_name']:guides}),[path])
    return [item for item in result['items'] if item['category']==category and roi[0]<=item['center'][0]<=roi[2] and roi[1]<=item['center'][1]<=roi[3]]


def save_measurement(model,image,payload,cid=None):
    """Replace one candidate atomically within the shared draft, not the business DB."""
    from measurement_structure import layer_fields
    target=payload['target'];category=payload['category']
    fields=layer_fields(target) if model.kind=='image_stack' else dict(layer=target,category=category,layer_number=None)
    if model.kind=='image_via':
        from image_materials import layer_name
        fields['layer']=payload.get('point_label') or layer_name({'category':category})
    if category!='solder_mask':fields['surface']=None
    else:fields['layer_number']=None
    if cid and any(model.state['records'][cid].get('locks',{}).values()):raise ValueError('请先明确解锁此候选，再替换测量')
    if not math.isfinite(payload['pixels']) or payload['pixels']<=0:raise ValueError('测量尺寸必须大于零')
    scale=payload.get('scale');value=payload['pixels']*scale if scale else payload['pixels']
    if scale is not None and (not math.isfinite(scale) or scale<=0):raise ValueError('校准比例无效')
    if cid is None:cid=model.add(image['image_id'])
    record=model.state['records'][cid];before=model.row(cid)
    record.setdefault('measurement_history',[]).append({k:copy.deepcopy(before.get(k)) for k in ('layer','values','unit','geometry_um','custom_measurement')})
    record['manual']=True;record.pop('unmatched',None);record.pop('neighbor_candidates',None)
    record['image_id']=image['image_id']
    details=copy.deepcopy(payload)
    record['changes'].update(fields,measured=value,unit='um' if scale else 'px',geometry_um=payload.get('geometry_um'),
        custom_measurement=details,image_id=image['image_id'],sheet=image['file_name'],
        method={'auto':'用户区域自动测量','points':'用户两点自测','parallel':'用户平行线自测'}[payload['mode']],
        remark='用户自测；保留原图坐标；'+payload.get('point_label',''),acquisition_eligible=True,replacement_applied=False,
        observations=[dict(image_id=image['image_id'],item_id=cid,center=[(payload['roi'][0]+payload['roi'][2])/2,(payload['roi'][1]+payload['roi'][3])/2],category=category)])
    record['manual_value']=True;record['manual_geometry']=payload.get('geometry_um') is not None
    record['locks'].update({key:True for key in ('measured','unit','geometry_um','layer','category')})
    record['base']=copy.deepcopy(model.row(cid))
    model.changed();return cid


def draw_evidence(canvas,row,zoom,flags):
    """Draw low-priority curves first, then lines, then the topmost label."""
    import measurement_ui as views
    from contour_review import draw_polyline
    g=views.G;custom=row.get('custom_measurement');obs=None
    if not custom:
        obs=next((o for o in row.get('observations',[]) if o.get('image_id')==row.get('image_id') and o.get('item_id')==row.get('image_item_id')),None)
        obs=obs or next(iter(row.get('observations',[])),{})
    evidence=(custom or {}).get('evidence') or obs or {}
    if not custom and row.get('manual_line'):
        line=row['manual_line'];custom={'lines':[line]};evidence={'center':[(line[0]+line[2])/2,(line[1]+line[3])/2]}
    contour=evidence.get('contour_measurement',{})
    if flags['contours']:
        for edge in contour.get('raw_boundaries',[]):draw_polyline(canvas,edge,zoom,g.MUTED_TEXT,1)
    if flags['lines']:
        lines=(custom or {}).get('lines',[])
        fit=contour.get('joint_fit',{})
        if fit.get('accepted') or contour.get('model')=='parallel':lines=lines+fit.get('fit_lines',[])
        for segment in contour.get('segments',[]):
            if segment.get('accepted'):lines=lines+segment.get('fit_lines',[])
        for line in lines:
            flat=[v for p in line for v in p] if isinstance(line[0],(list,tuple)) else line
            canvas.create_line(*(v*zoom for v in flat),fill=g.CURVE,width=3)
        annotation=evidence.get('annotation') or {}
        line=annotation.get('dimension_line')
        if line:canvas.create_line(*(v*zoom for v in line),fill=g.CURVE,width=3)
    if flags['labels']:
        roi=(custom or {}).get('roi');center=((roi[0]+roi[2])/2,roi[1]) if roi else evidence.get('center',[20,20])
        annotation=evidence.get('annotation') or {};box=annotation.get('bbox')
        if box:
            x,y,w,h=box;canvas.create_rectangle(x*zoom,y*zoom,(x+w)*zoom,(y+h)*zoom,outline=g.SELECT_OUTLINE,width=3)
        label=canvas.create_text(center[0]*zoom,center[1]*zoom,text=row.get('layer',''),anchor='sw',fill=g.SELECT_OUTLINE)
        back=canvas.create_rectangle(*canvas.bbox(label),fill=g.GLASS_BG,outline=g.SELECT_OUTLINE,width=2);canvas.tag_lower(back,label)
