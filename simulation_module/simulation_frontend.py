"""Offline design-review frontend, independent from the PCB application's Tk theme.

Design method: unslop by Damir Sokolovsky (@heydamir), CC BY 4.0.
https://heydamir.design/unslop - retain this attribution in adaptations.
"""
import json
from simulation_model import new_task
from simulation_io import load_task
from simulation_parameters import upgrade_task,parameter_catalog
from simulation_frontend_logic import LOGIC
from simulation_frontend_bridge import BRIDGE,OFFLINE_BRIDGE
from simulation_circuit_ui import SCRIPT as CIRCUIT_UI
from simulation_dcir_workbench import integrated_script,integrated_style
from simulation_guidance import SCRIPT as GUIDANCE_UI
from simulation_environment_ui import SCRIPT as ENVIRONMENT_UI
from simulation_native_ui import SCRIPT as NATIVE_UI
from simulation_exchange_ui import SCRIPT as EXCHANGE_UI
from simulation_frontend_views import STYLE,EXTRA_STYLE,BODY


def sample_task():
    task=new_task();task['notes']='界面审核用合成示例，不是实测值或已完成的仿真配置'
    task['materials']={
        'cu':dict(name='铜 · 示例',category='metal',conductivity_s_m=58000000,source='合成示例'),
        'resin':dict(name='FR-4 · 示例',category='dielectric',permittivity=4.2,loss_tangent=.02,source='合成示例，待工程确认'),
        'mask':dict(name='阻焊 · 示例',category='solder_mask',permittivity=3.3,loss_tangent=.03,source='合成示例，待工程确认')}
    rows=[('SolderMask-Top','solder_mask',20,'mask'),('Metal-1','metal',35,'cu'),('Dielectric-1','dielectric',260,'resin'),
          ('Metal-2','metal',35,'cu'),('Dielectric-2','dielectric',750,'resin'),('Metal-3','metal',35,'cu'),
          ('Dielectric-3','dielectric',260,'resin'),('Metal-4','metal',35,'cu'),('SolderMask-Bottom','solder_mask',20,'mask')]
    task['layers']=[dict(id='example-'+str(i),name=name,category=category,thickness=str(thickness),unit='um',material=material,
                         status='manual',source={'kind':'synthetic'}) for i,(name,category,thickness,material) in enumerate(rows)]
    task=upgrade_task(task)
    task['project']['name']='四层板 · 合成示例'
    return task


def embedded_json(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')


def render_preview(task, material_catalog=None, bridge=None):
    task=upgrade_task(load_task(task))
    if material_catalog:
        material_catalog={**material_catalog,'materials':{key:{k:v for k,v in record.items() if k!='definition_raw'} for key,record in material_catalog.get('materials',{}).items()}}
    body=BODY
    if bridge:body=body.replace('原生接口未连接 · 不执行求解','本机服务已连接 · 原生任务按需启动').replace('独立审核稿 · 仅草稿配置 · 不修改原始测量和仿真工程','独立仿真模块 · 配置与导出不修改原设计')
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>仿真模块 · 参数配置审核</title>'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            'script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; img-src data:; '
            'frame-src \'self\'; connect-src '+("'self'" if bridge else "'none'")+'; base-uri \'none\'; form-action \'none\'">'
            '<style>'+STYLE+EXTRA_STYLE+integrated_style()+'</style></head><body>'+body+
            '<script type="application/json" id="initial-task">'+embedded_json(task)+'</script>'+
            '<script type="application/json" id="parameters">'+embedded_json(parameter_catalog())+'</script>'+
            '<script type="application/json" id="material-library">'+embedded_json(material_catalog or dict(materials={},files=[],errors=[],status='not_found'))+'</script>'+
            '<script type="application/json" id="bridge-settings">'+embedded_json(bridge)+'</script>'+
            '<script>'+BOOTSTRAP+'</script><script>'+LOGIC+(BRIDGE if bridge else OFFLINE_BRIDGE)+CIRCUIT_UI+integrated_script()+GUIDANCE_UI+ENVIRONMENT_UI+NATIVE_UI+EXCHANGE_UI+CONTROLLER+'</script></body></html>')


BOOTSTRAP = r'''
(function () {
 function failed(message) {
  var box=document.getElementById('startup-failure');
  if(!box){box=document.createElement('section');box.id='startup-failure';box.setAttribute('role','alert');document.body.insertBefore(box,document.body.firstChild);}
  box.textContent='页面启动失败：'+message+'。请保留这条错误，并提供浏览器版本；当前草稿不会自动覆盖已保存任务。';
 }
 window.addEventListener('error',function(e){failed(e.message||'脚本无法执行');});
 window.addEventListener('unhandledrejection',function(e){failed(e.reason&&e.reason.message||String(e.reason));});
 if(typeof Object.hasOwn!=='function')Object.hasOwn=function(object,key){return Object.prototype.hasOwnProperty.call(object,key);};
 if(typeof Array.prototype.at!=='function')Object.defineProperty(Array.prototype,'at',{value:function(index){index=Math.trunc(Number(index)||0);return this[index<0?this.length+index:index];},writable:true,configurable:true});
 // Task snapshots contain JSON-like values; retain undefined and nonfinite candidates.
 if(typeof globalThis.structuredClone!=='function')globalThis.structuredClone=function clone(value){
  if(value===null||typeof value!=='object')return value;
  if(Array.isArray(value))return value.map(clone);
  var out={};Object.keys(value).forEach(function(key){Object.defineProperty(out,key,{value:clone(value[key]),enumerable:true,writable:true,configurable:true});});return out;
 };
 if(globalThis.crypto&&typeof crypto.randomUUID!=='function'&&typeof crypto.getRandomValues==='function')crypto.randomUUID=function(){
  var bytes=crypto.getRandomValues(new Uint8Array(16));bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;
  return Array.from(bytes,function(v,i){return ([4,6,8,10].indexOf(i)>=0?'-':'')+v.toString(16).padStart(2,'0');}).join('');
 };
})();
'''


CONTROLLER = r'''
'use strict';
const $=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)];
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const catalog=JSON.parse($('#parameters').textContent), C=SimCore;
const materialLibrary=JSON.parse($('#material-library').textContent);
let task=C.normalize(JSON.parse($('#initial-task').textContent));
applyDefaultStackMaterials(task.layers);
let saved=structuredClone(task),selected=task.layers[0]?.id,page=0,timer;
let stackState={status:'未选择',name:'',error:''}, fileToken=0, importBusy=false, electricBusy=false,taskBusy=false;
let renderedPage=-1;const expanded=new Map();
const view={scaled:false,hidden:new Set(),unit:'mm',filter:'all',labels:true,elevations:true,symmetry:false,selection:new Set(),anchor:''},titles=['导入PCB设计','叠层与材料','层映射与设计对象','网络与激励','边界与求解设置','校验与任务审核','后处理数据输出'];
const descriptions=['选择设计 → 确认电源与参考地 → 核对器件参数','层表、剖面和材料属性联动；底面为Z=0，首行为板顶','对应真实设计层、网络与器件；未解析的对象不能自动确认','配置多组源负载或端口；所有连接均需绑定设计对象','常用参数直接配置，高级选项按任务展开','检查缺项、来源和适配能力，再保存本次审核记录','选择结果、配置输出内容并查看真实导出状态'];
const catNames={metal:'金属',dielectric:'介质',solder_mask:'阻焊'};
const uid=()=>crypto.randomUUID();
const options=(values,value)=>'<option value="">请选择</option>'+values.map(v=>{const [key,label]=Array.isArray(v)?v:[v,v];return `<option value="${esc(key)}" ${String(value)===String(key)?'selected':''}>${esc(label)}</option>`}).join('');
function notice(text){$('#toast').textContent=text;$('#toast').hidden=false;clearTimeout(timer);timer=setTimeout(()=>$('#toast').hidden=true,4200)}
function updateConfigurationStatus(){$('#configuration-status').textContent=task.task_type==='dcir'&&task.execution.acceptance==='workflow_test'?'流程测试配置；执行检查见第6页':catalog.filter(p=>['project.version','project.engine'].includes(p.key)).some(p=>C.parameterProblem(task,p))?'待选择目标版本／分析引擎':!task.design.sha256?'尚未导入设计':task.task_type==='dcir'&&!Circuit.netValid(task)?'请在第四步选择本次分析电源／参考地':task.task_type==='dcir'&&(Circuit.pending(task).length||Circuit.ruleIssues(task).length)?'待核对器件参数':'参数配置中';}
function changed(){updateConfigurationStatus();task.confirmations={};$('#save-state').textContent='草稿已修改';$('#task-name').textContent=task.project.name||'未命名任务';document.dispatchEvent(new CustomEvent('simulation:draft-changed'));}
function modal(title,html){$('#dialog').classList.remove('circuit-dialog');$('#dialog-title').textContent=title;$('#dialog-content').innerHTML=html;if(!$('#dialog').open)$('#dialog').showModal();installParameterHelp($('#dialog-content'));}
function input(label,value,attrs='',type='text'){return `<div class="field"><label>${esc(label)}<input type="${type}" value="${esc(value)}" ${attrs}></label></div>`}
function selectField(label,value,values,attrs=''){return `<div class="field"><label>${esc(label)}<select ${attrs}>${options(values,value)}</select></label></div>`}
function paramHTML(p){const problem=C.parameterProblem(task,p),value=C.get(task,p.key),mode=task.parameter_modes[p.key]||'explicit';const type=['number','integer'].includes(p.type)?'number':'text';
 const choices=p.key==='project.version'?p.type.split('|').map(v=>[v,v.split('.')[0]+' R'+v.split('.')[1]]):p.key==='project.engine'?Guidance.engines.filter(e=>e.scope===task.task_type).map(e=>[e.id,e.label]):p.type.split('|');
 const selectedOutputs=String(value||'').split(',').map(v=>v.trim()).filter(Boolean),availableOutputs=Guidance.outputs.filter(o=>(o.scope==='all'||o.scope===task.task_type)&&(task.task_type!=='dcir'||['project_copy','configuration_report','dcir_report','voltage_drop'].includes(o.id))),unknownOutputs=selectedOutputs.filter(id=>!availableOutputs.some(o=>o.id===id));
 const control=p.type==='output_set'?'<div class="output-choices">'+[...availableOutputs,...unknownOutputs.map(id=>({id,label:'旧任务勾选（此处未支持，请取消并到第七步选择）：'+id}))].map(o=>`<label><input type="checkbox" data-output="${esc(o.id)}" ${selectedOutputs.includes(o.id)?'checked':''}>${esc(o.id==='voltage_drop'&&task.execution.acceptance==='workflow_test'?'电压源电压／电流数据（本测试版）':o.label)}</label>`).join('')+'</div><p class="quiet-note">结果资料须在后续求解成功后生成；当前仅保存选择。</p>':p.type.includes('|')?`<select data-param="${esc(p.key)}" ${mode==='version_default'?'disabled':''}>${options([...choices,...(value&&!choices.some(c=>(Array.isArray(c)?c[0]:c)===value)?[[value,'旧值／不适用：'+value]]:[])],value)}</select>`:`<input type="${type}" ${type==='number'?'step="any"':''} data-param="${esc(p.key)}" value="${esc(value)}" ${mode==='version_default'?'disabled':''}>`;

 return `<div class="param"><label>${esc(p.label)} ${p.unit?'<span class="muted">/ '+esc(p.unit)+'</span>':''}</label>${control}<select class="mode" data-mode="${esc(p.key)}" aria-label="${esc(p.label)} 取值方式">${options(p.allow_default?[['explicit','显式设置'],['version_default','采用目标版本默认值']]:[['explicit','显式设置']],mode)}</select><p class="meta">来源：${esc(task.parameter_sources[p.key]||'未配置')} · 适用：${esc(p.scope==='all'?'DCIR / SI':p.scope.toUpperCase())}</p><p class="meta ${problem?'error':'ok'}">${esc(problem||'格式已检查')} · ${bridgeConfig?.dcir_workflow_test&&task.task_type==='dcir'&&['project.version','project.engine','setup.name','setup.adaptive','setup.energy_error','setup.min_passes','setup.max_passes','execution.directory','execution.existing','execution.timeout_s','execution.cancel','execution.outputs'].includes(p.key)?'原生流程测试已接入，执行前另行检查':'仅保存草稿；填写此高级项可能阻止本版执行'}</p></div>`;
}
function params(filter){const list=catalog.filter(p=>filter(p)&&C.applicable(task,p));return `<div class="parameters">${list.filter(p=>!p.advanced).map(paramHTML).join('')}</div>${list.some(p=>p.advanced)?'<details><summary>高级参数</summary><div class="parameters">'+list.filter(p=>p.advanced).map(paramHTML).join('')+'</div></details>':''}`;}
function bindParams(){all('[data-output]').forEach(el=>el.onchange=()=>{task.execution.outputs=all('[data-output]').filter(v=>v.checked).map(v=>v.dataset.output).join(',');task.parameter_sources['execution.outputs']='用户勾选';changed();renderPage()});all('[data-param]').forEach(el=>el.onchange=()=>{const p=catalog.find(p=>p.key===el.dataset.param);C.set(task,p.key,el.value);if(p.key==='project.design_step'){task.inventory={};task.mapping={};notice('设计步骤变化，请重新读取清单和映射')}if(p.key==='project.version'&&task.inventory.origin==='native_verified'){task.inventory.origin='external_unverified';task.inventory.native_verified=false;notice('目标版本变化，原生对象需重新核验；源资料保留')}task.parameter_sources[p.key]='用户输入';changed();renderPage()});all('[data-mode]').forEach(el=>el.onchange=()=>{task.parameter_modes[el.dataset.mode]=el.value;task.parameter_sources[el.dataset.mode]=el.value==='version_default'?'目标版本默认（待解析）':'用户显式设置';changed();renderPage()});}
function panel(title,body){return `<section class="panel"><div class="panel-head"><h2>${title}</h2></div><div class="body-pad">${body}</div></section>`;}
function design(){return panel('目标仿真环境（先确认）',params(p=>['project.version','project.engine'].includes(p.key))+environmentControls()+'<p class="quiet-note">版本选择只指定配置目标，不证明已安装、已授权或原生适配通过。2020–2021需独立旧版适配。</p><button class="button" id="engine-reference">查看AEDT分析引擎参考目录</button>')+bridgePanel()+networkPanel()+componentPanel()+`<details><summary>任务名称与目标环境</summary>`+panel('任务与目标环境',params(p=>p.key.startsWith('project.')&&!['project.version','project.engine'].includes(p.key)))+`</details><div class="divider"></div>`+panel('4 · 选择叠层配置数据来源',`<div class="source-options"><div class="source-option"><div><h3>使用设计文件中的层序</h3><p>读取设计原始厚度；缺失项留空，铜重换算值需确认，未配置材料按分类设置默认值，缺失阻焊厚度默认18μm。</p></div><button class="button" id="source-stack-home" ${task.inventory.origin==='odb_source_verified'?'':'disabled'}>建立叠层草稿</button></div><div class="source-option"><div><h3>自定义叠层文件输入</h3><p>支持标准Excel（.xlsx）、CSV（.csv）；任务JSON用于恢复完整配置</p></div><button class="button" id="choose-stack" ${importBusy?'disabled':''}>选择文件</button><span class="source-status ${stackState.status==='解析完成'?'ok':stackState.error?'error':''}" role="status">${stackState.status==='解析完成'?'✓ ':''}${esc(stackState.status)}</span><button class="button" id="preview-stack" ${stackState.status!=='解析完成'?'disabled':''}>预览／编辑</button></div><p class="small ${stackState.error?'error':'muted'}">${esc(stackState.name)} ${esc(stackState.error)}</p><div class="source-option"><div><h3>PCB报告／指定图片组</h3><p>保留有效数据读取接口，暂不接入PCB主软件</p></div><span class="source-status">待接入</span></div></div><p class="quiet-note">解析完成只表示表格已读入；材料匹配、层序及工程参数仍需审核。CSV采用UTF-8，表头：name、category、thickness、unit、material、notes</p>`);}

function libraryData(){return typeof materialLibrary==='undefined'?{materials:{},files:[],errors:[],status:'not_found'}:materialLibrary;}
function applyDefaultStackMaterials(rows,fillThickness=true){
 const names={metal:'copper',dielectric:'fr4_epoxy',solder_mask:'soldermask'};
 for(const row of rows){
  if(row.default_material_checked)continue;
  row.default_material_checked=true;
  if(!row.material){
   const matches=Object.values(libraryData().materials).filter(m=>m.name.toLowerCase()===names[row.category]&&m.library_status==='scalar');
   if(matches.length===1){const m=structuredClone(matches[0]);m.category=row.category;task.materials[m.id]=m;row.material=m.id;row.material_default_source='用户指定的分类默认材料 · '+m.name;}
  }
  if(fillThickness&&row.category==='solder_mask'&&!row.thickness){row.thickness='18';row.unit='um';row.status='manual';row.notes=(row.notes||'')+'；阻焊厚度18μm：用户指定默认值，并非设计实测';}
 }
}
function materialChoices(category){
 const local=Object.entries(task.materials).filter(([k,m])=>m.category===category).map(([k,m])=>[k,m.name||k]);
 const imported=Object.entries(libraryData().materials).filter(([k,m])=>m.compatible_categories?.includes(category)&&['scalar','incomplete'].includes(m.library_status)).sort((a,b)=>a[1].name.localeCompare(b[1].name)).map(([k,m])=>[k,m.name+' · ANSYS'+(m.library_status==='incomplete'?'（缺参数）':'')]);
 return [...local,...imported];
}
function restoreStackDefaults(maskOnly){
 const ids=activeLayerIds(),before=JSON.stringify(C.snapshot(task)),rows=task.layers.filter(r=>ids.includes(r.id)&&(!maskOnly||r.category==='solder_mask'));
 if(!rows.length)return notice('请先选择需要恢复的层');
 modal(maskOnly?'恢复默认阻焊厚度':'恢复分类默认材料',`<p>将修改所选${rows.length}层的${maskOnly?'阻焊厚度为18μm':'材料为分类默认模板'}，保留原值作为编辑历史。</p><button class="button primary" id="apply-stack-defaults">确认恢复</button>`);
 $('#apply-stack-defaults').onclick=()=>{
  if(before!==JSON.stringify(C.snapshot(task)))return notice('任务已变化，请重新预览');
  for(const row of task.layers.filter(r=>rows.some(v=>v.id===r.id))){
   row.edit_history=[...(row.edit_history||[]),{kind:'restore_user_defaults',before:{material:row.material,thickness:row.thickness,unit:row.unit}}];
   if(maskOnly){row.thickness='18';row.unit='um';row.status='manual';row.notes=(row.notes||'')+'；用户恢复默认阻焊厚度18μm';}
   else {row.material='';row.default_material_checked=false;applyDefaultStackMaterials([row],false);}
  }
  changed();$('#dialog').close();renderPage();
 };
}
function materialOptions(category,current){return options(materialChoices(category),current)+'<option value="__browse_ansys__">搜索全部ANSYS材料…</option>';}
function withLibraryChoice(t,patch){const key=patch.layer?.material,record=libraryData().materials[key];return record&&!t.materials[key]?{...t,materials:{...t.materials,[key]:structuredClone(record)}}:t;}
function openMaterialLibrary(targetId=selected,origin="installed"){
 const target=task.layers.find(r=>r.id===targetId),data=libraryData(),records=Object.values(data.materials).filter(m=>origin==='installed'?!m.material_origin:m.material_origin===origin),files=[...new Set(records.map(m=>m.library_origin.file_name))].sort();
 const statuses={scalar:'常数参数已读取',incomplete:'缺少参数',complex:'复杂模型待解析',encrypted:'加密定义待解析',not_applicable:'非本模块电磁参数'};
 modal('材料库',`<div class="actions">${[['installed','本机ANSYS库'],['user_library','导入的用户库'],['custom','自定义材料']].map(([id,label])=>`<button class="button" data-material-origin="${id}" aria-pressed="${origin===id}">${label}</button>`).join('')}<button class="button" id="import-amat">导入AMAT文件</button><button class="button" id="new-custom-material">新建常数材料</button></div><p>只读导入 ${records.length} 项 · ${data.files.length} 个库。${target?'当前目标：'+esc(target.name):'未选择目标层，仅浏览'}。选用时复制到任务，不修改原始材料库</p>${data.errors.length?'<p class="error">部分文件读取失败：'+data.errors.map(e=>esc(e.file+': '+e.error)).join('；')+'</p>':''}${!records.length?'<p>未发现材料库，请用独立启动器重新生成，或指定 --material-root</p>':''}<div class="material-search"><label>搜索材料<input id="material-search" placeholder="材料名，例如 copper / FR4" autocomplete="off"></label><label>材料库<select id="material-lib-filter"><option value="">全部库</option>${files.map(f=>'<option>'+esc(f)+'</option>').join('')}</select></label><label><input type="checkbox" id="material-role-filter" ${target?'checked':''} ${target?'':'disabled'}>仅当前层可关联</label></div><p class="small muted" id="material-result-count"></p><div class="material-results table-scroll"><table><thead><tr><th>材料</th><th>库</th><th>σ / S·m⁻¹</th><th>εr</th><th>tanδ</th><th>状态 / 操作</th></tr></thead><tbody id="material-results"></tbody></table></div><div class="material-pagination"><button class="button" id="material-prev">上一页</button><button class="button" id="material-next">下一页</button></div><pre id="material-detail" class="small"></pre>`);
 let index=0;
 function results(){const query=$('#material-search').value.trim().toLowerCase(),file=$('#material-lib-filter').value,role=$('#material-role-filter').checked;
  const matched=records.filter(m=>(!query||m.name.toLowerCase().includes(query))&&(!file||m.library_origin.file_name===file)&&(!role||m.compatible_categories?.includes(target?.category))).sort((a,b)=>a.name.localeCompare(b.name));
  index=Math.min(index,Math.max(0,Math.ceil(matched.length/60)-1));const slice=matched.slice(index*60,(index+1)*60);
  $('#material-result-count').textContent=`匹配 ${matched.length} 项 · 第 ${index+1} / ${Math.max(1,Math.ceil(matched.length/60))} 页 · 加密或复杂模型不会猜测数值`;
  $('#material-prev').disabled=index===0;$('#material-next').disabled=(index+1)*60>=matched.length;
  $('#material-results').innerHTML=slice.map(m=>`<tr><td><button class="button compact" data-material-info="${esc(m.id)}">${esc(m.name)}</button></td><td>${esc(m.library_origin.file_name)}</td><td>${esc(m.conductivity_s_m??'—')}</td><td>${esc(m.permittivity??'—')}</td><td>${esc(m.loss_tangent??'—')}</td><td>${esc(statuses[m.library_status]||m.library_status)}<button class="button compact" data-copy-material="${esc(m.id)}">复制为自定义</button><button class="button compact" data-export-material="${esc(m.id)}" ${m.library_status==='scalar'?'':'disabled'}>导出AMAT</button><button class="button compact" data-use-library="${esc(m.id)}" ${target&&m.compatible_categories?.includes(target.category)&&m.library_status!=='encrypted'?'':'disabled'}>选用</button></td></tr>`).join('')||'<tr><td colspan="6">没有匹配项</td></tr>';
  all('[data-copy-material]').forEach(b=>b.onclick=()=>customMaterialDialog(targetId,data.materials[b.dataset.copyMaterial]));all('[data-export-material]').forEach(b=>b.onclick=()=>exportMaterial(data.materials[b.dataset.exportMaterial]));all('[data-material-info]').forEach(b=>b.onclick=()=>{const m=data.materials[b.dataset.materialInfo];$('#material-detail').textContent=JSON.stringify({name:m.name,source:m.source,status:statuses[m.library_status],issues:m.library_issues,origin:m.library_origin,raw_electromagnetic_properties:m.properties_raw},null,2)});
  all('[data-use-library]').forEach(b=>b.onclick=async()=>{if(!task.layers.some(r=>r.id===targetId)){notice('目标层已变化，请重新选择');return}let m=data.materials[b.dataset.useLibrary];if(bridgeConfig&&m.library_review_required){try{m=(await exchangeAPI({operation:'material_detail',kind:'materials',id:m.id})).record;data.materials[m.id]=m;}catch(e){return notice(e.message)}}if(m.library_status!=='scalar'&&!confirm('此材料存在缺项或复杂模型；选用后仍保持待确认，是否继续？'))return;if(applyLayerEdit(activeLayerIds().includes(targetId)?activeLayerIds().filter(id=>m.compatible_categories.includes(task.layers.find(r=>r.id===id)?.category)):[targetId],{layer:{material:m.id}}))$('#dialog').close();});
 }
 all('[data-material-origin]').forEach(b=>b.onclick=()=>openMaterialLibrary(targetId,b.dataset.materialOrigin));$('#import-amat').onclick=()=>importUserMaterials(targetId);$('#new-custom-material').onclick=()=>customMaterialDialog(targetId);
 $('#material-search').oninput=()=>{index=0;results()};$('#material-lib-filter').onchange=$('#material-role-filter').onchange=()=>{index=0;results()};$('#material-prev').onclick=()=>{index--;results()};$('#material-next').onclick=()=>{index++;results()};results();
}
function activeLayerIds(){const valid=new Set(task.layers.map(r=>r.id));return [...(view.selection?.size?view.selection:new Set(selected?[selected]:[]))].filter(id=>valid.has(id));}
function layerColor(r){return {metal:'var(--copper)',dielectric:'var(--resin)',solder_mask:'var(--mask)'}[r.category]||'var(--muted)';}
function layerBasic(r){const attrs=`data-row="${esc(r.id)}"`;
 return input('名称',r.name,attrs+' data-field="name"')+
 selectField('类型',r.category,Object.entries(catNames),attrs+' data-field="category"')+
 '<div class="field"><label>材料模板<select '+attrs+' data-field="material">'+materialOptions(r.category,r.material)+'</select></label></div>'+
 input('厚度 / '+view.unit,C.displayedThickness(r,view.unit),`data-display-thickness="${esc(r.id)}"`,'number');
}
function layers(){
 const z=C.elevations(task.layers),problems=C.layerProblems(task),total=task.layers.reduce((sum,r)=>sum+(C.um(r)||0),0);
 const rows=task.layers.filter(r=>view.filter==='all'||r.category===view.filter);
 const selectedRow=task.layers.find(r=>r.id===selected);
 return `<div class="wizard-controls">
  <fieldset><legend>显示 Display</legend><label>表格记录<select id="layer-filter">${options([['all','全部物理叠层'],['metal','仅导体'],['dielectric','仅板内介质'],['solder_mask','仅阻焊']],view.filter)}</select></label></fieldset>
  <fieldset><legend>叠层 Stackup</legend><label>类型<select disabled title="当前仅支持逐层累计高度；Overlapping与Multizone尚未适配"><option>顺序叠压 · Laminate</option></select></label><label>统一显示单位<select id="stack-unit">${options(['mm','um','mil','inch'],view.unit)}</select></label></fieldset>
  <label class="wizard-symmetry"><input type="checkbox" id="symmetric-edit" ${view.symmetry?'checked':''}>对称编辑<span>只同步后续参数修改</span></label><div class="wizard-total"><span>${task.layers.some(r=>C.um(r)===null)?'已知厚度合计':'总厚度'}</span><strong class="mono">${C.displayLength(total,view.unit)} <small>${esc(view.unit)}</small></strong><span>${task.layers.filter(r=>r.category==='metal').length}层导体 · ${task.layers.length}条记录</span></div>
 </div>
 <div class="layer-wizard">
  <div class="wizard-main">
   <section class="panel wizard-grid"><div class="wizard-selection-tools"><button class="button compact" id="browse-material-library">ANSYS材料库 · ${Object.keys(libraryData().materials).length}</button><label>快速选择<select id="layer-select-scope"><option value="">请选择范围</option>${options([['visible','当前可见层'],['all','全部层'],['metal','全部导体'],['dielectric','全部介质'],['solder_mask','全部阻焊'],['none','取消选择']],'')}</select></label><span>已选 ${activeLayerIds().length} 层${activeLayerIds().some(id=>!rows.some(r=>r.id===id))?'（包含筛选隐藏层）':''}</span><button class="button compact" id="restore-design-thickness">恢复设计原始厚度</button><button class="button compact" id="restore-default-materials">恢复分类默认材料</button><button class="button compact" id="restore-default-mask">恢复默认阻焊厚度</button><button class="button compact" id="batch-edit" ${activeLayerIds().length?'':'disabled'}>批量编辑…</button><span>Ctrl多选 · Shift连续选择</span></div><div class="wizard-grid-title"><h2>叠层编辑器 <span>Layer table</span></h2><span>${rows.length} / ${task.layers.length}条 · 点选层以编辑</span></div>
    <div class="wizard-table-scroll"><table class="wizard-table"><thead><tr><th class="swatch-col" scope="col"><input type="checkbox" id="select-visible-layers" aria-label="选择当前可见层" ${rows.length&&rows.every(r=>activeLayerIds().includes(r.id))?'checked':''}></th><th class="visible-col" scope="col">显</th><th scope="col">名称</th><th scope="col">类型</th><th scope="col">材料</th><th scope="col">厚度</th><th scope="col" title="蚀刻设置，原生应用待适配">E</th><th scope="col" title="粗糙度设置，原生应用待适配">R</th><th scope="col">下界</th><th scope="col">上界</th></tr></thead><tbody>
    ${rows.map(r=>`<tr data-layer="${esc(r.id)}" tabindex="0" aria-label="选择 ${esc(r.name)}" aria-selected="${activeLayerIds().includes(r.id)}" class="${activeLayerIds().includes(r.id)?'selected':''} ${r.id===selected?'active-layer':''}">
     <td class="swatch-col wizard-select-cell"><span class="wizard-swatch ${esc(r.category)}" aria-hidden="true"></span><input type="checkbox" data-pick-layer="${esc(r.id)}" aria-label="选择 ${esc(r.name)}" ${activeLayerIds().includes(r.id)?'checked':''}></td>
     <td class="visible-col"><input type="checkbox" aria-label="剖面显示 ${esc(r.name)}" data-visible="${esc(r.id)}" ${view.hidden.has(r.id)?'':'checked'}></td>
     <td><input aria-label="${esc(r.name)} 名称" data-row="${esc(r.id)}" data-field="name" value="${esc(r.name)}"></td>
     <td><select aria-label="${esc(r.name)} 类型" data-row="${esc(r.id)}" data-field="category">${options(Object.entries(catNames),r.category)}</select></td>
     <td><select aria-label="${esc(r.name)} 材料" data-row="${esc(r.id)}" data-field="material">${materialOptions(r.category,r.material)}</select></td>
     <td><input type="number" step="any" aria-label="${esc(r.name)} 厚度 / ${esc(view.unit)}" data-display-thickness="${esc(r.id)}" value="${esc(C.displayedThickness(r,view.unit))}" ${C.um(r)===null?'class="field-error"':''} title="当前值 ${esc(r.thickness)} ${esc(r.unit)}"></td>
     ${['etch','roughness'].map((key,i)=>`<td class="wizard-flag">${r.category==='metal'?`<input type="checkbox" aria-label="${esc(r.name)} ${i?'粗糙度':'蚀刻'}" data-analysis="${esc(r.id)}" data-analysis-key="${key}" ${r[key]?.enabled==='on'?'checked':''}>`:'<span aria-label="不适用">—</span>'}</td>`).join('')}
     <td class="mono">${esc(C.displayLength(z[r.id].bottom,view.unit))}</td><td class="mono">${esc(C.displayLength(z[r.id].top,view.unit))}</td>
    </tr>`).join('')||'<tr><td colspan="10">当前筛选下没有记录，完整叠层仍保留</td></tr>'}</tbody></table></div>
    <div class="wizard-grid-foot"><span class="${problems.length?'warning':'ok'}">${problems.length?'待处理 '+problems.length+' 项':'层序基础检查通过'}</span><span>单位：${esc(view.unit)} · 底面Z=0，首行为板顶</span></div>
   </section>
   <section class="panel wizard-editor" id="layer-properties" tabindex="-1">${properties()}</section>
   <p class="wizard-note">${selectedRow&&!rows.includes(selectedRow)?'所选层被表格筛选隐藏；下方仍编辑该层。 ':''}显示筛选、剖面隐藏与单位切换不改变物理层或源数据；E / R为当前草稿参数，尚未应用至AEDT</p>
  </div>
  <aside class="panel wizard-section"><div class="wizard-grid-title"><h2>叠层剖面 <span>Stackup viewer</span></h2></div>
   <div class="wizard-section-options"><label><input type="checkbox" id="section-scale" ${view.scaled?'checked':''}>等比例</label><label><input type="checkbox" id="section-labels" ${view.labels?'checked':''}>层名</label><label><input type="checkbox" id="section-elevations" ${view.elevations?'checked':''}>分界线</label></div>
   <div class="wizard-section-legend"><span>介质 / 阻焊</span><span>导体</span></div>
   <div class="wizard-section-scroll"><svg id="crosssection" role="img" aria-label="介质与导体分列叠层剖面"></svg></div>
   <div class="wizard-section-caption"><span class="wizard-selected-name">${esc(selectedRow?.name||'未选层')}</span><span>${view.scaled?'等比例显示':'归一化显示 · 不代表真实厚度比例'}</span><span>点击剖面与层表双向定位</span></div>
  </aside>
 </div>`;
}
function properties(){
 const r=task.layers.find(r=>r.id===selected),i=task.layers.indexOf(r);
 const operations=[['insert-before','上方插层'],['insert-after','下方插层'],['copy-layer','复制层'],['delete-layer','删除层'],['move-up','上移'],['move-down','下移'],['reverse-layers','翻转层序']];
 const buttons=operations.map(([id,label])=>`<button class="button compact" data-layer-action="${id}" ${!r&&id!=='insert-after'?'disabled':''}>${activeLayerIds().length>1?({'delete-layer':'删除活动层','copy-layer':'复制活动层'}[id]||label):label}</button>`).join('');
 if(!r)return `<div class="wizard-layer-actions">${buttons}</div><p class="empty-message">没有选中层；可点击下方插层创建新记录</p>`;
 const m=task.materials[r.material]||{},metal=r.category==='metal';
 const material=(key,label,type='text')=>input(label,m[key]??'',`data-material-field="${key}"`,type);
 const layer=(path,label,value,type='text')=>input(label,value??'',`data-layer-path="${path}"`,type);
 return `<div class="wizard-editor-title"><h2>${activeLayerIds().length>1?'编辑活动层（多选请用批量编辑）':'编辑选中层'} <span>Edit selected</span></h2><strong>${esc(r.name)}</strong><span>当前值 ${esc(r.thickness)} ${esc(r.unit)}</span></div>
  <p class="quiet-note">${esc(r.notes||'')} ${r.source?.thickness?.raw_value?'设计原始属性：'+esc(r.source.thickness.attribute)+' = '+esc(r.source.thickness.raw_value)+' ['+esc(r.source.thickness.source_unit)+']':''}</p>
 <div class="wizard-editor-body">
<div class="wizard-layer-actions" aria-label="层操作">${buttons}</div>
  <fieldset class="wizard-property-group"><legend>基本属性</legend><div class="wizard-fields">${layerBasic(r)}<div class="wizard-readonly"><span>叠层位置</span><strong>${i===0?'顶侧':i===task.layers.length-1?'底侧':'内部'}</strong></div></div></fieldset>
  <fieldset class="wizard-property-group"><legend>材料</legend>${m.library_origin?'<p class="library-provenance">'+esc(m.library_origin.file_name)+' · '+esc(m.library_origin.version)+(m.library_review_required?' · 复杂模型待解析':'')+'</p>':''}<div class="wizard-fields">${material('name','材料名称')}${metal?material('conductivity_s_m','导电率 / S/m','number'):material('permittivity','介电常数','number')+material('loss_tangent','损耗正切','number')}${material('source','来源 / 版本')}</div><details><summary>材料模型与温度</summary><div class="wizard-fields">${metal?'':selectField('介质模型',m.model||'constant',['constant','debye','table'],'data-material-field="model"')+material('reference_hz','参考频率 / Hz','number')+material('epsilon_static','Debye静态介电常数','number')+material('epsilon_infinite','Debye无限频介电常数','number')+material('relaxation_s','Debye弛豫时间 / s','number')+'<div class="field"><label>频率表：Hz,介电常数,损耗<textarea data-frequency-table rows="3">'+esc((m.frequency_table||[]).map(v=>[v.hz,v.permittivity,v.loss_tangent].join(',')).join('\n'))+'</textarea></label></div>'}${material('temperature_coefficient','温度系数 / 1/°C','number')}${material('reference_temperature_c','参考温度 / °C','number')}</div></details></fieldset>
  <fieldset class="wizard-property-group"><legend>分析 Analysis</legend>${metal?`<label class="wizard-toggle"><input type="checkbox" data-analysis="${esc(r.id)}" data-analysis-key="etch" ${r.etch?.enabled==='on'?'checked':''}>蚀刻 Etch</label><details ${r.etch?.enabled==='on'?'open':''} data-analysis-detail="etch"><summary>蚀刻参数</summary>${layer('etch.factor','有符号蚀刻因子',r.etch?.factor,'number')}</details><label class="wizard-toggle"><input type="checkbox" data-analysis="${esc(r.id)}" data-analysis-key="roughness" ${r.roughness?.enabled==='on'?'checked':''}>粗糙度 Rough</label><details ${r.roughness?.enabled==='on'?'open':''} data-analysis-detail="roughness"><summary>粗糙度参数</summary>${selectField('模型',r.roughness?.model,['huray','groisse'],'data-layer-path="roughness.model"')}${layer('roughness.radius_um','球半径 / RMS / μm',r.roughness?.radius_um,'number')}${layer('roughness.surface_ratio','Huray表面积比',r.roughness?.surface_ratio,'number')}</details><details><summary>介质填充</summary>${selectField('填充材料',r.fill_material,Object.entries(task.materials).filter(([k,m])=>m.category!=='metal').map(([k,m])=>[k,m.name]),'data-layer-path="fill_material"')}</details>`:'<p class="quiet-note">蚀刻与导体粗糙度不适用于此材料类型</p>'}<button class="button compact" disabled title="逐层原生求解器选项尚未适配">Solver · 待适配</button></fieldset>
 </div><div class="wizard-evidence"><span>记录ID <code>${esc(r.id)}</code></span><span>来源 ${esc(r.source?.kind||'未记录')} · ${esc(r.status||'未记录')}</span><label><input type="checkbox" id="ack-layer" ${r.acknowledged?'checked':''}>确认采用候选 / 替代厚度</label></div>`;
}
function draw(){
 const layout=C.sectionBands(task.layers,view.scaled),svg=$('#crosssection');svg.setAttribute('viewBox',`0 0 280 ${layout.height}`);svg.style.height=layout.height+'px';
 let content='<defs><pattern id="dielectric-hatch" width="6" height="6" patternUnits="userSpaceOnUse"><path d="M-1 1L1 -1M0 6L6 0M5 7L7 5" stroke="currentColor" stroke-width=".6" opacity=".18"/></pattern></defs>';
 layout.bands.forEach(b=>{const r=task.layers.find(r=>r.id===b.id);if(view.hidden.has(r.id))return;const active=activeLayerIds().includes(r.id),metal=r.category==='metal',x=metal?140:16,w=metal?124:100,h=metal?Math.min(b.height,8):b.height,top=metal?b.y+(b.height-h)/2:b.y;
  if(view.elevations)content+=`<path d="M16 ${b.y}H264" class="wizard-elevation ${metal?'conductor':''}"/>`;
  content+=`<g data-section="${esc(r.id)}" role="button" tabindex="0" aria-label="选择 ${esc(r.name)}"><title>${esc(r.name)} · ${esc(r.thickness)} ${esc(r.unit)}</title><rect x="${x}" y="${b.y}" width="${w}" height="${Math.max(b.height,1)}" fill="transparent"/><rect x="${x}" y="${top}" width="${w}" height="${h}" fill="${layerColor(r)}" stroke="${active?'var(--accent)':'var(--line)'}" stroke-width="${active?2:1}"/>`;
  if(!metal&&r.category==='dielectric')content+=`<rect x="${x}" y="${top}" width="${w}" height="${h}" fill="url(#dielectric-hatch)"/>`;
  if(active)content+=`<path d="M4 ${b.y+b.height/2}H12" stroke="var(--accent)" stroke-width="2"/><rect x="${x-2}" y="${b.y}" width="${w+4}" height="${Math.max(b.height,2)}" class="wizard-band-selected"/>`;
  if(view.labels&&b.height>=16)content+=`<text x="${x+5}" y="${b.y+b.height/2+(metal?-8:4)}" class="wizard-band-label">${esc(r.name.length>18?r.name.slice(0,16)+'…':r.name)}</text>`;
  content+='</g>';
 });svg.innerHTML=content;
 all('[data-section]').forEach(g=>{g.onclick=()=>selectLayer(g.dataset.section,true);g.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();selectLayer(g.dataset.section,true)}}});
}
function selectLayer(id,scroll=false,event=null){
 const visible=task.layers.filter(r=>view.filter==='all'||r.category===view.filter).map(r=>r.id);const picked=C.selectLayers(task.layers,activeLayerIds(),id,view.anchor,Boolean(event?.ctrlKey||event?.metaKey),Boolean(event?.shiftKey),visible);view.selection=new Set(picked.ids);view.anchor=picked.anchor;selected=view.selection.has(id)?id:(picked.ids[0]||'');renderPage();const row=all('[data-layer]').find(el=>el.dataset.layer===id);if(scroll)row?.scrollIntoView({block:'nearest',inline:'nearest'});(row||$('#layer-properties'))?.focus({preventScroll:true});
}

function resetLayerTools(){view.selection=new Set();view.anchor='';view.symmetry=false;}
function disableSymmetry(){if(view.symmetry){view.symmetry=false;notice('层结构已修改，对称编辑已关闭；请核对后重新开启')}}
function applyLayerEdit(ids,patch){
 try{const plan=C.planLayerEdit(withLibraryChoice(task,patch),ids,patch,view.symmetry);task=plan.task;selected=ids[0];if(view.selection&&!view.selection.has(selected))view.selection=new Set([selected]);changed();renderPage();if(view.symmetry)notice('已修改 '+plan.changes.length+' 层（含对称层），原来源保留');return true;}
 catch(error){notice('未修改：'+error.message);renderPage();return false;}
}
function bindLayerSelection(){
 $('#symmetric-edit').onchange=e=>{if(e.target.checked){try{C.symmetryPairs(task.layers);view.symmetry=true;notice('对称编辑已开启：仅同步后续参数修改，不覆盖现有数据')}catch(error){notice(error.message);view.symmetry=false;}}else view.symmetry=false;renderPage();};
 all('[data-pick-layer]').forEach(el=>el.onclick=e=>{const visible=task.layers.filter(r=>view.filter==='all'||r.category===view.filter).map(r=>r.id);const picked=C.selectLayers(task.layers,activeLayerIds(),el.dataset.pickLayer,view.anchor,true,Boolean(e.shiftKey),visible);view.selection=new Set(picked.ids);view.anchor=picked.anchor;selected=view.selection.has(el.dataset.pickLayer)?el.dataset.pickLayer:(picked.ids[0]||'');renderPage()});
 $('#select-visible-layers').onchange=e=>{const ids=new Set(activeLayerIds());task.layers.filter(r=>view.filter==='all'||r.category===view.filter).forEach(r=>e.target.checked?ids.add(r.id):ids.delete(r.id));view.selection=ids;selected=ids.has(selected)?selected:([...ids][0]||'');renderPage()};
 $('#layer-select-scope').onchange=e=>{const scope=e.target.value;if(!scope)return;const rows=scope==='none'?[]:task.layers.filter(r=>scope==='all'||(scope==='visible'?(view.filter==='all'||r.category===view.filter):r.category===scope));view.selection=new Set(rows.map(r=>r.id));selected=rows[0]?.id||'';view.anchor=selected;renderPage()};
 $('#batch-edit').onclick=()=>openBatchEditor();
}
function openBatchEditor(initial={}){
 const ids=activeLayerIds(),rows=task.layers.filter(r=>ids.includes(r.id));if(!rows.length){notice('请先选择层');return}
 const metal=rows.every(r=>r.category==='metal'),nonmetal=rows.every(r=>r.category!=='metal'),same=new Set(rows.map(r=>r.category)).size===1;
 const fields=[{key:'thickness',label:'厚度 / '+view.unit,type:'number',get:r=>C.displayedThickness(r,view.unit)}];
 if(same)fields.push({key:'l.material',label:'材料模板',type:'select',choices:materialChoices(rows[0].category),get:r=>r.material});
 if(metal)fields.push({key:'m.conductivity_s_m',label:'导电率 / S/m',type:'number',get:r=>task.materials[r.material]?.conductivity_s_m});
 if(nonmetal)for(const [key,label] of [['permittivity','介电常数'],['loss_tangent','损耗正切']])fields.push({key:'m.'+key,label,type:'number',get:r=>task.materials[r.material]?.[key]});
 if(metal)for(const [key,label,choices] of [['etch.enabled','蚀刻开关',['off','on']],['etch.factor','有符号蚀刻因子'],['roughness.enabled','粗糙度开关',['off','on']],['roughness.model','粗糙度模型',['huray','groisse']],['roughness.radius_um','球半径 / RMS / μm'],['roughness.surface_ratio','Huray表面积比']])fields.push({key:'l.'+key,label,type:choices?'select':'number',choices,get:r=>C.get(r,key)});
 const common=f=>{const values=rows.map(r=>f.get(r));return values.every(v=>String(v??'')===String(values[0]??''))?values[0]??'':''};
 modal('批量编辑 · '+rows.length+'层',`<p>只应用勾选字段；未勾选的字段保持原值。${view.symmetry?'已开启对称编辑，将同时包含上下镜像层。':'对称编辑未开启，仅修改所选层。'}</p><p class="small muted">${rows.map(r=>esc(r.name)).join('、')}${same?'':' · 混合类别仅提供通用可用参数'}</p><div class="batch-fields">${fields.map((f,i)=>{const previous=initial[f.key],value=previous===undefined?common(f):previous;return `<div class="batch-field"><label><input type="checkbox" data-batch-check="${i}" ${previous===undefined?'':'checked'}>${esc(f.label)}</label>${f.type==='select'?`<select data-batch-value="${i}" aria-label="${esc(f.label)}">${options(f.choices,value)}</select>`:`<input type="number" step="any" data-batch-value="${i}" value="${esc(value)}" placeholder="各层不同或未配置" aria-label="${esc(f.label)}">`}</div>`}).join('')}</div><div class="batch-actions"><button class="button primary" id="preview-batch">预览修改</button></div>`);
 $('#preview-batch').onclick=()=>{
  const patch={},remember={};try{
   fields.forEach((f,i)=>{if(!all('[data-batch-check]').find(el=>el.dataset.batchCheck===String(i)).checked)return;const value=all('[data-batch-value]').find(el=>el.dataset.batchValue===String(i)).value;if(!value.trim())throw Error(f.label+'未填写');if(f.type==='number'&&!Number.isFinite(Number(value)))throw Error(f.label+'数值无效');remember[f.key]=value;
    if(f.key==='thickness')patch.thickness={value,unit:view.unit};else {const [target,...parts]=f.key.split('.'),key=parts.join('.');const section=target==='m'?'material':'layer';(patch[section]??={})[key]=value;}
   });
   const plan=C.planLayerEdit(withLibraryChoice(task,patch),ids,patch,view.symmetry),before=JSON.stringify(C.snapshot(task));
   const valueText=v=>v===undefined?'未配置':typeof v==='object'?JSON.stringify(v):String(v);
   modal('确认批量修改 · '+plan.changes.length+'层',`<p>选中 ${ids.length} 层；额外镜像 ${plan.changes.filter(r=>r.mirrored).length} 层。名称、ID、来源和层序不变</p><div class="table-scroll"><table><thead><tr><th>层</th><th>范围</th><th>字段</th><th>原值 → 新值</th></tr></thead><tbody>${plan.changes.flatMap(r=>r.diff.map(([key,old,value])=>`<tr><td>${esc(r.name)}</td><td>${r.mirrored?'对称联动':'选中层'}</td><td>${esc(key)}</td><td>${esc(valueText(old))} → ${esc(valueText(value))}</td></tr>`)).join('')}</tbody></table></div><div class="batch-actions"><button class="button" id="back-batch">返回编辑</button><button class="button primary" id="apply-batch">确认应用</button></div>`);
   $('#back-batch').onclick=()=>openBatchEditor(remember);
   $('#apply-batch').onclick=()=>{if(before!==JSON.stringify(C.snapshot(task))){notice('任务已变化，请重新预览；未应用旧修改');$('#dialog').close();return}task=plan.task;changed();$('#dialog').close();renderPage();notice('已批量修改 '+plan.changes.length+' 层，原值记录已保留')};
  }catch(error){notice('未修改：'+error.message)}
 };
}
function mapping(){const inv=task.inventory,targets=inv.layers||[],review=C.mappingReview(task);return `<div class="notice">${inv.origin==='synthetic'?'当前为合成示例，不是实际PCB。':targets.length?'设计层清单已读取，可以配置层对应关系。':'尚未读取设计，请先返回导入页读取资料。'}<details><summary>示例操作</summary><button class="button compact" id="sample-inventory">载入合成设计对象</button></details></div>`+panel('层映射',`<p class="${review.complete?'ok':'quiet-note'}"><strong>${review.complete?'层映射已完成':'层映射尚需调整'}</strong> · 已匹配${review.matched} / ${review.total}层。${review.complete?'唯一对应、材料类别和顺序检查已通过，无需逐层确认。':'请按行内提示选择目标层，或使用一键配置。'}</p><div class="tool-row"><button class="button primary" id="auto-layer-mapping" ${targets.length&&task.layers.length?'':'disabled'}>一键配置层映射</button><span class="quiet-note">保留已有映射，仅补充可唯一匹配的空项。</span></div><div class="table-scroll"><table><thead><tr><th>源层</th><th>目标层</th><th>映射检查结果</th></tr></thead><tbody>${task.layers.map((r,i)=>`<tr><td>${esc(r.name)}</td><td><select aria-label="${esc(r.name)} 目标层" data-map="${esc(r.id)}">${options(targets.map(t=>[t.id,t.name||t.id]),task.mapping[r.id])}</select></td><td class="${review.rows[i].matched?'ok':'error'}">${esc(review.rows[i].label)}</td></tr>`).join('')}</tbody></table></div>${review.issues.length?'<p class="error small">'+review.issues.map(esc).join('；')+'</p>':''}`)+`<div class="divider"></div>`+sourceMappingPanel()+`<p class="quiet-note">这里用于设置层的对应关系。自动导入ANSYS和运行仿真尚未开放。</p><div class="divider"></div>`+componentPanel();}
function autoLayerMapping(){try{const before=JSON.stringify(C.snapshot(task)),plan=C.planLayerMapping(task);modal('一键配置层映射 · 预览',`<p>新增${plan.changes.length}项，保留已有${plan.preserved.length}项，待人工处理${plan.unresolved.length}项。此操作只更新任务映射，不修改源文件，也不代表原生核验通过。</p><div class="table-scroll"><table><thead><tr><th>源层</th><th>目标层</th><th>匹配依据</th></tr></thead><tbody>${plan.changes.map(r=>`<tr><td>${esc(r.name)}</td><td>${esc(task.inventory.layers.find(v=>v.id===r.target)?.name||r.target)}</td><td>${esc(r.reason)}</td></tr>`).join('')}</tbody></table></div>${plan.unresolved.map(r=>'<p class="error">'+esc(r.name)+'：'+esc(r.reason)+'</p>').join('')}<details><summary>当前校验提示（${plan.issues.length}）</summary>${plan.issues.map(m=>'<p class="error">'+esc(m)+'</p>').join('')}</details>${!plan.changes.length?'<p>没有需要自动补充的映射；已有错误请在表中手动调整。</p>':''}<button class="button primary" id="apply-auto-mapping" ${plan.changes.length?'':'disabled'}>应用建议映射</button>`);$('#apply-auto-mapping').onclick=()=>{if(before!==JSON.stringify(C.snapshot(task)))return notice('任务已变化，请重新生成映射建议');task=plan.task;changed();$('#dialog').close();renderPage()};}catch(e){notice('未修改映射：'+e.message)}}
function bindingFields(r,i,prefix,title){const inv=task.inventory,nets=task.task_type==='dcir'&&r.kind!=='probe'&&Circuit.netValid(task)?Circuit.selected(task,prefix?'ground':'power'):inv.nets||[],components=Object.keys(inv.components||{}),pins=Object.entries(inv.components?.[r[prefix+'component']]||{}).filter(([pin,net])=>net===r[prefix+'net']).map(([pin])=>pin),values=Electrical.pins(r[prefix+'pins']);
 return `<h3>${title}</h3><div class="property-grid">${selectField('网络',r[prefix+'net'],[...nets,...(r[prefix+'net']&&!nets.includes(r[prefix+'net'])?[r[prefix+'net']]:[])],`data-electric="${i}" data-field="${prefix}net"`)}${selectField('器件',r[prefix+'component'],components,`data-electric="${i}" data-field="${prefix}component"`)}<div class="field"><label>引脚（Ctrl／Shift多选）<select multiple data-pins="${i}" data-field="${prefix}pins" aria-label="${title}引脚">${pins.map(p=>`<option value="${esc(p)}" ${values.includes(p)?'selected':''}>${esc(task.inventory.component_details?.[r[prefix+'component']]?.pins?.[p]?.label||p)} [${esc(p)}]</option>`).join('')}</select></label></div></div>`;
}
function connectionCSV(kind,rows){const fields=Electrical.contract[kind+'_fields'];modal('标准连接CSV · '+kind,'<p>UTF-8编码；引脚列表用逗号并将整个单元格加引号。名称必须唯一，绑定对象来自设计清单。空模板不含工程默认值。</p><p>DCIR：current必须填写distribution(total/distributed)、current_direction(draw/inject)；至少一个源显式指定ground_terminal。SI：mode=single，port_type=circuit，deembed=off；配对模板的端口引用填写唯一端口名称。旧模板缺项可进入草稿，但不能通过审核。</p><textarea id="csv-content" rows="12" style="width:100%" aria-label="连接CSV">'+esc(Electrical.csv(rows,fields))+'</textarea><button class="button" id="select-csv">全选CSV</button>');$('#select-csv').onclick=()=>{$('#csv-content').focus();$('#csv-content').select()};}
function electrical(){if(task.task_type==='dcir')return DCIRWorkbench.html;const si=task.task_type==='si',rows=si?task.si_ports:task.dc_sources;
 const field=(i,key,label,value,type='text')=>input(label,value,`data-electric="${i}" data-field="${key}"`,type);
 const choice=(i,key,label,value,values)=>selectField(label,value,values,`data-electric="${i}" data-field="${key}"`);
 return `<div class="notice">本步骤定义激励连接，不定义网格与扫频。设计清单：${task.inventory.origin==='synthetic'?'合成示例，未经原生核验':'待原生核验'} · ${task.inventory.nets?.length||0}网络。所有连接必须绑定实际网络、器件及引脚；自由文本不算验证。${task.inventory.binding_kind==='odb_source_index'?'当前引脚采用ODB++源索引（标签可能重名），尚未绑定ANSYS原生引脚。':''}</div><div class="tool-row"><button class="button" id="add-electric">新增${si?'物理端口':'源／负载／探针'}</button><button class="button" id="import-electric">导入连接CSV</button><button class="button" id="template-electric">标准模板／填写要求</button><button class="button" id="export-electric">预览当前CSV</button>${si?'<button class="button" id="number-ports">按当前顺序编号</button>':''}</div>${si?selectField('输出端口基底',task.setup.output_basis,[['single_ended','单端S参数'],['mixed_mode','混模S参数（显式差分配对）']],'id="output-basis"'):'<p class="quiet-note">电压单位V；电流幅值单位A，方向另选。参考网络不等于理想零电位；须明确源参考端；允许多个明确参考。探针无需电流分配。</p>'}
 ${rows.length?rows.map((r,i)=>`<section class="record"><div class="record-head"><h2>${i+1}. ${esc(r.name||'未命名连接')}</h2><span class="status">${esc(C.bindingIssue(r,task.inventory,!si&&r.kind==='probe')||'对象匹配；仍需检查完整参数')}</span><button class="button compact" data-copy-electric="${i}">复制</button><button class="button compact" data-remove-electric="${i}">删除</button></div><div class="record-body"><div class="property-grid">${field(i,'name','连接名称',r.name)}${si?field(i,'port_number','物理端口号（1…N）',r.port_number,'number')+choice(i,'mode','端口关系',r.mode,[['single','单端物理端口'],...(r.mode&&r.mode!=='single'?[[r.mode,'旧模式：须拆分为两个物理端口']]:[])])+field(i,'impedance_ohm','单端参考阻抗 / Ω',r.impedance_ohm,'number'):choice(i,'kind','源类型',r.kind,[['voltage','电压源'],['current','电流负载'],['probe','电压探针']])+(r.kind==='probe'?'':field(i,'value','源数值',r.value,'number')+choice(i,'unit','单位',r.unit,['V','A']))}</div><div class="divider"></div>${bindingFields(r,i,'',si?'信号端':'正端')}${bindingFields(r,i,'reference_','参考／回流端')}<div class="property-grid">${si?choice(i,'port_type','端口实现',r.port_type,[['circuit','引脚绑定Circuit'],...(r.port_type&&r.port_type!=='circuit'?[[r.port_type,'尚未适配：'+r.port_type]]:[])])+choice(i,'deembed','去嵌',r.deembed,[['off','关闭（开启尚未适配）'],...(r.deembed==='on'?[['on','旧值开启：尚未适配']]:[])])+choice(i,'renormalize','重归一化',r.renormalize,['off','on'])+(r.renormalize==='on'?field(i,'renormalize_ohm','重归一化阻抗 / Ω',r.renormalize_ohm,'number'):''):(r.kind==='current'?choice(i,'distribution','电流分配',r.distribution,[['total','引脚组总电流'],['distributed','每个所选引脚的电流']])+choice(i,'current_direction','电流方向',r.current_direction,[['draw','draw · 从板抽取'],['inject','inject · 向板注入']]):'')+choice(i,'ground_terminal','理想零电位端',r.ground_terminal||'none',[['none','不指定'],['positive','正端'],['negative','参考／负端']])+field(i,'contact_radius_um','接触半径 / μm（可空）',r.contact_radius_um,'number')}${field(i,'notes','连接说明',r.notes)}</div><p class="quiet-note">来源：${esc((r.source?.file_name||'用户输入')+(r.edited?'（有人工修订）':''))}；仅草稿，原生写入未接通。</p></div></section>`).join(''):'<div class="empty-message">尚无连接。先核对设计对象，再新增记录或查看标准模板；下一步仅浏览，不代表本页已通过。</div>'}
 ${si?panel('差分配对',`<p>每对引用两个已建立的单端物理端口，不能用一个“差分行”代替两个端口。阻抗由用户明确指定。</p><div class="tool-row"><button class="button" id="add-pair">新增配对</button><button class="button" id="template-pair">配对模板</button><button class="button" id="import-pair">导入配对CSV</button><button class="button" id="export-pair">预览配对CSV</button></div>${task.si_pairs.map((r,i)=>`<div class="record"><div class="property-grid">${input('配对名称',r.name,`data-pair="${i}" data-field="name"`)}${['positive_port','negative_port'].map((k,j)=>selectField(j?'负物理端口':'正物理端口',r[k],rows.map(p=>[p.id,p.name||p.id]),`data-pair="${i}" data-field="${k}"`)).join('')}${['differential_ohm','common_ohm'].map((k,j)=>input(j?'共模阻抗 / Ω':'差模阻抗 / Ω',r[k],`data-pair="${i}" data-field="${k}"`,'number')).join('')}<button class="button" data-remove-pair="${i}">删除配对</button></div></div>`).join('')}`):''}<div class="issue-list">${C.electricalProblems(task).map(p=>'<p class="error">'+esc(p)+'</p>').join('')||'<p class="ok">连接字段检查通过；不代表原生验收</p>'}</div>`;
}
function solver(){return `<div class="notice">${task.task_type==='si'?'HFSS 3D Layout · S参数提取':'SIwave DCIR · 流程测试配置'}。原生执行前会检查支持范围；未实现的参数不会被忽略</div>`+panel('边界与求解参数',params(p=>p.key.startsWith('setup.')||p.key.startsWith('boundaries.')))+`<div class="divider"></div>`+nativeSettings()+panel('执行与输出',params(p=>p.key.startsWith('execution.')));}
function audit(){return nativeAudit()+(task.task_type==='dcir'&&task.execution.acceptance==='workflow_test'?panel('任务与参数来源',`<p>本次是否可执行，以“检查执行参数”的本机回执为准。未支持的参数将阻止执行，不会被忽略。</p><details><summary>完整配置草稿</summary><pre>${esc(JSON.stringify(task,null,2))}</pre></details>`):auditDetails());}
function auditDetails(){const problems=C.draftIssues(task,catalog),capabilities=C.capabilityIssues(task);return `<div class="notice">${problems.length?'还有'+problems.length+'项草稿问题':'前端字段检查通过'}。能力限制单独列出；任何预审记录均不可执行。</div>`+panel('问题定位',`<div class="issue-list">${problems.map(p=>`<button data-jump="${p.page}">${esc(p.message)} → ${esc(titles[p.page])}</button>`).join('')||'<p>没有发现前端配置格式问题</p>'}</div><h3>执行能力限制</h3>${capabilities.map(p=>'<p class="error">'+esc(p.message)+'</p>').join('')}`)+`<div class="divider"></div>`+panel('完整参数审核',`<label><input type="checkbox" id="review-ack">我已核对来源，知悉合成／未核验对象及原生能力限制，仅保存参数预审</label><button class="button" id="confirm-review" disabled ${problems.length?'data-blocked="true"':''}>保存参数审核快照</button><p class="file-state">${task.confirmations.frontend?'已保存前端审核快照 · 不可执行':'尚未确认'}</p>${[['层序与材料',{layers:task.layers,materials:task.materials}],['设计身份与映射',{design:task.design,selection:task.design_selection,mapping:task.mapping,inventory:task.inventory}],['器件、连接与差分配对',{output_basis:task.setup.output_basis,net_review:task.net_review,component_history:task.component_history,component_rules:task.component_rules,dc_sources:task.dc_sources,si_ports:task.si_ports,si_pairs:task.si_pairs}]].map(([name,data])=>'<details><summary>'+name+'</summary><pre>'+esc(JSON.stringify(data,null,2))+'</pre></details>').join('')}<details><summary>求解、边界、执行参数与来源</summary><div class="table-scroll"><table><thead><tr><th>参数</th><th>值</th><th>单位</th><th>来源</th><th>状态</th></tr></thead><tbody>${catalog.filter(p=>C.applicable(task,p)).map(p=>`<tr><td>${esc(p.label)}</td><td>${esc(C.get(task,p.key))}</td><td>${esc(p.unit)}</td><td>${esc(task.parameter_sources[p.key]||'未配置')}</td><td>${esc(C.parameterProblem(task,p)||'格式已检查')} · 原生未实现</td></tr>`).join('')}</tbody></table></div></details><details><summary>完整任务JSON</summary><pre>${esc(JSON.stringify(task,null,2))}</pre></details>`);}
function postprocessPage(){return bridgeConfig?'<iframe title="后处理数据输出工作台" src="/postprocess/" style="width:100%;height:1100px;border:0"></iframe>':'<p>请通过本机启动器打开后处理功能。</p>';}
function renderPage(){
 const scrolls=renderedPage===page?all('.wizard-table-scroll,.wizard-section-scroll').map(el=>({className:el.className,top:el.scrollTop,left:el.scrollLeft})):[];
 if(page===1&&view.selection){view.selection=new Set([...view.selection].filter(id=>task.layers.some(r=>r.id===id)));if(!view.selection.size&&selected&&task.layers.some(r=>r.id===selected))view.selection.add(selected);}
 if(renderedPage>=0)expanded.set(renderedPage,all('#page-content details').map(d=>d.open));
 $('#breadcrumb').textContent=$('#page-title').textContent=page===3&&task.task_type==='dcir'?'DCIR源与探针配置':titles[page];
 $('.workspace').classList.toggle('stack-page',page===1);$('.workspace').classList.toggle('pi-page',page===3&&task.task_type==='dcir');
 if(bridgeConfig?.dcir_workflow_test){document.querySelector('.rail-bottom p').textContent='SIwave 2025 R2 · DCIR流程测试';document.querySelector('.footer span').textContent='独立离线测试版 · 写入新副本 · 原始设计保持不变';}
 $('#page-content').innerHTML=[design,layers,mapping,electrical,solver,audit,postprocessPage][page]();$('#task-name').textContent=task.project.name||'未命名任务';$('#save-session').textContent=bridgeConfig?'保存任务':'暂存本页';$('#reset-session').textContent=bridgeConfig?'打开任务':'恢复暂存';$('#next').textContent=page===0?'下一步：叠层与材料':'下一步';updateConfigurationStatus();
 all('[data-kind]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.kind===task.task_type)));
 all('#page-content details').forEach((d,i)=>{const previous=expanded.get(page)?.[i];if(previous!==undefined)d.open=previous});renderedPage=page;
 bindParams();bindPage();bindCircuit();bindNative();bindExchange();installParameterHelp($('#page-content'));if(page===1)draw();
 scrolls.forEach(saved=>{const el=all('.wizard-table-scroll,.wizard-section-scroll').find(el=>el.className===saved.className);if(el){el.scrollTop=saved.top;el.scrollLeft=saved.left;}});
}
function show(n){page=Math.max(0,Math.min(6,n));$('#breadcrumb').textContent=$('#page-title').textContent=titles[page];$('#page-description').textContent=descriptions[page];$('#step-number').textContent=String(page+1).padStart(2,'0')+' / 07';all('[data-page]').forEach(b=>{b.classList.toggle('active',Number(b.dataset.page)===page);if(Number(b.dataset.page)===page)b.setAttribute('aria-current','step');else b.removeAttribute('aria-current')});$('#previous').disabled=page===0;$('#next').disabled=page===6;renderPage();window.scrollTo(0,0);}
function restoreDesignThickness(){try{const before=JSON.stringify(C.snapshot(task)),plan=C.restoreSourceThickness(task);modal('恢复设计原始厚度',`<p>恢复${plan.changes.length}层厚度，跳过${plan.skipped.length}层。保留层序、名称、材料、映射及其他参数；不执行对称联动。铜重名义换算值仍需确认。</p><pre>${esc(JSON.stringify({changes:plan.changes,skipped:plan.skipped},null,2))}</pre><button class="button primary" id="apply-source-thickness" ${plan.changes.length?'':'disabled'}>确认恢复厚度</button>`);$('#apply-source-thickness').onclick=()=>{if(before!==JSON.stringify(C.snapshot(task)))return notice('任务已变化，请重新预览');task=plan.task;changed();$('#dialog').close();renderPage()};}catch(e){notice(e.message)}}
function mutateLayer(action){const i=task.layers.findIndex(r=>r.id===selected);if(action==='reverse-layers'){task.layers.reverse();}else if(action==='move-up'||action==='move-down'){C.move(task.layers,selected,action==='move-up'?-1:1)}else if(action==='delete-layer'){if(i<0)return;if(!confirm('删除选中层？仅影响当前草稿'))return;delete task.mapping[selected];task.layers.splice(i,1);selected=task.layers[Math.min(i,task.layers.length-1)]?.id;}else {const r=action==='copy-layer'&&i>=0?structuredClone(task.layers[i]):{name:'新层',category:'dielectric',thickness:'',unit:'um',material:'',status:'manual',source:{kind:'manual'}};r.id=uid();if(action==='copy-layer'){r.name+=' 副本';r.source={kind:'manual_copy',original:structuredClone(r.source)}}const pos=i<0?task.layers.length:i+(action==='insert-before'?0:1);task.layers.splice(pos,0,r);selected=r.id;}disableSymmetry();view.selection=new Set(selected?[selected]:[]);view.anchor=selected;changed();renderPage();}
function bindPage(){
 if(page===0){bindEnvironment();$('#engine-reference').onclick=()=>openEngineReference();bindBridge();if($('#source-stack-home'))$('#source-stack-home').onclick=()=>importSourceStack();$('#choose-stack').onclick=()=>$('#stack-file').click();$('#preview-stack').onclick=()=>show(1);}

 if(page===1){
  $('#restore-design-thickness').onclick=restoreDesignThickness;
  $('#restore-default-materials').onclick=()=>restoreStackDefaults(false);
  $('#restore-default-mask').onclick=()=>restoreStackDefaults(true);
  all('[data-layer-action]').forEach(b=>b.onclick=()=>mutateLayer(b.dataset.layerAction));
  all('[data-layer]').forEach(tr=>{tr.onclick=e=>{if(!e.target.closest('input,select,button'))selectLayer(tr.dataset.layer,false,e)};tr.onkeydown=e=>{if(e.target===tr&&['Enter',' '].includes(e.key)){e.preventDefault();selectLayer(tr.dataset.layer,false,e)}}});
  bindLayerSelection();$('#browse-material-library').onclick=()=>openMaterialLibrary();
  all('[data-row]').forEach(el=>el.onchange=()=>{const r=task.layers.find(r=>r.id===el.dataset.row);if(el.dataset.field==='material'){if(el.value==='__browse_ansys__'){el.value=r.material||'';openMaterialLibrary(r.id);}else applyLayerEdit([r.id],{layer:{material:el.value}});return;}r[el.dataset.field]=el.value;r.manual_revision=true;selected=r.id;if(el.dataset.field==='category')disableSymmetry();changed();renderPage()});
  all('[data-display-thickness]').forEach(el=>el.onchange=()=>{const r=task.layers.find(r=>r.id===el.dataset.displayThickness);applyLayerEdit([r.id],{thickness:{value:el.value,unit:view.unit}})});
  $('#stack-unit').onchange=e=>{view.unit=e.target.value;renderPage()};$('#layer-filter').onchange=e=>{view.filter=e.target.value;renderPage()};
  all('[data-visible]').forEach(el=>el.onchange=()=>{el.checked?view.hidden.delete(el.dataset.visible):view.hidden.add(el.dataset.visible);draw()});
  for(const [id,key] of [['section-scale','scaled'],['section-labels','labels'],['section-elevations','elevations']])$('#'+id).onchange=e=>{view[key]=e.target.checked;renderPage()};
  all('[data-analysis]').forEach(el=>el.onchange=()=>{applyLayerEdit([el.dataset.analysis],{layer:{[el.dataset.analysisKey+'.enabled']:el.checked?'on':'off'}});if(el.checked){const detail=all('[data-analysis-detail]').find(d=>d.dataset.analysisDetail===el.dataset.analysisKey);if(detail)detail.open=true;}});
  if($('#ack-layer'))$('#ack-layer').onchange=e=>{task.layers.find(r=>r.id===selected).acknowledged=e.target.checked;changed();};
  all('[data-layer-path]').forEach(el=>el.onchange=()=>{const r=task.layers.find(r=>r.id===selected);applyLayerEdit([r.id],{layer:{[el.dataset.layerPath]:el.value}});});
  all('[data-material-field], [data-frequency-table]').forEach(el=>el.onchange=()=>{const values=el.hasAttribute('data-frequency-table')?{frequency_table:el.value.split('\n').filter(v=>v.trim()).map(v=>{const [hz,permittivity,loss_tangent]=v.split(',');return {hz,permittivity,loss_tangent}})}:{[el.dataset.materialField]:el.value};applyLayerEdit([selected],{material:values});});
 }
 if(page===2){bindSourceMapping();$('#auto-layer-mapping').onclick=autoLayerMapping;all('[data-map]').forEach(el=>el.onchange=()=>{task.mapping[el.dataset.map]=el.value;changed();renderPage()});$('#sample-inventory').onclick=()=>{if(!confirm('用明确标记的合成对象替换当前清单和映射？仅用于界面体验'))return;task.inventory={origin:'synthetic',multizone:false,layers:task.layers.map((r,i)=>({id:'demo-'+r.id,name:r.name,category:r.category,order:i})),nets:['VDD_DEMO','GND_DEMO','TX_P_DEMO','TX_N_DEMO'],components:{J_DEMO:{'1':'VDD_DEMO','2':'GND_DEMO','3':'TX_P_DEMO','4':'TX_N_DEMO'},U_DEMO:{'1':'VDD_DEMO','2':'GND_DEMO','3':'TX_P_DEMO','4':'TX_N_DEMO'}}};task.mapping={};changed();renderPage()};

 }
 if(page===3&&task.task_type==='dcir')DCIRWorkbench.mount($('#dcir-host'),task,sources=>{task.dc_sources=sources;changed();},()=>show(4),review=>{task.net_review=review;changed();},()=>openNetworkClassification());
 if(page===3&&task.task_type==='si'){const si=true,rows=task.si_ports,kind='si';
 $('#add-electric').onclick=()=>{rows.push({id:uid(),...(si?{mode:'single'}:{}),source:{kind:'manual'}});changed();renderPage()};
 $('#import-electric').onclick=()=>{$('#electric-file').dataset.kind=kind;$('#electric-file').click()};
 $('#template-electric').onclick=()=>connectionCSV(kind,[]);$('#export-electric').onclick=()=>connectionCSV(kind,rows);
 all('[data-electric]').forEach(el=>el.onchange=()=>{const r=rows[Number(el.dataset.electric)],key=el.dataset.field;r[key]=el.value;for(const prefix of ['','reference_'])if(key===prefix+'net'||key===prefix+'component')r[prefix+'pins']=[];r.edited=true;changed();renderPage()});
 all('[data-pins]').forEach(el=>el.onchange=()=>{rows[Number(el.dataset.pins)][el.dataset.field]=[...el.selectedOptions].map(v=>v.value);rows[Number(el.dataset.pins)].edited=true;changed();renderPage()});
 all('[data-copy-electric]').forEach(b=>b.onclick=()=>{const r=structuredClone(rows[Number(b.dataset.copyElectric)]);r.id=uid();r.name=(r.name||'')+' 副本';r.ground_terminal='none';delete r.port_number;r.source={kind:'manual_copy',original:structuredClone(r.source)};rows.push(r);changed();renderPage()});
 all('[data-remove-electric]').forEach(b=>b.onclick=()=>{rows.splice(Number(b.dataset.removeElectric),1);changed();renderPage()});
 if(si){$('#output-basis').onchange=e=>{task.setup.output_basis=e.target.value;changed();renderPage()};$('#number-ports').onclick=()=>{rows.forEach((r,i)=>r.port_number=i+1);changed();renderPage()};$('#add-pair').onclick=()=>{task.si_pairs.push({id:uid()});changed();renderPage()};
 $('#template-pair').onclick=()=>connectionCSV('pair',[]);$('#export-pair').onclick=()=>connectionCSV('pair',task.si_pairs.map(r=>({...r,positive_port:rows.find(p=>p.id===r.positive_port)?.name||r.positive_port,negative_port:rows.find(p=>p.id===r.negative_port)?.name||r.negative_port})));
 $('#import-pair').onclick=()=>{$('#electric-file').dataset.kind='pair';$('#electric-file').click()};
 all('[data-pair]').forEach(el=>el.onchange=()=>{task.si_pairs[Number(el.dataset.pair)][el.dataset.field]=el.value;changed();renderPage()});all('[data-remove-pair]').forEach(el=>el.onclick=()=>{task.si_pairs.splice(Number(el.dataset.removePair),1);changed();renderPage()});}
 }
 if(page===5&&$('#review-ack')){$('#review-ack').onchange=e=>$('#confirm-review').disabled=!e.target.checked||Boolean($('#confirm-review').dataset.blocked);all('[data-jump]').forEach(b=>b.onclick=()=>show(Number(b.dataset.jump)));$('#confirm-review').onclick=async()=>{if(!$('#review-ack').checked||C.draftIssues(task,catalog).length)return;const before=JSON.stringify(C.snapshot(task));try{const data=new TextEncoder().encode(before),digest=await crypto.subtle.digest('SHA-256',data);if(before!==JSON.stringify(C.snapshot(task))){notice('配置已变化，请重新审核');return}task.confirmations.frontend={sha256:[...new Uint8Array(digest)].map(v=>v.toString(16).padStart(2,'0')).join(''),confirmed_at:new Date().toISOString(),state:'review_only',native_verified:false};renderPage()}catch(e){notice('未保存审核快照：'+e.message)}};}
}
$('#steps').innerHTML=titles.map((name,i)=>`<button class="step" data-page="${i}"><span class="n">0${i+1}</span>${name}</button>`).join('');all('[data-page]').forEach(b=>b.onclick=()=>show(Number(b.dataset.page)));
all('[data-kind]').forEach(b=>b.onclick=()=>{if(b.dataset.kind===task.task_type)return;task.task_type=b.dataset.kind;changed();renderPage()});
$('#previous').onclick=()=>show(page-1);$('#next').onclick=()=>{if(page===0&&catalog.filter(p=>['project.version','project.engine'].includes(p.key)).some(p=>C.parameterProblem(task,p))){notice('请先选择目标AEDT版本与匹配的分析引擎；左侧导航可浏览其他配置');return;}show(page+1)};$('#close-dialog').onclick=()=>$('#dialog').close();
$('#about').onclick=()=>{modal('审核范围与设计说明','<p>本页面独立运行。CSV可真实解析；本机服务模式可读取ODB++源清单。Excel及通用新设计转换尚未接通；带核验缓存的离线测试版可调用SIwave 2025 R2执行DCIR，其他版本与SI仍只保存草稿。Clarity尚未实现。工程参数不会上传，不联网查验license。</p><p>层表—剖面—属性编辑参考HFSS 3D Layout操作结构，独立视觉采用unslop方法：Damir Sokolovsky (@heydamir)，CC BY 4.0。</p><p>Tab导航，Enter操作，Esc关闭对话框。会话草稿仅在内存中，刷新前请保存任务或导出JSON。</p>'+ (bridgeConfig?'<button class="button" id="stop-local-server">停止本次本机服务</button>':''));if(bridgeConfig)$('#stop-local-server').onclick=async()=>{if(confirm('停止本次服务？请先保存任务。')){await bridgeAPI('/api/shutdown','POST',{});notice('本机服务已停止')}};};
$('#save-session').onclick=async()=>{if(bridgeConfig){try{await bridgeAPI('/api/tasks','POST',task);saved=structuredClone(task);notice('任务已保存到本机目录：'+task.task_id);$('#save-state').textContent='任务已保存'}catch(e){notice('未保存：'+e.message)}return;}saved=structuredClone(task);$('#save-state').textContent='已保存本页会话';notice('仅保存在当前页面内存；刷新或关闭前请导出JSON')};
$('#reset-session').onclick=async()=>{if(bridgeConfig){const id=prompt('填写任务ID，打开已保存任务',task.task_id);if(!id)return;try{const next=C.normalize(await bridgeAPI('/api/tasks/'+encodeURIComponent(id)));if(!confirm('打开此任务并替换当前草稿？请先保存未完成的修改。'))return;task=next;fileToken++;resetLayerTools();selected=task.layers[0]?.id;bridgeState.result=null;bridgeState.input={path:'',step:'',encoding:'auto',...(task.design_input||{})};changed();show(0)}catch(e){notice('未打开：'+e.message)}return;}if(!confirm('放弃当前修改并恢复最近保存的会话？'))return;fileToken++;task=structuredClone(saved);resetLayerTools();selected=task.layers[0]?.id;stackState={status:'未选择',name:'',error:''};renderPage();$('#save-state').textContent='已恢复会话'};
$('#export-json').onclick=()=>{modal('导出任务草稿JSON','<p>请复制以下JSON并保存到D盘或E盘。网页不自动下载到浏览器默认目录，以免写入C盘</p><textarea id="export-content" rows="16" style="width:100%" aria-label="任务JSON">'+esc(JSON.stringify(task,null,2))+'</textarea><button class="button" id="select-export">全选JSON</button>');$('#select-export').onclick=()=>{$('#export-content').focus();$('#export-content').select()}};
$('#restore-json').onclick=()=>$('#task-file').click();
$('#task-file').onchange=async e=>{const f=e.target.files[0];if(!f||taskBusy)return;taskBusy=true;const token=++fileToken;try{const next=C.normalize(JSON.parse(C.decodeText(await f.arrayBuffer())));if(token!==fileToken)return;if(!confirm('替换整份任务草稿？未保存修改将丢失，原文件不变'))return;task=next;resetLayerTools();selected=task.layers[0]?.id;stackState={status:'未选择',name:'',error:''};changed();show(0);notice('已恢复副本；确认记录已失效，新增参数仍需审核')}catch(err){notice('未恢复：'+err.message)}finally{taskBusy=false;e.target.value=''}};
$('#stack-file').onchange=async e=>{const f=e.target.files[0];if(!f||importBusy)return;const token=++fileToken;importBusy=true;stackState={status:'解析中',name:f.name,error:''};if(page===0)renderPage();try{
 if(f.name.toLowerCase().endsWith('.xlsx')){stackState={status:'解析服务待接入',name:f.name,error:'Excel须由现有Python读取器解析，本稿未接通；上一份有效叠层保持不变'};return}
 if(!f.name.toLowerCase().endsWith('.csv'))throw Error('请选择CSV或XLSX');
 const rows=C.layerImport(C.decodeText(await f.arrayBuffer()),f.name,uid);if(token!==fileToken)return;
 if(!confirm('已读取'+rows.length+'层；替换当前叠层并清除旧层映射？材料、激励和原文件保持不变')){stackState={status:'未选择',name:'',error:''};return}
 C.replaceLayers(task,rows);resetLayerTools();selected=rows[0]?.id;changed();stackState={status:'解析完成',name:f.name,error:''};
 }catch(err){if(token===fileToken)stackState={status:'解析失败',name:f.name,error:err.message}}finally{importBusy=false;e.target.value='';if(page===0)renderPage()}};
$('#electric-file').onchange=async e=>{const f=e.target.files[0];if(!f||electricBusy)return;electricBusy=true;const token=fileToken,type=task.task_type,kind=e.target.dataset.kind,before=JSON.stringify(C.snapshot(task));try{if(!f.name.toLowerCase().endsWith('.csv'))throw Error('请选择UTF-8 CSV');const parsed=C.csv(C.decodeText(await f.arrayBuffer()));if(token!==fileToken||type!==task.task_type||before!==JSON.stringify(C.snapshot(task)))throw Error('任务已变化，请重新导入');
 const required=Electrical.contract[kind==='pair'?'pair_fields':kind+'_required'];for(const key of required)if(!parsed.header.includes(key))throw Error('缺少字段：'+key);if(!parsed.rows.length)throw Error('没有连接记录');
 let rows=parsed.rows.map((r,i)=>({...Electrical.normalize(r),id:uid(),source:{kind:'external',file_name:f.name,row:i+2,raw:structuredClone(r)}}));
 if(kind==='pair')rows=rows.map(r=>{for(const key of ['positive_port','negative_port']){const ports=task.si_ports.filter(p=>p.name===r[key]);if(ports.length!==1)throw Error('配对引用的端口名称不唯一或不存在：'+r[key]);r[key]=ports[0].id;}return r});
 const key=kind==='pair'?'si_pairs':kind==='si'?'si_ports':'dc_sources',trial=structuredClone(task);trial[key]=rows;const problems=C.electricalProblems(trial);
 if(!confirm('替换'+key+'？原'+task[key].length+'条，新'+rows.length+'条。\n'+rows.map(r=>r.name||'未命名').join('、')+'\n检查：'+(problems.join('；')||'字段检查通过')+'\n仅导入草稿，缺项须补齐；已有配对不会自动改绑。'))return;
 task[key]=rows;changed();if(page===3)renderPage();
 }catch(err){notice('未导入：'+err.message)}finally{electricBusy=false;e.target.value=''}};
$('#design-file').onchange=e=>{const f=e.target.files[0];if(!f)return;try{if(!/\.(tgz|tar\.gz|zip)$/i.test(f.name)||!f.size)throw Error('请选择非空ODB++ TGZ／TAR.GZ／ZIP；尚未验证包内结构');fileToken++;stackState={status:'未选择',name:'',error:''};task.design={};task.inventory={};task.mapping={};task.design_selection={name:f.name,size:f.size,unparsed:true};changed();if(page===0)renderPage();notice('新设计尚未解析，旧清单、映射和确认已失效')}catch(err){notice('未替换设计：'+err.message)}finally{e.target.value=''}};
window.addEventListener('message',e=>{if(e.origin!==location.origin||e.data?.type!=='simulation-postprocess-saved')return;task.postprocess={...(task.postprocess||{}),config:e.data.config,directory:e.data.directory};$('#save-state').textContent='输出方案已更新；请保存任务';});
window.addEventListener('beforeunload',e=>{if(JSON.stringify(C.snapshot(task))!==JSON.stringify(C.snapshot(saved))){e.preventDefault();e.returnValue=''}});
window.SimulationPreview=Object.freeze({protocol:'simulation-task/v2',getDraft:()=>structuredClone(task)});
show(0);
'''
