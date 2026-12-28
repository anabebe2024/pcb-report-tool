"""Pure network-role and passive-component draft policy, not native execution."""
import copy
import json
import math
import re
from simulation_electrical import number,pin_list

UNITS={'R':{'ohm':1,'mohm':.001,'kohm':1000,'Mohm':1000000},'L':{'H':1,'mH':.001,'uH':1e-6,'nH':1e-9},'C':{'F':1,'mF':.001,'uF':1e-6,'nF':1e-9,'pF':1e-12}}
FIELDS=('component','part_number','design_sha256','design_step','mode','kind','positive_pins','negative_pins','R','R_unit','L','L_unit','C','C_unit','zero_confirmed')


def scalar(kind,value):
    if not isinstance(value,dict) or not isinstance(value.get('unit'),str) or value.get('unit') not in UNITS.get(kind,{}) or not number(value.get('value')):return None
    n=float(value['value'])*UNITS[kind][value['unit']]
    return n if math.isfinite(n) else None


def review_state(task):
    review=task.get('net_review',{});review=review if isinstance(review,dict) else {};roles=review.get('roles',{});roles=roles if isinstance(roles,dict) else {}
    return dict(design_sha256=task.get('design',{}).get('sha256'),step=task.get('design',{}).get('step',''),
                rows=[[n,(roles[n] if isinstance(roles.get(n),dict) else {}).get('role','unknown'),(roles[n] if isinstance(roles.get(n),dict) else {}).get('selected',False)] for n in task.get('inventory',{}).get('nets',[])])


def expanded(rule):
    r=copy.deepcopy(rule)
    if 'model' not in r and isinstance(r.get('rlc_type'),str) and r.get('rlc_type') in UNITS:r['model']={'kind':r['rlc_type'],r['rlc_type']:dict(value=r.get('value'),unit=r.get('unit'))}
    return r


def component_issues(task):
    out=[];seen=set();components=task.get('inventory',{}).get('components',{});details=task.get('inventory',{}).get('component_details',{})
    for raw in task.get('component_rules',[]):
        r=expanded(raw);name=r.get('component','');label=str(name)+'：'
        if not isinstance(name,str) or name not in components or name in seen:out.append(label+'器件不存在或规则重复');continue
        seen.add(name)
        if r.get('source_design_sha256') and r['source_design_sha256']!=task.get('design',{}).get('sha256'):out.append(label+'设计已变化，须重新核对')
        if r.get('mode')=='not_passive':continue
        if r.get('mode')=='exclude':
            if any(e.get('component')==name or e.get('reference_component')==name for e in task.get('si_ports' if task.get('task_type')=='si' else 'dc_sources',[])):out.append(label+'被排除器件仍被激励引用')
            continue
        if r.get('mode') not in ('original','rlc_override'):out.append(label+'参与方式无效');continue
        model=details.get(name,{}).get('source_model') if r['mode']=='original' else r.get('model')
        if not isinstance(model,dict) or not isinstance(model.get('kind'),str) or model.get('kind') not in UNITS:out.append(label+'缺少明确的R/L/C模型');continue
        kind=model['kind']
        for key in UNITS:
            if key in model:
                v=scalar(key,model[key])
                if v is None or (key in ('L','C') and key==kind and v<=0):out.append(label+key+'数值或单位无效')
        if task.get('task_type')=='dcir' and kind=='L' and 'R' not in model:out.append(label+'电感DCR未提供')
        if kind not in model:out.append(label+'主参数缺失')
        if scalar('R',model.get('R'))==0 and not r.get('zero_confirmed'):out.append(label+'零欧姆须明确确认')
        a,b=pin_list(r.get('positive_pins')),pin_list(r.get('negative_pins'))
        if not a or not b or len(set(a+b))!=len(a+b) or any(p not in components[name] for p in a+b):out.append(label+'端子引脚缺失、重叠或引用冲突')
    return out


def pending_components(task):
    roles=task.get('net_review',{}).get('roles',{})
    power={n for n,r in roles.items() if isinstance(r,dict) and r.get('role')=='power' and r.get('selected') is True}
    reviewed={r.get('component') for r in task.get('component_rules',[]) if isinstance(r.get('component'),str)}
    details=task.get('inventory',{}).get('component_details',{});out=[]
    for name,pins in task.get('inventory',{}).get('components',{}).items():
        source=details.get(name,{})
        model=source.get('source_model',{});candidate=bool(re.match(r'^[RCL]\d',name,re.I)) or (isinstance(model,dict) and isinstance(model.get('kind'),str) and model['kind'] in UNITS)
        nets={r.get('net') for r in source.get('pins',{}).values()} if source.get('pins') else set(pins.values())
        if candidate and power.intersection(nets) and name not in reviewed:out.append(name)
    return out


def circuit_issues(task):
    issues=component_issues(task)
    if task.get('task_type')!='dcir':return issues
    review=task.get('net_review',{});review=review if isinstance(review,dict) else {};roles=review.get('roles',{});roles=roles if isinstance(roles,dict) else {};nets=task.get('inventory',{}).get('nets',[])
    if review.get('confirmed_state')!=review_state(task):issues.append('电源和参考地网络尚未确认或已变化')
    if any(n not in nets or not isinstance(v,dict) or v.get('role') not in ('power','ground','other','unknown') or type(v.get('selected')) is not bool for n,v in roles.items()):issues.append('网络角色记录无效')
    if any(isinstance(v,dict) and v.get('selected') is True and v.get('role') not in ('power','ground') for v in roles.values()):issues.append('参与分析的网络必须明确电源或参考地角色')
    selected={role:{n for n,v in roles.items() if isinstance(v,dict) and v.get('role')==role and v.get('selected') is True} for role in ('power','ground')}
    if not selected['power'] or not selected['ground']:issues.append('至少选择一个电源和一个参考地网络')
    for name in pending_components(task):issues.append(name+'：电源关联的建议无源器件尚未核对处理方式')
    for r in task.get('dc_sources',[]):
        if r.get('kind')!='probe' and (r.get('net') not in selected['power'] or r.get('reference_net') not in selected['ground']):issues.append(str(r.get('name','连接'))+'：源负载未使用已选电源／参考地')
    return issues


JAVASCRIPT=r'''
const Circuit=(()=>{
 const units=@@UNITS@@,fields=@@FIELDS@@;
 function scalar(k,p){if(!p||!Object.hasOwn(units[k]||{},p.unit)||!['string','number'].includes(typeof p.value)||!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(String(p.value).trim()))return null;const n=Number(p.value)*units[k][p.unit];return Number.isFinite(n)&&n>=0?n:null;}

 const rulesVersion='network-roles-1';
 const control=/(?:^|[_./-])(?:EN|ENB|ENABLE|PG|PGOOD|GOOD|FAULT|ALERT|SENSE|SNS|REF|FB|MON|DET|OK|RESET|RST|CLK|SCLK|CS|TX|RX)(?:$|[_./\d-])/i;
 const ground=/(?:^|_)(?:GND(?:A|D|PWR|P|S|ISO)?|AGND|DGND|PGND|SGND)(?:$|[_./\d-])/i;
 const rail=/(?:^|[_/])(?:[+-]?\d+(?:[.P]\d+)?V(?:\d+)?(?:A|D)?|[PN]\d+V\d*)(?:$|[_/])/i;
 const supply=/^(?:[AD]?VDD(?:A|D|IO|Q|CORE|CPU|RTC|PLL|SDIO)?|[AD]?VCC(?:A|D|IO|INT|AUX|CORE)?|VCORE|PWR|POWER)(?:$|[_./\d])/i;
 const families=[['I²C',/(?:^|[_./])(?:I2C\w*|SDA|SCL)(?:$|[_\d])/i],['SPI',/(?:^|[_./])(?:SPI\w*|MOSI|MISO|SCLK)(?:$|[_\d])/i],['UART',/(?:^|[_./])(?:UART\w*|USART\w*)(?:$|[_\d])/i],['JTAG',/(?:^|[_./])(?:JTAG\w*|TCK|TMS|TDI|TDO|TRST)(?:$|[_\d])/i],['DDR',/(?:^|[_./])(?:DDR\w*|DQS|DQ|CKE)(?:$|[_\d])/i],['USB',/(?:^|[_./])USB\w*(?:$|[_\d])/i],['PCIe',/(?:^|[_./])(?:PCIE|PCIE\w+)(?:$|[_\d])/i],['Ethernet',/(?:^|[_./])(?:ETH\w*|RGMII|RMII|MDIO|MDC)(?:$|[_\d])/i],['CAN',/(?:^|[_./])CAN\w*(?:$|[_\d])/i],['LVDS/SERDES',/(?:^|[_./])(?:LVDS\w*|SERDES\w*)(?:$|[_\d])/i],['时钟',/(?:^|[_./])(?:CLK\w*|CLOCK\w*|XTAL\w*)(?:$|[_\d])/i],['复位/控制',/(?:^|[_./])(?:RESET\w*|RST\w*|EN|ENABLE|PGOOD|FAULT)(?:$|[_\d])/i],['GPIO',/(?:^|[_./])GPIO\w*(?:$|[_\d])/i]];
 function suggest(name){
  const n=String(name).trim(),isRail=rail.test(n)||supply.test(n)||/^(?:VBAT|VBUS|VSYS)(?:$|[_\d])/i.test(n),isGround=ground.test(n),family=families.find(([,pattern])=>pattern.test(n));
  if(control.test(n)&&(isRail||isGround))return {role:'unknown',level:'疑似',family:'控制/检测候选',reason:'供电或地名称同时含控制/检测标识，不能自动归类'};
  if(isGround)return {role:'ground',level:'明确建议',family:'参考地',reason:'命中常见地网络名称；不同地网保持独立'};
  if(isRail)return {role:'power',level:'明确建议',family:'电源',reason:'命中电压或供电域命名；不推算实际工作电压'};
  if(/^(?:VSS|VREF|VIN|VOUT|VTT|VPP|CHASSIS|EARTH)(?:$|[_\d])/i.test(n))return {role:'unknown',level:'疑似',family:'参考/供电候选',reason:'该名称也可能表示参考、电路信号或独立地，需人工判断'};
  if(family)return {role:'other',level:'明确建议',family:family[0],reason:'名称符合'+family[0]+'信号习惯；不代表协议已验证'};
  return {role:'unknown',level:'未知',family:'未确定',reason:'名称不足以判断'};
 }
 function recognize(nets){
  const index=new Map();for(const n of nets){const key=n.toUpperCase();index.set(key,index.has(key)?null:n);}
  const entries=Object.fromEntries(nets.map(n=>[n,suggest(n)])),pairs=[];
  for(const n of nets){
   if(['power','ground'].includes(entries[n].role))continue;
   const m=n.match(/^(.*?)(_(?:P|N)|_(?:DP|DM))$/i);if(!m)continue;
   const suffix=m[2].toUpperCase(),opposite={_P:'_N',_N:'_P',_DP:'_DM',_DM:'_DP'}[suffix],partner=index.get((m[1]+opposite).toUpperCase());
   if(!partner||['power','ground'].includes(entries[partner].role))continue;
   entries[n]={...entries[n],pair:partner,reason:entries[n].reason+'；找到同名根的差分伙伴，需核对真实连接'};
   if(['_P','_DP'].includes(suffix))pairs.push({positive:n,negative:partner,reason:'成对名称候选；未创建端口'});
  }return {rules_version:rulesVersion,entries,pairs};
 }
 function classify(t){
  const metadata=recognize(t.inventory.nets||[]),roles=structuredClone(t.net_review?.roles||{});
  for(const [n,hint] of Object.entries(metadata.entries)){
   const old=Object.hasOwn(roles,n)?roles[n]:null;if(old&&old.classification_origin!=='suggestion')continue;
   Object.defineProperty(roles,n,{value:{...old,role:hint.role,selected:old?.selected??false,classification_origin:'suggestion'},enumerable:true,writable:true,configurable:true});
  }return {review:{...(t.net_review||{}),roles},metadata};
 }
 function kind(name){return /^R\d/i.test(name)?'R':/^C\d/i.test(name)?'C':/^L\d/i.test(name)?'L':'other';}
 function expanded(raw){const r=structuredClone(raw);if(!r.model&&typeof r.rlc_type==='string'&&units[r.rlc_type])r.model={kind:r.rlc_type,[r.rlc_type]:{value:r.value,unit:r.unit}};return r;}
 function state(t){const roles=t.net_review?.roles||{};return {design_sha256:t.design.sha256,step:t.design.step||'',rows:(t.inventory.nets||[]).map(n=>[n,roles[n]?.role||'unknown',roles[n]?.selected??false])};}
 function netValid(t){const saved=t.net_review?.confirmed_state,current=state(t);return Boolean(saved)&&saved.design_sha256===current.design_sha256&&saved.step===current.step&&JSON.stringify(saved.rows)===JSON.stringify(current.rows);}
 function selected(t,role){return Object.entries(t.net_review?.roles||{}).filter(([n,r])=>r.role===role&&r.selected===true&&(t.inventory.nets||[]).includes(n)).map(([n])=>n);}
 function ruleIssues(t,rules=t.component_rules){const out=[],seen=new Set(),components=t.inventory.components||{},details=t.inventory.component_details||{};
  for(const raw of rules){const r=expanded(raw),n=r.component,label=String(n||'')+'：';if(typeof n!=='string'||!Object.hasOwn(components,n)||seen.has(n)){out.push(label+'器件不存在或规则重复');continue;}seen.add(n);
   if(r.source_design_sha256&&r.source_design_sha256!==t.design.sha256)out.push(label+'设计已变化，须重新核对');
   if(r.mode==='not_passive')continue;
   if(r.mode==='exclude'){if((t.task_type==='si'?t.si_ports:t.dc_sources).some(e=>e.component===n||e.reference_component===n))out.push(label+'被排除器件仍被激励引用');continue;}
   if(!['original','rlc_override'].includes(r.mode)){out.push(label+'参与方式无效');continue;}
   const m=r.mode==='original'?details[n]?.source_model:r.model;
   if(!m||typeof m.kind!=='string'||!units[m.kind]){out.push(label+'缺少明确的R/L/C模型');continue;}
   for(const k of ['R','L','C'])if(k in m){const v=scalar(k,m[k]);if(v===null||(['L','C'].includes(k)&&k===m.kind&&v<=0))out.push(label+k+'数值或单位无效');}
   if(t.task_type==='dcir'&&m.kind==='L'&&!('R' in m))out.push(label+'电感DCR未提供');if(!(m.kind in m))out.push(label+'主参数缺失');if(scalar('R',m.R)===0&&!r.zero_confirmed)out.push(label+'零欧姆须明确确认');
   const a=Electrical.pins(r.positive_pins),b=Electrical.pins(r.negative_pins);if(!a.length||!b.length||new Set([...a,...b]).size!==a.length+b.length||[...a,...b].some(p=>!Object.hasOwn(components[n],p)))out.push(label+'端子引脚缺失、重叠或引用冲突');
  }return out;
 }
 function pending(t){const power=new Set(selected(t,'power')),reviewed=new Set(t.component_rules.map(r=>r.component));return Object.entries(t.inventory.components||{}).filter(([n,pins])=>{const d=t.inventory.component_details?.[n]||{},candidate=kind(n)!=='other'||units[d.source_model?.kind],nets=d.pins?Object.values(d.pins).map(p=>p.net):Object.values(pins);return candidate&&!reviewed.has(n)&&nets.some(net=>power.has(net));}).map(([n])=>n);}
 function issues(t){const out=ruleIssues(t);if(t.task_type!=='dcir')return out;const roles=t.net_review?.roles||{},nets=t.inventory.nets||[];
  if(!netValid(t))out.push('电源和参考地网络尚未确认或已变化');if(Object.entries(roles).some(([n,r])=>!nets.includes(n)||!r||!['power','ground','other','unknown'].includes(r.role)||typeof r.selected!=='boolean'))out.push('网络角色记录无效');if(Object.values(roles).some(r=>r?.selected===true&&!['power','ground'].includes(r.role)))out.push('参与分析的网络必须明确电源或参考地角色');
  const power=selected(t,'power'),ground=selected(t,'ground');if(!power.length||!ground.length)out.push('至少选择一个电源和一个参考地网络');for(const n of pending(t))out.push(n+'：电源关联的建议无源器件尚未核对处理方式');for(const r of t.dc_sources)if(r.kind!=='probe'&&(!power.includes(r.net)||!ground.includes(r.reference_net)))out.push((r.name||'连接')+'：源负载未使用已选电源／参考地');return out;
 }
 function batch(t,rules,ids,patch){if(!ids.length)throw Error('请先选择器件');if(patch.mode!==undefined&&!['original','exclude','rlc_override','not_passive'].includes(patch.mode))throw Error('参与方式无效');const next=structuredClone(rules),changes=[];
  for(const n of ids){if(!Object.hasOwn(t.inventory.components||{},n))throw Error('器件不存在：'+n);const matches=next.filter(r=>r.component===n);if(matches.length>1)throw Error('重复规则须先清除：'+n);
   const old=matches[0],r=expanded(old||{component:n,id:'component:'+n});r.mode=patch.mode??r.mode??'rlc_override';r.source_design_sha256=t.design.sha256;if(r.mode==='original'&&['kind','R','L','C','reset_model'].some(k=>patch[k]!==undefined))throw Error('修改RLC参数时，请将参与方式改为参数覆盖');
   if(patch.kind&&r.model?.kind&&patch.kind!==r.model.kind&&!patch.reset_model)throw Error('切换模型类型须明确清除旧参数，不能静默改作寄生值');if(patch.reset_model&&r.model)for(const k of ['R','L','C'])delete r.model[k];
   if(patch.kind!==undefined){if(!units[patch.kind])throw Error('模型类型无效');r.model={...(r.model||{}),kind:patch.kind};}
   for(const k of ['R','L','C'])if(patch[k]!==undefined){if(scalar(k,patch[k])===null)throw Error(k+'数值或单位无效');r.model={...(r.model||{}),[k]:structuredClone(patch[k])};}
   for(const k of ['positive_pins','negative_pins','zero_confirmed'])if(k in patch)r[k]=structuredClone(patch[k]);
   if(patch.auto_terminals){const pins=Object.keys(t.inventory.components[n]),total=Object.keys(t.inventory.component_details?.[n]?.pins||t.inventory.components[n]).length;if(pins.length===2&&total===2){r.positive_pins=[pins[0]];r.negative_pins=[pins[1]];}}
   if(old)next[next.indexOf(old)]=r;else next.push(r);changes.push({component:n,before:old||null,after:r});
  }return {rules:next,changes};
 }
 function fromRows(t,rows,baseRules=t.component_rules){const seen=new Set(),next=[];for(const row of rows){const n=row.component;if(seen.has(n)||!Object.hasOwn(t.inventory.components||{},n))throw Error('器件不存在或重复：'+n);seen.add(n);if(row.design_sha256&&row.design_sha256!==t.design.sha256)throw Error('设计身份不匹配');if(row.design_step&&row.design_step!==(t.design.step||''))throw Error('设计单元不匹配');const part=t.inventory.component_details?.[n]?.part_number;if(row.part_number&&part&&row.part_number!==part)throw Error('料号不匹配：'+n);
  const patch={mode:row.mode||'rlc_override',reset_model:true,positive_pins:Electrical.pins(row.positive_pins),negative_pins:Electrical.pins(row.negative_pins)};if(patch.mode==='original')delete patch.reset_model;if(row.kind)patch.kind=row.kind;
  for(const k of ['R','L','C'])if(String(row[k]??'').trim())patch[k]={value:row[k],unit:row[k+'_unit']};
  if(row.zero_confirmed!==undefined&&row.zero_confirmed!==''){if(!['true','false'].includes(String(row.zero_confirmed)))throw Error('零值确认须为true/false');patch.zero_confirmed=String(row.zero_confirmed)==='true';}
  const old=baseRules.filter(r=>r.component===n);if(old.length>1)throw Error('存在重复器件规则：'+n);const value=batch(t,old,[n],patch);next.push(value.rules[0]);
 }return next;}
 function toRows(t,rules){return rules.map(raw=>{const r=expanded(raw),m=r.mode==='original'?{}:r.model||{},row={component:r.component,part_number:t.inventory.component_details?.[r.component]?.part_number||'',design_sha256:t.design.sha256||'',design_step:t.design.step||'',mode:r.mode,kind:m.kind||'',positive_pins:Electrical.pins(r.positive_pins).join(','),negative_pins:Electrical.pins(r.negative_pins).join(','),zero_confirmed:String(Boolean(r.zero_confirmed))};for(const k of ['R','L','C']){row[k]=m[k]?.value??'';row[k+'_unit']=m[k]?.unit||'';}return row;});}
 return {units,fields,scalar,suggest,recognize,classify,kind,expanded,state,netValid,selected,ruleIssues,issues,pending,batch,fromRows,toRows};
})();
'''.replace('@@UNITS@@',json.dumps(UNITS)).replace('@@FIELDS@@',json.dumps(FIELDS))
