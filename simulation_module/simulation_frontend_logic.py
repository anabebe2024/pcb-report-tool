"""Pure browser draft operations, also executed under Node by regression tests."""

from simulation_electrical import JAVASCRIPT
from simulation_circuit import JAVASCRIPT as CIRCUIT_JS
from simulation_guidance import OUTPUTS
from simulation_parameters import CURRENT_SOURCE_DEFAULT,EXECUTION_DEFAULTS
import json

LOGIC = JAVASCRIPT + CIRCUIT_JS + r'''
const SimCore = (() => {
 const outputChoices=@@OUTPUTS@@;
 const currentSourceDefault=@@CURRENT_SOURCE_DEFAULT@@;
 const executionDefaults=@@EXECUTION_DEFAULTS@@;
 const factors={um:1,'μm':1,'µm':1,mm:1000,cm:10000,mil:25.4,inch:25400,nm:.001,m:1000000};
 const object=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
 const numeric=(v,min=0)=>['string','number'].includes(typeof v)&&/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(String(v).trim())&&Number.isFinite(Number(v))&&Number(v)>=min;
 const um=r=>{const value=numeric(r.thickness)&&Number(r.thickness)>0&&factors[r.unit]?Number(r.thickness)*factors[r.unit]:NaN;return Number.isFinite(value)&&value>0?value:null;};
 const decodeText=bytes=>new TextDecoder('utf-8',{fatal:true}).decode(bytes);
 function normalize(input){
  if(!object(input)||![1,2].includes(input.schema_version))throw Error('任务JSON版本须为1或2');
  const t=structuredClone(input);
  for(const k of ['layers','dc_sources','si_ports','si_pairs','component_rules']){if(t[k]===undefined)t[k]=[];if(!Array.isArray(t[k])||!t[k].every(object))throw Error(k+'应为记录列表')}
  for(const k of ['materials','mapping','inventory','setup','design','confirmations','project','boundaries','execution','parameter_modes','parameter_sources']){if(t[k]===undefined)t[k]={};if(!object(t[k]))throw Error(k+'应为对象')}
  if(!t.layers.every(r=>typeof r.id==='string'&&r.id&&typeof r.name==='string')||new Set(t.layers.map(r=>r.id)).size!==t.layers.length)throw Error('层身份无效或重复');
  if(!Object.values(t.materials).every(object)||!Object.values(t.mapping).every(v=>typeof v==='string'))throw Error('材料或映射结构无效');
  if(t.layers.some(r=>(r.roughness!==undefined&&!object(r.roughness))||(r.etch!==undefined&&!object(r.etch))))throw Error('轮廓及蚀刻属性应为对象');
  if(Object.values(t.materials).some(m=>m.frequency_table!==undefined&&(!Array.isArray(m.frequency_table)||!m.frequency_table.every(object))))throw Error('材料频率表应为记录列表');
  if(t.inventory.layers!==undefined&&(!Array.isArray(t.inventory.layers)||!t.inventory.layers.every(r=>object(r)&&typeof r.id==='string'&&r.id&&(r.order===undefined||Number.isInteger(r.order)))||new Set(t.inventory.layers.map(r=>r.id)).size!==t.inventory.layers.length))throw Error('设计层清单ID或顺序结构无效');
  if(t.inventory.nets!==undefined&&(!Array.isArray(t.inventory.nets)||!t.inventory.nets.every(v=>typeof v==='string'&&v)||new Set(t.inventory.nets).size!==t.inventory.nets.length))throw Error('网络清单无效');
  if(t.inventory.components!==undefined&&(!object(t.inventory.components)||!Object.values(t.inventory.components).every(v=>object(v)&&Object.values(v).every(n=>typeof n==='string'))))throw Error('器件引脚清单无效');
  if(t.inventory.component_details!==undefined&&(!object(t.inventory.component_details)||!Object.values(t.inventory.component_details).every(d=>object(d)&&object(d.pins||{})&&Object.values(d.pins||{}).every(object)&&object(d.source_model||{}))))throw Error('器件来源及引脚详情结构无效');
  if(!['dcir','si'].includes(t.task_type||'dcir'))throw Error('任务类型无效');
  t.task_type=t.task_type||'dcir';
  if(t.task_type==='dcir'&&!Object.hasOwn(t.project,'output_name')){
   t.project.output_name='simulation';t.parameter_sources['project.output_name']='模块文件名默认值：simulation，可修改';
  }
  if(t.task_type==='dcir')for(const [key,value] of Object.entries(executionDefaults))if(!Object.hasOwn(t.execution,key)){
   t.execution[key]=value.value;t.parameter_sources['execution.'+key]=value.source;
  }
  if(Object.keys(t.inventory).length)t.inventory.origin='external_unverified';
  if(t.schema_version===1)t.migration={from_version:1,review_required:true};
  for(const key of ['dc_sources','si_ports'])t[key]=t[key].map((r,i)=>({...Electrical.normalize(r),id:('id' in r?r.id:'legacy-'+key+'-'+i)}));
  for(const key of ['dc_sources','si_ports','si_pairs']){const ids=t[key].filter(r=>r.id!==undefined).map(r=>r.id);if(ids.some(id=>typeof id!=='string'||!id)||new Set(ids).size!==ids.length)throw Error(key+'记录ID无效或重复');}
  if(t.net_review!==undefined&&(!object(t.net_review)||!object(t.net_review.roles||{})||!Object.values(t.net_review.roles||{}).every(object)))throw Error('网络审核应为对象');if(t.net_review)delete t.net_review.confirmed_state;
  if(t.component_history!==undefined&&(!Array.isArray(t.component_history)||!t.component_history.every(object)))throw Error('器件历史应为记录列表');
  t.schema_version=2;t.confirmations={};return t;
 }
 function csv(text){
  text=text.replace(/^\uFEFF/,'');const rows=[];let row=[],cell='',quoted=false,closed=false;
  for(let i=0;i<text.length;i++){
   const c=text[i];
   if(quoted){if(c==='"'){if(text[i+1]==='"'){cell+='"';i++}else{quoted=false;closed=true}}else cell+=c;continue}
   if(c==='"'){if(cell||closed)throw Error('第'+(rows.length+1)+'记录：引号位置无效');quoted=true;continue}
   if(c===','||c==='\n'||c==='\r'){row.push(cell);cell='';closed=false;if(c!==','){if(c==='\r'&&text[i+1]==='\n')i++;if(row.some(v=>v!==''))rows.push(row);row=[]}continue}
   if(closed)throw Error('第'+(rows.length+1)+'记录：闭引号后应为分隔符');cell+=c;
  }
  if(quoted)throw Error('CSV引号未闭合');
  row.push(cell);if(row.some(v=>v!==''))rows.push(row);
  const header=rows.shift()?.map(v=>v.trim());if(!header?.length||header.some(v=>!v)||new Set(header).size!==header.length)throw Error('表头为空或重复');
  return {header,rows:rows.map((r,i)=>{if(r.length!==header.length)throw Error('第'+(i+2)+'记录：列数与表头不一致');return Object.fromEntries(header.map((k,j)=>[k,r[j]]))})};
 }
 function layerImport(text,file,id){const data=csv(text);for(const k of ['name','category','thickness','unit'])if(!data.header.includes(k))throw Error('缺少字段：'+k);
  if(!data.rows.length)throw Error('文件没有叠层记录');
  return data.rows.map((r,i)=>({...r,id:id(),status:'manual',source:{kind:'external',file_name:file,row:i+2,raw:structuredClone(r)}}));
 }
 function replaceLayers(t,rows){t.layers=rows;t.mapping={};t.confirmations={};}
 function restoreSourceThickness(t){
  const inv=t.inventory;if(inv.origin!=='odb_source_verified'||inv.design_sha256!==t.design.sha256||inv.step!==t.design.step)throw Error('请先重新读取并采用当前设计，才能恢复原始厚度');
  const byId=new Map((inv.layers||[]).map(r=>[r.id,r])),next=structuredClone(t),changes=[],skipped=[];
  for(const r of next.layers){const src=r.source||{},original=byId.get(src.record_id);
   if(src.kind!=='odb_source'||src.design_sha256!==inv.design_sha256||src.step!==inv.step||!original){skipped.push({id:r.id,name:r.name,reason:'非当前设计源层或人工新增／复制层'});continue;}
   const value=original.thickness_um;if(typeof value!=='number'||!Number.isFinite(value)||value<=0){skipped.push({id:r.id,name:r.name,reason:original.thickness_issue||'源文件未提供有效厚度'});continue;}
   const status=original.thickness_status==='candidate'?'candidate':'valid';if(um(r)===value&&r.status===status)continue;
   const before={thickness:r.thickness,unit:r.unit,status:r.status,acknowledged:r.acknowledged};r.thickness=String(value);r.unit='um';r.status=status;r.acknowledged=false;r.manual_revision=false;
   r.source.thickness=structuredClone(original.thickness_source||{});r.edit_history=[...(r.edit_history||[]),{kind:'restore_design_thickness',before,source:structuredClone(r.source.thickness)}];changes.push({id:r.id,name:r.name,before,after:{thickness:r.thickness,unit:r.unit,status}});
  }if(changes.length)next.confirmations={};return {task:next,changes,skipped};
 }
 function convert(r,unit){const value=um(r);if(value===null||!factors[unit])throw Error('厚度或单位无效');r.thickness=String(Number((value/factors[unit]).toPrecision(12)));r.unit=unit;}
 function displayLength(value,unit){return value===null||!factors[unit]?'—':String(Number((value/factors[unit]).toPrecision(10)));}
 function displayedThickness(r,unit){return um(r)===null?'':displayLength(um(r),unit);}
 function editDisplayedThickness(r,value,unit){
  if(!factors[unit])throw Error('显示单位无效');
  const draft={thickness:value,unit};
  if(String(value).trim()&&um(draft)===null)throw Error('厚度须为有限正数');
  if(String(value).trim()&&factors[r.unit]){convert(draft,r.unit);r.thickness=draft.thickness;}
  else {r.thickness=value;r.unit=unit;}
  r.status='manual';r.manual_revision=true;
 }
 function sectionBands(rows,proportional){
  const height=Math.max(420,rows.length*24), weights=rows.map(r=>proportional?(um(r)||0):1),sum=weights.reduce((a,b)=>a+b,0)||1;
  let y=24;return {height:height+48,bands:rows.map((r,i)=>{const h=height*weights[i]/sum,band={id:r.id,y,height:h};y+=h;return band;})};
 }
 function elevations(rows){let z=0;const out={};for(let i=rows.length-1;i>=0;i--){const h=um(rows[i]);out[rows[i].id]={bottom:z,top:h===null||z===null?null:z+h};z=out[rows[i].id].top}return out;}
 function move(rows,id,delta){const i=rows.findIndex(r=>r.id===id),j=i+delta;if(i>=0&&j>=0&&j<rows.length)[rows[i],rows[j]]=[rows[j],rows[i]];}
 function symmetryPairs(rows){
  const core=rows.filter(r=>r.category!=='solder_mask'),pairs=new Map();
  if(core.length<3||core.some((r,i)=>r.category!==(i%2?'dielectric':'metal'))||core.at(-1).category!=='metal')throw Error('层序尚未完整交替，不能建立上下对称关系');
  if(rows.some((r,i)=>r.category==='solder_mask'&&i!==0&&i!==rows.length-1))throw Error('阻焊位置异常，不能建立对称关系');
  core.forEach((r,i)=>pairs.set(r.id,core[core.length-1-i].id));
  if(rows[0]?.category==='solder_mask'&&rows.at(-1)?.category==='solder_mask'){pairs.set(rows[0].id,rows.at(-1).id);pairs.set(rows.at(-1).id,rows[0].id)}
  return pairs;
 }
 function selectLayers(rows,ids,id,anchor,toggle,range,visible){
  if(!rows.some(r=>r.id===id))throw Error('所选层不存在');
  const valid=new Set(rows.map(r=>r.id)),set=new Set(ids.filter(v=>valid.has(v)));
  if(range&&visible.includes(anchor)&&visible.includes(id)){
   if(!toggle)set.clear();const a=visible.indexOf(anchor),b=visible.indexOf(id);visible.slice(Math.min(a,b),Math.max(a,b)+1).forEach(v=>set.add(v));
  }else if(toggle){set.has(id)?set.delete(id):set.add(id);anchor=id;}
  else{set.clear();set.add(id);anchor=id;}
  return {ids:[...set],anchor};
 }
 function planLayerEdit(t,ids,patch,symmetric=false){
  const source=new Set(ids);if(!source.size||[...source].some(id=>!t.layers.some(r=>r.id===id)))throw Error('请选择有效层记录');
  const targets=new Set(source);
  if(symmetric){const pairs=symmetryPairs(t.layers);for(const id of source){if(!pairs.has(id))throw Error('所选阻焊没有对应侧，不能对称编辑');targets.add(pairs.get(id));}}
  const layerKeys=['material','fill_material','etch.enabled','etch.factor','roughness.enabled','roughness.model','roughness.radius_um','roughness.surface_ratio'];
  const materialKeys=['name','source','conductivity_s_m','permittivity','loss_tangent','model','reference_hz','epsilon_static','epsilon_infinite','relaxation_s','frequency_table','temperature_coefficient','reference_temperature_c'];
  if(!object(patch)||Object.keys(patch).some(k=>!['thickness','layer','material'].includes(k)))throw Error('不支持的批量字段');
  if(patch.layer&&(!object(patch.layer)||Object.keys(patch.layer).some(k=>!layerKeys.includes(k))))throw Error('不支持的层属性');
  if(patch.material&&(!object(patch.material)||Object.keys(patch.material).some(k=>!materialKeys.includes(k))))throw Error('不支持的材料属性');
  if(!patch.thickness&&!Object.keys(patch.layer||{}).length&&!Object.keys(patch.material||{}).length)throw Error('请至少勾选一个修改字段');
  const next=structuredClone(t),changes=[];
  for(const r of next.layers){if(!targets.has(r.id))continue;const before=structuredClone(r),beforeMaterial=structuredClone(next.materials[r.material]||{}),diff=[];
   if(patch.thickness){const {value,unit}=patch.thickness;editDisplayedThickness(r,value,unit);diff.push(['厚度',before.thickness+' '+before.unit,r.thickness+' '+r.unit]);}
   for(const [key,value] of Object.entries(patch.layer||{})){
    if((key.startsWith('etch.')||key.startsWith('roughness.')||key==='fill_material')&&r.category!=='metal')throw Error(r.name+'不适用导体分析参数，请按类别选择');
    if(key==='material'&&value!==''&&next.materials[value]?.category==='ansys_library'){
     const base=next.materials[value];if(!base.compatible_categories?.includes(r.category))throw Error('该ANSYS材料未提供当前层所需的电磁属性');
     const roleMaterial={...structuredClone(base),category:r.category},roleBase=value+'@'+r.category;let roleKey=roleBase,index=1;
     while(Object.hasOwn(next.materials,roleKey)&&JSON.stringify(next.materials[roleKey])!==JSON.stringify(roleMaterial))roleKey=roleBase+'-'+index++;
     if(!Object.hasOwn(next.materials,roleKey))next.materials[roleKey]=roleMaterial;
     diff.push([key,r.material,roleKey]);r.material=roleKey;continue;
    }
    if(key==='material'&&value!==''&&next.materials[value]?.category!==r.category)throw Error(r.name+'与材料模板类别不一致');
    if(key==='fill_material'&&value&&(!next.materials[value]||next.materials[value].category==='metal'))throw Error('填充材料必须为介质或阻焊');
    diff.push([key,get(r,key),value]);set(r,key,structuredClone(value));
   }
   if(Object.keys(patch.material||{}).length){
    const material=structuredClone(next.materials[r.material]||{category:r.category});
    for(const [key,value] of Object.entries(patch.material)){
     if(key==='conductivity_s_m'&&r.category!=='metal')throw Error('导电率只能批量应用于导体');
     if(['permittivity','loss_tangent','model','reference_hz','epsilon_static','epsilon_infinite','relaxation_s','frequency_table'].includes(key)&&r.category==='metal')throw Error('介质模型参数不能应用于导体');
     diff.push(['材料.'+key,material[key],value]);material[key]=structuredClone(value);
    }
    material.parameter_origin='user_edit';const base='material-'+r.id;let key=base,index=1;while(Object.hasOwn(next.materials,key))key=base+'-'+index++;next.materials[key]=material;r.material=key;
   }
   r.manual_revision=true;
   r.edit_history=[...(r.edit_history||[]),{kind:symmetric?'symmetric_edit':'layer_edit',before:{thickness:before.thickness,unit:before.unit,material:before.material,material_values:beforeMaterial,etch:before.etch,roughness:before.roughness,fill_material:before.fill_material,status:before.status,acknowledged:before.acknowledged},fields:structuredClone(diff)}];
   changes.push({id:r.id,name:r.name,mirrored:!source.has(r.id),diff});
  }
  next.confirmations={};return {task:next,changes};
 }
 function layerProblems(t){const issues=[],names=new Set();if(!t.layers.length)issues.push('至少需要一套叠层');
  for(const r of t.layers){const p=r.name||'未命名层';if(!r.name||names.has(r.name))issues.push(p+'：名称为空或重复');names.add(r.name);
   if(um(r)===null)issues.push(p+'：厚度或单位无效');
   if(!['valid','manual'].includes(r.status)&&!r.acknowledged)issues.push(p+'：候选或替代厚度尚未经用户确认');
   const m=t.materials[r.material];if(!m||m.category!==r.category){issues.push(p+'：请选择对应类别材料');continue}
   if(m.library_review_required)issues.push(p+'：ANSYS复杂或加密定义尚待原生解析，不能确认');
   const fields=r.category==='metal'?['conductivity_s_m']:['permittivity','loss_tangent'];
   for(const k of fields)if(!numeric(m[k])||(k!=='loss_tangent'&&Number(m[k])===0))issues.push(p+'：材料参数'+k+'无效');
   if(!m.source)issues.push(p+'：材料来源缺失');
   if(m.model&&!['constant','debye','table'].includes(m.model))issues.push(p+'：材料模型尚未适配');
   if(m.model&&m.model!=='constant'&&(!numeric(m.reference_hz)||Number(m.reference_hz)<=0))issues.push(p+'：频率模型缺少参考频率');
   if(m.model==='debye'&&(!numeric(m.epsilon_static)||!numeric(m.epsilon_infinite)||Number(m.epsilon_infinite)<=0||!numeric(m.relaxation_s)||Number(m.relaxation_s)<=0||Number(m.epsilon_static)<Number(m.epsilon_infinite)))issues.push(p+'：Debye模型参数不完整');
   if(m.model==='table'&&(!Array.isArray(m.frequency_table)||m.frequency_table.length<2||m.frequency_table.some((v,i,a)=>!numeric(v.hz)||Number(v.hz)<=0||!numeric(v.permittivity)||Number(v.permittivity)<=0||!numeric(v.loss_tangent)||(i>0&&Number(v.hz)<=Number(a[i-1].hz)))))issues.push(p+'：频率表须至少两点且频率递增');
   if(r.roughness?.enabled==='on'&&(!['huray','groisse'].includes(r.roughness.model)||!numeric(r.roughness.radius_um)||Number(r.roughness.radius_um)<=0||(r.roughness.model==='huray'&&(!numeric(r.roughness.surface_ratio)||Number(r.roughness.surface_ratio)<=0))))issues.push(p+'：粗糙度参数不完整');
   if(r.etch?.enabled==='on'&&(!numeric(r.etch.factor,-Infinity)||!String(r.etch.factor??'').trim()||Number(r.etch.factor)===0))issues.push(p+'：蚀刻因子无效');
  }
  const inner=t.layers.filter(r=>r.category!=='solder_mask');if(!inner.length||inner.some((r,i)=>r.category!==(i%2?'dielectric':'metal'))||inner.at(-1)?.category!=='metal')issues.push('金属与介质必须交替且以金属结束');
  if(inner.filter(r=>r.category==='metal').length<2)issues.push('至少需要两个金属层');
  if(t.layers.some((r,i)=>r.category==='solder_mask'&&i!==0&&i!==t.layers.length-1))issues.push('阻焊只能位于首尾');return issues;
 }
 function get(t,key){return key.split('.').reduce((v,k)=>v?.[k],t)}
 function set(t,key,value){const parts=key.split('.');let obj=t;for(const k of parts.slice(0,-1)){if(!object(obj[k]))obj[k]={};obj=obj[k]}obj[parts.at(-1)]=value;}
 function applicable(t,p){if(p.scope!=='all'&&p.scope!==t.task_type)return false;
  if(p.key==='boundaries.cutout')return t.boundaries.extent==='cutout';
  if(p.key==='boundaries.open_type')return t.boundaries.region==='open';
  if(p.key==='setup.adaptive_frequencies')return t.setup.adaptive_mode==='multi';
  if(p.key==='setup.adaptive_hz')return t.setup.adaptive_mode!=='multi';
  if(['setup.energy_error','setup.min_passes','setup.max_passes','setup.refinement'].includes(p.key)&&t.task_type==='dcir')return t.setup.adaptive==='on';
  if(p.key==='setup.interpolation_error')return t.setup.sweep_type==='interpolating';
  if(p.key==='setup.via_sides')return t.setup.via_mesh==='on';
  if(p.key==='setup.bondwire_sides')return t.setup.bondwire_mesh==='on';return true;
 }
 function parameterProblem(t,p){if(!applicable(t,p))return '';
  if(t.parameter_modes[p.key]!==undefined&&!['explicit','version_default'].includes(t.parameter_modes[p.key]))return '参数取值方式无效';
  if(t.parameter_modes[p.key]==='version_default')return p.allow_default?'待目标环境解析默认值':'此参数须由用户显式指定';
  const v=get(t,p.key);if(v===undefined||v===null||String(v).trim()==='')return '未配置';
  if(p.type==='output_set'){if(typeof v!=='string')return '资料选择格式无效';const ids=v.split(',').map(s=>s.trim()).filter(Boolean);return ids.length&&new Set(ids).size===ids.length&&ids.every(id=>outputChoices.some(([key,label,scope])=>id===key&&(scope==='all'||scope===t.task_type)))?'':'请选择适用于当前任务的资料；旧值不会被静默忽略';}
  if(['number','integer'].includes(p.type)){if(!numeric(v,p.minimum??0)||(p.type==='integer'&&!Number.isInteger(Number(v))))return '数值或单位无效';if(['setup.delta_s','setup.adaptive_hz'].includes(p.key)&&Number(v)<=0)return '必须大于0';}
  else if(typeof v!=='string')return '文本或选项格式无效';
  else if(p.type.includes('|')&&!p.type.split('|').includes(v))return '不支持的选项';
  if(p.key==='execution.directory'&&!/^[DE]:[\\/]/i.test(v))return '结果目录必须是D/E盘绝对路径';
  if(['setup.energy_error','setup.interpolation_error','setup.refinement'].includes(p.key)&&(Number(v)<=0||Number(v)>100))return '须在0至100%之间（不含0）';
  if(p.key==='setup.delta_s'&&Number(v)>1)return 'S参数误差阈值不能大于1';
  if(p.key==='project.engine'&&v!==(t.task_type==='dcir'?'siwave_dcir':'hfss_3d_layout'))return '分析引擎与任务类型不匹配';
  if(p.key==='setup.name'&&!/^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(v))return '以英文字母开头，仅使用字母、数字和下划线，最多64字符';
  return '';
 }
 function bindingIssue(row,inv,allowSameNet=false){return Electrical.binding(row,inv,allowSameNet);}
 function electricalProblems(t){return Electrical.issues(t);}
 function planLayerMapping(t){
  const targets=t.inventory.layers||[],draft=structuredClone(t),changes=[],unresolved=[],preserved=[],proposals=[];
  if(!targets.length||new Set(targets.map(r=>r.id)).size!==targets.length||new Set(targets.map(r=>r.order)).size!==targets.length||targets.some(r=>!r.id||!Number.isInteger(r.order)))throw Error('请先读取完整且身份唯一的设计层清单');
  const used=new Set(Object.values(t.mapping||{}).filter(Boolean)),name=v=>typeof v==='string'?v.trim().toLowerCase():'';
  for(const r of t.layers){if(t.mapping?.[r.id]){preserved.push({id:r.id,name:r.name,target:t.mapping[r.id]});continue;}
   const src=r.source||{},sameSource=src.kind==='odb_source'&&src.design_sha256===t.design.sha256&&src.design_sha256===t.inventory.design_sha256&&src.step===t.inventory.step&&src.step===t.design.step;
   const exact=sameSource?targets.filter(v=>v.id===src.record_id):[];
   if(src.kind==='odb_source'&&(!sameSource)){unresolved.push({id:r.id,name:r.name,reason:'源设计身份或设计单元不一致，需人工核对'});continue;}
   const matches=exact.length?exact:targets.filter(v=>name(v.name)&&name(v.name)===name(r.name)&&v.category===r.category);
   if(matches.length!==1||matches[0].category!==r.category){unresolved.push({id:r.id,name:r.name,reason:matches.length>1?'同名层不唯一':'没有唯一且材料类别一致的目标层'});continue;}
   proposals.push({id:r.id,name:r.name,target:matches[0].id,reason:exact.length?'设计源层ID一致':'唯一同名且材料类别一致'});
  }
  const counts=new Map();for(const r of proposals)counts.set(r.target,(counts.get(r.target)||0)+1);
  for(const r of proposals){if(used.has(r.target)||counts.get(r.target)>1){unresolved.push({...r,reason:'目标层已被占用或多条源层竞争同一目标'});continue;}draft.mapping[r.id]=r.target;changes.push(r);}
  if(mappingProblems(draft).includes('层映射方向交叉')){for(const r of changes)unresolved.push({...r,reason:'建议映射产生方向交叉，请人工核对'});draft.mapping=structuredClone(t.mapping);changes.length=0;}
  if(changes.length)draft.confirmations={};return {task:draft,changes,unresolved,preserved,issues:mappingProblems(draft)};
 }
 function mappingReview(t){
  const targets=t.inventory.layers||[],out=[],used=[],counts=new Map(),rows=[];
  for(const r of t.layers){const id=t.mapping[r.id];if(id)counts.set(id,(counts.get(id)||0)+1);}
  const invalid=targets.some(r=>!['metal','dielectric','solder_mask'].includes(r.category)||!Number.isInteger(r.order))||new Set(targets.map(r=>r.id)).size!==targets.length||new Set(targets.map(r=>r.order)).size!==targets.length;
  if(!targets.length)out.push('缺少设计层清单');if(invalid)out.push('设计层类别、ID或顺序不完整／重复');
  if(Object.keys(t.mapping).some(id=>!t.layers.some(r=>r.id===id)))out.push('层映射包含已不存在的源层');
  for(const r of t.layers){const id=t.mapping[r.id],target=targets.find(v=>v.id===id),reasons=[];
   if(!target){reasons.push(id?'目标层已不存在，请重新选择':'请选择目标层或点击一键配置');out.push(r.name+'未映射');}
   else{used.push(target);if(target.category!==r.category){reasons.push('材料类别不一致，请选择同类别层');out.push(r.name+'映射材料类别冲突');}if(counts.get(id)>1)reasons.push('目标层被重复使用，请调整对应关系');}
   if(invalid)reasons.push('设计层清单异常，请重新读取或核对原资料');rows.push({id:r.id,target:id||'',matched:!reasons.length,label:reasons.length?reasons.join('；'):'已匹配',reasons});
  }
  if(new Set(used.map(v=>v.id)).size!==used.length)out.push('目标层重复映射');
  if(targets.some(v=>!used.some(u=>u.id===v.id)))out.push('目标层未完全映射');
  const order=used.map(v=>v.order);if(order.length>1&&!order.every((v,i)=>!i||v>order[i-1])&&!order.every((v,i)=>!i||v<order[i-1])){out.push('层映射方向交叉');for(const r of rows.filter(r=>r.target)){r.matched=false;r.reasons.push('对应顺序交叉，请调整目标层');r.label=r.reasons.join('；');}}
  return {rows,issues:out,total:rows.length,matched:rows.filter(r=>r.matched).length,complete:rows.length>0&&out.length===0};
 }
 function mappingProblems(t){return mappingReview(t).issues;}
 function issues(t,catalog){const out=[...layerProblems(t).map(message=>({page:1,message})),...mappingProblems(t).map(message=>({page:2,message})),...electricalProblems(t).map(message=>({page:3,message}))];
  for(const p of catalog){const problem=parameterProblem(t,p);if(problem)out.push({page:p.key.startsWith('project.')?0:4,message:p.label+'：'+problem})}
  if((t.task_type==='si'||t.setup.adaptive==='on')&&Number(t.setup.max_passes)<Number(t.setup.min_passes))out.push({page:4,message:'最大迭代次数低于最小次数'});
  if(t.task_type==='si'&&numeric(t.setup.start_hz)&&numeric(t.setup.stop_hz)&&Number(t.setup.stop_hz)<=Number(t.setup.start_hz))out.push({page:4,message:'扫频终止频率必须高于起始频率'});
  if(t.task_type==='si'&&t.setup.spacing==='log'&&Number(t.setup.start_hz)<=0)out.push({page:4,message:'对数扫频起始频率必须大于0'});
  if(t.task_type==='si'&&t.setup.adaptive_mode==='multi'&&(String(t.setup.adaptive_frequencies||'').split(',').some(v=>!numeric(v)||Number(v)<=0)||new Set(String(t.setup.adaptive_frequencies||'').split(',').map(Number)).size<2))out.push({page:4,message:'多频自适应频率无效'});
  if(!t.design.sha256||t.design_selection?.unparsed)out.push({page:0,message:'ODB++尚未解析并核验文件身份'});
  if(t.inventory.origin!=='native_verified'||t.inventory.design_sha256!==t.design.sha256)out.push({page:2,message:'设计对象清单尚未通过原生核验'});
  const componentMessages=new Set(Circuit.ruleIssues(t));
  out.push(...Circuit.issues(t).map(message=>({page:componentMessages.has(message)||message.includes('建议无源器件')?0:3,message})));
  return out;
 }
 function capabilityIssues(t){return [{page:5,message:'ANSYS原生写入与求解尚未实现／验收，当前只保存配置；这属于后续程序能力，不要求用户在层映射页完成原生核验'}];}
 function nativeExecutionProblems(t){
  if(t.task_type!=='dcir')return [];
  const fields=[['via_plating_um','孔壁镀铜厚度 / μm'],['timeout_s','任务超时 / s']];
  if(t.dc_sources.some(r=>r.kind==='current'))fields.push(['current_parallel_ohm','电流源内部并联电阻 / Ω']);
  return fields.filter(([key])=>!numeric(t.execution[key])||Number(t.execution[key])<=0).map(([key,label])=>({page:4,field:key,message:label+'：请输入有限正数'+(key==='current_parallel_ohm'?'，或点击“恢复50 MΩ默认值”':'')}));
 }
 function draftIssues(t,catalog){return issues(t,catalog).filter(p=>p.message!=='设计对象清单尚未通过原生核验').concat(nativeExecutionProblems(t).filter(p=>p.field==='current_parallel_ohm'));}
 function snapshot(t){const c=structuredClone(t);for(const k of ['confirmations','view','notes','migration'])delete c[k];return c;}
 return {normalize,decodeText,csv,layerImport,replaceLayers,restoreSourceThickness,um,convert,displayLength,displayedThickness,editDisplayedThickness,sectionBands,elevations,move,symmetryPairs,selectLayers,planLayerEdit,layerProblems,get,set,applicable,parameterProblem,bindingIssue,electricalProblems,mappingProblems,mappingReview,planLayerMapping,issues,draftIssues,capabilityIssues,snapshot,currentSourceDefault,nativeExecutionProblems};
})();
'''.replace('@@OUTPUTS@@',json.dumps(OUTPUTS)).replace('@@CURRENT_SOURCE_DEFAULT@@',json.dumps(CURRENT_SOURCE_DEFAULT)).replace('@@EXECUTION_DEFAULTS@@',json.dumps(EXECUTION_DEFAULTS))
