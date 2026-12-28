"""Read-only solved-run identities and independent DCIR export jobs."""
import copy
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import time
import uuid

from file_io import digest
from simulation_io import atomic_json
from simulation_postprocess import CATALOG, export_plan, validate_config, validate_html, validate_image, visible_native_field


def read_run(receipt_path):
    path=Path(receipt_path).resolve()
    if path.drive.upper() not in ('D:','E:') or path.name!='receipt.json':raise ValueError('请选择D/E盘求解目录中的receipt.json')
    receipt=json.loads(path.read_text('utf8'));root=path.parent
    project=Path(receipt.get('project','')).resolve()
    if project.parent!=root or project.suffix.lower()!='.siw' or not project.is_file():raise ValueError('求解工程缺失或不属于该回执')
    if receipt.get('state')!='workflow_completed':raise ValueError('该回执没有已完成的DCIR计算')
    task=json.loads((root/'frontend-task.json').read_text('utf8'))
    name=task['setup']['name'];results=project.with_suffix('.siwaveresults')
    candidates=[p for p in results.glob('*/*.lmap') if p.stem.endswith('_'+name)]
    if len(candidates)!=1:raise ValueError('未找到唯一的分析结果层清单')
    prefix=candidates[0].with_suffix('');layers=[]
    for line in candidates[0].read_text('gb18030').splitlines():
        f=shlex.split(line)
        if len(f)>=3 and f[2]=='METAL':layers.append(f[1])
    tree=prefix.with_suffix('.pwrtree').read_text('gb18030')
    nodes=re.findall(r'^B_NODE "([^"\n]+)"',tree,re.M)
    if not layers or not nodes:raise ValueError('结果缺少导体层或源节点')
    nets=sorted({r[p+'net'] for r in task['dc_sources'] for p in ('','reference_')})
    result_nets=sorted(set(nets)|{n for n in re.findall(r'(?:IN|OUT)_NET "([^"\n]+)"',tree) if n!='(NULL)'})
    files=[path,project,root/'frontend-task.json']+sorted(p for p in results.rglob('*') if p.is_file() and p.suffix.lower() not in ('.log','.tmp'))
    hashes={str(p.relative_to(root)):digest(p) for p in files}
    run_id=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()[:24]
    capabilities={r['id']:dict(state='unverified',reason='此项原生自动导出尚未接通') for r in CATALOG}
    for key in ('report','configuration','diagnostics','voltage_sources','current_sources','vias','voltage_probes','bondwires','loop_resistance','convergence','profile','simulation_properties','refinement','path_resistance','voltage','current_density','power_density'):
        capabilities[key]=dict(state='available',reason='从选定运行读取，执行后逐项校验内容')
    capabilities['power_tree']=dict(state='available',requires_node_limits=True,native_thresholds=True,reason='限值可单独填写；缺项使用明确标注的导出缺省值，不作工程合格判定')
    for key in ('icepak','mechanical'):capabilities[key]=dict(state='unverified',reason='已有热功耗映射的原生读取尚未接通；不能将未检查当作无数据')
    parameters=task.get('execution',{})
    test_note='；'.join(v for v in [('孔壁镀层 '+str(parameters['via_plating_um'])+' μm') if parameters.get('via_plating_um') else '', '未配置电容采用100 nF测试值' if parameters.get('capacitor_policy')=='test_100nf' else ''])
    return dict(id=run_id,receipt_path=str(path),project=str(project),prefix=str(prefix),hashes=hashes,
                context=dict(run_id=run_id,name=task['project'].get('name',project.stem)+' · '+name,analysis=name,
                             networks=nets,result_networks=result_nets,layers=layers,power_tree_nodes=[dict(id=n) for n in nodes],
                             capabilities=capabilities,warnings=receipt.get('warnings',[]),
                             convergence={k:receipt[k] for k in ('converged','passes','final_error_percent','criterion_percent') if k in receipt},
                             test_only=bool(receipt.get('test_only')),test_note=test_note,test_parameters={k:task.get('execution',{}).get(k) for k in ('via_plating_um','capacitor_policy','acceptance')},version=task['project'].get('version','2025.2')),
                task=task)


def verify_run(run):
    root=Path(run['receipt_path']).parent
    for rel,expected in run['hashes'].items():
        path=(root/rel).resolve()
        if not path.is_relative_to(root) or not path.is_file() or digest(path)!=expected:raise ValueError('结果或配置已变化，请重新登记：'+rel)


def table_rows(path):
    lines=Path(path).read_text('utf8',errors='strict').splitlines()
    if len(lines)<2:raise ValueError('原生表头不完整')
    return [row for row in csv.reader(lines[1:],delimiter='\t') if any(value.strip() for value in row)]


def execute(run,config,directory,workspace,progress,cancelled=lambda:False,previous=None):
    from simulation_environment import installations
    from simulation_postprocess_script import render
    from simulation_postprocess_documents import assemble
    config=validate_config(config);verify_run(run)
    output=Path(directory).resolve();source=Path(run['receipt_path']).parent
    if output.drive.upper() not in ('D:','E:') or output.is_relative_to(source) or source.is_relative_to(output):raise ValueError('输出请选择D/E盘独立目录，不能与原工程目录重叠')
    output.mkdir(parents=True,exist_ok=True)
    if previous:
        out=Path(previous['directory']).resolve()
        if out.parent!=output or previous['run_id']!=run['id'] or previous['config']!=config:raise ValueError('重试必须使用原运行、原方案和原输出目录')
        jobs=copy.deepcopy(previous['jobs'])
        for j in jobs:
            if j['state']=='failed':j.update(state='pending',reason='',files=[])
    else:
        out=output/('DCIR_export_'+time.strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]);out.mkdir()
        jobs=export_plan(config,run['context'])
    manifest=dict(run_id=run['id'],context=run['context'],config=config,directory=str(out),jobs=jobs,state='running',started=time.time())
    def publish(phase):
        atomic_json(out/'manifest.json',manifest)
        progress(dict(phase=phase,items=copy.deepcopy(jobs),output_directory=str(out)))
    publish('校验运行身份并建立逐项导出清单')
    stage=Path(output.drive+'/AI_TempFile/siwave_postprocess')/('native_'+uuid.uuid4().hex)
    project=stage/'simulation.siw'
    executable=next((Path(v['path']).with_name('siwave.exe') for v in installations() if v['version']==run.get('task',{}).get('project',{}).get('version','2025.2')),None)
    native=[]
    suffixes={'diagnostics':['.simlog','.refine','.gridstats'],'convergence':['.refine'],'profile':['.prof','.simlog'],'simulation_properties':['.cfg'],'refinement':['.refine','.gridstats'],'path_resistance':['.pathres']}
    for job in jobs:
        if job['state']!='pending':continue
        key=job['item'];job['files']=[]
        if cancelled():job.update(state='cancelled',reason='已请求停止');continue
        if job['readiness']['state'] in ('needs_input','no_data','unsupported','unverified'):
            job.update(state=job['readiness']['state'],reason=job['readiness']['reason']);continue
        try:
            if key=='configuration':
                p=out/'reports'/'source-task.json';atomic_json(p,run['task']);job['files']=[p.relative_to(out).as_posix()];job['state']='success'
            elif key in suffixes:
                folder=out/('tables' if key=='path_resistance' else 'diagnostics');folder.mkdir(exist_ok=True)
                for suffix in suffixes[key]:
                    p=Path(run['prefix']).with_suffix(suffix)
                    if p.is_file() and p.stat().st_size:
                        target=folder/p.name;shutil.copy2(p,target);job['files'].append(target.relative_to(out).as_posix())
                if not job['files']:job.update(state='no_data',reason='本次结果未保存对应原生记录')
                else:job.update(state='success',reason='保留原生记录及其端子/单位定义；未触发计算')
            else:native.append(job)
        except (OSError,ValueError) as exc:job.update(state='failed',reason=str(exc))
    child=None;seen=set();running_seen=set()
    try:
        if native:
            # Reports/Power Tree mutate SIwave display state; capture field images before those exports.
            priority={'voltage':0,'current_density':0,'power_density':0,'via_current':0,'power_tree':2}
            native.sort(key=lambda row:priority.get(row['item'],1))
            stage.mkdir(parents=True)
            shutil.copy2(run['project'],project);shutil.copytree(Path(run['project']).with_suffix('.siwaveresults'),project.with_suffix('.siwaveresults'))
            if not executable or not executable.is_file():raise ValueError('未找到SIwave 2025 R2')
            request=dict(analysis=run['context']['analysis'],jobs=native,units=config['units'],context=run['context'])
            atomic_json(stage/'request.json',request);(stage/'native.py').write_text(render(stage/'request.json'),'utf8')
            startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=0
            with (stage/'launch.log').open('wb') as log:
                from simulation_runtime import native_process
                child=native_process([str(executable),str(project),'-RunScriptAndExit',str(stage/'native.py')],cwd=stage,env=dict(os.environ,TEMP=str(stage),TMP=str(stage)),startupinfo=startup,stdout=log,stderr=log)
                start=time.monotonic()
                while True:
                    if cancelled():(stage/'stop.requested').touch()
                    journal=stage/'events'
                    if journal.exists():
                        # Completed event files are immutable: Windows readers never race an append writer.
                        for event_file in journal.glob('*.json'):
                            line=event_file.read_text('utf8')
                            try:event=json.loads(line)
                            except ValueError:continue
                            if event['id'] in seen:continue
                            if event['state']=='running':
                                if event['id'] in running_seen:continue
                                running_seen.add(event['id'])
                                next(j for j in jobs if j['id']==event['id'])['state']='running';publish(event['phase']);continue
                            seen.add(event['id']);job=next(j for j in jobs if j['id']==event['id'])
                            job.update(state=event['state'],reason=event.get('reason',''))
                            if job['state']=='success' and job['item']=='power_tree' and job['settings'].get('defaulted_fields'):
                                job['reason']='部分节点使用前端缺省限值：电流 '+str(job['settings']['default_current_limit'])+' A，电压允许偏差 '+str(job['settings']['default_voltage_tolerance'])+'%；仅用于生成电源树，原生Pass/Fail不是工程结论。补充项见限值CSV及manifest。'
                            if job['state']=='success':
                                try:
                                    for rel in event.get('files',[]):
                                        p=(stage/rel).resolve()
                                        if not p.is_relative_to(stage):raise ValueError('原生文件超出本次作业目录')
                                        target=out/rel;target.parent.mkdir(parents=True,exist_ok=True)
                                        if p.suffix.lower() in ('.htm','.html'):validate_html(p)
                                        elif p.suffix.lower()=='.png':
                                            validate_image(p,cloud=job['item']!='report')
                                            if job['item'] in ('voltage','current_density','power_density') and not visible_native_field(p):
                                                job.update(state='no_data',reason='该网络/图层的原生图只有图例，没有可见场分布；未作为有效云图交付，原图保留供核对')
                                                target=out/'diagnostics'/'empty_fields'/job['id']/p.name;target.parent.mkdir(parents=True,exist_ok=True)
                                        elif p.suffix=='.dc':
                                            rows=table_rows(p)
                                            if len(rows)<2:job.update(state='no_data',reason='只有表头，没有实际数据');continue
                                            job['rows']=len(rows)-1
                                        if not p.is_file() or not p.stat().st_size:raise ValueError('文件缺失或为空')
                                        shutil.copy2(p,target);job['files'].append(target.relative_to(out).as_posix())
                                    # Native reports reference a sibling resource directory.
                                    for rel in event.get('resource_dirs',[]):
                                        p=(stage/rel).resolve()
                                        if not p.is_relative_to(stage):raise ValueError('资源目录越界')
                                        shutil.copytree(p,out/rel,dirs_exist_ok=True)
                                except (OSError,ValueError) as exc:job.update(state='failed',reason=str(exc))
                            publish(job['label']+'：'+job['state'])
                    if child.poll() is not None:break
                    if time.monotonic()-start>max(180,120*len(native)):
                        (stage/'stop.requested').touch();raise TimeoutError('原生导出超时，日志：'+str(stage))
                    time.sleep(.2)
                for job in native:
                    if job['id'] not in seen:job.update(state='cancelled' if cancelled() else 'failed',reason='未收到原生完成回执；日志：'+str(stage))
    except Exception as exc:
        for job in native:
            if job['state'] in ('pending','running'):job.update(state='failed',reason=str(exc))
    finally:
        if child is not None and child.poll() is None:child.terminate();child.wait(timeout=20)
        manifest.update(state='cancelled' if cancelled() else 'completed',finished=time.time(),native_directory=str(stage))
        try:verify_run(run);manifest['source_verified']=True
        except ValueError as exc:manifest.update(state='failed',source_verified=False,source_error=str(exc))
        assemble(out,manifest)
        publish('导出完成；成功、缺参数和失败项分别列出')
    return manifest
