"""Use a uniquely tagged dimension interval to unite fragmented material localization."""
import copy,re
from statistics import median
from slice_text import annotation_usable


def material_tags(labels,limit=None):
    candidates=[a for a in labels if a.get('label_index') and (limit is None or 1<=a['label_index']<=limit)]
    trusted=[a for a in candidates if a.get('confidence',100)>=60]
    for tag in candidates:
        if tag in trusted or tag.get('confidence',100)<30:continue
        if not re.fullmatch(r'G\d+\s*-\s*\d+',tag.get('text','').strip(),re.I):continue
        y=tag['bbox'][1]+tag['bbox'][3]/2
        if any(abs(other['label_index']-tag['label_index'])==1 and
               (other['bbox'][1]+other['bbox'][3]/2-y)*(other['label_index']-tag['label_index'])>0
               for other in candidates if other.get('confidence',100)>=60):trusted.append(tag)
    return trusted


def reconcile(items,labels,scale=None,extent_px=None,expected_layers=None):
    output=list(items);events=[]
    for label in labels:
        line=label.get('dimension_line')
        if not line or len(line)!=4 or abs(line[2]-line[0])>max(3,abs(line[3]-line[1])*.1):continue
        if not annotation_usable(copy.deepcopy(label),scale,extent_px):continue
        if any(word in label.get('text','').lower() for word in ('总厚','total','overall')):continue
        lo,hi=sorted((line[1],line[3]));length=hi-lo
        if length<=0:continue
        tags=[a for a in material_tags(labels,2*expected_layers-1 if expected_layers else None) if lo<a['bbox'][1]+a['bbox'][3]/2<hi]
        if len(tags)!=1:continue
        parts=[i for i in output if i.get('category')=='metal' and lo<=i['center'][1]<=hi and
               i.get('material_extent') and i['material_extent'][0]>=lo-max(4,length*.15) and i['material_extent'][1]<=hi+max(4,length*.15)]
        if len(parts)<2:continue
        parts.sort(key=lambda i:i['center'][1]);tolerance=max(4,length*.15)
        if abs(parts[0]['material_extent'][0]-lo)>tolerance or abs(parts[-1]['material_extent'][1]-hi)>tolerance:continue
        anchors={i.get('layer_number') for i in parts if i.get('layer_number') is not None}
        if len(anchors)>1:continue
        upper={v[0]:v[1] for v in parts[0].get('localization_lines',[])}
        lower={v[0]:v[3] for v in parts[-1].get('localization_lines',[])}
        lines=[[x,upper[x],x,lower[x]] for x in sorted(upper.keys()&lower.keys()) if lower[x]>upper[x]]
        if len(lines)<8:continue
        merged=copy.deepcopy(parts[0]);merged.update(localization_lines=lines,
            material_extent=[median(v[1] for v in lines),median(v[3] for v in lines)],
            center=[median(v[0] for v in lines),(lo+hi)/2],measured=None,method='candidate')
        if anchors:
            merged['layer_number']=next(iter(anchors))
            merged['layer_source']='manual' if any(i.get('layer_source')=='manual' for i in parts) else next((i.get('layer_source') for i in parts if i.get('layer_number')),None)
        merged['localization_width']=merged['material_extent'][1]-merged['material_extent'][0]
        merged['annotation_region']={'source':'dimension_and_unique_material_tag','line':list(line),'tag':tags[0]['label_index'],
            'merged_candidate_ids':[i['item_id'] for i in parts],'fragments':[copy.deepcopy(i.get('material_extent')) for i in parts]}
        ids={i['item_id'] for i in parts};output=[i for i in output if i['item_id'] not in ids]+[merged]
        events.append(dict(code='dimension_united_fragments',item_id=merged['item_id'],candidates=sorted(ids),line=list(line)))
    return sorted(output,key=lambda i:i['center'][1]),events


def validate_group(result):
    """Cross-check annotation ownership independently of the expected layer count."""
    if result.get('kind')!='image_stack':return result
    from slice_text import dimension_evidence
    count=result['expected_layers'];issues=[];structural=[]
    for image in result['images']:
        owners={i['item_id']:i for i in image['items']};used=set()
        for label in image.get('annotations',[]):
            if not dimension_evidence(label,'x'):continue
            item=owners.get(label.get('owner_item_id'))
            if label.get('assignment_status')!='accepted':
                issues.append(dict(code='dimension_not_assigned',image_id=image['image_id'],bbox=label['bbox'],reason=label.get('validation_reason','')));continue
            code=None
            if item is None:code='missing_annotation_owner'
            elif item['item_id'] in used:code='reused_annotation_owner'
            elif item['category'] in ('metal','dielectric'):
                n=item.get('layer_number')
                if not n or not 1<=n<=count-(item['category']=='dielectric'):code='annotation_layer_unlocated'
                mode=result.get('label_interpretation',{}).get('mode')
                lo,hi=sorted((label['dimension_line'][1],label['dimension_line'][3]))
                tags=[a for a in material_tags(image['annotations'],2*count-1) if lo<a['bbox'][1]+a['bbox'][3]/2<hi]
                if mode=='all_materials' and len(tags)==1:
                    expected='metal' if tags[0]['label_index']%2 else 'dielectric'
                    if expected!=item['category']:code='annotation_material_conflict'
                if len({a['label_index'] for a in tags})>1:
                    label['assignment_status']='cross_material';label['validation_reason']='尺寸跨越多个材料标签，不能作为单层厚度'
                    item.update(measured=None,method='candidate',acquisition_eligible=False,annotation_status=label['validation_reason'])
                    issues.append(dict(code='cross_material_dimension',image_id=image['image_id'],bbox=label['bbox']));continue
            if code:
                structural.append(code);issues.append(dict(code=code,image_id=image['image_id'],bbox=label['bbox']))
            if item:used.add(item['item_id'])
    if structural:
        matching=result['layer_matching'];matching.update(state='conflict',statistics_allowed=False,message='尺寸标注与全局层序存在冲突，请审查')
        matching['conflicts']=list(dict.fromkeys(matching.get('conflicts',[])+structural))
        result['warnings']=list(dict.fromkeys(result.get('warnings',[])+[matching['message']]))
    result['annotation_validation']=dict(version=1,state='conflict' if structural else 'warnings' if issues else 'passed',issues=issues)
    return result
