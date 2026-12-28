"""Reviewed DCIR workbench shared by the task window and standalone preview.

The mounted component edits dc_sources only; task persistence stays with its host.
"""
import json
import re
from simulation_pi_ui import SCRIPT as LEGACY_PI

PI_CORE = LEGACY_PI.split('const piView=', 1)[0]

CORE = r'''
const Workbench = (() => {
 const copy=v=>structuredClone(v),pair=(c,n)=>JSON.stringify([c,n]);
 const fieldInvalid=(r,t,code)=>Electrical.issues({...t,dc_sources:[r]}).includes('第1连接：'+Electrical.contract.messages[code]);
 function defaultGround(t) {
  const grounds=Circuit.netValid(t)?Circuit.selected(t,'ground'):null;
  const available=grounds??t.inventory.nets??[],named=available.filter(n=>/^GND$/i.test(n));
  if(named.length===1){const role=t.net_review?.roles?.[named[0]];return !grounds&&role&&(role.role!=='ground'||role.selected===false)?'':named[0];}
  return grounds?.length===1?grounds[0]:'';
 }
 function withDefaultReference(r,t,ground) {
  if(Object.hasOwn(r,'reference_net')||!ground)return r;
  const component=r.reference_component||r.component;
  const pins=Object.keys(t.inventory.components[component]||{}).filter(p=>t.inventory.components[component][p]===ground);
  return {...r,reference_net:ground,reference_component:r.reference_component||(pins.length?component:''),reference_pins:pins,default_reference:true};
 }
 function rows(t) {
  const ground=defaultGround(t),occupied=new Set(),out=t.dc_sources.map(r=>{occupied.add(pair(r.component,r.net));return {...withDefaultReference(copy(r),t,ground),key:'record:'+r.id,configured:true};});
  for(const c of PI.candidates(t,t.inventory.nets||[],false))if(!occupied.has(pair(c.component,c.net)))out.push({...withDefaultReference(c,t,ground),key:'device:'+c.key,configured:false});
  return out;
 }
 function selectedRows(t,keys) {
  const byKey=new Map(rows(t).map(r=>[r.key,r]));
  if(!keys.length||new Set(keys).size!==keys.length||keys.some(k=>!byKey.has(k)))throw Error('请选择仍然存在的器件行');
  return keys.map(k=>byKey.get(k));
 }
 function common(rows,field) {
  const values=rows.map(r=>String(r[field]??''));
  return values.length&&values.every(v=>v===values[0])?values[0]:null;
 }
 function status(r,t) {
  if(!r.configured)return '未配置';
  if(!r.kind)return '请选择源／探针';
  const binding=Electrical.binding(r,t.inventory,r.kind==='probe');
  if(binding)return !r.reference_net?'请选择参考网络':!r.reference_component?'请选择参考器件和引脚':binding;
  if(r.kind!=='probe'&&fieldInvalid(r,t,'value'))return '请填写数值及匹配的单位';
  if(r.kind==='current'&&!['total','distributed'].includes(r.distribution))return '请选择电流连接方式';
  if(r.kind==='current'&&!['draw','inject'].includes(r.current_direction))return '请确认电流方向';
  return '本行字段已检查';
 }
 function update(t,keys,field,value,id) {
  const chosen=selectedRows(t,keys),next=copy(t),changes=new Map(),removed=new Set();
  if(!['kind','net','reference_net','distribution','magnitude'].includes(field))throw Error('不支持的更新项');
  if(field==='kind'&&!['none','voltage','current','probe'].includes(value))throw Error('Terminal尚未实现，不能转换成其他激励');
  if(field==='reference_net'&&!t.inventory.nets.includes(value))throw Error('请选择设计中真实存在的参考网络');
  if(field==='net'&&(!t.inventory.nets.includes(value)||chosen.some(r=>!Object.values(t.inventory.components[r.component]||{}).includes(value))))throw Error('所选器件必须具有目标正端网络的真实引脚');
  if(field==='distribution'&&(!['total','distributed'].includes(value)||chosen.some(r=>r.kind!=='current')))throw Error('连接方式只适用于电流源，请选择同一类型的行');
  if(field==='magnitude') {
   if(chosen.some(r=>!['current','voltage'].includes(r.kind))||new Set(chosen.map(r=>r.kind)).size!==1)throw Error('请先选择同一类型的电压源或电流源');
   if(fieldInvalid({...chosen[0],value:value.value,unit:value.unit},t,'value'))throw Error('数值必须有效，电压使用V，电流使用A；空白不是零');
  }
  for(const row of chosen) {
   if(field==='kind'&&value==='none'){if(row.configured)removed.add(row.id);continue;}
   const original=row.configured?t.dc_sources.find(r=>r.id===row.id):null;
   const base=original?copy(original):{id:id(),name:'',component:row.component,net:row.net,pins:copy(row.pins),reference_pins:[],ground_terminal:'none',source:{kind:'pi_workbench',design_sha256:t.design.sha256,step:t.design.step||''}};
   const r=withDefaultReference(base,t,defaultGround(t));delete r.default_reference;
   if(!original&&next.dc_sources.some(v=>v.id===r.id))throw Error('新激励身份重复，请重试');
   if(field==='kind') {
    if(r.kind!==value){delete r.value;delete r.unit;delete r.distribution;delete r.current_direction;}
    r.kind=value;
    if(value==='probe')r.ground_terminal='none';
   } else if(field==='net') {
    r.net=value;r.pins=Object.keys(t.inventory.components[r.component]).filter(p=>t.inventory.components[r.component][p]===value);
   } else if(field==='reference_net') {
    r.reference_net=value;
    const c=r.reference_component||r.component;
    const pins=Object.keys(t.inventory.components[c]||{}).filter(p=>t.inventory.components[c][p]===value);
    r.reference_component=pins.length?c:'';r.reference_pins=pins;
   } else if(field==='distribution')r.distribution=value;
   else {r.value=value.value;r.unit=value.unit;}
   if(r.kind!=='probe'&&r.net===r.reference_net)throw Error(row.component+'：源的正端和参考端不能是同一网络');
   if(!r.name){const base=(r.kind||'连接')+'_'+r.component+'_'+r.net;let name=base,n=2;while(next.dc_sources.some(v=>v.name===name))name=base+'_'+n++;r.name=name;}
   if(original){const old=copy(original);delete old.revisions;r.revisions=[...(original.revisions||[]),old];}
   r.edited=true;
   if(original)changes.set(r.id,r);else next.dc_sources.push(r);
  }
  next.dc_sources=next.dc_sources.filter(r=>!removed.has(r.id)).map(r=>changes.get(r.id)||r);
  next.confirmations={};return next;
 }
 function importCSV(t,text,id) {
  const data=SimCore.csv(text);
  for(const key of Electrical.contract.dc_required)if(!data.header.includes(key))throw Error('缺少标准列：'+key);
  if(!data.rows.length)throw Error('CSV没有连接记录');
  const next=copy(t),changes=[],names=new Set();
  for(const raw of data.rows) {
   if(!raw.name||names.has(raw.name))throw Error('导入名称为空或重复');names.add(raw.name);
   const error=Electrical.binding(raw,t.inventory,raw.kind==='probe');if(error)throw Error(raw.name+'：'+error);
   if(!['voltage','current','probe'].includes(raw.kind))throw Error(raw.name+'：源类型不支持');
   if(raw.kind!=='probe'&&fieldInvalid(raw,t,'value'))throw Error(raw.name+'：数值或单位无效');
   if(raw.kind==='current'&&(!['total','distributed'].includes(raw.distribution)||!['draw','inject'].includes(raw.current_direction)))throw Error(raw.name+'：电流方式或方向缺失');
   const old=next.dc_sources.find(r=>r.name===raw.name),row={...copy(old||{}),...Electrical.normalize(raw),id:old?.id||id()};
   if(old){const previous=copy(old);delete previous.revisions;row.revisions=[...(old.revisions||[]),previous];}
   if(next.dc_sources.some(r=>r.id===row.id&&r!==old))throw Error('连接ID重复');
   if(old)next.dc_sources[next.dc_sources.indexOf(old)]=row;else next.dc_sources.push(row);
   changes.push({name:row.name,action:old?'替换同名配置':'新增配置',before:old?copy(old):null,after:copy(row)});
  }
  next.confirmations={};return {task:next,changes};
 }
 return {rows,selectedRows,common,status,update,importCSV,fieldInvalid,defaultGround};
})();
'''

CSS = r'''
body{font-size:13px}main.review{max-width:1600px;margin:auto;padding:26px 28px}.review header{display:flex;justify-content:space-between;align-items:center;gap:16px;margin-bottom:16px}.review h1{font-size:25px}.review h2{font-size:14px}.review .caption{color:var(--muted);font-size:12px;margin-top:6px}.review .ribbon{padding:10px 14px;border:1px solid var(--line);background:var(--surface);margin-bottom:16px;border-radius:6px}.board{display:grid;grid-template-columns:220px minmax(0,1fr);border:1px solid var(--line);background:var(--surface);border-radius:8px;overflow:hidden}.network{border-right:1px solid var(--line);padding:14px}.network input[type=search]{width:100%;margin:12px 0}.nets{max-height:565px;overflow:auto}.net{display:flex;align-items:center;gap:8px;padding:6px 2px;overflow-wrap:anywhere}.net small{color:var(--muted);margin-left:auto}.grid-area{min-width:0}.grid-tools{padding:12px 14px;display:flex;align-items:center;gap:12px;flex-wrap:wrap;border-bottom:1px solid var(--line)}.grid-tools input[type=search]{min-width:210px}.grid-scroll{height:410px;overflow:auto}table{border-collapse:collapse;width:100%;font-size:12px}th{position:sticky;top:0;background:var(--raised);z-index:1;text-align:left;font-weight:500}th,td{padding:9px 10px;border-bottom:1px solid var(--line);white-space:nowrap}tr.selected{outline:2px solid var(--accent);outline-offset:-2px;background:var(--accent-soft)}.review input:not([type=checkbox]),.review select,.review textarea{padding:6px 9px;min-height:32px;border:1px solid var(--line);border-radius:4px;background:var(--surface);max-width:100%}.review input[type=checkbox]{accent-color:var(--accent)}.editor{padding:12px 14px;border-top:1px solid var(--line);background:var(--raised)}.editor-title{display:flex;gap:16px;align-items:center;margin-bottom:12px}.editor-title span{margin-left:auto;color:var(--secondary)}.edit-fields{display:grid;grid-template-columns:1fr 1fr;gap:10px 24px}.edit-field{display:grid;grid-template-columns:85px minmax(100px,1fr) auto;align-items:center;gap:8px}.edit-field .magnitude{display:flex;gap:6px;min-width:0}.magnitude input{width:100%;min-width:60px}.magnitude select{width:65px}.hint{color:var(--muted);font-size:12px;margin-top:10px}.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:14px 0}.actions .spacer{flex:1}.feedback{min-height:36px;padding:9px 12px;border-left:3px solid var(--accent);background:var(--raised);margin-top:12px}.feedback.error{border-color:var(--danger);color:var(--danger)}.quiet-button{border:0;background:transparent;color:var(--accent);text-decoration:underline;cursor:pointer}.help{width:24px;height:24px;border-radius:50%;border:1px solid var(--line);background:var(--surface);color:var(--accent);padding:0}.review .button{padding:6px 12px;min-height:32px;font-size:12px}.empty{padding:45px 20px;color:var(--muted);text-align:center}.review footer{color:var(--muted);font-size:11px;margin:18px 0}.review-dialog{width:min(820px,calc(100vw - 32px));max-height:85vh;border:1px solid var(--line);border-radius:8px;background:var(--surface);color:var(--ink);padding:20px}.review-dialog::backdrop{background:var(--rail);opacity:.5}.review-dialog h2{margin-bottom:12px}.review-dialog .detail-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.detail-grid label{display:grid;gap:5px}.review-dialog .foot{display:flex;justify-content:flex-end;gap:8px;margin-top:18px}.review-dialog .dialog-scroll{max-height:55vh;overflow:auto}.issues p{margin:8px 0}.readonly-note{color:var(--warning)}.review-dialog select[multiple]{min-height:110px;width:100%}
.edit-column{display:grid;gap:10px;align-content:start}.edit-field{grid-template-columns:105px minmax(100px,1fr) auto}.grid-scroll td{padding:5px 8px}.grid-scroll [data-inline]{font-size:12px;padding:3px 5px;min-height:27px;max-width:190px;width:100%;border-color:var(--line);background:var(--surface)}.grid-scroll input[data-inline="magnitude"]{width:90px}.grid-scroll td .inline-magnitude{display:flex;align-items:center;gap:5px}.grid-scroll tr:focus-within{outline:2px solid var(--accent);outline-offset:-2px}
@media(max-width:1050px){.edit-fields{grid-template-columns:1fr}.board{grid-template-columns:185px minmax(0,1fr)}main.review{padding:18px}.edit-field{grid-template-columns:85px minmax(100px,1fr) auto}}
@media(max-width:650px){.board{grid-template-columns:1fr}.network{border-right:0;border-bottom:1px solid var(--line)}.nets{max-height:150px}.review header{align-items:flex-start}.review h1{font-size:21px}.edit-field{grid-template-columns:1fr auto}.edit-field>label{grid-column:1/-1}.review-dialog .detail-grid{grid-template-columns:1fr}}
@media(prefers-contrast:more){.board,th,td,.editor,.review input,.review select{border-color:var(--ink)}}
'''

BODY = r'''
<main class="review">
 <header><div><div class="caption">仿真模块 / 独立交互审核稿</div><h1>DCIR源与探针配置</h1><p class="caption">单行：直接修改表格单元格　·　批量：选中多行后使用下方Update</p></div><button class="help" id="help" aria-label="查看操作说明">?</button></header>
 <div class="ribbon" id="provenance"></div>
 <section class="board" aria-label="DCIR配置工作台">
  <aside class="network"><h2>本次分析电源</h2><p class="caption">勾选保存分析范围并显示器件；不创建激励。</p><button class="button" id="classify-nets">打开网络分类</button><input id="net-search" type="search" aria-label="搜索设计网络" placeholder="搜索网络名称"><div class="nets" id="nets"></div><label for="analysis-grounds">本次参考地（可多选）</label><select multiple size="3" id="analysis-grounds" style="width:100%"></select><button class="button" id="apply-analysis">确认本次分析选择</button><p class="caption" id="analysis-state"></p></aside>
  <div class="grid-area"><div class="grid-tools"><input id="row-search" type="search" aria-label="搜索器件或激励" placeholder="搜索器件、料号或激励名称"><span class="caption" id="row-count"></span><button class="button" id="show-existing">仅查看已有激励</button><button class="button" id="clear-filters">清除搜索／显示RLC</button></div>
   <div class="grid-scroll"><table aria-label="器件与激励配置"><thead><tr><th><input id="select-all" type="checkbox" aria-label="选择全部筛选结果"></th><th>器件 / 激励</th><th>料号</th><th>Positive Net / 正端网络</th><th>Reference Net / 参考网络</th><th>Source/Probe / 源与探针</th><th>Type / 连接方式</th><th>Magnitude / 数值</th><th>状态</th><th>引脚</th></tr></thead><tbody id="rows"></tbody></table><div class="empty" id="empty">先在左侧选择要配置的电源网络</div></div><details id="unavailable-components" hidden><summary id="unavailable-title"></summary><div id="unavailable-body"></div></details>
   <section class="editor" aria-label="更新所选行"><div class="editor-title"><h2>更新所选行</h2><span id="selection-count">未选择器件</span></div>
    <div class="edit-fields">
     <div class="edit-column">
      <div class="edit-field"><label for="positive">Positive Net<br>正端网络</label><select id="positive"></select><button class="button" data-update="net">Update / 更新</button></div>
      <div class="edit-field"><label for="reference">Reference Net<br>参考网络</label><select id="reference"></select><button class="button" data-update="reference_net">Update / 更新</button></div>
     </div>
     <div class="edit-column">
      <div class="edit-field"><label for="kind">Source/Probe<br>源与探针</label><select id="kind"><option value="">请选择</option><option value="none">None / 不配置</option><option value="current">Current Source / 电流源</option><option value="voltage">Voltage Source / 电压源</option><option value="probe">Voltage Probe / 电压探针</option><option value="terminal" disabled>Terminal · 尚未实现</option></select><button class="button" data-update="kind">Update / 更新</button></div>
      <div class="edit-field"><label for="distribution">Type<br>连接方式</label><select id="distribution"><option value="">请选择</option><option value="total">引脚组合计电流</option><option value="distributed">每个引脚单独电流</option></select><button class="button" data-update="distribution">Update / 更新</button></div>
      <div class="edit-field"><label for="magnitude">Magnitude<br>数值</label><div class="magnitude"><input id="magnitude" inputmode="decimal" aria-label="激励数值" placeholder="未设置"><select id="unit" aria-label="数值单位"><option value="">单位</option><option>V</option><option>A</option></select></div><button class="button" data-update="magnitude">Update / 更新</button></div>
     </div>
    </div><p class="hint" id="editor-hint">先选行。Ctrl多选，Shift连续选择；更新只修改当前筛选中选中的行。</p>
   </section>
  </div>
 </section>
 <div class="actions"><button class="button" id="import">导入配置</button><button class="button" id="export">导出配置</button><button class="button" id="template">下载CSV模板</button><button class="button" id="naming">命名规则</button><label><input type="checkbox" id="hide-rlc" checked> 隐藏RLC器件</label><button class="button" id="undo" disabled>撤销上次修改</button><span class="spacer"></span><button class="button" id="check">检查配置</button><button class="button primary" id="next">下一步</button></div>
 <p class="caption">选择一行后可打开“连接详情”，修改引脚、名称、电流方向及零电位参考；不使用按字段勾选的大弹窗。</p>
 <div class="feedback" id="feedback" role="status" aria-live="polite">本页只修改独立内存副本，不连接当前服务，不执行仿真。关闭页面后未导出的修改不会保留。</div>
 <footer>设计清单只读副本 · 参数检查不等于ANSYS原生验收 · unslop / Damir Sokolovsky / CC BY 4.0</footer>
</main>
<datalist id="network-options"></datalist>
<input id="file" type="file" accept=".csv" hidden>
<dialog class="review-dialog" id="dialog" aria-labelledby="dialog-title"><h2 id="dialog-title"></h2><div class="dialog-scroll" id="dialog-body"></div><div class="foot" id="dialog-actions"></div></dialog>
'''

UI = r'''
const initial=JSON.parse(document.getElementById('task-data').textContent);
let task=structuredClone(initial),projection=Workbench.rows(task),undoTask=null,selected=new Set(),netFilter=new Set(),anchor=null,returnFocus=null,showExisting=false;
let analysisNets=new Set(Circuit.selected(task,'power')),analysisGrounds=new Set(Circuit.selected(task,'ground'));
const classifiedGrounds=(task.inventory.nets||[]).filter(n=>task.net_review?.roles?.[n]?.role==='ground');
if(!analysisGrounds.size){const g=classifiedGrounds.filter(n=>/^GND$/i.test(n));if(g.length===1)analysisGrounds.add(g[0]);}
const $=s=>document.querySelector(s),all=s=>[...document.querySelectorAll(s)],uid=()=>crypto.randomUUID();
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const option=(v,label)=>'<option value="'+esc(v)+'">'+esc(label??v)+'</option>';
const feedback=(text,error=false)=>{$('#feedback').textContent=text;$('#feedback').classList.toggle('error',error);};
function openDialog(title,body,buttons=[]) {
 if(!$('#dialog').open)returnFocus=document.activeElement;$('#dialog-title').textContent=title;$('#dialog-body').innerHTML=body;
 $('#dialog-actions').innerHTML='<button class="button" id="close-dialog">取消 / 关闭</button>'+buttons.map(([id,label])=>'<button class="button primary" id="'+id+'">'+esc(label)+'</button>').join('');
 $('#close-dialog').onclick=()=>$('#dialog').close();if(!$('#dialog').open)$('#dialog').showModal();
}
$('#dialog').addEventListener('close',()=>{if(returnFocus?.isConnected)returnFocus.focus();});
function visibleRows() {
 const q=$('#row-search').value.trim().toLowerCase();
 return projection.filter(r=>(showExisting?r.configured:netFilter.has(r.net))&&(showExisting||!$('#hide-rlc').checked||task.component_rules?.some(v=>v.component===r.component&&v.mode==='not_passive')||!(task.component_rules?.some(v=>v.component===r.component&&v.model?.kind)||task.inventory.component_details?.[r.component]?.source_model?.kind||Circuit.kind(r.component)!=='other'))&&[r.name,r.component,r.net,task.inventory.component_details?.[r.component]?.part_number].join(' ').toLowerCase().includes(q));
}

function applyAnalysis(){
 const roles=structuredClone(task.net_review?.roles||{});
 for(const n of task.inventory.nets||[]){const old=roles[n]||{role:'unknown'};Object.defineProperty(roles,n,{value:{...old,selected:old.role==='power'?analysisNets.has(n):old.role==='ground'?analysisGrounds.has(n):false},enumerable:true,writable:true,configurable:true});}
 task.net_review={...(task.net_review||{}),roles};delete task.net_review.confirmed_state;
 if(analysisNets.size&&analysisGrounds.size)task.net_review.confirmed_state=Circuit.state(task);
 task.confirmations={};if(typeof onAnalysis==='function')onAnalysis(structuredClone(task.net_review));
 projection=Workbench.rows(task);netFilter=new Set(analysisNets);showExisting=false;clearSelection();
 $('#analysis-state').textContent=analysisNets.size&&analysisGrounds.size?'已保存本次分析选择；未创建激励':'请选择至少一个电源和一个参考地；已保存为草稿';
}
function renderNets() {
 const q=$('#net-search').value.toLowerCase(),allPower=(task.inventory.nets||[]).filter(n=>task.net_review?.roles?.[n]?.role==='power'),list=allPower.filter(n=>n.toLowerCase().includes(q));
 list.sort((a,b)=>a.localeCompare(b,undefined,{numeric:true}));
 $('#nets').innerHTML=list.map(n=>'<label class="net"><input type="checkbox" data-net="'+esc(n)+'" '+(analysisNets.has(n)?'checked':'')+'>'+esc(n)+'</label>').join('')||'<p>'+(!task.inventory.nets.length?'尚未载入设计':!allPower.length?'尚无已分类电源，请打开网络分类':'没有匹配电源，请清除搜索')+'</p>';
 all('[data-net]').forEach(e=>e.onchange=()=>{e.checked?analysisNets.add(e.dataset.net):analysisNets.delete(e.dataset.net);applyAnalysis();});
}
function clearSelection(){selected.clear();anchor=null;renderRows();}
function inlineCells(r) {
 const attr=(field,label)=>' data-inline="'+field+'" data-key="'+esc(r.key)+'" aria-label="'+esc(r.component+' '+label)+'"';
 const select=(field,label,values,value,disabled=false)=>'<select'+attr(field,label)+(disabled?' disabled':'')+'>'+values.map(([v,l,off])=>'<option value="'+esc(v)+'" '+(v===value?'selected':'')+(off?' disabled':'')+'>'+esc(l)+'</option>').join('')+'</select>';
 const nets=[...new Set(Object.values(task.inventory.components[r.component]||{}))];
 const source=[['none','None'],['current','Current Source'],['voltage','Voltage Source'],['probe','Voltage Probe'],['terminal','Terminal · 尚未实现',true]];
 const numeric=['voltage','current'].includes(r.kind),unit=numeric?(r.unit||(r.kind==='voltage'?'V':'A')):'';
 return '<td>'+select('net','正端网络',nets.map(n=>[n,n]),r.net)+'</td><td><input'+attr('reference_net','参考网络')+' list="network-options" value="'+esc(r.reference_net||'')+'" placeholder="选择或输入网络"></td><td>'+select('kind','源与探针',source,r.kind||'none')+'</td><td>'+select('distribution','连接方式',[['','—'],['total','引脚组合计电流'],['distributed','逐引脚电流']],r.distribution||'',r.kind!=='current')+'</td><td><span class="inline-magnitude"><input'+attr('magnitude','数值')+' inputmode="decimal" value="'+esc(numeric?(r.value??''):'')+'" placeholder="未设置" '+(numeric?'':'disabled')+'><span>'+esc(unit)+'</span></span></td>';
}
function updateInline(element) {
 const key=element.dataset.key,field=element.dataset.inline,row=Workbench.selectedRows(task,[key])[0];
 try {
  const value=field==='magnitude'?{value:element.value,unit:row.kind==='voltage'?'V':'A'}:element.value;
  const next=Workbench.update(task,[key],field,value,uid);commit(next,'已更新 '+(row.component||row.name)+' 的当前单元格');
  if(field==='net'&&!netFilter.has(value))feedback('正端网络已更新为 '+value+'；请在左侧勾选该网络查看这条记录。');
 }catch(error){feedback(error.message,true);renderRows();}
}
function renderRows() {
 const rows=visibleRows(),keys=new Set(rows.map(r=>r.key));selected=new Set([...selected].filter(k=>keys.has(k)));
 $('#rows').innerHTML=rows.map(r=>'<tr tabindex="0" data-row="'+esc(r.key)+'" aria-selected="'+selected.has(r.key)+'" class="'+(selected.has(r.key)?'selected':'')+'"><td><input type="checkbox" aria-label="选择'+esc(r.component)+'" '+(selected.has(r.key)?'checked':'')+'></td><td>'+esc(r.component||'人工连接')+(r.configured?'<br><small>'+esc(r.name)+'</small>':'')+'</td><td>'+esc(task.inventory.component_details?.[r.component]?.part_number||'—')+'</td>'+inlineCells(r)+'<td>'+esc(Workbench.status(r,task))+'</td><td><button class="quiet-button" data-detail="'+esc(r.key)+'">连接详情</button></td></tr>').join('');
 const coverage=PI.coverage(task,[...netFilter],$('#hide-rlc').checked);
 $('#empty').hidden=rows.length>0;
 $('#empty').textContent=!task.inventory.nets.length?'尚未载入设计，请返回导入页':showExisting?'尚无已配置激励；关闭仅查看已有激励以配置器件':!netFilter.size?'请在左侧选择本次分析电源；此处未创建任何激励':$('#row-search').value.trim()?'搜索无匹配，请清除搜索':coverage.hidden?'相关器件被筛选隐藏，请显示RLC或检查器件排除规则':coverage.blocked.length?'所选电源有引脚关联异常，请查看下方不可配置记录':'所选电源没有可绑定器件，请检查源连接';
 $('#row-count').textContent=rows.length+'行 · '+task.dc_sources.length+'条草稿配置；涉及'+coverage.related+'个器件，'+coverage.configurable+'个可配置，'+coverage.hidden+'个被筛选隐藏';
 $('#unavailable-components').hidden=!coverage.blocked.length;
 $('#unavailable-title').textContent=coverage.blocked.length+'个器件存在不可配置引脚（只读，其他有效引脚不受影响）';
 $('#unavailable-body').innerHTML=coverage.blocked.map(item=>'<p>'+esc(item.component+' · '+item.pins.map(p=>p.id+' / '+p.label+' / '+p.net+' / '+p.reason+' / 源行'+p.source_line).join('；')+' · '+item.source)+'</p>').join('');
 all('[data-row]').forEach(e=>{e.onclick=ev=>{if(ev.target.closest('[data-detail],[data-inline]'))return;const key=e.dataset.row,keys=rows.map(r=>r.key);if(ev.shiftKey&&keys.includes(anchor)){if(!ev.ctrlKey)selected.clear();const a=keys.indexOf(anchor),b=keys.indexOf(key);keys.slice(Math.min(a,b),Math.max(a,b)+1).forEach(k=>selected.add(k));}else if(ev.ctrlKey||ev.target.type==='checkbox'){selected.has(key)?selected.delete(key):selected.add(key);anchor=key;}else{selected=new Set([key]);anchor=key;}paintSelection();};e.onkeydown=ev=>{if(ev.target.closest('[data-inline],button'))return;if(ev.key===' '){ev.preventDefault();e.onclick(ev)}if(ev.key==='Enter'){ev.preventDefault();details(e.dataset.row);}};e.ondblclick=ev=>{if(!ev.target.closest('button,input,select'))details(e.dataset.row);};});
 all('[data-detail]').forEach(e=>e.onclick=()=>details(e.dataset.detail));all('[data-inline]').forEach(e=>e.onchange=()=>updateInline(e));paintSelection();
}
function paintSelection() {
 all('[data-row]').forEach(e=>{e.classList.toggle('selected',selected.has(e.dataset.row));e.setAttribute('aria-selected',selected.has(e.dataset.row));e.querySelector('input').checked=selected.has(e.dataset.row);});
 const rows=projection.filter(r=>selected.has(r.key)),n=rows.length;
 $('#selection-count').textContent=n?'已选'+n+'行':'未选择器件';
 $('#select-all').checked=!!n&&n===visibleRows().length;$('#select-all').indeterminate=n>0&&n<visibleRows().length;
 for(const [selector,field] of [['#positive','net'],['#reference','reference_net'],['#kind','kind'],['#distribution','distribution'],['#unit','unit']]){const v=Workbench.common(rows,field);$(selector).value=v??'';$(selector).options[0].text=n&&v===null?'多种值':'请选择';}
 const val=Workbench.common(rows,'value');$('#magnitude').value=val??'';$('#magnitude').placeholder=n&&val===null?'多种值':'未设置';
 const current=n&&rows.every(r=>r.kind==='current'),numeric=n&&new Set(rows.map(r=>r.kind)).size===1&&rows.every(r=>['voltage','current'].includes(r.kind));
 all('[data-update]').forEach(e=>e.disabled=!n||(e.dataset.update==='distribution'&&!current)||(e.dataset.update==='magnitude'&&!numeric));
 $('#distribution').disabled=!current;$('#magnitude').disabled=!numeric;$('#unit').disabled=!numeric;
 if(numeric){const unit=rows[0].kind==='current'?'A':'V';$('#unit').value=unit;all('#unit option').forEach(e=>e.disabled=!!e.value&&e.value!==unit);}
 $('#editor-hint').textContent=current?'数值分别用于每条电流源，不在器件间分摊。请在连接详情确认电流方向。':'更新参考网络时使用本行器件的对应引脚；跨器件参考请打开连接详情。';
}
function commit(next,message) {
 const chosen=projection.filter(r=>selected.has(r.key));
 undoTask=structuredClone(task);task=next;projection=Workbench.rows(task);
 selected=new Set(projection.filter(r=>chosen.some(old=>old.configured&&r.configured?old.id===r.id:old.component===r.component&&old.net===r.net)).map(r=>r.key));
 anchor=null;$('#undo').disabled=false;renderRows();feedback(message+'；仅更新本页草稿，可撤销。');
}
all('[data-update]').forEach(e=>e.onclick=()=>{try{const field=e.dataset.update,keys=[...selected],value=field==='magnitude'?{value:$('#magnitude').value,unit:$('#unit').value}:$(field==='kind'?'#kind':field==='distribution'?'#distribution':field==='net'?'#positive':'#reference').value;
 const next=Workbench.update(task,keys,field,value,uid);const labels={kind:'源／探针',net:'正端网络',reference_net:'参考网络',distribution:'连接方式',magnitude:'数值'};
 const message='已更新'+keys.length+'行的'+labels[field]+(field==='magnitude'?'，每条设置为 '+value.value+' '+value.unit:'');commit(next,message);
 }catch(error){feedback(error.message,true);}});
function details(key) {
 const original=Workbench.selectedRows(task,[key])[0],r=original.configured?structuredClone(task.dc_sources.find(v=>v.id===original.id)):{id:uid(),name:'',component:original.component,net:original.net,pins:original.pins,reference_net:original.reference_net||'',reference_component:original.reference_component||'',reference_pins:structuredClone(original.reference_pins||[]),ground_terminal:'none',source:{kind:'pi_workbench',design_sha256:task.design.sha256,step:task.design.step||''}};
 if(original.default_reference)Object.assign(r,{reference_net:original.reference_net,reference_component:original.reference_component,reference_pins:structuredClone(original.reference_pins)});
 function draw() {
  const field=(label,key,values)=>'<label>'+esc(label)+(values?'<select data-field="'+key+'">'+option('','请选择')+values.map(v=>Array.isArray(v)?option(v[0],v[1]):option(v)).join('')+'</select>':'<input data-field="'+key+'" value="'+esc(r[key]||'')+'">')+'</label>';
  const terminal=(prefix,label)=>'<section><h3>'+label+'</h3>'+field('网络',prefix+'net',task.inventory.nets)+field('器件',prefix+'component',Object.keys(task.inventory.components))+'<label>引脚（Ctrl / Shift多选）<select multiple data-pins="'+prefix+'pins">'+Object.entries(task.inventory.components[r[prefix+'component']]||{}).filter(([p,n])=>n===r[prefix+'net']).map(([p])=>'<option value="'+esc(p)+'" '+(Electrical.pins(r[prefix+'pins']).includes(p)?'selected':'')+'>'+esc(task.inventory.component_details?.[r[prefix+'component']]?.pins?.[p]?.label||p)+' ['+esc(p)+']</option>').join('')+'</select></label></section>';
  openDialog('连接详情 · '+r.component,'<p class="caption">只编辑这一条连接；保存前不会改变表格。名称、引脚和高级参数均在此处理。</p><div class="detail-grid">'+field('激励名称','name')+field('源／探针','kind',[['voltage','电压源'],['current','电流源'],['probe','电压探针']])+terminal('','正端')+terminal('reference_','参考／回流端')+field('数值','value')+field('单位','unit',['V','A'])+field('电流连接方式','distribution',[['total','引脚组总电流'],['distributed','逐引脚电流']])+field('电流方向','current_direction',[['draw','从板抽取'],['inject','向板注入']])+field('理想零电位参考','ground_terminal',[['none','不指定'],['negative','参考端'],['positive','正端']])+field('接触半径（μm，可空）','contact_radius_um')+field('说明','notes')+'</div><p class="caption" id="detail-error" role="alert"></p>',[['save-detail','保存此连接']]);
  all('[data-field]').forEach(e=>{if(e.tagName==='SELECT')e.value=r[e.dataset.field]??'';e.onchange=()=>{const k=e.dataset.field;r[k]=e.value;for(const p of ['','reference_'])if([p+'net',p+'component'].includes(k)){r[p+'pins']=[];draw();}};});
  all('[data-pins]').forEach(e=>e.onchange=()=>r[e.dataset.pins]=[...e.selectedOptions].map(o=>o.value));
  $('#save-detail').onclick=()=>{try{const trial=structuredClone(task);if(original.configured){const old=structuredClone(trial.dc_sources.find(v=>v.id===r.id));delete old.revisions;r.revisions=[...(r.revisions||[]),old];trial.dc_sources[trial.dc_sources.findIndex(v=>v.id===r.id)]=r;}else trial.dc_sources.push(r);
   const error=Electrical.binding(r,task.inventory,r.kind==='probe');if(error)throw Error(error);
   if(!r.name||task.dc_sources.some(v=>v.id!==r.id&&v.name===r.name))throw Error('请填写不重复的激励名称');
   if(!['voltage','current','probe'].includes(r.kind))throw Error('请选择源／探针');
   if(r.kind==='probe'){delete r.value;delete r.unit;r.ground_terminal='none';}
   const rowError=Workbench.status({...r,configured:true},trial);if(rowError!=='本行字段已检查')throw Error(rowError);
   if(Workbench.fieldInvalid(r,task,'contact'))throw Error('接触半径必须为有限正数');
   trial.confirmations={};commit(trial,'已保存 '+r.name);$('#dialog').close();
  }catch(error){$('#detail-error').textContent=error.message;}};
 }draw();
}
function download(name,text,type='text/plain') {
 const url=URL.createObjectURL(new Blob([text],{type})),link=document.createElement('a');link.href=url;link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function check(next=false) {
 const issues=Electrical.issues(task);
 openDialog(next?'下一步：边界与求解设置':'检查源与探针配置','<div class="issues">'+(issues.length?issues.map(e=>'<p>'+esc(e)+'</p>').join(''):'<p>参数检查通过。</p>')+'</div><p class="readonly-note">独立交互稿到此为止。当前未接入边界页面、ANSYS写入或求解。</p>');
}
for(const selector of ['#reference','#positive'])$(selector).innerHTML=option('','请选择')+task.inventory.nets.map(n=>option(n)).join('');
$('#network-options').innerHTML=task.inventory.nets.map(n=>option(n)).join('');
$('#classify-nets').onclick=()=>{if(typeof onClassify==='function')onClassify();else feedback('此独立审核页只浏览已有分类；请返回任务窗口修改分类');};
$('#analysis-grounds').innerHTML=classifiedGrounds.map(n=>'<option value="'+esc(n)+'" '+(analysisGrounds.has(n)?'selected':'')+'>'+esc(n)+'</option>').join('');
$('#analysis-grounds').onchange=e=>{analysisGrounds=new Set([...e.target.selectedOptions].map(o=>o.value));applyAnalysis();};$('#apply-analysis').onclick=applyAnalysis;
$('#show-existing').onclick=()=>{showExisting=!showExisting;$('#show-existing').textContent=showExisting?'返回分析电源器件':'仅查看已有激励';clearSelection();};
$('#clear-filters').onclick=()=>{$('#row-search').value='';$('#net-search').value='';$('#hide-rlc').checked=false;clearSelection();renderNets();};
$('#net-search').oninput=()=>{clearSelection();renderNets();};$('#row-search').oninput=clearSelection;$('#hide-rlc').onchange=clearSelection;
$('#select-all').onchange=e=>{selected=new Set(e.target.checked?visibleRows().map(r=>r.key):[]);paintSelection();};
$('#undo').onclick=()=>{if(!undoTask)return;task=undoTask;projection=Workbench.rows(task);undoTask=null;selected.clear();$('#undo').disabled=true;renderRows();feedback('已撤销上次修改，原值和历史均已恢复。');};
$('#check').onclick=()=>check();$('#next').onclick=()=>check(true);
$('#help').onclick=()=>openDialog('怎样配置DCIR源与探针','<p>1. 左侧勾选要处理的电源网络。</p><p>2. 在器件表中选行；Ctrl多选，Shift连续选择。</p><p>3. 单行可直接改表格单元格；批量修改先选行，再设置下方某一项并点击Update。其他字段保持不变。</p><p>4. 点击连接详情，检查参考引脚、电流方向和理想零电位。</p><p>5. 检查配置。关闭前可导出JSON保存草稿。</p><p>切换筛选会清除行选择。电流值按每条连接设置，不自动分摊。</p><p>Terminal尚未实现；不会被转换为其他激励。</p>');
$('#naming').onclick=()=>openDialog('命名规则','<p>首次编辑器件时，生成“类型_器件_网络”名称；重名追加数字。后续修改保留名称与ID。</p><p>可在单行连接详情中改名；导入CSV以完整名称匹配已有连接，并在确认前显示差异。</p>');
$('#export').onclick=()=>{openDialog('导出本页草稿','<p>JSON保留完整草稿和历史；CSV用于连接参数交换，可从“导入配置”重新读入。</p>',[['export-json','导出完整JSON'],['export-csv','导出连接CSV']]);$('#export-json').onclick=()=>download('DCIR审核草稿.json',JSON.stringify(task,null,2),'application/json');$('#export-csv').onclick=()=>download('DCIR连接配置.csv','\uFEFF'+Electrical.csv(task.dc_sources,Electrical.contract.dc_fields),'text/csv');};
$('#template').onclick=()=>download('DCIR连接模板.csv','\uFEFF'+Electrical.csv([],Electrical.contract.dc_fields),'text/csv');
$('#import').onclick=()=>$('#file').click();
$('#file').onchange=async e=>{const file=e.target.files[0];e.target.value='';if(!file)return;try{if(file.size>4*1024*1024)throw Error('CSV超过4MiB');const bytes=await file.arrayBuffer(),text=new TextDecoder('utf-8',{fatal:true}).decode(bytes),plan=Workbench.importCSV(task,text,uid),baseline=JSON.stringify(task);
 const labels={name:'名称',kind:'源／探针',net:'正端网络',component:'正端器件',pins:'正端引脚',reference_net:'参考网络',reference_component:'参考器件',reference_pins:'参考引脚',value:'数值',unit:'单位',distribution:'电流连接方式',current_direction:'电流方向',ground_terminal:'零电位参考',contact_radius_um:'接触半径',notes:'说明'},display=v=>v==null||v===''?'未设置':Array.isArray(v)?v.join(', '):typeof v==='object'?JSON.stringify(v):String(v);
 const differences=plan.changes.flatMap(r=>Object.keys(r.after).filter(k=>!['id','revisions','source'].includes(k)&&JSON.stringify(r.before?.[k])!==JSON.stringify(r.after[k])).map(k=>'<tr><td>'+esc(r.name)+'</td><td>'+esc(r.action)+'</td><td>'+esc(labels[k]||'附加字段 '+k)+'</td><td>'+esc(display(r.before?.[k]))+'</td><td>'+esc(display(r.after[k]))+'</td></tr>')).join('');
 openDialog('确认导入差异','<p>仅替换同名连接；其他已有连接保留。取消不会改变草稿。</p><table><thead><tr><th>名称</th><th>操作</th><th>字段</th><th>原值</th><th>新值</th></tr></thead><tbody>'+differences+'</tbody></table>',[['accept-import','确认导入']]);
 $('#accept-import').onclick=()=>{if(JSON.stringify(task)!==baseline)return feedback('草稿已变化，请重新导入',true);commit(plan.task,'已导入'+plan.changes.length+'条配置');$('#dialog').close();};
 }catch(error){feedback('未导入：'+error.message,true);}};
$('#provenance').textContent='真实ODB++清单副本 · '+task.inventory.layers.length+'物理层 / '+task.inventory.nets.length+'网络 / '+Object.keys(task.inventory.components).length+'器件。'+(analysisGrounds.size?'参考地已选 '+[...analysisGrounds].join('、')+'；勾选电源或点击确认后保存分析范围。':'尚无明确参考地，请从左侧选择或打开网络分类。')+'未预填电压或电流；本页不会保存到现有服务。';
window.addEventListener('beforeunload',e=>{if(JSON.stringify(task)!==JSON.stringify(initial)){e.preventDefault();e.returnValue='';}});
renderNets();renderRows();
'''


def integrated_body():
    body = BODY.replace('<main class="review">', '<div class="review">').replace('</main>', '</div>')
    start, end = body.index(' <header>'), body.index('</header>') + len('</header>')
    body = body[:start] + ('<div class="editor-title"><p class="caption">单行直接编辑表格；'
                          '批量修改选中行后使用下方Update。</p><button class="help" '
                          'id="help" aria-label="工作台操作说明">?</button></div>') + body[end:]
    body = body.replace('本页只修改独立内存副本，不连接当前服务，不执行仿真。关闭页面后未导出的修改不会保留。',
                        '修改将同步到当前任务草稿；请用顶部“保存任务”保存。原生执行请到第六步预览并确认。')
    body = re.sub(r' <footer>.*?</footer>', '', body)
    # Prefix IDs as well as selectors so the task window keeps its own Next/dialog.
    body = body.replace('id="', 'id="dcir-').replace('for="', 'for="dcir-')
    body = body.replace('aria-labelledby="', 'aria-labelledby="dcir-')
    body = body.replace('list="network-options"', 'list="dcir-network-options"')
    return '<div class="dcir-host" id="dcir-host">' + body + '</div>'


def integrated_style():
    def scope(match):
        selectors = match.group(0)
        if selectors.lstrip().startswith('@'):
            return selectors
        return ','.join('.dcir-host' if selector.strip() == 'body' else
                        '.dcir-host ' + selector.strip().replace('main.review', '.review')
                        for selector in selectors.split(','))
    return re.sub(r'[^{}]+(?=\{)', scope, CSS) + '.dcir-host .review{padding:0;max-width:none;margin:0}'


def integrated_script():
    runtime = UI.replace("const initial=JSON.parse(document.getElementById('task-data').textContent);",
                         'const initial=initialTask;')
    runtime = runtime.replace("const $=s=>document.querySelector(s),all=s=>[...document.querySelectorAll(s)],uid=()=>crypto.randomUUID();",
                              "const selector=s=>s.replace(/#([A-Za-z][\\w-]*)/g,'#dcir-$1');"
                              "const $=s=>host.querySelector(selector(s)),all=s=>[...host.querySelectorAll(selector(s))],uid=()=>crypto.randomUUID();")
    runtime = runtime.replace("list=\"network-options\"", "list=\"dcir-network-options\"")
    runtime = runtime.replace('id="', 'id="dcir-').replace('for="', 'for="dcir-')
    runtime = runtime.replace('netFilter=new Set()',
                              "netFilter=new Set(Circuit.selected(initialTask,'power'))")
    runtime = runtime.replace('undoTask=structuredClone(task);task=next;',
                              'undoTask=structuredClone(task.dc_sources);task=next;')
    runtime = runtime.replace('function applyAnalysis(){', "function applyAnalysis(){\n if(!host.isConnected)return;")
    runtime = runtime.replace('function commit(next,message) {',
                              "function commit(next,message) {\n if(!host.isConnected)throw Error('页面或任务已变化，请重新操作');")
    runtime = runtime.replace("feedback(message+'；仅更新本页草稿，可撤销。');",
                              "feedback(message+'；已同步到当前任务草稿，可撤销。');onChange(structuredClone(task.dc_sources));")
    runtime = runtime.replace('task=undoTask;projection=', 'task={...task,dc_sources:undoTask};projection=')
    runtime = runtime.replace("feedback('已撤销上次修改，原值和历史均已恢复。');",
                              "feedback('已撤销上次修改，原值和历史均已恢复。');onChange(structuredClone(task.dc_sources));")
    start, end = runtime.index('function download('), runtime.index('\nfunction check(')
    runtime = runtime[:start] + r'''
function download(name,text,type='text/plain') {
 openDialog('导出 '+name,'<p>复制文本并保存到D/E盘；不使用浏览器默认下载目录。</p><textarea id="export-text" rows="14" style="width:100%" aria-label="导出配置">'+esc(text)+'</textarea>',[['select-export','全选文本']]);
 $('#select-export').onclick=()=>{$('#export-text').focus();$('#export-text').select();};
}
''' + runtime[end:]
    runtime = runtime.replace("const issues=Electrical.issues(task);", "const issues=Electrical.issues(task);if(next){onNext();return;}")
    runtime = runtime.replace('独立交互稿到此为止。当前未接入边界页面、ANSYS写入或求解。',
                              '这里只检查源与探针参数；原生执行请到第六步预览并确认。')
    runtime = runtime.replace('关闭前可导出JSON保存草稿。', '使用顶部“保存任务”保存当前配置。')
    runtime = runtime.replace('真实ODB++清单副本 · ', '当前任务设计清单 · ')
    runtime = runtime.replace('未预填电压或电流；本页不会保存到现有服务。', '修改会进入当前任务草稿；请在顶部保存任务。')
    runtime = runtime.replace('const bytes=await file.arrayBuffer(),text=',
                              'const bytes=await file.arrayBuffer();if(!host.isConnected)return;const text=')
    runtime = re.sub(r"window.addEventListener\('beforeunload'.*?;\n", '', runtime)
    return (PI_CORE + CORE + '\nconst DCIRWorkbench={html:' + json.dumps(integrated_body(), ensure_ascii=False)
            + ',mount(host,initialTask,onChange,onNext,onAnalysis=()=>{},onClassify=()=>{}){\ntry{\n' + runtime + r'''
}catch(error){
 const diagnostics=JSON.stringify({stage:'DCIR工作台初始化',message:String(error.message||error),browser:typeof navigator==='undefined'?'unavailable':navigator.userAgent,hasOwn:typeof Object.hasOwn,arrayAt:typeof Array.prototype.at,networks:initialTask.inventory?.nets?.length||0,components:Object.keys(initialTask.inventory?.components||{}).length},null,2);
 host.innerHTML='<section role="alert" class="notice"><h3>DCIR工作台未能加载</h3><p>设计清单仍保留。可打开网络分类，或复制下方诊断供排查。</p><button class="button" data-recover-classification>打开网络分类</button><textarea readonly rows="9" style="width:100%" aria-label="初始化诊断"></textarea><button class="button" data-select-diagnostic>全选诊断</button></section>';
 host.querySelector('textarea').value=diagnostics;host.querySelector('[data-recover-classification]').onclick=onClassify;host.querySelector('[data-select-diagnostic]').onclick=()=>{host.querySelector('textarea').focus();host.querySelector('textarea').select();};
}
}};
''')
