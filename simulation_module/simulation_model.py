"""Pure simulation draft and confirmation contract; never changes measurement policy."""
import copy
import hashlib
import json
import math
import uuid
from datetime import datetime,timezone
from measurement_units import scalar_um

SCHEMA_VERSION = 1
CATEGORIES = ('metal', 'dielectric', 'solder_mask')


def new_task(parent_id=''):
    return dict(schema_version=SCHEMA_VERSION, task_id=uuid.uuid4().hex, parent_id=parent_id,
                design={}, layers=[], materials={}, inventory={}, mapping={}, dc_sources=[],
                si_ports=[], task_type='dcir', setup={}, confirmations={}, notes='')


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def snapshot(task, section):
    keys = ('design','layers','materials') if section == 'stack' else (
        'design','layers','materials','inventory','mapping','dc_sources','si_ports','task_type','setup')
    if task.get('schema_version')==2:
        keys=(*keys,'project') if section=='stack' else (*keys,'project','boundaries','execution','component_rules','component_history','net_review','si_pairs','parameter_modes','parameter_sources')
    return {key:task.get(key) for key in keys}


def confirmed(task, section):
    try:return task.get('confirmations',{}).get(section,{}).get('sha256') == fingerprint(snapshot(task,section))
    except (ValueError,TypeError):return False


def finite(value, minimum=0, inclusive=False):
    try:
        number=float(value)
        return not isinstance(value,bool) and math.isfinite(number) and (number>=minimum if inclusive else number>minimum)
    except (TypeError,ValueError):return False


def layer_um(layer):
    return scalar_um(layer.get('thickness',''),layer.get('unit',''))


def stack_issues(task):
    issues=[];layers=task.get('layers',[]);names=set();ids=set()
    if not layers:return ['叠层：至少需要一套完整层序']
    metals=[];dielectrics=[]
    for index,layer in enumerate(layers):
        prefix=f'叠层第{index+1}行'
        if not layer.get('id') or layer['id'] in ids:issues.append(prefix+'：记录ID缺失或重复')
        ids.add(layer.get('id'))
        name=layer.get('name','')
        if not name or name in names:issues.append(prefix+'：层名为空或重复')
        names.add(name)
        category=layer.get('category')
        if category not in CATEGORIES:issues.append(prefix+'：材料类别无效')
        value=layer_um(layer)
        if value is None or value<=0:issues.append(prefix+'：厚度或单位无效')
        material=task.get('materials',{}).get(layer.get('material',''))
        if not material:issues.append(prefix+'：请选择材料模板')
        elif material.get('category')!=category:issues.append(prefix+'：材料模板类别不匹配')
        else:
            if material.get('library_review_required'):issues.append(prefix+'：ANSYS复杂或加密定义尚待原生解析')
            required=('conductivity_s_m',) if category=='metal' else ('permittivity','loss_tangent')
            for key in required:
                if not finite(material.get(key),inclusive=key=='loss_tangent'):issues.append(prefix+'：材料参数无效 '+key)
        if layer.get('status') not in ('valid','manual') and not layer.get('acknowledged'):
            issues.append(prefix+'：候选、替代或缺失数据尚未经用户确认')
        if category=='metal':metals.append(index)
        elif category=='dielectric':dielectrics.append(index)
        elif category=='solder_mask' and index not in (0,len(layers)-1):issues.append(prefix+'：阻焊只能在首尾')
    if len(metals)<2:issues.append('叠层：至少需要两个金属层')
    if len(dielectrics)!=max(0,len(metals)-1):issues.append('叠层：金属与板内介质数量不对应')
    for left,right in zip(metals,metals[1:]):
        if right-left!=2 or layers[left+1].get('category')!='dielectric':issues.append('叠层：相邻金属之间必须有一层介质')
    return list(dict.fromkeys(issues))


def pin_issues(row, inventory, prefix):
    from simulation_electrical import pin_list
    errors=[];nets=set(inventory.get('nets',[]));components=inventory.get('components',{})
    for role in ('','reference_'):
        net=row.get(role+'net','');component=row.get(role+'component','')
        pins=pin_list(row.get(role+'pins',''))
        if len(set(pins))!=len(pins):errors.append(prefix+'：引脚重复')
        if net not in nets:errors.append(prefix+'：网络不存在 '+net)
        available=components.get(component,{})
        if not component or not any(p.strip() for p in pins):errors.append(prefix+'：必须指定器件及引脚')
        for pin in pins:
            if available.get(pin.strip())!=net:errors.append(prefix+'：引脚与网络不匹配 '+component+':'+pin)
    if row.get('net')==row.get('reference_net'):errors.append(prefix+'：正负参考网络不能相同')
    return errors


def inventory_issues(inventory):
    issues=[]
    if not isinstance(inventory,dict):return ['设计清单必须是对象']
    layers=inventory.get('layers');nets=inventory.get('nets');components=inventory.get('components')
    if not isinstance(layers,list) or not all(isinstance(r,dict) and isinstance(r.get('id'),str) and r['id'] and
        r.get('category') in CATEGORIES and type(r.get('order')) is int for r in layers):issues.append('清单layers须包含id/category/order')
    elif len({r['id'] for r in layers})!=len(layers) or len({r['order'] for r in layers})!=len(layers):issues.append('清单层ID或顺序重复')
    if not isinstance(nets,list) or not all(isinstance(n,str) and n for n in nets):issues.append('清单nets必须为网络名称列表')
    if not isinstance(components,dict) or not all(isinstance(pins,dict) and all(isinstance(p,str) and isinstance(n,str) for p,n in pins.items()) for pins in components.values()):issues.append('清单components必须为器件→引脚→网络')
    return issues


def task_issues(task):
    issues=stack_issues(task)
    if not confirmed(task,'stack'):issues.append('叠层确认已失效或尚未确认')
    if not task.get('design',{}).get('sha256'):issues.append('未选择并校验ODB++设计')
    inventory=task.get('inventory',{})
    structural=inventory_issues(inventory)
    if structural:return issues+structural
    if not inventory.get('layers') or not inventory.get('nets'):issues.append('未读取目标设计清单')
    if inventory.get('design_sha256')!=task.get('design',{}).get('sha256'):issues.append('设计清单与当前ODB++不一致')
    targets={item['id']:item for item in inventory.get('layers',[])};used=[]
    for layer in task.get('layers',[]):
        target=task.get('mapping',{}).get(layer['id']);used.append(target)
        if target not in targets:issues.append('层映射缺失：'+layer['name'])
        elif targets[target].get('category')!=layer['category']:issues.append('层映射材料类别冲突：'+layer['name'])
    if len(set(used))!=len(used):issues.append('同一目标层被重复映射')
    if set(targets)-set(used):issues.append('存在未映射的目标叠层；首版要求完整一对一映射')
    mapped=[targets[t].get('order') for t in used if t in targets]
    if len(mapped)>1 and mapped!=sorted(mapped) and mapped!=sorted(mapped,reverse=True):issues.append('目标层映射顺序交叉')
    if task.get('schema_version')==2:
        from simulation_electrical import electrical_issues
        from simulation_circuit import circuit_issues
        return issues+electrical_issues(task)+circuit_issues(task)
    names=set();kind=task.get('task_type')
    records=task.get('dc_sources',[]) if kind=='dcir' else task.get('si_ports',[])
    if kind not in ('dcir','si'):issues.append('任务类型无效')
    if not records:issues.append('尚未配置源负载或SI端口')
    for index,row in enumerate(records):
        prefix=f'电气第{index+1}行'
        if not row.get('name') or row['name'] in names:issues.append(prefix+'：名称为空或重复')
        names.add(row.get('name'))
        issues.extend(pin_issues(row,inventory,prefix))
        if kind=='dcir':
            valid={'voltage':'V','current':'A','probe':''}
            if row.get('kind') not in valid:issues.append(prefix+'：源类型须为voltage/current/probe')
            elif row['kind']!='probe' and (not finite(row.get('value'),inclusive=True) or row.get('unit')!=valid[row['kind']]):issues.append(prefix+'：源数值或单位无效')
        else:
            if row.get('mode') not in ('single','differential'):issues.append(prefix+'：端口模式无效')
            if not finite(row.get('impedance_ohm')):issues.append(prefix+'：参考阻抗无效')
            if row.get('mode')=='differential':
                negative={**row,'net':row.get('negative_net'),'component':row.get('negative_component'),'pins':row.get('negative_pins')}
                issues.extend(pin_issues(negative,inventory,prefix+'差分负端'))
                if row.get('negative_net')==row.get('net'):issues.append(prefix+'：差分正负网络相同')
    if kind=='dcir' and not any(row.get('kind')=='voltage' for row in records):issues.append('DCIR至少需要一个电压源')
    if kind=='si':
        setup=task.get('setup',{})
        if not finite(setup.get('start_hz'),inclusive=True) or not finite(setup.get('stop_hz')) or float(setup.get('stop_hz',0))<=float(setup.get('start_hz',0)):
            issues.append('SI扫频范围无效（单位Hz）')
        if not isinstance(setup.get('points'),int) or isinstance(setup.get('points'),bool) or setup['points']<2:issues.append('SI扫频点数至少为2')
    return list(dict.fromkeys(issues))


def confirm(task, section, user='local-user'):
    if task.get('schema_version')==2 and section!='stack':
        from simulation_parameters import review_issues
        raise ValueError('\n'.join(review_issues(task)))
    issues=stack_issues(task) if section=='stack' else task_issues(task)
    if issues:raise ValueError('\n'.join(issues))
    task.setdefault('confirmations',{})[section]=dict(sha256=fingerprint(snapshot(task,section)),user=user,
        confirmed_at=datetime.now(timezone.utc).isoformat())


def operation_plan(task):
    if task.get('schema_version')==2:
        from simulation_parameters import review_issues
        raise ValueError('\n'.join(review_issues(task)))
    issues=task_issues(task)
    if not confirmed(task,'task'):issues.append('完整任务尚未确认')
    if issues:raise ValueError('\n'.join(issues))
    return dict(schema_version=SCHEMA_VERSION,task_id=task['task_id'],task_sha256=fingerprint(snapshot(task,'task')),
                state='configuration_only',native_verified=False,solver='siwave_dcir' if task['task_type']=='dcir' else 'hfss_3d_layout',
                operations=[dict(action='assign_layer',source_id=l['id'],target_id=task['mapping'][l['id']],
                                 thickness_um=layer_um(l),material=copy.deepcopy(task['materials'][l['material']])) for l in task['layers']]+
                           [dict(action='configure_'+task['task_type'],records=copy.deepcopy(task['dc_sources'] if task['task_type']=='dcir' else task['si_ports']),setup=copy.deepcopy(task['setup']))])
