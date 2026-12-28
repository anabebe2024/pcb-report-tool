"""SIwave pilot identity reconciliation; never infer a connection from its name alone."""
import math
import shlex
import hashlib
import re
from simulation_electrical import number


def solver_net_name(name):
    """Use stable ASCII aliases; callers must retain the original-name mapping."""
    return name if name.isascii() else 'SIMNET_'+hashlib.sha256(name.encode('utf8')).hexdigest()


def component_positions(text):
    """Read the native CMP export, using its declared length unit."""
    result=[];scale=None
    for line in text.splitlines():
        fields=shlex.split(line)
        if not fields:continue
        if fields[0]=='LENGTH_UNITS':
            scale=float(fields[1])*1000
            if not math.isfinite(scale) or scale<=0:raise ValueError('CMP长度单位无效')
        elif fields[0]=='X':
            if scale is None or len(fields)<11:raise ValueError('CMP引脚缺少长度单位或字段')
            x,y=float(fields[5])*scale,float(fields[6])*scale
            if not all(math.isfinite(v) for v in (x,y)):raise ValueError('CMP引脚位置无效')
            result.append(dict(ref=fields[-2],pin=fields[-1],net_id=int(fields[1]),x_mm=x,y_mm=y))
    if scale is None:raise ValueError('CMP未声明长度单位')
    return result


def match_position(rows,ref,x_mm,y_mm,label=None,tolerance_mm=2e-5):
    """Match physical evidence; never resolve coincident pads by list order."""
    if not all(math.isfinite(v) for v in (x_mm,y_mm,tolerance_mm)) or tolerance_mm<=0:
        raise ValueError('位置或容差无效')
    # Native coordinate conversion can shift a pad by ~14 nm; coincident candidates still fail.
    found=[p for p in rows if p['ref']==ref and math.hypot(p['x_mm']-x_mm,p['y_mm']-y_mm)<=tolerance_mm]
    if label is not None:
        exact=[p for p in found if p['pin']==label]
        if exact:found=exact
    if len(found)!=1:raise ValueError('物理引脚位置缺失或不唯一：'+ref)
    return dict(found[0])


def reconcile_net_names(expected_endpoints,native_membership):
    """Restore names only when actual component/pin membership proves identity."""
    changes={};used=set()
    for original,endpoints in expected_endpoints.items():
        wanted=set(map(tuple,endpoints))
        if not wanted:raise ValueError('网络缺少物理身份：'+original)
        matches=[name for name,pins in native_membership.items() if wanted<=set(map(tuple,pins))]
        if len(matches)!=1 or matches[0] in used:raise ValueError('网络身份缺失或冲突：'+original)
        native=matches[0];used.add(native);target=solver_net_name(original)
        if native!=target:
            if target in native_membership:raise ValueError('恢复名称将覆盖已有网络：'+original)
            changes[native]=target
    return changes


def source_endpoints(task,source_positions,native_positions,native_membership,component_mapping=None):
    """Resolve selected source pins and explicit references against native evidence."""
    result=[]
    for row in task['dc_sources']:
        kind=row['kind']
        if kind not in ('voltage','current') or row['unit']!=('V' if kind=='voltage' else 'A') or not number(row['value'],-math.inf if kind=='voltage' else 0):
            raise ValueError('原生试点仅接受有效的V电压源或A电流源')
        terminals=[]
        for prefix in ('','reference_'):
            net=row[prefix+'net'];ref=row.get(prefix+'component') or row['component']
            native_ref=(component_mapping or {}).get(ref,ref)
            available=native_membership.get(net,[])
            selected=row.get(prefix+'pins',[])
            pins=[]
            if selected:
                for identity in selected:
                    pos=source_positions[(ref,identity)]
                    pin=match_position(native_positions,native_ref,pos['x_mm'],pos['y_mm'],pos['label'])['pin']
                    matches=[p for p in available if p['ref']==native_ref and p['pin']==pin]
                    if len(matches)!=1:raise ValueError('原生引脚不属于指定网络：'+ref+'/'+pin)
                    pins.append(matches[0])
            elif prefix:
                pins=[p for p in available if p['ref']==native_ref]
            if not pins or len({(p['ref'],p['pin']) for p in pins})!=len(pins):
                raise ValueError('端子引脚缺失或重复：'+row['name'])
            if len({p['part'] for p in pins})!=1:raise ValueError('器件类型身份不唯一：'+ref)
            terminals.append(dict(ref=native_ref,part=pins[0]['part'],net=net,pins=[p['pin'] for p in pins]))
        result.append(dict(id=row['id'],name=row['name'],kind=row['kind'],value=row['value'],unit=row['unit'],positive=terminals[0],reference=terminals[1]))
    return result


def source_values(kind,value):
    """Native cap/L/R/Z/magnitude/phase; current R follows SIwave 2025 R2 Help p215."""
    if kind not in ('voltage','current') or not number(value,-math.inf if kind=='voltage' else 0):
        raise ValueError('源类型或幅值无效')
    return (0.,0.,5e7 if kind=='current' else 0.,0.,float(value),0.)


def saved_configuration(text):
    """Read 2025 R2's saved circuit records, never modify its project text."""
    block=text.split('B_CIRCUIT_ELEMENTS\n',1)[1].split('E_CIRCUIT_ELEMENTS',1)[0]
    sources={}
    for line in block.splitlines():
        if not line.startswith(('VSRC ','CSRC ')):continue
        f=shlex.split(line)
        if len(f)<19 or f[1] in sources:raise ValueError('原生源记录不完整或重复')
        sources[f[1]]=dict(kind='voltage' if f[0]=='VSRC' else 'current',value=float(f[10]),resistance=float(f[11]),ground=int(f[18]))
    terminals={}
    for name,body in re.findall(r'^B_CIRC_ELEM_PIN_INFO "([^"\n]+)"[^\n]*\n(.*?)^E_CIRC_ELEM_PIN_INFO',text,re.M|re.S):
        if name in terminals:raise ValueError('原生端子记录重复')
        ends={}
        for line in body.splitlines():
            f=shlex.split(line)
            if len(f)!=5 or f[0] in ends:raise ValueError('原生端子记录无效')
            ends[f[0]]=dict(mode=f[1],pin=f[2],ref=f[3],part=f[4])
        terminals[name]=ends
    groups={}
    for header,body in re.findall(r'^B_PIN_GROUP ([^\n]+)\n(.*?)^E_PIN_GROUP$',text,re.M|re.S):
        f=shlex.split(header);pins=shlex.split(body)
        if f[0] in groups or len(pins)!=int(f[1]) or len(set(pins))!=len(pins):raise ValueError('原生引脚组记录无效')
        groups[f[0]]=pins
    settings={}
    for key in ('DC_SIM_NAME','SIDIRECT_MIN_NUM_PASSES','SIDIRECT_MAX_NUM_PASSES','SIDIRECT_ENERGY_ERROR','SIDIRECT_ADAPTIVE_REFINE'):
        values={shlex.split(v)[0] for v in re.findall(r'^'+key+r' (.+)$',text,re.M)}
        if len(values)!=1:raise ValueError('原生求解参数缺失或冲突：'+key)
        settings[key]=values.pop()
    return dict(sources=sources,terminals=terminals,groups=groups,settings=settings)


def material_definitions(text):
    """Compare named properties, not SIwave's regenerated internal material IDs."""
    body=text.split('B_MATERIALS\n',1)[1].split('E_MATERIALS',1)[0];definitions={}
    for line in body.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):continue
        fields=shlex.split(line)
        if fields[0] in ('INSULATOR','CONDUCTOR') and len(fields)>=6:
            key=tuple(fields[:2]);value=tuple(fields[2:5]+fields[6:])
        else:key=('unparsed',line);value=line
        if key in definitions:raise ValueError('材料名称或定义重复')
        definitions[key]=value
    return definitions


def verify_configuration(plan,snapshot):
    """Require persisted magnitudes, physical bindings, ground and explicit settings."""
    rows=plan['sources'];ids=[r['id'] for r in rows];names=[r['name'] for r in rows]
    if not rows or len(set(ids))!=len(ids) or len(set(names))!=len(names) or plan['ground_source_id'] not in ids:
        raise ValueError('执行计划缺少源、唯一身份或理想参考源')
    for row in plan['sources']:
        if row['unit']!=('V' if row['kind']=='voltage' else 'A'):raise ValueError('源单位不一致')
        actual=snapshot['sources'][row['name']]
        if actual['kind']!=row['kind'] or not math.isclose(actual['value'],float(row['value']),rel_tol=1e-12,abs_tol=1e-12):
            raise ValueError('源数值或类别不一致：'+row['name'])
        resistance=actual['resistance']
        if not math.isfinite(resistance) or resistance<0 or (row['kind']=='current' and resistance==0):
            raise ValueError('源电阻无效，电流源并联电阻不能为0：'+row['name'])
        ground=1 if row['id']==plan['ground_source_id'] else 0
        if actual['ground']!=ground:raise ValueError('理想参考端不一致：'+row['name'])
        for key,expected in [('POS',row['positive']),('REF',row['reference'])]:
            terminal=snapshot['terminals'][row['name']][key]
            if terminal['ref']!=expected['ref'] or terminal['part']!=expected['part']:raise ValueError('端子器件身份不一致')
            pins=[terminal['pin']] if terminal['mode']=='PIN' else snapshot['groups'][terminal['pin']] if terminal['mode']=='PINGROUP' else []
            if set(pins)!=set(expected['pins']):raise ValueError('端子引脚集合不一致：'+row['name'])
    settings=snapshot['settings'];setup=plan['setup']
    for key,expected in [('DC_SIM_NAME',setup['name']),('SIDIRECT_MIN_NUM_PASSES',setup['min_passes']),('SIDIRECT_MAX_NUM_PASSES',setup['max_passes']),('SIDIRECT_ADAPTIVE_REFINE','1')]:
        if settings[key]!=expected:raise ValueError('求解设置未保存：'+key)
    if not math.isclose(float(settings['SIDIRECT_ENERGY_ERROR']),float(setup['energy_error']),abs_tol=1e-12):raise ValueError('能量误差不一致')
    return True
