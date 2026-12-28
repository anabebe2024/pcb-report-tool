"""Electrical review contract and parity-tested Python/browser validators; no native API."""
import copy
import json
import math
import re

COMMON=('name','net','component','pins','reference_net','reference_component','reference_pins')
DC_REQUIRED=('name','kind',*COMMON[1:],'value','unit')
SI_REQUIRED=('name','mode',*COMMON[1:],'impedance_ohm')
DC_FIELDS=(*DC_REQUIRED,'distribution','current_direction','ground_terminal','contact_radius_um','notes')
SI_FIELDS=(*SI_REQUIRED,'port_number','port_type','deembed','renormalize','renormalize_ohm','notes')
SI_PAIR_FIELDS=('name','positive_port','negative_port','differential_ohm','common_ohm')
MESSAGES={
    'empty':'尚未配置连接','name':'名称为空或重复','binding':'网络、器件或引脚未绑定设计对象',
    'pins':'引脚为空、重复或格式无效','reference':'信号／源正端不能与参考端使用同一网络（电压探针可跨同网络测压降）',
    'terminals':'测量两端不能绑定完全相同的引脚组','duplicate':'重复物理端口或源定义冲突','kind':'源类型无效','value':'源数值或单位无效',
    'distribution':'电流负载须明确总电流／逐引脚电流','direction':'电流方向须明确draw或inject',
    'contact':'接触半径须为有限正数','ground':'请明确至少一个源端子作为理想零电位参考',
    'ground_kind':'只有源可以指定理想参考端，不能使用探针','ground_value':'参考端须为none、positive或negative',
    'voltage':'DCIR至少需要一个电压源或电流源','mode':'旧差分行须拆为两个单端物理端口，再显式配对',
    'port_type':'首版仅支持引脚绑定Circuit；Coax／Edge尚未适配','impedance':'单端参考阻抗须为有限正数',
    'deembed':'Circuit去嵌尚未适配，请明确选择off','renormalize':'重归一化须明确on／off及有效阻抗',
    'port_number':'端口号必须为1至端口总数的不重复整数','basis':'请选择single_ended或mixed_mode输出',
    'pair_empty':'混模输出至少需要一个差分配对','pair_name':'差分配对名称为空或重复',
    'pair_ports':'配对须引用两个不同且未被其他配对占用的物理端口',
    'pair_reference':'配对两端须使用不同信号网络和相同参考网络','pair_impedance':'差模及共模阻抗须分别明确为有限正数',
}
DECIMAL=re.compile(r'^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$',re.I)


def contract():
    return dict(revision=2,dc_fields=list(DC_FIELDS),si_fields=list(SI_FIELDS),pair_fields=list(SI_PAIR_FIELDS),
                dc_required=list(DC_REQUIRED),si_required=list(SI_REQUIRED),messages=MESSAGES)


def pin_list(value):
    if isinstance(value,str):return [p.strip() for p in value.split(',') if p.strip()]
    if isinstance(value,list) and all(isinstance(p,str) for p in value):return [p.strip() for p in value if p.strip()]
    return []


def normalize_connection(row):
    result=copy.deepcopy(row)
    for key in ('pins','reference_pins','negative_pins'):
        if key in result:result[key]=pin_list(result[key])
    return result


def number(value,minimum=0,positive=False):
    if isinstance(value,bool) or not isinstance(value,(str,int,float)) or not DECIMAL.fullmatch(str(value).strip()):return False
    n=float(value)
    return math.isfinite(n) and (n>minimum if positive else n>=minimum)


def binding_issue(row,inventory,allow_same_net=False):
    for prefix in ('','reference_'):
        pins=pin_list(row.get(prefix+'pins'))
        if not pins or len(set(pins))!=len(pins):return MESSAGES['pins']
        net=row.get(prefix+'net');component=row.get(prefix+'component')
        if not isinstance(net,str) or not isinstance(component,str) or net not in inventory.get('nets',[]) or not component or any(inventory.get('components',{}).get(component,{}).get(p)!=net for p in pins):return MESSAGES['binding']
    if not allow_same_net and row.get('net')==row.get('reference_net'):return MESSAGES['reference']
    if row.get('component')==row.get('reference_component') and set(pin_list(row.get('pins')))==set(pin_list(row.get('reference_pins'))):return MESSAGES['terminals']
    return ''


def electrical_issues(task):
    si=task.get('task_type')=='si';rows=task.get('si_ports' if si else 'dc_sources',[]);inventory=task.get('inventory',{})
    out=[];names=set();physical=set();ground=0;numbers=[]
    if not rows:out.append(MESSAGES['empty'])
    for index,r in enumerate(rows):
        prefix=f'第{index+1}连接：'
        def add(code):out.append(prefix+MESSAGES[code])
        name=r.get('name');name=name.strip() if isinstance(name,str) else ''
        if not name or name in names:add('name')
        names.add(name)
        error=binding_issue(r,inventory,not si and r.get('kind')=='probe')
        if error:out.append(prefix+error)
        endpoints=sorted(json.dumps([r.get(p+'net'),r.get(p+'component'),sorted(pin_list(r.get(p+'pins')))],ensure_ascii=False,separators=(',',':')) for p in ('','reference_'))
        key=tuple(endpoints) if si else (str(r.get('kind')),tuple(endpoints))
        if si or r.get('kind')!='probe':
            if key in physical:add('duplicate')
            physical.add(key)
        if si:
            if r.get('mode')!='single':add('mode')
            if r.get('port_type')!='circuit':add('port_type')
            if not number(r.get('impedance_ohm'),positive=True):add('impedance')
            if r.get('deembed')!='off':add('deembed')
            if r.get('renormalize') not in ('off','on') or (r.get('renormalize')=='on' and not number(r.get('renormalize_ohm'),positive=True)):add('renormalize')
            value=r.get('port_number');numbers.append(float(value) if number(value,1) else None)
        else:
            kind=r.get('kind')
            if kind not in ('voltage','current','probe'):add('kind')
            if kind in ('voltage','current') and (not number(r.get('value'),-math.inf if kind=='voltage' else 0) or r.get('unit')!=('V' if kind=='voltage' else 'A')):add('value')
            if kind=='current':
                if r.get('distribution') not in ('total','distributed'):add('distribution')
                if r.get('current_direction') not in ('draw','inject'):add('direction')
            if r.get('contact_radius_um') is not None and str(r.get('contact_radius_um')).strip() and not number(r['contact_radius_um'],positive=True):add('contact')
            terminal=r.get('ground_terminal') or 'none'
            if terminal not in ('none','positive','negative'):add('ground_value')
            elif terminal!='none':
                if kind=='probe':add('ground_kind')
                else:ground+=1
    if si:
        if any(n is None or not n.is_integer() for n in numbers) or sorted(n for n in numbers if n is not None)!=list(range(1,len(rows)+1)):out.append(MESSAGES['port_number'])
        basis=task.get('setup',{}).get('output_basis')
        if basis not in ('single_ended','mixed_mode'):out.append(MESSAGES['basis'])
        pairs=task.get('si_pairs',[]);by_id={r.get('id'):r for r in rows if isinstance(r.get('id'),str) and r['id']};used=set();pair_names=set()
        if basis=='mixed_mode' and not pairs:out.append(MESSAGES['pair_empty'])
        for i,pair in enumerate(pairs):
            prefix=f'第{i+1}配对：';name=pair.get('name','')
            if not isinstance(name,str) or not name.strip() or name.strip() in pair_names:out.append(prefix+MESSAGES['pair_name'])
            pair_names.add(name.strip() if isinstance(name,str) else '')
            pos=pair.get('positive_port');neg=pair.get('negative_port')
            if not isinstance(pos,str) or not isinstance(neg,str) or pos==neg or pos not in by_id or neg not in by_id or pos in used or neg in used:out.append(prefix+MESSAGES['pair_ports'])
            else:
                a,b=by_id[pos],by_id[neg]
                if a.get('net')==b.get('net') or a.get('reference_net')!=b.get('reference_net'):out.append(prefix+MESSAGES['pair_reference'])
            used.update(v for v in (pos,neg) if isinstance(v,str))
            if not number(pair.get('differential_ohm'),positive=True) or not number(pair.get('common_ohm'),positive=True):out.append(prefix+MESSAGES['pair_impedance'])
    else:
        if not any(r.get('kind') in ('voltage','current') for r in rows):out.append(MESSAGES['voltage'])
        if ground<1:out.append(MESSAGES['ground'])
    return out


JAVASCRIPT = r'''
const Electrical=(()=>{
 const contract=@@CONTRACT@@,messages=contract.messages;
 const pins=value=>Array.isArray(value)?(value.every(p=>typeof p==='string')?value.map(p=>p.trim()).filter(Boolean):[]):typeof value==='string'?value.split(',').map(p=>p.trim()).filter(Boolean):[];
 const number=(v,min=0,positive=false)=>['string','number'].includes(typeof v)&&/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(String(v).trim())&&Number.isFinite(Number(v))&&(positive?Number(v)>min:Number(v)>=min);
 function normalize(row){const r=structuredClone(row);for(const key of ['pins','reference_pins','negative_pins'])if(key in r)r[key]=pins(r[key]);return r;}
 function binding(row,inv,allowSameNet=false){for(const pre of ['','reference_']){const list=pins(row[pre+'pins']);if(!list.length||new Set(list).size!==list.length)return messages.pins;const net=row[pre+'net'],c=row[pre+'component'];if(typeof net!=='string'||typeof c!=='string'||!inv.nets?.includes(net)||!c||list.some(p=>inv.components?.[c]?.[p]!==net))return messages.binding;}if(!allowSameNet&&row.net===row.reference_net)return messages.reference;if(row.component===row.reference_component&&JSON.stringify(pins(row.pins).sort())===JSON.stringify(pins(row.reference_pins).sort()))return messages.terminals;return '';}
 function issues(t){const si=t.task_type==='si',rows=si?t.si_ports||[]:t.dc_sources||[],inv=t.inventory||{},out=[],names=new Set(),physical=new Set(),numbers=[];let ground=0;
  if(!rows.length)out.push(messages.empty);
  rows.forEach((r,i)=>{const prefix='第'+(i+1)+'连接：',add=code=>out.push(prefix+messages[code]),name=typeof r.name==='string'?r.name.trim():'';
   if(!name||names.has(name))add('name');names.add(name);const error=binding(r,inv,!si&&r.kind==='probe');if(error)out.push(prefix+error);
   const key=(si?'':String(r.kind)+':')+JSON.stringify(['','reference_'].map(p=>JSON.stringify([r[p+'net']??null,r[p+'component']??null,pins(r[p+'pins']).sort()])).sort());
   if(si||r.kind!=='probe'){if(physical.has(key))add('duplicate');physical.add(key);}
   if(si){if(r.mode!=='single')add('mode');if(r.port_type!=='circuit')add('port_type');if(!number(r.impedance_ohm,0,true))add('impedance');if(r.deembed!=='off')add('deembed');if(!['off','on'].includes(r.renormalize)||(r.renormalize==='on'&&!number(r.renormalize_ohm,0,true)))add('renormalize');numbers.push(number(r.port_number,1)?Number(r.port_number):null);}
   else {if(!['voltage','current','probe'].includes(r.kind))add('kind');if(['voltage','current'].includes(r.kind)&&(!number(r.value,r.kind==='voltage'?-Infinity:0)||r.unit!==(r.kind==='voltage'?'V':'A')))add('value');
    if(r.kind==='current'){if(!['total','distributed'].includes(r.distribution))add('distribution');if(!['draw','inject'].includes(r.current_direction))add('direction');}
    if(String(r.contact_radius_um??'').trim()&&!number(r.contact_radius_um,0,true))add('contact');const terminal=r.ground_terminal||'none';if(!['none','positive','negative'].includes(terminal))add('ground_value');else if(terminal!=='none'){if(r.kind==='probe')add('ground_kind');else ground++;}
   }
  });
  if(si){if(numbers.some(n=>!Number.isInteger(n))||[...numbers].sort((a,b)=>a-b).some((n,i)=>n!==i+1))out.push(messages.port_number);
   const basis=t.setup?.output_basis;if(!['single_ended','mixed_mode'].includes(basis))out.push(messages.basis);const pairs=t.si_pairs||[],byId=new Map(rows.filter(r=>r.id).map(r=>[r.id,r])),used=new Set(),pairNames=new Set();if(basis==='mixed_mode'&&!pairs.length)out.push(messages.pair_empty);
   pairs.forEach((r,i)=>{const prefix='第'+(i+1)+'配对：',name=typeof r.name==='string'?r.name.trim():'';if(!name||pairNames.has(name))out.push(prefix+messages.pair_name);pairNames.add(name);const pos=r.positive_port,neg=r.negative_port;if(pos===neg||!byId.has(pos)||!byId.has(neg)||used.has(pos)||used.has(neg))out.push(prefix+messages.pair_ports);else{const a=byId.get(pos),b=byId.get(neg);if(a.net===b.net||a.reference_net!==b.reference_net)out.push(prefix+messages.pair_reference);}used.add(pos);used.add(neg);if(!number(r.differential_ohm,0,true)||!number(r.common_ohm,0,true))out.push(prefix+messages.pair_impedance);});
  }else{if(!rows.some(r=>['voltage','current'].includes(r.kind)))out.push(messages.voltage);if(ground<1)out.push(messages.ground);}
  return out;
 }
 function csv(rows,fields){const quote=v=>'"'+String(Array.isArray(v)?v.join(','):v??'').replace(/"/g,'""')+'"';return [fields.join(','),...rows.map(r=>fields.map(k=>quote(r[k])).join(','))].join('\r\n');}
 return {contract,pins,normalize,binding,issues,csv};
})();
'''.replace('@@CONTRACT@@',json.dumps(contract(),ensure_ascii=False))
