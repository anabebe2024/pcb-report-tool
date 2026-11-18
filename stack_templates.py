"""Group-level annotation routing; fixed physical slots never depend on colour fragments."""
import copy,hashlib,math,re
from pathlib import Path
from slice_text import dimension_evidence,annotation_usable


def dimensions(labels):
    found=[];uncertain=[]
    for original in labels:
        box=original.get('bbox',[0,0,0,0]);text=original.get('text','')
        if original.get('label_index') or re.search(r'FOV|比例尺|总厚|total|overall|solder|阻焊',text,re.I):continue
        caption=re.search(r'长度|厚度|length|thickness|\bPL\d+\b',text,re.I)
        evidence=original.get('annotated_um') is not None or bool(caption and dimension_evidence(original))
        shape=box[3]>max(60,box[2]*3)
        if not evidence and not shape:
            if caption:uncertain.append(copy.deepcopy(original))
            continue
        label=copy.deepcopy(original)
        if any(abs(box[0]-p['bbox'][0])<=3 and abs(box[1]-p['bbox'][1])<=3 and abs(box[2]-p['bbox'][2])<=3 and abs(box[3]-p['bbox'][3])<=3 for p in found):continue
        found.append(label)
    return sorted(found,key=lambda a:(a['bbox'][1]+a['bbox'][3]/2,a['bbox'][0]+a['bbox'][2]/2)),uncertain


def classify(count,images):
    if not isinstance(count,int) or count<2:raise ValueError('LXX金属层数无效，须至少2层')
    total=sum(len(i['dimensions']) for i in images)
    if any(i.get('uncertain_dimensions') for i in images):raise ValueError('存在疑似厚度标注，但数量无法确定；请检查标注清晰度')
    if not total:return 'geometry'
    if total==2*count-1:return 'all_materials'
    if total==count:return 'metal_only'
    raise ValueError(f'厚度标注数量不合格：L{count}应有{count}个金属标注或{2*count-1}个全材料标注，实际检测{total}个')


def preflight(paths,guides=None):
    from slice_vision import parse_name,read_image,annotations,calibration
    from sampling_policy import image_guides
    paths=sorted(map(Path,paths),key=lambda p:parse_name(p)['sequence']);info=parse_name(paths[0]);images=[];known_markers=set()
    for path in paths:
        current=parse_name(path)
        if any(current[k]!=info[k] for k in ('pcb_code','kind','letter','expected_layers')):raise ValueError('同组文件名的工程、类别、组别或LXX不一致')
        pixels=read_image(path);h,w=pixels.shape[:2];labels=annotations(pixels);dims,uncertain=dimensions(labels)
        ignored=[];remaining=[]
        for label in uncertain:
            marker=re.search(r'\bPL\s*(\d+)\s*[-–]\s*(\d+)',label.get('text',''),re.I)
            x,y,bw,bh=label['bbox']
            if marker and marker.groups() in known_markers and (y<=1 or y+bh>=h-1):
                ignored.append(dict(label=copy.deepcopy(label),reason='照片边缘残片，与前图完整尺寸标识相同，不作为新标注计数'))
            else:remaining.append(label)
        uncertain=remaining
        for label in dims:
            marker=re.search(r'\bPL\s*(\d+)\s*[-–]\s*(\d+)',label.get('text',''),re.I)
            if marker and label.get('annotated_um') is not None:known_markers.add(marker.groups())
        images.append(dict(file_name=path.name,image_id=hashlib.sha256(path.read_bytes()).hexdigest(),width=w,height=h,
            roi=[0,0,w,h],calibration=calibration(pixels,image_guides(guides or {},path.name).get('calibration')),
            annotations=labels,dimensions=dims,uncertain_dimensions=uncertain,ignored_annotation_fragments=ignored,items=[],warnings=[]))
    return dict(mode=classify(info['expected_layers'],images),images=images,count=info['expected_layers'])


def annotated_group(info,check,guides,paths):
    from slice_vision import stable,ENGINE_VERSION,read_image,copper_mask
    from image_materials import placeholder,from_faces,facing_boundaries
    result={**info,'engine_version':ENGINE_VERSION,'guides':guides,'images':copy.deepcopy(check['images']),
            'registrations':[],'physical_layers_found':check['count'],'warnings':[],
            'template_preflight':dict(version=1,mode=check['mode'],count=sum(len(i['dimensions']) for i in check['images']))}
    count=check['count'];conflicts=[];owners=[]
    all_tags=check['mode']=='all_materials' or any(count<a['label_index']<=2*count-1 for im in check['images'] for a in im['annotations'] if isinstance(a.get('label_index'),int))
    for image in result['images']:
        image.update(annotation_only=True,registration_component=0,to_component_image=[[1,0,0],[0,1,0],[0,0,1]],to_first_image=None)
        for label in image['dimensions']:owners.append((image,label))
    categories=[('metal',n) for n in range(1,count+1)] if check['mode']=='metal_only' else [(category,n) for n in range(1,count+1) for category in ('metal','dielectric') if category=='metal' or n<count]
    for (category,n),(image,label) in zip(categories,owners):
        x,y,w,h=label['bbox'];center=[x+w/2,y+h/2]
        item=placeholder(image,category,n,center,'尺寸标注读取失败，待人工补录')
        item.update(item_id=stable('slot',category,n),physical_layer_id=stable(info['pcb_code'],info['letter'],category,n),fixed_slot=True,
                    partial=False,annotation_only=True,annotation=label,annotation_status='尺寸标注读取失败，待人工补录',layer_source='fixed_template')
        line=label.get('dimension_line');valid_line=line and len(line)==4 and all(isinstance(v,(int,float)) and math.isfinite(v) for v in line)
        valid_line=valid_line and abs(line[3]-line[1])>0 and abs(line[2]-line[0])<=max(3,abs(line[3]-line[1])*.1)
        if valid_line:
            lo,hi=sorted((line[1],line[3]));item['material_extent']=[lo,hi]
            item['localization_width']=hi-lo
            item['localization_lines']=[[px,lo,px,hi] for px in range(0,image['width'],max(1,image['width']//100))]
        else:item['localization_lines']=[]
        tags=[a['label_index'] for a in image['annotations'] if isinstance(a.get('label_index'),int) and 1<=a['label_index']<=2*count-1 and a.get('confidence',0)>=60 and abs((a['bbox'][1]+a['bbox'][3]/2)-center[1])<=max(3,(hi-lo)/2 if valid_line else 3)]
        expected=(2*n-1 if category=='metal' else 2*n) if all_tags else n
        if any(t!=expected for t in tags):
            conflicts.append(f'{image["file_name"]}：标注顺序与材料编号冲突')
            item['annotation_status']='标注顺序与材料编号冲突，请人工纠正'
        elif annotation_usable(label,image['calibration'].get('um_per_pixel'),image['height']):
            item.update(measured=label['annotated_um'],method='annotation',acquisition_eligible=True,warnings=[],annotation_status='固定层序标注直读，未执行几何测厚')
            label.update(assignment_status='accepted',owner_item_id=item['item_id'])
        else:
            item['warnings']=[label.get('validation_reason','尺寸数值或单位无法读取')]
            item['annotation_status']='尺寸标注读取失败：'+item['warnings'][0]
        item['acquisition_status']=item['annotation_status']
        image['items'].append(item)
    path_map={p.name:p for p in paths};material_cache={}
    def material(image):
        name=image['file_name']
        if name not in material_cache:
            pixels=read_image(path_map[name]);material_cache[name]=copper_mask(pixels,close=False,include_dark=True)
        return material_cache[name]
    for image in result['images']:
        request=guides.get(image['file_name'],{})
        requested=request.get('geometry_materials',[])
        for item in list(image['items']):
            name=('Metal-' if item['category']=='metal' else 'Dielectric-')+str(item['layer_number'])
            if not request.get('geometry_supplement') and name not in requested:continue
            if not item.get('localization_lines'):continue
            mask,obscured=material(image)
            upper=facing_boundaries(image,item,mask,obscured,'upper');lower=facing_boundaries(image,item,mask,obscured,'lower')
            from sampling_policy import image_guides
            measured=from_faces(image,item['category'],item['layer_number'],upper,lower,config=image_guides(guides,image['file_name'])['measurement_parameters'])
            for field in ('geometry_um','geometry_px','contour_measurement','min_um','max_um','mean_px'):item[field]=measured.get(field)
            item['manual_geometry_request']=True
            if item.get('measured') is None and measured.get('acquisition_eligible'):
                item.update(measured=measured.get('measured'),method=measured['method'],acquisition_eligible=True,annotation_only=False)
    if check['mode']=='metal_only':
        for n in range(1,count):
            observations=[]
            for image in result['images']:
                metals={i['layer_number']:i for i in image['items'] if i['category']=='metal'}
                if n not in metals or n+1 not in metals:continue
                mask,obscured=material(image)
                upper=facing_boundaries(image,metals[n],mask,obscured,'lower');lower=facing_boundaries(image,metals[n+1],mask,obscured,'upper')
                from sampling_policy import image_guides
                config=image_guides(guides,image['file_name'])['measurement_parameters']
                item=from_faces(image,'dielectric',n,upper,lower,config=config,neighbors=(metals[n]['item_id'],metals[n+1]['item_id']))
                item.update(physical_layer_id=stable(info['pcb_code'],info['letter'],'dielectric',n),annotation_only=False)
                image['items'].append(item);observations.append(item)
            if not observations:
                image=result['images'][0];item=placeholder(image,'dielectric',n,[0,0],'缺少同一照片内完整相向铜面，待人工补录')
                item['physical_layer_id']=stable(info['pcb_code'],info['letter'],'dielectric',n);image['items'].append(item)
    result['layer_matching']=dict(version=3,state='conflict' if conflicts else 'passed',statistics_allowed=not conflicts,
        expected=count,unique=count,missing=0,excess=0,conflicts=conflicts,message='；'.join(conflicts) if conflicts else '固定层序与标注数量校验通过')
    result['warnings']=conflicts
    for surface,index,number in (('Top',0,1),('Bottom',-1,count)):
        image=result['images'][index];item=placeholder(image,'solder_mask',number,[image['width']/2,0 if index==0 else image['height']-1],'未获得可靠阻焊值',surface)
        item.update(physical_layer_id=stable(info['pcb_code'],info['letter'],'solder_mask',surface),mask_fallback_allowed=not conflicts)
        exterior=next((i for i in image['items'] if i['category']=='metal' and i['layer_number']==number),None)
        labels=[a for a in image['annotations'] if re.search(r'solder|阻焊',a.get('text',''),re.I) and exterior and
                ((a['bbox'][1]+a['bbox'][3]/2<exterior['center'][1]) if surface=='Top' else (a['bbox'][1]+a['bbox'][3]/2>exterior['center'][1]))]
        if len(labels)==1 and annotation_usable(labels[0],image['calibration'].get('um_per_pixel'),image['height']):
            item.update(measured=labels[0]['annotated_um'],raw_measured_um=labels[0]['annotated_um'],method='annotation',annotation=labels[0],acquisition_eligible=True,warnings=[])
        image['items'].append(item)
    for image in result['images']:
        image['items'].sort(key=lambda i:-1 if i.get('surface')=='Top' else 2*count+1 if i.get('surface')=='Bottom' else 2*i['layer_number']+(i['category']=='dielectric'))
    return result
