"""Native workflow-test controls, sharing the existing draft and job service."""

SCRIPT = r'''
const nativeState={job:null,preview:null,busy:false,phase:'尚未执行',result:null,error:'',timeline:[],workspace:'',diagnostics:null,started:null,finished:null};
document.addEventListener('DOMContentLoaded',async()=>{if(!bridgeConfig)return;try{const e=await bridgeAPI('/api/environment');if(e.native_job?.task_id===task.task_id){nativeState.job=e.native_job.job_id;nativeState.busy=true;await nativePoll(nativeState.job);}}catch(error){notice('未恢复流程监护：'+error.message);}});
document.addEventListener('simulation:draft-changed',()=>{nativeState.preview=null;});
function nativeSettings(){if(task.task_type!=='dcir')return '';
 const ex=task.execution,ground=task.dc_sources.find(r=>r.ground_terminal==='negative')?.id||'';
 return panel('孔壁与原生执行参数',`<p>孔壁镀层是过孔内壁的铜厚，不是叠层铜厚。请填写实际工艺值；本案例25μm仅用于流程测试。</p><div class="property-grid">
 ${selectField('SIwave运行方式',ex.native_display||'background',[['background','后台运行（隐藏SIwave窗口）'],['foreground','前台运行（显示SIwave窗口）']],'data-native="native_display"')}<p>两种模式都全自动配置、求解与导出；后台模式仍使用本机SIwave程序，不需要你操作软件窗口。</p>
 ${input('孔壁镀铜厚度 / μm',ex.via_plating_um,'data-native="via_plating_um" step="any"','number')}
 ${input('电流源内部并联电阻 / Ω（默认50 MΩ）',ex.current_parallel_ohm,'data-native="current_parallel_ohm" step="any"','number')}<div><button class="button" id="native-default-resistance">恢复50 MΩ默认值</button><p>这是电流源模型的内部参数，不是PCB器件电阻；仅配置电流源时需要。默认值已在2025 R2验证，可自行修改。</p><p>来源：${esc(task.parameter_sources['execution.current_parallel_ohm']||'已保存任务')}</p></div>
 ${selectField('未指定材料的层',ex.material_policy,[['preserve','沿用原设计材料（不覆盖）']],'data-native="material_policy"')}
 ${selectField('异常电容值的处理',ex.capacitor_policy,[['stop','停止，等待核对实际值'],['test_100nf','使用100nF，仅流程测试']],'data-native="capacitor_policy"')}
 ${selectField('参考引脚未逐一指定时',ex.reference_binding,[['explicit','停止，要求逐一选择'],['same_component_ground','使用同器件在参考网络上的全部真实引脚']],'data-native="reference_binding"')}
 ${selectField('理想0V参考（使用该电压源的参考端）',ground,task.dc_sources.filter(r=>r.kind==='voltage').map(r=>[r.id,r.name]),'id="native-ground"')}
 ${selectField('本次验收范围',ex.acceptance,[['workflow_test','流程测试：完成计算和结果读取；收敛状态单独显示']],'data-native="acceptance"')}
 </div><p class="quiet-note">本版按所选2020及以上安装版本尝试DCIR；2025 R2已验证，其他版本先检查接口。仅支持直流总电流负载及原材料保留。未支持的高级参数会明确阻止执行。</p>`);
}
function nativeAudit(){if(task.task_type!=='dcir')return '';
 const r=nativeState.result;
 return panel('调用SIwave完成流程测试',`<p>先检查参数 → 必要时转换设计 → 确认写入独立副本 → 运行DCIR → 导出结果 → 重开工程核对。</p><p>转换工程与ODB++校验值绑定；没有有效缓存时自动转换。不会修改源设计，也不复用以前的求解结果。</p><div class="tool-row"><button class="button" id="native-preview" ${!bridgeConfig||nativeState.busy?'disabled':''}>检查执行参数</button><button class="button primary" id="native-run" ${!bridgeConfig||nativeState.busy||!nativeState.preview?'disabled':''}>确认并运行DCIR</button><button class="button" id="native-cancel" ${nativeState.busy?'':'disabled'}>请求停止</button></div><h3>流程状态监护</h3><p>运行使用提交时的固定配置快照；继续编辑不会改变正在运行的任务。</p>${nativeState.started?`<p>总耗时：${Math.max(0,Math.floor((nativeState.finished||Date.now()/1000)-nativeState.started))}秒；当前步骤：${nativeState.timeline.length?Math.max(0,Math.floor((nativeState.finished||Date.now()/1000)-nativeState.timeline.at(-1).at)):0}秒。</p>`:''}<p>当前步骤由实际执行回执更新；未能量化的原生调用显示忙碌状态，不虚构进度。</p><ol>${nativeState.timeline.map(v=>'<li>'+esc(new Date(v.at*1000).toLocaleTimeString())+' · '+esc(v.phase)+'</li>').join('')}</ol>${nativeState.workspace?'<p>本次日志目录：'+esc(nativeState.workspace)+'</p>':''}<div role="status" aria-live="polite"><p>${esc(nativeState.phase)}</p>${nativeState.busy?'<progress aria-label="原生任务运行中"></progress>':''}<p class="error">${esc(nativeState.error)}</p>${nativeState.diagnostics?'<p>工作进程目录：'+esc(nativeState.diagnostics.job_directory||'未创建')+'</p><p>转换目录：'+esc(nativeState.diagnostics.native_directory||'未开始转换')+'</p><ul>'+ (nativeState.diagnostics.diagnostic_files||[]).map(p=>'<li>'+esc(p)+'</li>').join('')+'</ul><button class="button" id="native-copy-error">复制错误说明</button><button class="button" id="native-export-diagnostic">导出诊断包</button>':''}</div>
 ${r?.warnings?.length?'<ul>'+r.warnings.map(v=>'<li>'+esc(v)+'</li>').join('')+'</ul>':''}
 ${r?.workflow_passed?`<p class="ok">调用、求解、导出及重开读取已完成；${r.sources}个源、${r.layers}层。</p><p class="${r.converged?'ok':'error'}">收敛：${r.converged?'达到要求':'未达到要求'}；${r.passes}轮，最终误差${esc(r.final_error_percent)}%，目标${esc(r.criterion_percent)}%。</p><p>结果目录：${esc(r.output_directory)}</p><p>本次仅流程测试，不是工程结果验收。</p>`:''}
 ${task.execution_supplements?.length?'<details open><summary>本案例补充的参数及设置位置</summary><div class="table-scroll"><table><thead><tr><th>设置项</th><th>补充值</th><th>来源与理由</th><th>前端位置</th></tr></thead><tbody>'+task.execution_supplements.map(v=>'<tr><td>'+esc(v.label)+'</td><td>'+esc(({test_100nf:'100nF（仅流程测试）',preserve:'沿用原设计材料',same_component_ground:'同器件参考网络上的真实引脚',total:'所选引脚合计电流',draw:'从电源抽取',workflow_test:'只验收流程'}[v.value]??v.value))+'</td><td>'+esc(v.reason)+'</td><td>'+esc(v.location)+'</td></tr>').join('')+'</tbody></table></div></details>':''}`);
}
async function nativePoll(id){try{
 const j=await bridgeAPI('/api/jobs/'+id);if(nativeState.job!==id)return;
 nativeState.phase=j.phase||j.state;nativeState.started=j.started;nativeState.finished=j.finished||null;nativeState.timeline=j.timeline||[];nativeState.workspace=j.native_directory||j.workspace||j.log_directory||'';
 if(j.state==='running'){if(page===5)renderPage();setTimeout(()=>nativePoll(id),500);return;}
 nativeState.busy=false;nativeState.error=j.error?.message||'';nativeState.diagnostics=j.error||null;
 if(j.state==='completed'){nativeState.result=j.result;if(j.action==='dcir_preview')nativeState.preview={job:id,task:JSON.stringify(task)};}
 if(page===5)renderPage();else notice(nativeState.phase+'；到第6页查看回执');
 }catch(e){nativeState.busy=false;nativeState.preview=null;nativeState.error='无法取得回执：'+e.message+'；请勿重复启动，先核对原生软件和作业日志';if(page===5)renderPage();}}
async function startNative(action,confirmed=false){
 if(nativeState.busy)return;
 const problem=C.nativeExecutionProblems(task)[0];
 if(problem){nativeState.preview=null;nativeState.error=problem.message;nativeState.phase='参数检查未通过，尚未调用SIwave';notice(problem.message);page=4;renderPage();return;}
 if(action==='dcir_run'&&(!nativeState.preview||nativeState.preview.task!==JSON.stringify(task))){nativeState.preview=null;notice('配置已变化，请重新检查执行参数');renderPage();return;}
 if(action==='dcir_run'&&!confirmed){modal('确认运行流程测试',`<p>将在新工程副本中写入当前参数并运行DCIR。</p><p>运行方式：${task.execution.native_display==='foreground'?'前台显示':'后台运行'}；全程自动执行。</p><p>孔壁镀铜：${esc(task.execution.via_plating_um)}μm；异常电容：100nF测试值；最多${esc(task.setup.max_passes)}轮。</p><p>不修改源设计。计算完成与是否收敛分别记录，不作为工程验收。</p><button class="button primary" id="confirm-native-run">开始本次计算</button>`);$('#confirm-native-run').onclick=()=>{$('#dialog').close();startNative(action,true)};return;}
 const preview=nativeState.preview;nativeState.busy=true;nativeState.error='';nativeState.result=null;nativeState.phase='提交本机作业';nativeState.timeline=[];nativeState.workspace='';
 try{await bridgeAPI('/api/tasks','POST',task);const j=await bridgeAPI('/api/jobs','POST',{action,request_id:uid(),task:structuredClone(task),preview_job:preview?.job});nativeState.job=j.job_id;renderPage();await nativePoll(j.job_id);}
 catch(e){nativeState.busy=false;nativeState.preview=null;nativeState.error=e.message;renderPage();}
}
function bindNative(){all('[data-native]').forEach(el=>el.onchange=()=>{task.execution[el.dataset.native]=el.value;task.parameter_sources['execution.'+el.dataset.native]='用户输入';changed();renderPage();});
 if($('#native-default-resistance'))$('#native-default-resistance').onclick=()=>{task.execution.current_parallel_ohm=C.currentSourceDefault.value;task.parameter_sources['execution.current_parallel_ohm']=C.currentSourceDefault.source;changed();renderPage();};
 if($('#native-ground'))$('#native-ground').onchange=e=>{task.dc_sources.forEach(r=>r.ground_terminal=r.id===e.target.value?'negative':'none');changed();renderPage();};
 if($('#native-preview'))$('#native-preview').onclick=()=>startNative('dcir_preview');
 if($('#native-run'))$('#native-run').onclick=()=>startNative('dcir_run');
 if($('#native-copy-error'))$('#native-copy-error').onclick=async()=>{try{await navigator.clipboard.writeText(JSON.stringify(nativeState.diagnostics,null,2));notice('错误说明已复制');}catch(e){notice('复制失败：'+e.message);}};
 if($('#native-export-diagnostic'))$('#native-export-diagnostic').onclick=async()=>{try{const v=await bridgeAPI('/api/jobs/'+nativeState.job+'/diagnostics','POST',{});notice('诊断包已保存：'+v.path);}catch(e){notice(e.message);}};
 if($('#native-cancel'))$('#native-cancel').onclick=async()=>{try{await bridgeAPI('/api/jobs/'+nativeState.job+'/cancel','POST',{});nativeState.phase='已请求停止，等待原生调用结束';renderPage();}catch(e){notice(e.message)}};
}
'''
