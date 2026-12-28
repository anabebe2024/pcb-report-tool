"""Real service bindings for the reviewed postprocessing workbench component."""


def decorate(body,script,context):
    from html import escape
    convergence=context.get('convergence',{}).get('converged')
    body=body.replace('未达到要求','已达到要求' if convergence is True else '未达到要求' if convergence is False else '原运行未记录')
    note='流程测试：'+context.get('test_note','参数见运行记录')+'；不可作为工程验收。' if context.get('test_only') else '收敛状态及告警以本次运行记录为准。'
    body=body.replace('流程测试：25μm孔壁、100nF电容。导出成功不代表工程结论通过。',escape(note))
    body=body.replace('独立审核稿：方案保存与导出计划真实可用；执行进度仅作交互演示，不会调用SIwave或更改工程。原生能力证据单独显示。','选择已完成的运行结果。导出使用独立副本，不重新求解；缺参数、无数据和失败项分别说明。')
    body=body.replace('<section class="source">','<section class="source"><label class="field">结果运行<select id="run-select"></select></label><div class="actions"><input id="receipt-path" aria-label="历史运行回执路径" placeholder="历史求解目录中的receipt.json"><button id="register-run">载入历史结果</button></div>')
    body=body.replace('本审核稿不向此路径写入仿真成果。方案文件不包含绝对输出路径或仿真参数。','每次新建独立导出目录；失败项可原位重试，成功文件保留。')
    body=body.replace('演示不等于原生导出验收','真实作业状态与文件内容检查').replace('演示导出状态','开始导出').replace('Summary演示','打开Summary').replace('独立审核稿 · 源文件不变','正式本机作业 · 原工程不变')
    body=body.replace('E:\\AI_TempFile\\simulation_module\\postprocess-review\\exports','E:\\AI_TempFile\\simulation_module\\exports')
    body=body.replace('<aside class="rail">','<aside class="rail" style="display:none">').replace('<div class="shell">','<div class="shell" style="grid-template-columns:minmax(0,1fr)">')
    # The shared component keeps selection/validation; real execution replaces only its bindings.
    return body,script+'\n'+LIVE


LIVE=r'''
let liveJob=null,lastExport=null;
async function liveAPI(path,method='GET',data){const r=await fetch(path,{method,headers:{'X-Simulation-Token':D.live.token,...(data?{'Content-Type':'application/json'}:{})},...(data?{body:JSON.stringify(data)}:{})});const v=await r.json();if(!r.ok)throw Error(v.error||'本机服务请求失败');return v}
api=async(path,data)=>liveAPI('/api/postprocess/'+path.split('/').at(-1),'POST',{run_id:D.live.run_id,config:data});
$('#save').onclick=async()=>{try{const r=await liveAPI('/api/postprocess/save','POST',{run_id:D.live.run_id,config:collect(),directory:$('#directory').value});parent.postMessage({type:'simulation-postprocess-saved',config:collect(),directory:$('#directory').value},location.origin);modal('输出方案已保存','<p>'+esc(r.path)+'</p>')}catch(e){$('#error').textContent=e.message}};
function completedExport(j){setBusy(false);lastExport=j.result;$('#cancel').disabled=true;$('#retry').disabled=!jobs.some(r=>r.state==='failed');$('#summary').disabled=!lastExport;$('#status').textContent=j.error?.message||j.phase;$('#export-state').textContent=lastExport?.state==='cancelled'?'已停止；成功文件保留':j.state==='completed'?'导出完成（逐项结果见下表）':j.state;if(lastExport)$('#summary').onclick=()=>window.open('/api/postprocess/artifact/'+j.id+'/Summary.html?token='+encodeURIComponent(D.live.token),'_blank');}
async function pollExport(id){try{const j=await liveAPI('/api/jobs/'+id);if(liveJob!==id)return;if(j.items){jobs=j.items;renderJobs()}$('#status').textContent=(j.phase||j.state)+' · '+Math.floor((Date.now()/1000-j.started))+'秒';if(j.state==='running'){setTimeout(()=>pollExport(id),500);return}completedExport(j)}catch(e){setBusy(false);$('#error').textContent='监护连接中断：'+e.message+'。请刷新恢复状态，不要重复启动。'}}
async function submitExport(retry=false){if(busy)return;try{if(!D.live.run_id)throw Error('请先载入已完成的运行结果');setBusy(true);const c=collect();const r=await liveAPI('/api/jobs','POST',{action:'postprocess_export',request_id:crypto.randomUUID(),run_id:D.live.run_id,config:c,directory:$('#directory').value,...(retry?{retry_job:liveJob}:{})});liveJob=r.job_id;await pollExport(liveJob)}catch(e){setBusy(false);$('#error').textContent=e.message}}
$('#simulate').onclick=()=>submitExport();$('#retry').onclick=()=>submitExport(true);$('#cancel').onclick=async()=>{try{await liveAPI('/api/jobs/'+liveJob+'/cancel','POST',{});$('#status').textContent='已请求停止，等待当前原生操作到达安全边界'}catch(e){$('#error').textContent=e.message}};
$('#register-run').onclick=async()=>{if(busy)return;try{const r=await liveAPI('/api/postprocess/register','POST',{path:$('#receipt-path').value});location.href='/postprocess/?run='+encodeURIComponent(r.id)}catch(e){$('#error').textContent=e.message}};
$('#run-select').onchange=e=>{if(busy)return;location.href='/postprocess/?run='+encodeURIComponent(e.target.value)};
(async()=>{try{const r=await liveAPI('/api/postprocess/runs');$('#run-select').innerHTML='<option value="">请选择已完成的运行</option>'+r.runs.map(v=>'<option value="'+esc(v.id)+'" '+(v.id===D.live.run_id?'selected':'')+'>'+esc(v.name)+'</option>').join('');if(D.live.directory)$('#directory').value=D.live.directory;if(D.live.job_id){liveJob=D.live.job_id;setBusy(true);await pollExport(liveJob)}}catch(e){$('#error').textContent=e.message}})();
'''
