"""Data-only stackup/DCIR exchange; native acceptance is tracked separately."""
import ast
import copy
import hashlib
import json
import math
import re
import uuid
import xml.etree.ElementTree as ET

from measurement_units import scalar_um
from simulation_materials import constant_material

FORMAT='simulation-scheme'
STACK_KEYS=('layers','materials','stack_exchange')
DCIR_KEYS=('dc_sources','net_review','analysis_selection')
FACTORS={'um':1,'mm':1000,'mil':25.4,'in':25400,'inch':25400,'cm':10000,'meter':1e6,'m':1e6,'nm':.001}
XML_FIELDS={'Conductivity':'conductivity_s_m','Permittivity':'permittivity','Permeability':'relative_permeability','DielectricLossTangent':'loss_tangent','MagneticLossTangent':'magnetic_loss_tangent'}
FCF_KINDS={'Voltage Source':'voltage','Current Source':'current','Voltage Probe':'probe','Terminal':'terminal','None':'none'}


def number(value,positive=False):
    try:n=float(value)
    except (TypeError,ValueError):raise ValueError('参数不是数值：'+str(value)) from None
    if isinstance(value,bool) or not math.isfinite(n) or (positive and n<=0):raise ValueError('参数应为有限'+('正数' if positive else '数'))
    return n


def scheme(task,kind):
    if kind not in ('stack','dcir'):raise ValueError('方案类型无效')
    keys=STACK_KEYS if kind=='stack' else DCIR_KEYS
    return dict(format=FORMAT,version=1,kind=kind,payload={k:copy.deepcopy(task[k]) for k in keys if k in task})


def decode(data):
    if isinstance(data,str):return data
    for encoding in (('utf-16',) if data.startswith((b'\xff\xfe',b'\xfe\xff')) else ('utf-8-sig','gb18030')):
        try:return data.decode(encoding)
        except UnicodeDecodeError:pass
    raise ValueError('文件编码无法读取；请保存为UTF-8或UTF-16')


def read_scheme(data,kind):
    value=json.loads(decode(data))
    if not isinstance(value,dict) or value.get('format')!=FORMAT or value.get('version')!=1 or value.get('kind')!=kind:
        raise ValueError('不是受支持的'+kind+'模块方案；完整任务JSON请用恢复任务入口')
    payload=value.get('payload')
    if not isinstance(payload,dict):raise ValueError('方案内容无效')
    rows=payload.get('layers' if kind=='stack' else 'dc_sources')
    if not isinstance(rows,list) or not all(isinstance(r,dict) for r in rows):raise ValueError('方案记录应为列表')
    if kind=='stack':validate_layers(rows)
    return value


def validate_layers(rows):
    names=set()
    if not rows:raise ValueError('文件没有物理叠层')
    for r in rows:
        name=r.get('name')
        if not isinstance(name,str) or not name or name in names:raise ValueError('层名为空或重复：'+str(name))
        names.add(name)
        if r.get('category') not in ('metal','dielectric','solder_mask'):raise ValueError('不支持的物理层类型：'+name)
        if r.get('thickness') not in ('',None):
            if scalar_um(r['thickness'],r.get('unit')) is None or scalar_um(r['thickness'],r.get('unit'))<=0:
                raise ValueError(name+'：厚度或单位无效')


def _literal(node):
    if isinstance(node,ast.Name) and node.id in ('true','false'):return node.id=='true'
    if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='Color' and not node.keywords:
        values=[ast.literal_eval(n) for n in node.args]
        if len(values)!=3 or any(not isinstance(v,int) or not 0<=v<=255 for v in values):raise ValueError('图层颜色无效')
        return values
    try:return ast.literal_eval(node)
    except (ValueError,TypeError):raise ValueError('叠层文件包含非数据表达式') from None


def _stk_layer(line):
    try:node=ast.parse(re.sub(r',\s*Color\(',', Color=Color(',line.strip()),mode='eval').body
    except SyntaxError:raise ValueError('无法解析SIwave Layer记录') from None
    if not isinstance(node,ast.Call) or not isinstance(node.func,ast.Name) or node.func.id!='Layer' or len(node.args)>1:
        raise ValueError('不是SIwave图层记录')
    attrs={}
    for item in node.keywords:
        if not item.arg or item.arg in attrs:raise ValueError('图层属性重复或展开')
        attrs[item.arg]=_literal(item.value)
    if node.args:attrs['Color']=_literal(node.args[0])
    return attrs


def read_stack(data,name=''):
    text=decode(data);stripped=text.lstrip()
    if stripped.startswith('{'):return read_scheme(text,'stack')
    sha=hashlib.sha256(text.encode()).hexdigest();rows=[];materials={};warnings=[]
    if stripped.startswith("$begin 'StackupLayers'"):
        match=re.search(r"Units\('([^']+)'\)",text)
        unit=match.group(1).lower() if match else ''
        if unit not in FACTORS:raise ValueError('SIwave叠层单位未知')
        for line in text.splitlines():
            if not line.strip().startswith('Layer('):continue
            attrs=_stk_layer(line);native_type=attrs.get('LayerType')
            if native_type not in (0,1,2):raise ValueError('不支持的SIwave层类型：'+str(native_type))
            rows.append(dict(id=uuid.uuid4().hex,name=attrs.get('LayerName'),category='dielectric' if native_type==0 else 'metal',
                             thickness=str(attrs.get('Thickness','')),unit=unit,material='',status='manual',native_attributes=attrs,
                             native_unit=unit,
                             source=dict(kind='ansys_stack',file=name,sha256=sha)))
        warnings.append('SIwave文本将阻焊和介质均记为绝缘层；请核对首尾层类别，不按名称猜测。原生材料与高级属性完整保留。')
        exchange=dict(dialect='siwave-stk',raw=text,sha256=sha,name=name)
        for match in re.finditer(r"\$begin '(Insulator|Conductor)'\s*\n(.*?)\$end '\1'",text,re.S):
            body=match.group(2);props={}
            for key,value in re.findall(r'^\s*(Name|Permittivity|LossTangent|Conductivity|Permeability)\s*=\s*([^\r\n]+)',body,re.M):
                if key=='Name':props['name']=_literal(ast.parse(value.strip(),mode='eval').body)
                else:props[{'Permittivity':'permittivity','LossTangent':'loss_tangent','Conductivity':'conductivity_s_m','Permeability':'relative_permeability'}[key]]=number(value)
            if not props.get('name'):raise ValueError('原生STK材料缺少名称')
            complex_model='$begin ' in body
            mid='stk:'+hashlib.sha256(match.group(0).encode()).hexdigest()[:24]
            props.update(id=mid,category='metal' if match.group(1)=='Conductor' else 'dielectric',model='ansys_unresolved' if complex_model else 'constant',
                         library_status='complex' if complex_model else 'scalar',library_review_required=complex_model,
                         source='SIwave STK原生材料',native_stk_definition=match.group(0))
            props['native_values']={k:props[k] for k in XML_FIELDS.values() if k in props}
            materials[mid]=props
        for row in rows:
            material=next((m for m in materials.values() if m['name']==row['native_attributes']['Material']),None)
            if material:row['material']=material['id']
    elif stripped.startswith('<'):
        if re.search(r'<!DOCTYPE|<!ENTITY',text,re.I):raise ValueError('不接受DTD或外部XML实体')
        try:root=ET.fromstring(text)
        except ET.ParseError as e:raise ValueError('XML结构损坏：'+str(e)) from None
        local=lambda e:e.tag.split('}')[-1]
        if local(root) not in ('Control','Stackup'):raise ValueError('不是ANSYS叠层XML')
        stacks=[e for e in root.iter() if local(e)=='Stackup']
        if len(stacks)!=1:raise ValueError('需要且只支持一套Stackup')
        stack=stacks[0]
        if any(local(e)=='Zones' for e in stack):raise ValueError('多区域叠层不支持本次方案导入')
        containers=[e for e in stack if local(e) in ('Layers','ELayers')]
        if len(containers)!=1:raise ValueError('图层容器缺失或重复')
        container=containers[0];unit=container.get('LengthUnit','mm')
        if local(container)=='ELayers':raise ValueError('此XML使用带高度的分区ELayers；请从原生叠层编辑器导出普通Layers格式，不能推测重叠介质厚度')
        if unit not in FACTORS:raise ValueError('XML长度单位未知：'+unit)
        nonphysical=[]
        for e in stack.iter():
            if local(e)!='Material':continue
            mat=dict(name=e.get('Name',''),category='dielectric',model='constant',source='ANSYS叠层XML',definition_xml=ET.tostring(e,encoding='unicode'))
            complex_model=False
            for child in e:
                key=XML_FIELDS.get(local(child));children=list(child)
                if key and len(children)==1 and local(children[0])=='Double':mat[key]=number(children[0].text)
                else:complex_model=True
            mat.update(id='xml:'+hashlib.sha256(mat['definition_xml'].encode()).hexdigest()[:24],library_status='complex' if complex_model else 'scalar',library_review_required=complex_model)
            mat['native_values']={k:mat[k] for k in XML_FIELDS.values() if k in mat}
            if 'conductivity_s_m' in mat and mat['conductivity_s_m']>0:mat['category']='metal'
            if complex_model:mat['model']='ansys_unresolved'
            if any(m['name']==mat['name'] for m in materials.values()):raise ValueError('XML材料名称重复')
            materials[mat['id']]=mat
        for e in container:
            if local(e) not in ('Layer','ELayer'):raise ValueError('包含非物理图层或未支持的图层节点：'+local(e))
            typ=e.get('Type');category={'conductor':'metal','plane':'metal','dielectric':'dielectric','soldermask':'solder_mask'}.get(typ)
            if typ in ('outline','assembly','silkscreen','solderpaste','user'):
                nonphysical.append(ET.tostring(e,encoding='unicode'));continue
            if category is None:raise ValueError('不支持的XML层类型：'+str(typ))
            mat=next((m for m in materials.values() if m['name']==e.get('Material')),None)
            rows.append(dict(id=uuid.uuid4().hex,name=e.get('Name'),category=category,thickness=e.get('Thickness',''),unit=unit,
                             material=mat['id'] if mat else '',native_material_name=e.get('Material',''),status='manual',
                             native_xml=ET.tostring(e,encoding='unicode'),source=dict(kind='ansys_stack',file=name,sha256=sha)))
        exchange=dict(dialect='hfss-control' if local(root)=='Control' else 'stackup-xml',raw=text,sha256=sha,name=name,nonphysical=nonphysical)
    else:raise ValueError('未识别的叠层内容；请使用原生STK或叠层XML，不要仅更改后缀')
    validate_layers(rows)
    elevations=[]
    for r in rows:
        if 'native_attributes' in r:elevations.append(r['native_attributes'].get('Elevation'))
        elif 'native_xml' in r:elevations.append(ET.fromstring(r['native_xml']).get('Elevation'))
    if elevations and all(v is not None for v in elevations):
        for top,bottom,upper_elev,lower in zip(rows,rows[1:],elevations,elevations[1:]):
            if not math.isclose(number(upper_elev),number(lower)+number(bottom['thickness']),abs_tol=1e-7):
                raise ValueError('层高度不连续或顺序矛盾：'+str(top['name']))
    return dict(format=FORMAT,version=1,kind='stack',payload=dict(layers=rows,materials=materials,stack_exchange=exchange),warnings=warnings)


def stack_export(task,target,partial=False):
    rows=task.get('layers',[]);validate_layers(rows);losses=[]
    exchange=task.get('stack_exchange',{});same_stk=exchange.get('dialect')=='siwave-stk'
    if target not in ('siwave-stk','siwave-xml','hfss-xml'):raise ValueError('请选择目标原生格式')
    for r in rows:
        if scalar_um(r.get('thickness'),r.get('unit')) is None:raise ValueError(r['name']+'：缺少厚度')
        mat=task.get('materials',{}).get(r.get('material'))
        if not mat and not (same_stk and r.get('native_attributes',{}).get('Material')):raise ValueError(r['name']+'：缺少材料定义')
        if mat and mat.get('library_review_required') and not mat.get('definition_xml') and not (same_stk and target=='siwave-stk' and mat.get('native_stk_definition')):
            raise ValueError(r['name']+'：复杂模型无法转换为该格式；请沿用原生格式，不允许常数化导出')
        attrs=r.get('native_attributes',{})
        if target!='siwave-stk' and attrs.get('DefinedDielectricFill'):losses.append(r['name']+'：填充介质需在目标XML中明确核对')
        if target!='siwave-stk' and any(attrs.get(k) not in (None,'',False,0,1,[]) for k in attrs if k not in ('LayerID','LayerName','LayerType','Material','Elevation','Thickness','Color','DefinedDielectricFill','IsNegative')):
            losses.append(r['name']+'：SIwave高级属性需要在XML目标中重新设置')
    if target!='siwave-stk' and rows[-1].get('native_attributes',{}).get('Elevation',0)!=0:
        losses.append('XML普通Layers从底面Z=0开始；原生非零底面高度不包含在导出中')
    if losses and not partial:raise ValueError('完整导出被阻止：'+'；'.join(losses))
    heights={};height=0
    if rows and rows[-1].get('native_attributes',{}).get('Elevation') is not None:
        height=number(rows[-1]['native_attributes']['Elevation'])*FACTORS[rows[-1].get('native_unit',rows[-1]['unit'])]
    elif rows and rows[-1].get('native_xml'):
        height=number(ET.fromstring(rows[-1]['native_xml']).get('Elevation',0))*FACTORS[rows[-1]['unit']]
    for r in reversed(rows):heights[r['id']]=height;height+=scalar_um(r['thickness'],r['unit'])
    if target=='siwave-stk':
        def quote(v):return "'"+str(v).replace('\\','\\\\').replace("'","\\'")+"'"
        def fmt(v):return 'true' if v is True else 'false' if v is False else quote(v) if isinstance(v,str) else format(number(v),'.17g')
        lines=["$begin 'StackupLayers'","\tUnits('mm')","\t$begin 'Layers'"]
        for i,r in enumerate(rows,1):
            attrs=copy.deepcopy(r.get('native_attributes',{}));mat=task.get('materials',{}).get(r.get('material'),{})
            native_type=attrs.get('LayerType')
            if (native_type in (1,2))!=(r['category']=='metal'):native_type=1 if r['category']=='metal' else 0
            attrs.update(LayerID=i,LayerName=r['name'],LayerType=native_type if native_type is not None else (1 if r['category']=='metal' else 0),
                         Thickness=scalar_um(r['thickness'],r['unit'])/1000,Elevation=heights[r['id']]/1000)
            attrs['Material']=mat.get('name') or attrs.get('Material','')
            if any(not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',k) for k in attrs):raise ValueError('原生图层属性名称无效')
            color=attrs.pop('Color',[127,127,127]);lines.append('\t\tLayer('+', '.join(k+'='+fmt(v) for k,v in attrs.items())+', Color('+', '.join(str(v) for v in color)+'))')
        lines.append("\t$end 'Layers'")
        # Native material/Huray blocks are kept verbatim for same-dialect round trips.
        original=exchange.get('raw','');tail=original.split("$end 'Layers'",1)[1].rsplit("$end 'StackupLayers'",1)[0] if same_stk else ''
        if tail:lines.append(tail)
        else:lines += ["\t$begin 'Materials'","\t$end 'Materials'"]
        lines.append("$end 'StackupLayers'")
        # New constant definitions are emitted in the native material section.
        definitions=[]
        for mat in task.get('materials',{}).values():
            if mat.get('id') not in {r.get('material') for r in rows}:continue
            if same_stk and mat.get('native_stk_definition'):
                if any(mat.get(k)!=v for k,v in mat.get('native_values',{}).items()):raise ValueError('修改原生材料请先复制为新的自定义材料：'+mat['name'])
                continue
            m=constant_material(mat);typ='Conductor' if m['category']=='metal' else 'Insulator'
            if tail and re.search(r'Name\s*=\s*'+re.escape(quote(m['name'])),tail):
                raise ValueError('导出材料与原生已有定义同名；请另存材料名称或沿用原定义')
            definitions += ["\t\t$begin '"+typ+"'",'\t\t\tName='+quote(m['name'])]
            for field,key in {'Conductivity':'conductivity_s_m','Permittivity':'permittivity','LossTangent':'loss_tangent','Permeability':'relative_permeability'}.items():
                if key in m:definitions.append('\t\t\t'+field+'='+fmt(m[key]))
            definitions.append("\t\t$end '"+typ+"'")
        text='\n'.join(lines).replace("\t$end 'Materials'",'\n'.join(definitions)+"\n\t$end 'Materials'")+'\n'
        return dict(content=text,extension='stk',losses=losses,target=target)
    stack=ET.Element('Stackup',schemaVersion='1.0')
    container_attributes={}
    if exchange.get('dialect') in ('stackup-xml','hfss-control'):
        original_root=ET.fromstring(exchange['raw'])
        original_stack=next(e for e in original_root.iter() if e.tag.split('}')[-1]=='Stackup')
        stack.attrib.update(original_stack.attrib)
        original_container=next(e for e in original_stack if e.tag.split('}')[-1] in ('Layers','ELayers'))
        container_attributes=dict(original_container.attrib)
        for child in original_stack:
            if child.tag.split('}')[-1] not in ('Materials','Layers','ELayers'):stack.append(copy.deepcopy(child))
    mats=ET.SubElement(stack,'Materials');used={}
    for r in rows:
        mat=task.get('materials',{}).get(r.get('material'),{})
        if not mat:
            raise ValueError(r['name']+'：原生STK材料尚未转为可核对XML定义；请明确选择材料')
        if mat['name'] in used and used[mat['name']]!=mat:raise ValueError('同名材料定义冲突：'+mat['name'])
        if mat['name'] in used:continue
        used[mat['name']]=mat
        if mat.get('definition_xml') and mat.get('library_review_required'):
            if any(mat.get(k)!=v for k,v in mat.get('native_values',{}).items()):raise ValueError('复杂模型只读；修改请新建常数材料：'+mat['name'])
            mats.append(ET.fromstring(mat['definition_xml']));continue
        m=constant_material(mat);node=ET.SubElement(mats,'Material',Name=m['name'])
        for field,key in XML_FIELDS.items():
            if key in m:ET.SubElement(ET.SubElement(node,field),'Double').text=format(m[key],'.17g')
    if exchange.get('dialect') in ('stackup-xml','hfss-control'):
        for node in original_stack.iter():
            if node.tag.split('}')[-1]=='Material' and node.get('Name') not in used:mats.append(copy.deepcopy(node))
    container_attributes.update(LengthUnit='mm');container_attributes.pop('BaseElevation',None)
    container=ET.SubElement(stack,'Layers',container_attributes)
    for r in rows:
        node=ET.fromstring(r['native_xml']) if r.get('native_xml') else ET.Element('Layer')
        node.tag='Layer';node.attrib.pop('Elevation',None)
        node.set('Name',r['name']);node.set('Type',{'metal':'conductor','dielectric':'dielectric','solder_mask':'soldermask'}[r['category']])
        node.set('Material',task['materials'][r['material']]['name']);node.set('Thickness',format(scalar_um(r['thickness'],r['unit'])/1000,'.17g'))
        container.append(node)
    for raw in exchange.get('nonphysical',[]):container.append(ET.fromstring(raw))
    if target=='hfss-xml':
        root=ET.Element('{http://www.ansys.com/control}Control',schemaVersion='1.0');root.append(stack)
    else:root=stack
    return dict(content=ET.tostring(root,encoding='unicode',xml_declaration=True),extension='xml',losses=losses,target=target)


def read_dcir(data):
    text=decode(data)
    if text.lstrip().startswith('{'):return read_scheme(text,'dcir')
    lines=text.strip().splitlines()
    if not lines or lines[0].strip()!='B_FLOW_GEN_CIRCUIT_ELEMENTS' or lines[-1].strip()!='E_FLOW_GEN_CIRCUIT_ELEMENTS':raise ValueError('不是SIwave DCIR原生FCF配置')
    rows=[]
    for index,line in enumerate(lines[1:-1],2):
        if not line.strip():continue
        # FCF uses quoted fields, not executable commands or comma-separated records.
        values=re.findall(r'"([^"\r\n]*)"',line)
        if len(values)!=7 or re.sub(r'"[^"\r\n]*"','',line).strip():raise ValueError(f'FCF第{index}行字段不完整或包含未支持的引号')
        part,component,native_kind,native_type,magnitude,net,reference=values
        if native_kind not in FCF_KINDS:raise ValueError('未知原生激励类型：'+native_kind)
        kind=FCF_KINDS[native_kind];value='';unit=''
        if kind in ('voltage','current'):
            match=re.fullmatch(r'([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(mV|V|mA|A)',magnitude)
            if not match or match.group(2)[-1]!=('V' if kind=='voltage' else 'A'):raise ValueError('FCF源数值或单位未知：'+magnitude)
            value,unit=match.groups();number(value)
        rows.append(dict(id=uuid.uuid4().hex,name=kind+'_'+component+'_'+net,kind=kind,value=value,unit=unit,component=component,net=net,
                         reference_net=reference,reference_component=component,pins=[],reference_pins=[],native_fcf=values,
                         notes='FCF未保存精确引脚、电流含义或0V参考；导入后需核对'))
    return dict(format=FORMAT,version=1,kind='dcir',payload=dict(dc_sources=rows),warnings=['FCF仅保存料号、器件、源类型、原生Type、幅值及两端网络；不包含精确端子、0V参考、网络分类或电流分配语义。'])


def dcir_export(task,partial=False):
    rows=task.get('dc_sources',[]);losses=[];lines=['B_FLOW_GEN_CIRCUIT_ELEMENTS'];identities=set()
    if not rows:raise ValueError('没有可导出的激励')
    for r in rows:
        kind=r.get('kind');native_kind=next((k for k,v in FCF_KINDS.items() if v==kind),None)
        if not native_kind:raise ValueError('FCF不支持此激励类型：'+str(kind))
        identity=(r.get('component'),r.get('net'))
        if identity in identities:raise ValueError('FCF无法表达同器件同网络的多个独立激励')
        identities.add(identity)
        if not all(isinstance(r.get(k),str) and r[k] for k in ('component','net','reference_net')):raise ValueError('请先完整绑定器件及两端网络')
        losses.append(r.get('name','')+'：精确引脚、名称、电流分配/方向及0V参考保留在模块方案，FCF不能表达')
        original=r.get('native_fcf',[]);native_type=r.get('native_fcf_type') or (original[3] if len(original)==7 else ('NA' if kind in ('voltage','probe','none') else ''))
        if not native_type:raise ValueError(r.get('name','')+'：需选择原生FCF Type；不把电流分配语义当作原生Type')
        magnitude='NA'
        if kind in ('voltage','current'):
            number(r.get('value'));unit=r.get('unit')
            if unit not in (('V','mV') if kind=='voltage' else ('A','mA')):raise ValueError('激励单位无效')
            magnitude=str(r['value'])+unit
        values=[original[0] if len(original)==7 else '',r['component'],native_kind,native_type,magnitude,r['net'],r['reference_net']]
        if any(any(c in v for c in '"\r\n\x00') for v in values):raise ValueError('FCF字段包含未支持的引号或换行')
        lines.append('  '+' '.join('"'+v+'"' for v in values))
    if losses and not partial:raise ValueError('FCF不是完整任务，请选择“受支持字段导出”并另存模块方案：'+'；'.join(losses))
    lines.append('E_FLOW_GEN_CIRCUIT_ELEMENTS')
    return dict(content='\n'.join(lines)+'\n\n',extension='fcf',losses=losses,target='siwave-dcir')


def import_plan(task,incoming,mode='update',mapping=None,conflicts='keep'):
    """Pure preview, also used at commit; callers compare task snapshots before applying."""
    result=copy.deepcopy(task);payload=incoming['payload'];kind=incoming['kind'];changes=[];issues=[]
    if mode not in ('update','replace'):raise ValueError('导入方式无效')
    if conflicts not in ('keep','replace'):raise ValueError('冲突处理方式无效')
    if kind=='stack':
        current=task.get('layers',[]);updated=[];seen=set()
        for row in payload['layers']:
            matches=[r for r in current if r.get('name')==row.get('name') and r.get('category')==row.get('category')]
            target=(mapping or {}).get(row['id'])
            if target:matches=[r for r in current if r['id']==target]
            if len(matches)>1:issues.append('层映射不唯一：'+row['name']);continue
            old=matches[0] if matches else None
            if mode=='update' and not old:issues.append('请选择层映射：'+row['name']);continue
            item=copy.deepcopy(row)
            item['default_material_checked']=True
            if old:
                if old['id'] in seen:issues.append('多个输入层指向同一目标：'+old['name']);continue
                seen.add(old['id']);item={**copy.deepcopy(old),**item,'id':old['id']}
            item['edit_history']=[*(old or {}).get('edit_history',[]),dict(kind='stack_scheme_import',before=copy.deepcopy(old),source=incoming.get('source',{}))]
            changes.append(dict(name=row['name'],before=old,after=item));updated.append(item)
        if mode=='replace':result['layers']=updated
        else:
            by_id={r['id']:r for r in updated};result['layers']=[by_id.get(r['id'],r) for r in current]
        for key,mat in payload.get('materials',{}).items():
            existing=result.setdefault('materials',{}).get(key)
            if existing is not None and existing!=mat:issues.append('材料稳定身份存在不同定义：'+str(mat.get('name')))
            else:result['materials'][key]=copy.deepcopy(mat)
        if 'stack_exchange' in payload:result['stack_exchange']=copy.deepcopy(payload['stack_exchange'])
        if any(c['before'] is None or c['before'].get('category')!=c['after'].get('category') for c in changes) or mode=='replace':result['mapping']={}
    elif kind=='dcir':
        from simulation_electrical import binding_issue
        current=result.setdefault('dc_sources',[]);inventory=task.get('inventory',{})
        for source in payload['dc_sources']:
            row=copy.deepcopy(source)
            if row.get('native_fcf'):
                # A native FCF binds all pins on that component/net; missing reference pins stay unresolved.
                pins=inventory.get('components',{}).get(row.get('component'),{})
                row['pins']=[p for p,n in pins.items() if n==row.get('net')]
                row['reference_pins']=[p for p,n in pins.items() if n==row.get('reference_net')]
            error=binding_issue(row,inventory,row.get('kind')=='probe')
            row['exchange_binding_issue']=error
            matches=[i for i,r in enumerate(current) if r.get('name')==row.get('name') or (r.get('component'),r.get('net'),r.get('kind'))==(row.get('component'),row.get('net'),row.get('kind'))]
            if len(matches)>1:issues.append('激励冲突不唯一：'+row.get('name',''));continue
            old=current[matches[0]] if matches else None
            if old and conflicts=='keep':changes.append(dict(name=row.get('name'),action='保留当前',before=old,after=old));continue
            if old:row['id']=old['id']
            elif any(r.get('id')==row.get('id') for r in current):row['id']=uuid.uuid4().hex
            changes.append(dict(name=row.get('name'),before=old,after=row,warning=error))
            if old:current[matches[0]]=row
            else:current.append(row)
        # Importing a module scheme restores classification without granting confirmation.
        if payload.get('net_review') is not None:
            review=copy.deepcopy(payload['net_review']);review.pop('confirmed_state',None)
            result['net_review']=review
        if payload.get('analysis_selection') is not None:
            selection=copy.deepcopy(payload['analysis_selection'])
            selection.pop('confirmed_state',None)
            result['analysis_selection']=selection
    else:raise ValueError('导入方案类别无效')
    result['confirmations']={}
    result.setdefault('exchange_history',[]).append(dict(kind=kind,scheme=copy.deepcopy(incoming)))
    return dict(task=result,changes=changes,issues=issues,warnings=incoming.get('warnings',[]))
