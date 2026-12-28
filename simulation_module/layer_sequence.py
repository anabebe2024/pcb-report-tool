"""Group-level layer identity and admission, independent of thickness fitting."""
from statistics import median


def localization_width(item):
    """Candidate width is registration evidence, never a reported thickness."""
    extent=item.get('material_extent')
    return item.get('localization_width') or (extent[1]-extent[0] if extent else None) or item.get('mean_px') or 12.


def label_on_material(item,y):
    extent=item.get('material_extent')
    if extent:return extent[0]-5<=y<=extent[1]+5
    return abs(item['center'][1]-y)<max(25,localization_width(item)*.6+10)


def admission(result):
    if result.get('kind') != 'image_stack':
        return {'state': 'passed', 'statistics_allowed': True, 'message': ''}
    return result.get('layer_matching') or {
        'state': 'legacy', 'statistics_allowed': False,
        'message': '旧结果尚未按新规则复核，请重新识别本组后统计'}


def validate_guides(images,guides,expected):
    for image in images:
        guide=guides.get(image['file_name'],{});excluded=set(guide.get('excluded_items',[]))
        numbers=[guide.get('layers',{}).get(i['item_id']) for i in sorted(image['items'],key=lambda i:i['center'][1])
                 if i['category']=='metal' and i['item_id'] not in excluded]
        numbers=[int(n) for n in numbers if n is not None]
        if any(not 1<=n<=expected for n in numbers) or any(a>=b for a,b in zip(numbers,numbers[1:])):
            raise ValueError('人工层号越界或不符合照片内自上而下顺序：'+image['file_name'])


def face_signature(image, item):
    """Use observed faces, not a cropped band's displaced centre."""
    lines = item.get('localization_lines') or item.get('lines') or []
    transform = image['to_component_image']
    faces = []
    clipping = {e['side'] for e in item.get('frame_clipping', {}).get('evidence', [])}
    for index, side in ((0, 'upper'), (1, 'lower')):
        observed=item.get('localization_faces',{}).get(side)
        pts=observed if observed and len(observed)>=8 else [line[index*2:index*2+2] for line in lines]
        coordinates = [float(transform[1][0]*point[0]+transform[1][1]*point[1]+transform[1][2]) for point in pts]
        faces.append(None if side in clipping or not coordinates else median(coordinates))
    return faces


def face_differences(image,item,other,member,cache=None):
    """Compare real faces over their shared horizontal support after registration."""
    from slice_vision import vision_modules
    _,np=vision_modules();values=[]
    def points(im,it,index):
        key=(im['image_id'],it['item_id'],index)
        if cache is not None and key in cache:return cache[key]
        side=('upper','lower')[index]
        if side in {e['side'] for e in it.get('frame_clipping',{}).get('evidence',[])}:return None
        observed=it.get('localization_faces',{}).get(side)
        lines=it.get('localization_lines') or it.get('lines') or []
        if not lines and not observed:return None
        pts=np.asarray(observed,dtype=float) if observed and len(observed)>=8 else np.asarray(lines,dtype=float)[:,index*2:index*2+2]
        matrix=np.asarray(im['to_component_image'],dtype=float)
        pts=pts@matrix[:2,:2].T+matrix[:2,2]
        pts=pts[np.argsort(pts[:,0])]
        if cache is not None:cache[key]=pts
        return pts
    for side in (0,1):
        a=points(image,item,side);b=points(other,member,side)
        if a is None or b is None:continue
        lo=max(a[0,0],b[0,0]);hi=min(a[-1,0],b[-1,0])
        if hi-lo<8:continue
        margin=(hi-lo)*.2;lo+=margin;hi-=margin
        x=np.linspace(lo,hi,min(80,max(8,int(hi-lo))))
        valid=np.minimum(abs(x[:,None]-a[:,0]).min(axis=1),1000)<10
        valid&=abs(x[:,None]-b[:,0]).min(axis=1)<10
        if valid.sum()<8:continue
        values.append(float(np.median(abs(np.interp(x[valid],a[:,0],a[:,1])-np.interp(x[valid],b[:,0],b[:,1])))))
    return values


def resolve_group_labels(result):
    """Interpret copper/dielectric numbering once per group, not once per photograph."""
    evidence=[];expected=result['expected_layers']
    for image in result['images']:
        metals=[i for i in image['items'] if i['category']=='metal']
        for item in metals:
            if item.get('layer_source','').startswith('image_'):item.update(layer_number=None,layer_source='local_only')
        for label in image.get('annotations',[]):
            n=label.get('label_index')
            if not n or not 1<=n<=2*expected-1 or label.get('confidence',100)<15 or not metals:continue
            y=label['bbox'][1]+label['bbox'][3]/2
            item=min(metals,key=lambda i:abs(i['center'][1]-y))
            on_metal=label_on_material(item,y)
            evidence.append((n,item,on_metal,label.get('confidence',0)))
    gap_even=sum(n%2==0 and not near for n,_,near,_ in evidence)
    metal_odd=sum(n%2==1 and near for n,_,near,_ in evidence)
    alternating=(gap_even>=2 and metal_odd>=2) or (metal_odd>=2 and any(n>expected for n,_,_,_ in evidence))
    result['label_interpretation']=dict(mode='all_materials' if alternating else 'metal_only',labels=len(evidence),gap_even=gap_even)
    votes={}
    for n,item,near,confidence in evidence:
        if not near or alternating and n%2==0:continue
        number=(n+1)//2 if alternating else n
        if number<=expected:votes.setdefault(id(item),(item,set()))[1].add(number)
        if number<=expected:item['layer_label_confidence']=max(item.get('layer_label_confidence',0),confidence)
    for item,numbers in votes.values():
        if len(numbers)==1 and item.get('layer_source')!='manual':
            item.update(layer_number=next(iter(numbers)),layer_source='group_image_label')


def merge_anchored_tracks(clusters,images,first):
    """A failed texture registration does not erase independently corroborated layer IDs."""
    anchors={};links=[]
    for cluster in clusters:
        for im,it in cluster['members']:
            if it.get('layer_source')=='manual' or (it.get('layer_source')=='group_image_label' and it.get('layer_label_confidence',0)>=60):
                if it.get('layer_number')==cluster['number']:anchors.setdefault(im['registration_component'],set()).add(cluster['number'])
    if first:anchors.setdefault(first['component'],set()).add(1)
    for number in {c['number'] for c in clusters if c['number']}:
        candidates=[c for c in clusters if c['number']==number]
        while len(candidates)>1:
            ca=candidates.pop(0)
            for cb in list(candidates):
                if ca['component']==cb['component']:continue
                if {im['image_id'] for im,_ in ca['members']} & {im['image_id'] for im,_ in cb['members']}:continue
                manual=any(it.get('layer_source')=='manual' for _,it in ca['members']+cb['members'])
                if not manual and not all(len(anchors.get(c['component'],set()))>=2 for c in (ca,cb)):continue
                ca['members'].extend(cb['members']);clusters.remove(cb);candidates.remove(cb)
                links.append(dict(layer=number,source='manual_global_layer' if manual else 'corroborated_group_labels_and_capture_order',
                                  components=[ca['component'],cb['component']]))
    return links


def match_layers(result):
    """Order-preserving, one-observation-per-image layer tracks."""
    from slice_vision import stable
    images = result['images']; expected = result['expected_layers']; clusters = []
    conflicts = []; guides = result.get('guides', {});point_cache={}
    resolve_group_labels(result)
    validate_guides(images,guides,expected)
    for image in images:
        excluded = set(guides.get(image['file_name'], {}).get('excluded_items', []))
        items = sorted((i for i in image['items'] if i['category'] == 'metal'),
                       key=lambda i: i['center'][1])
        for item in items:
            if item['item_id'] in excluded:
                item.update(sequence_excluded=True, acquisition_eligible=False, measured=None,
                            geometry_um=None, method='excluded')
                continue
            faces = face_signature(image, item)
            component = image['registration_component']; matches = []
            for cluster in clusters:
                if cluster['component'] != component or any(im['image_id'] == image['image_id'] for im, _ in cluster['members']):
                    continue
                alternatives=[face_differences(image,item,im,it,point_cache) for im,it in cluster['members']]
                alternatives=[d for d in alternatives if d]
                differences=min(alternatives,key=lambda d:sum(d)/len(d)) if alternatives else []
                tolerance = max(6., min(localization_width(item), cluster['thickness'])*.18)
                if differences and max(differences) <= tolerance:
                    matches.append((sum(differences)/len(differences), cluster))
            matches.sort(key=lambda pair: pair[0])
            if len(matches) > 1 and matches[1][0]-matches[0][0] < 3:
                conflicts.append('可见边界对应多个候选层：'+image['file_name'])
                matches = []
            if matches:
                cluster = matches[0][1]; cluster['members'].append((image, item))
                signatures = [face_signature(im, it) for im, it in cluster['members']]
                cluster['faces'] = [median(values) if values else None
                                    for values in ([pair[j] for pair in signatures if pair[j] is not None] for j in (0, 1))]
            else:
                cluster = dict(component=component, faces=faces, thickness=localization_width(item),
                               members=[(image, item)])
                clusters.append(cluster)
    clusters.sort(key=lambda c: (c['component'], median([v for v in c['faces'] if v is not None])
                                if any(v is not None for v in c['faces']) else 0))
    # The first real copper region in the first photograph is the capture contract's anchor.
    first = next((c for c in clusters if any(im is images[0] for im, _ in c['members'])), None)
    ignored_labels=[];sequence=[c for c in clusters if first and c['component']==first['component']]
    offset=sequence.index(first) if first else 0
    votes=[(i-offset+1,it['layer_number']) for i,c in enumerate(sequence) for _,it in c['members']
           if it.get('layer_number') and it.get('layer_source')=='group_image_label']
    consistent=len(votes)>=3 and sum(a==b for a,b in votes)/len(votes)>=.75
    for cluster in clusters:
        manual = {it['layer_number'] for _, it in cluster['members'] if it.get('layer_source') == 'manual'}
        labels = {it['layer_number'] for _, it in cluster['members'] if it.get('layer_number') and it.get('layer_source') != 'manual'}
        if consistent and cluster in sequence and not manual:
            predicted=sequence.index(cluster)-offset+1
            if labels and labels!={predicted}:
                ignored_labels.append(dict(labels=sorted(labels),sequence_number=predicted,reason='标签与已配准多数层序矛盾，仅保留为OCR证据'))
                labels={predicted}
        if len(manual) > 1:
            raise ValueError('同一物理层存在冲突的人工层号')
        if cluster is first and manual and manual!={1}:
            raise ValueError('首张照片的第一个真实金属层必须为Metal-1，请先排除误检候选')
        cluster['number'] = next(iter(manual)) if manual else 1 if cluster is first else next(iter(labels)) if len(labels) == 1 else None
        if len(labels) > 1 or (cluster is first and labels and labels != {1}):
            conflicts.append('原图层号与组首图Metal-1锚点或重叠对应冲突')
    for component in {c['component'] for c in clusters}:
        seq = [c for c in clusters if c['component'] == component]
        anchors = [(i, c['number']) for i, c in enumerate(seq) if c['number']]
        if any(bn-an != bi-ai for (ai, an), (bi, bn) in zip(anchors, anchors[1:])):
            conflicts.append('已知层号与候选层间顺序不一致')
            continue
        # An excess track is not an extra physical layer. Do not shift every later
        # number before overlap correspondence has actually been resolved.
        if anchors and len(clusters)<=expected:
            offset = anchors[0][1]-anchors[0][0]
            for i, cluster in enumerate(seq):
                number = offset+i
                if not 1 <= number <= expected:
                    conflicts.append('候选层序超出预期范围'); continue
                cluster['number'] = number
    # Explicit image-level edits can bind or separate observations even if registration failed.
    for edit in guides.get('sequence_links', []):
        a = tuple(edit['a']); b = tuple(edit['b'])
        ca = next((c for c in clusters if any((im['file_name'], it['item_id']) == a for im, it in c['members'])), None)
        cb = next((c for c in clusters if any((im['file_name'], it['item_id']) == b for im, it in c['members'])), None)
        if not ca or not cb:raise ValueError('重复层编辑引用的候选已不存在，请重新选择')
        if edit.get('separate'):
            if ca is cb:
                member = next(pair for pair in cb['members'] if (pair[0]['file_name'], pair[1]['item_id']) == b)
                cb['members'].remove(member)
                split = dict(cb, members=[member], number=member[1].get('layer_number'))
                clusters.append(split)
            continue
        if ca is cb:continue
        if {im['image_id'] for im, _ in ca['members']} & {im['image_id'] for im, _ in cb['members']}:
            raise ValueError('同张图片中的不同金属层不能合并成同一物理层')
        if ca['number'] and cb['number'] and ca['number'] != cb['number']:
            raise ValueError('关联层号冲突，请先指定一致的全局层号')
        ca['members'].extend(cb['members']);ca['number'] = ca['number'] or cb['number'];clusters.remove(cb)
    # Explicit duplicate links transfer the same anchor through each photo's local order.
    for _ in images:
        changed=False
        for image in images:
            seq=[next((c for c in clusters if any(im is image and member is it for im,member in c['members'])),None)
                 for it in sorted(image['items'],key=lambda it:it['center'][1]) if it['category']=='metal']
            seq=[c for c in seq if c is not None]
            anchors=[(i,c['number']) for i,c in enumerate(seq) if c['number']]
            if not anchors:continue
            offsets={number-index for index,number in anchors}
            if len(offsets)>1:
                conflicts.append('跨图对应关系与照片内层序冲突');continue
            offset=next(iter(offsets))
            for index,cluster in enumerate(seq):
                if cluster['number'] is None and 1<=offset+index<=expected:
                    cluster['number']=offset+index;changed=True
        if not changed:break
    identity_links=merge_anchored_tracks(clusters,images,first)
    numbers = [c['number'] for c in clusters]
    if len([n for n in numbers if n]) != len(set(n for n in numbers if n)):
        conflicts.append('不同物理候选仍使用相同全局层号')
        repeated={n for n in numbers if n and numbers.count(n)>1}
        for c in clusters:
            if c['number'] in repeated and c is not first and not any(it.get('layer_source')=='manual' for _,it in c['members']):
                for _,it in c['members']:it['candidate_layer_number']=c['number']
                c['number']=None
        numbers=[c['number'] for c in clusters]
    for image in images:
        numbered = [c['number'] for it in image['items'] for c in clusters
                    if any(im is image and member is it for im, member in c['members']) and c['number']]
        if any(a >= b for a, b in zip(numbered, numbered[1:])):conflicts.append('图片内全局层号倒置')
    count = len(clusters)
    complete = count == expected and set(numbers) == set(range(1, expected+1)) and not conflicts
    state = 'passed' if complete else 'conflict' if conflicts else 'incomplete' if count < expected else 'excess' if count > expected else 'ambiguous'
    message = ('层序匹配通过' if complete else '层序未闭合：可靠局部厚度保留，整组暂停统计')+f'；预期{expected}层，唯一候选{count}层'
    result['layer_matching'] = dict(version=2, state=state, statistics_allowed=complete,identity_links=identity_links,
        expected=expected, unique=count, missing=max(0, expected-count), excess=max(0, count-expected),
        conflicts=list(dict.fromkeys(conflicts)), message=message)
    result['layer_matching']['ignored_ocr_labels']=ignored_labels
    for cluster in clusters:
        members = sorted((im['image_id'], it['item_id']) for im, it in cluster['members'])
        identity = stable('physical-metal', *members[0])
        for image, item in cluster['members']:
            item.update(physical_layer_id=identity, layer_number=cluster['number'],
                        layer_source='group_sequence' if cluster['number'] else 'local_only')
    result['physical_layers_found'] = count
    result['warnings'] = [] if complete else [message]+result['layer_matching']['conflicts']
    return result
