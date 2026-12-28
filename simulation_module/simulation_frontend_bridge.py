"""Same-origin source-reader controls, independent of native solver capabilities."""

OFFLINE_BRIDGE = r'''
const bridgeConfig=null;
function bridgePanel(){return '<div class="notice">静态审核模式：请用启动器解析真实设计。</div>';}
function bindBridge(){}
function sourceMappingPanel(){return '';}
function bindSourceMapping(){}
'''

BRIDGE = r'''
const bridgeConfig=JSON.parse(document.querySelector('#bridge-settings').textContent);
const bridgeInitial=JSON.parse(document.querySelector('#initial-task').textContent);
const bridgeState={input:{path:'',step:'',encoding:'auto',...(bridgeInitial.design_input||{})},job:null,result:null,busy:false,submitted:null,phase:'尚未读取',error:'',diagnostics:null,timer:null};
async function bridgeAPI(path,method='GET',data){const response=await fetch(path,{method,headers:{'X-Simulation-Token':bridgeConfig.token,...(data?{'Content-Type':'application/json'}:{})},...(data?{body:JSON.stringify(data)}:{})});const result=await response.json();if(!response.ok)throw Error(result.error||'本机服务请求失败');return result;}
function sourceRows(inventory){return inventory.layers.map(r=>{const known=typeof r.thickness_um==='number'&&Number.isFinite(r.thickness_um)&&r.thickness_um>0;return {id:'source-'+inventory.design_sha256.slice(0,16)+'-'+r.id,name:r.name,category:r.category,thickness:known?String(r.thickness_um):'',unit:'um',material:'',status:known?(r.thickness_status==='candidate'?'candidate':'valid'):'missing',notes:'源文件材料名：'+(r.material_name||'未提供')+'；'+(r.thickness_issue|| (known?'设计厚度已读取':'源厚度缺失')),source:{kind:'odb_source',record_id:r.id,design_sha256:inventory.design_sha256,step:inventory.step,evidence:structuredClone(r.source),thickness:structuredClone(r.thickness_source||{})}};});}
function bridgeSummary(inv){const v=inv.source_validation||{};return `${inv.layers?.length||0}物理层 · ${inv.nets?.length||0}网络 · ${Object.keys(inv.components||{}).length}器件 · ${v.total_pins||0}源引脚，其中${v.selectable_pins||0}可绑定；${v.conflicts?.length||0}条引用待核对。`}
function bridgePanel(){
 if(!bridgeConfig)return '<div class="notice">静态审核模式。请用启动器打开本机服务，解析PCB设计文件。</div>';
 const inv=bridgeState.result?.inventory,adopted=task.design.sha256&&task.inventory.design_sha256===task.design.sha256;
 return panel('1 · 导入PCB设计',`<p>选择ODB++文件，读取层序、网络和器件。${bridgeConfig.dcir_workflow_test?'本实例支持设计读取，并可用核验缓存运行DCIR流程测试。':'当前支持设计读取和参数配置，暂不写入ANSYS。'}</p><div class="tool-row"><button class="button" id="pick-source">选择ODB++压缩文件</button><button class="button" id="pick-directory">选择ODB++文件夹</button><button class="button primary" id="read-source" ${bridgeState.busy?'disabled':''}>解析设计文件</button><button class="button" id="cancel-source" ${bridgeState.busy?'':'disabled'}>取消</button></div><p id="picker-status" role="status" aria-live="polite"></p>${input('设计路径（文件或文件夹；包含多份设计时会列出供选择）',bridgeState.input.path,'id="source-path"')}${selectField('文字编码',bridgeState.input.encoding,[['auto','自动检测（UTF-8优先，GB18030回退）'],['utf-8-sig','UTF-8'],['gb18030','GB18030（常见中文设计）']],'id="source-encoding"')}<p>自动检测不会替换乱码；解析后请核对中文网络名。若仍异常，可手动指定编码重新解析。</p>${inv?.state==='requires_step_selection'?selectField('选择板件／设计单元',bridgeState.input.step,inv.steps,'id="source-step"'):'<input id="source-step" type="hidden" value="'+esc(bridgeState.input.step)+'">'}<div role="status" aria-live="polite"><p id="source-state">${esc(bridgeState.phase)}</p>${bridgeState.busy?'<progress aria-label="正在解析设计"></progress>':''}<p class="error">${esc(bridgeState.error)}</p>${bridgeState.error&&bridgeState.diagnostics?'<button class="button" id="source-copy-error">复制错误说明</button><button class="button" id="source-export-diagnostic">导出诊断包</button>':''}</div><div id="source-report">${inv?.state==='source_inventory_ready'?`<h3>核对解析结果</h3><p>文字编码：${esc(inv.source_encoding||'未确定')}</p>${(inv.notes||[]).map(n=>'<p>'+esc(n)+'</p>').join('')}<p>${esc(bridgeSummary(inv))}</p><button class="button primary" id="adopt-source">使用此设计</button><details><summary>查看需要核对的记录</summary><pre>${esc(JSON.stringify({conflicts:inv.source_validation.conflicts.slice(0,30),orphan_references:inv.source_validation.orphan_references.slice(0,30)},null,2))}</pre><p>这里只显示前30项，完整资料保存在本机作业回执。</p></details>`:''}</div>${adopted?'<p class="ok">当前采用：'+esc(task.design.name)+'；已读取设计对象，尚未原生验证。</p>':''}`);
}

async function bridgePoll(id){
 try{
  const job=await bridgeAPI('/api/jobs/'+id);if(bridgeState.job!==id)return;
  bridgeState.phase=(job.phase||job.state)+(Number.isFinite(job.current)?' · 已处理 '+job.current+(job.total?' / '+job.total:''):'');
  if(job.state==='running'){if(page===0)renderPage();bridgeState.timer=setTimeout(()=>bridgePoll(id),250);return;}
  bridgeState.busy=false;bridgeState.diagnostics=job.error||null;
  if(job.state==='completed'){if(bridgeState.submitted!==JSON.stringify(bridgeState.input)){bridgeState.error='读取期间输入已变化，结果未采用；请重新读取';bridgeState.result=null;}else{bridgeState.result=job.result;bridgeState.error='';}}
  else bridgeState.error=job.error?.message||'作业已取消或失败；未替换现有草稿';
  if(page===0)renderPage();else notice(bridgeState.phase+'；返回设计与数据页查看');
 }catch(error){bridgeState.busy=false;bridgeState.error='无法取得服务回执：'+error.message;if(page===0)renderPage();}
}
function chooseSource(path){bridgeState.diagnostics=null;bridgeState.input.path=path;bridgeState.input.step='';bridgeState.result=null;bridgeState.error='';bridgeState.phase='已选择设计，请点击解析设计文件';renderPage();}
async function resolveDesign(path){
 const r=await bridgeAPI('/api/design-candidates','POST',{path});
 if(r.candidates.length===1){if(bridgeState.input.path!==r.candidates[0])chooseSource(r.candidates[0]);return true;}
 modal('请选择本次导入的设计',`<p>找到${r.candidates.length}份候选设计。每次导入一份，不自动合并。</p><div class="table-scroll"><table><thead><tr><th>文件或目录完整路径</th><th>操作</th></tr></thead><tbody>${r.candidates.map((p,i)=>`<tr><td>${esc(p)}</td><td><button class="button" data-design-choice="${i}">选择此设计</button></td></tr>`).join('')}</tbody></table></div>`);
 all('[data-design-choice]').forEach(b=>b.onclick=()=>{chooseSource(r.candidates[Number(b.dataset.designChoice)]);$('#dialog').close();});return false;
}
let pickerSerial=0;
async function openDesignBrowser(mode,path='D:/'){
 const serial=++pickerSerial;
 modal(mode==='file'?'选择ODB++压缩文件':'选择ODB++文件夹',`<p role="status">正在读取目录…</p>`);
 try{
  const r=await bridgeAPI('/api/design-browser','POST',{path});if(serial!==pickerSerial||!$('#dialog').open)return;
  modal(mode==='file'?'选择ODB++压缩文件':'选择ODB++文件夹',`<p>点击文件夹进入；${mode==='file'?'点击一个ZIP、TGZ或TAR.GZ文件完成选择。':'进入目标目录后，点击“选择当前文件夹”；其中有多份设计时会再次列出供选择。'}</p><div class="tool-row"><button class="button" data-browse="D:/">D盘</button><button class="button" data-browse="E:/">E盘</button>${r.parent?'<button class="button" data-browse="'+esc(r.parent)+'">上一级</button>':''}</div><label for="browse-path">当前文件夹路径</label><div class="tool-row"><input id="browse-path" value="${esc(r.path)}"><button class="button" id="browse-go">转到目录</button></div><div class="table-scroll"><table><thead><tr><th>名称</th><th>类型</th><th>操作</th></tr></thead><tbody>${r.entries.map((v,i)=>`<tr><td>${esc(v.name)}</td><td>${v.directory?'文件夹':'ODB++压缩包'}</td><td>${v.directory?'<button class="button" data-open-folder="'+i+'">进入</button>':mode==='file'?'<button class="button" data-open-file="'+i+'">选择此文件</button>':'—'}</td></tr>`).join('')}</tbody></table>${!r.entries.length?'<p>此目录没有可显示的子目录或设计压缩文件。</p>':''}</div>${mode==='directory'?'<button class="button primary" id="browse-use-folder">选择当前文件夹</button>':''}<p class="error" id="browse-error" role="alert"></p>`);
  all('[data-browse]').forEach(b=>b.onclick=()=>openDesignBrowser(mode,b.dataset.browse));
  $('#browse-go').onclick=()=>openDesignBrowser(mode,$('#browse-path').value);
  $('#browse-path').onkeydown=e=>{if(e.key==='Enter')openDesignBrowser(mode,e.target.value)};
  all('[data-open-folder]').forEach(b=>b.onclick=()=>openDesignBrowser(mode,r.entries[Number(b.dataset.openFolder)].path));
  all('[data-open-file]').forEach(b=>b.onclick=()=>{chooseSource(r.entries[Number(b.dataset.openFile)].path);$('#dialog').close();});
  if($('#browse-use-folder'))$('#browse-use-folder').onclick=async()=>{try{if(await resolveDesign(r.path))$('#dialog').close();}catch(e){$('#browse-error').textContent=e.message;}};
 }catch(e){if(serial===pickerSerial&&$('#dialog').open){$('#dialog-content').innerHTML='<p class="error">未读取目录：'+esc(e.message)+'</p><p>关闭后可重试，或直接在主页面粘贴设计路径。</p>';}}
}
function bindBridge(){if(!bridgeConfig)return;
 if($('#source-copy-error'))$('#source-copy-error').onclick=async()=>{try{await navigator.clipboard.writeText(JSON.stringify(bridgeState.diagnostics,null,2));notice('错误说明已复制');}catch(e){notice('复制失败：'+e.message);}};
 if($('#source-export-diagnostic'))$('#source-export-diagnostic').onclick=async()=>{try{const v=await bridgeAPI('/api/jobs/'+bridgeState.job+'/diagnostics','POST',{});notice('诊断包已保存：'+v.path);}catch(e){notice(e.message);}};

 for(const [id,mode] of [['pick-source','file'],['pick-directory','directory']])$('#'+id).onclick=()=>openDesignBrowser(mode);

 for(const [id,key] of [['source-path','path'],['source-step','step'],['source-encoding','encoding']])$('#'+id).onchange=e=>{bridgeState.input[key]=e.target.value;bridgeState.result=null;bridgeState.phase='输入已变化，请重新读取';$('#source-report')?.replaceChildren();$('#source-state').textContent=bridgeState.phase;};
 $('#read-source').onclick=async()=>{if(bridgeState.busy)return;bridgeState.diagnostics=null;bridgeState.busy=true;$('#read-source').disabled=true;try{if(!await resolveDesign(bridgeState.input.path)){bridgeState.busy=false;renderPage();return;}}catch(e){bridgeState.busy=false;bridgeState.error=e.message;renderPage();return;}bridgeState.error='';bridgeState.result=null;bridgeState.phase='提交读取任务';bridgeState.submitted=JSON.stringify(bridgeState.input);
  try{const result=await bridgeAPI('/api/jobs','POST',{action:'source_inventory',request_id:uid(),...bridgeState.input});bridgeState.job=result.job_id;if(page===0)renderPage();await bridgePoll(result.job_id);}
  catch(error){bridgeState.busy=false;bridgeState.error=error.message;if(page===0)renderPage();}
 };
 $('#cancel-source').onclick=async()=>{try{await bridgeAPI('/api/jobs/'+bridgeState.job+'/cancel','POST',{});bridgeState.phase='已请求取消，等待安全退出';if(page===0)renderPage();}catch(e){notice(e.message)}};
 if($('#adopt-source'))$('#adopt-source').onclick=()=>{
  if(!confirm('采用真实源清单？将替换设计身份、对象清单和层映射，保留现有叠层及连接草稿；原文件不变。冲突引脚不能自动绑定。'))return;
  const historicalRegion=task.inventory.stack_region_review;const r=bridgeState.result;if(!r){notice('输入已变化，请重新读取');return;}netUI.page=0;netUI.query='';if(task.design.sha256!==r.design.sha256||task.design.step!==r.inventory.step)delete task.net_review;task.design={...structuredClone(r.design),step:r.inventory.step};task.inventory=structuredClone(r.inventory);if(task.inventory.multizone==null&&historicalRegion?.design_sha256===r.design.sha256&&historicalRegion?.step===r.inventory.step){task.inventory.stack_region_review=structuredClone(historicalRegion);}if(!task.net_review){const classified=Circuit.classify(task);task.net_review=classified.review;task.network_classification=classified.metadata;}task.mapping={};task.design_selection={name:r.design.name,unparsed:false};task.design_input=structuredClone(bridgeState.input);task.project.design_step=r.inventory.step;if(!task.layers.length)assignSourceStack();fileToken++;changed();show(0);
 };

}
function sourceMappingPanel(){const inv=task.inventory;if(inv.origin!=='odb_source_verified')return '';
 return `<details><summary>查看已读取的源资料与引用检查</summary><p>${esc(bridgeSummary(inv))}</p><button class="button" id="import-source-stack">重新从设计层序和原始厚度建立草稿</button><p class="quiet-note">重新建立会替换当前叠层草稿，执行前需要确认。引脚引用问题与本页层映射分别处理。</p><pre>${esc(JSON.stringify(inv.source_validation.conflicts.slice(0,30),null,2))}</pre></details>`;
}
function assignSourceStack(){const rows=sourceRows(task.inventory);applyDefaultStackMaterials(rows);C.replaceLayers(task,rows);task.mapping=Object.fromEntries(rows.map(r=>[r.id,r.source.record_id]));resetLayerTools();selected=rows[0]?.id;}
function importSourceStack(){if(!confirm('用设计层序与原始厚度替换叠层草稿？导体和介质缺失厚度保留空白，阻焊缺失厚度填18μm；材料按分类采用默认模板，铜重换算值仍需确认。'))return;assignSourceStack();changed();show(1);}
function bindSourceMapping(){if($('#import-source-stack'))$('#import-source-stack').onclick=importSourceStack;}
'''
