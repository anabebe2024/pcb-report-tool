"""Bounded SIwave DCIR test runner, using an explicitly verified conversion cache."""
import copy
import csv
import hashlib
import json
import os
import subprocess
import math
from pathlib import Path
import re
import shutil
import time
import uuid

from simulation_io import atomic_json, design_info, load_task
from simulation_model import fingerprint, layer_um
from simulation_odb import ODBSource, source_inventory, tokens, SOURCE_BINDING_VERSION
from simulation_siwave import component_positions, saved_configuration, source_endpoints, source_values, verify_configuration, material_definitions
from simulation_postprocess import validate_html


def publish_run(run, destination, receipt):
    shutil.copytree(run, destination,ignore=shutil.ignore_patterns('receipt.json'))
    published=dict(receipt,project=str(destination/Path(receipt['project']).name),output_directory=str(destination),native_directory=str(run))
    atomic_json(destination/'receipt.json',published)
    return published


def read_cache(path, design_sha256):
    import json
    path = Path(path).resolve()
    cache = json.loads(path.read_text(encoding='utf8'))
    if cache.get('design_sha256') != design_sha256:
        raise ValueError('原生转换缓存与当前ODB++不一致；请先完成新设计的原生转换核验')
    if cache.get('generic_conversion') and cache.get('source_binding_version') != SOURCE_BINDING_VERSION:
        raise ValueError('原生转换缓存采用旧引脚关联规则；请重新转换，旧工程保留不变')
    project = (path.parent / cache['project']).resolve()
    if not project.is_relative_to(path.parent) or project.suffix.lower() != '.siw':
        raise ValueError('原生缓存路径无效')
    if hashlib.sha256(project.read_bytes()).hexdigest() != cache['project_sha256']:
        raise ValueError('原生缓存校验失败，不能执行')
    return cache, project


def layer_material_plan(task):
    """Only explicitly supported constants may replace a layer's material."""
    result=[]
    for row in task['layers']:
        key=row.get('material')
        if not key:continue
        material=task['materials'].get(key)
        if not material or material.get('model','constant')!='constant' or material.get('library_review_required'):
            raise ValueError('材料模型不可直接写入：'+row['name'])
        if material.get('frequency_table') or material.get('temperature_coefficient') not in (None,'',0,'0') or material.get('magnetic_loss_tangent') not in (None,'',0,'0'):
            raise ValueError('频率、温度或磁损耗属性尚未支持写入：'+row['name'])
        if row.get('fill_material'):raise ValueError('介质填充材料覆盖尚未支持：'+row['name'])
        category=row['category']
        if material.get('category')!=category and category not in material.get('compatible_categories',[]):
            raise ValueError('材料类别不匹配：'+row['name'])
        kind='conductor' if category=='metal' else 'dielectric'
        keys=('conductivity_s_m','relative_permeability') if kind=='conductor' else ('permittivity','loss_tangent')
        try:values=[float(material[keys[0]]),float(material.get(keys[1],1)) if kind=='conductor' else float(material[keys[1]])]
        except (KeyError,TypeError,ValueError):raise ValueError('材料参数缺失：'+row['name']) from None
        if not all(math.isfinite(v) for v in values) or values[0]<=0 or values[1]<0 or kind=='conductor' and values[1]==0:
            raise ValueError('材料参数无效：'+row['name'])
        identity=hashlib.sha256(json.dumps([task['task_id'],key,kind,values],ensure_ascii=False).encode('utf8')).hexdigest()[:24]
        result.append(dict(layer_id=row['id'],name='SIMMAT_'+identity,kind=kind,values=values,source=copy.deepcopy(material)))
    return result


def verify_material_plan(request,actual,before,layer_materials):
    if any(actual.get(key)!=value for key,value in before.items()):raise ValueError('未计划修改的原设计材料定义变化')
    for material in request.get('materials',[]):
        key=('CONDUCTOR' if material['kind']=='conductor' else 'INSULATOR',material['name'])
        properties=actual.get(key)
        if properties is None or not all(math.isclose(float(properties[i]),v,rel_tol=1e-8,abs_tol=1e-12) for i,v in enumerate(material['values'])):raise ValueError('保存的材料参数不一致：'+material['layer'])
        if layer_materials.get(material['layer'])!=material['name']:raise ValueError('保存的层材料归属不一致：'+material['layer'])


def preflight(task):
    """Validate task parameters before starting any native conversion."""
    task = load_task(task)
    info = design_info(task['design']['path'])
    if info['format'] != 'odb++' or info['sha256'] != task['design'].get('sha256'):
        raise ValueError('源ODB++身份已变化，请重新读取')
    from simulation_parameters import VERSIONS
    problems=[]
    if task.get('task_type') != 'dcir' or task['project'].get('version') not in VERSIONS or task['project'].get('engine') != 'siwave_dcir':
        problems.append('请选择已登记版本的SIwave DCIR；SI仍为配置草稿')
    ex, setup = task['execution'], task['setup']
    if ex.get('native_display', 'background') not in ('foreground', 'background'): problems.append('请选择前台显示或后台运行')
    if ex.get('acceptance') != 'workflow_test':
        problems.append('请选择“流程测试”；本模块尚未作为工程结果验收工具')
    if ex.get('material_policy') != 'preserve':
        problems.append('未配置模板的层须沿用原设计材料')
    try:layer_material_plan(task)
    except ValueError as exc:problems.append(str(exc))
    if ex.get('reference_binding') not in ('explicit', 'same_component_ground'):
        problems.append('请选择参考引脚绑定方式')
    fields=[('via_plating_um','孔壁镀铜厚度 / μm'),('timeout_s','任务超时 / s')]
    if any(r.get('kind')=='current' for r in task['dc_sources']):
        fields.append(('current_parallel_ohm','电流源内部并联电阻 / Ω（可恢复50 MΩ默认值）'))
    numeric_values={}
    for key,label in fields:
        try: value = float(ex[key])
        except (KeyError, TypeError, ValueError):
            problems.append('请到第五步“边界与求解设置”填写：' + label);continue
        numeric_values[key]=value
        if isinstance(ex[key],bool) or not math.isfinite(value) or value <= 0:
            problems.append('第五步“边界与求解设置”：'+label+'须为有限正数')
    if numeric_values.get('via_plating_um',0)>1000: problems.append('孔壁镀层超过1000μm，请核对单位')
    if ex.get('cancel') != 'safe_boundary': problems.append('原生求解仅支持安全边界取消')
    if ex.get('existing') != 'new_run': problems.append('请选择每次创建新运行目录，不覆盖旧工程')
    directory = Path(ex.get('directory', ''))
    if not directory.is_absolute() or directory.drive.upper() not in ('D:', 'E:'):
        problems.append('输出目录须为D/E盘绝对路径')
    source = Path(info['path']).resolve()
    if source.is_dir() and directory.resolve().is_relative_to(source): problems.append('输出目录不能位于源设计内')
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', setup.get('name', '')): problems.append('第五步“分析配置名称”：请以英文字母开头，仅使用英文、数字、下划线，例如set1')
    passes={}
    for key in ('min_passes', 'max_passes'):
        try:value = float(setup.get(key, 'nan'))
        except (TypeError,ValueError):value=float('nan')
        passes[key]=value
        if isinstance(setup.get(key),bool) or not math.isfinite(value) or not value.is_integer() or value < 1: problems.append('迭代次数须为正整数')
    if passes['min_passes']>passes['max_passes']: problems.append('最大迭代次数不能小于最小次数')
    try:error = float(setup.get('energy_error', 'nan'))
    except (TypeError,ValueError):error=float('nan')
    if not math.isfinite(error) or not 0 < error <= 100: problems.append('能量误差须在0至100%之间（不含0）')
    if setup.get('adaptive') != 'on': problems.append('此版原生回读仅验收自适应网格开启模式')
    supported_setup = {'name', 'precision', 'adaptive', 'energy_error', 'min_passes', 'max_passes'}
    supported_execution = {'directory', 'existing', 'timeout_s', 'cancel', 'outputs', 'via_plating_um', 'current_parallel_ohm', 'material_policy', 'capacitor_policy', 'reference_binding', 'acceptance', 'native_display'}
    for section, allowed in [('setup', supported_setup), ('execution', supported_execution)]:
        for key, value in task[section].items():
            if key not in allowed and value not in ('', None): problems.append('此原生测试版未支持参数，请清空或保留草稿：' + section + '.' + key)
    if any(mode == 'version_default' for key, mode in task.get('parameter_modes', {}).items() if key.startswith(('setup.', 'execution.'))):
        problems.append('执行前请将求解和执行参数改为显式设置；不能默默采用未解析的版本默认值')
    supported_outputs = {'project_copy', 'configuration_report', 'dcir_report', 'voltage_drop'}
    unsupported_outputs=set(str(ex.get('outputs', '')).split(','))-supported_outputs
    if unsupported_outputs: problems.append('第五步“期望生成的资料”含不支持的执行项：'+', '.join(sorted(unsupported_outputs))+'；请取消这些勾选，电流密度／功率密度云图到第七步“后处理数据输出”选择')
    name = task['project'].get('output_name', '')
    if not name or len(name)>80 or re.search(r'[<>:"/\\|?*]',name) or name.endswith(('.', ' ')): problems.append('输出工程名称应为不含路径及特殊符号的文件名，长度不超过80字')
    if task.get('component_rules'): problems.append('器件批量覆盖规则尚未接入原生执行；请先核对，不会忽略规则')
    rows = task['dc_sources']
    ids, names = [r.get('id') for r in rows], [r.get('name') for r in rows]
    if not rows or len(set(ids)) != len(rows) or len(set(names)) != len(rows) or not all(ids) or not all(names):
        problems.append('激励名称及ID不能为空或重复')
    ground = [r for r in rows if r.get('ground_terminal') == 'negative']
    if len(ground) != 1 or ground[0].get('kind') != 'voltage': problems.append('请指定一个电压源的参考端为理想0V')
    for r in rows:
        try:source_values(r.get('kind'), r.get('value'))
        except ValueError as exc:problems.append(str(exc))
        if r.get('unit') != ('V' if r['kind'] == 'voltage' else 'A'): problems.append('源单位须使用V或A')
        if not r.get('pins') or not r.get('net') or not r.get('reference_net'): problems.append('请补齐端子：' + r['name'])
        if r['kind'] == 'current' and (r.get('distribution') != 'total' or r.get('current_direction') != 'draw'):
            problems.append('第四步电流负载“'+r['name']+'”：连接方式请选择“引脚组合计电流”，电流方向请选择“从电源抽取”')
        if not r.get('reference_pins') and ex.get('reference_binding') != 'same_component_ground': problems.append('参考引脚未选择：' + r['name'])
        if r.get('ground_terminal', 'none') not in ('none', 'negative'): problems.append('尚未支持该理想参考端形式')
    if problems:raise ValueError('请先修正以下执行配置（尚未调用SIwave）：\n• '+'\n• '.join(dict.fromkeys(problems)))
    return task, info


def prepare(task, cache_path):
    """Recheck parameters and verify the native cache before applying them."""
    task, info = preflight(task)
    cache, project = read_cache(cache_path, info['sha256'])
    ex = task['execution']
    if cache.get('target_version','2025.2')!=task['project']['version']:raise ValueError('转换工程版本与目标版本不同，请重新转换')
    if not cache.get('generic_conversion') and ex.get('capacitor_policy') != 'test_100nf':
        raise ValueError('当前转换缓存含未确认电容；需明确采用100nF流程测试值，或先核对实际器件参数')
    targets = {r['source_id']: r for r in cache['layers']}
    used = []
    for row in task['layers']:
        target = task['mapping'].get(row['id'])
        if target not in targets or targets[target]['category'] != row['category'] or layer_um(row) is None:
            raise ValueError('层厚或映射无效：' + row['name'])
        if row.get('status') == 'candidate' and not row.get('acknowledged'): raise ValueError('请确认候选层厚：' + row['name'])
        if row.get('roughness', {}).get('enabled') == 'on' or row.get('etch', {}).get('enabled') == 'on':
            raise ValueError('尚不支持写入粗糙度或蚀刻覆盖：' + row['name'])
        used.append(target)
    if used != [r['source_id'] for r in cache['layers']]: raise ValueError('本次执行须完整顺序映射，不支持新增、删除、重排原生层')
    rows = task['dc_sources']
    return dict(task_sha256=fingerprint(task), design=info, cache=cache, cache_project=str(project),
                sources=len(rows), layers=len(task['layers']), test_only=True,
                warnings=['流程测试：孔壁镀层和100nF电容值不是实际工艺／BOM验收值',
                          '采用显式网格与迭代参数；精度预设名称仅保留在草稿，不另行叠加预设',
                          '采用校验绑定的原生转换缓存；不是任意新ODB++的完整转换验收',
                          *cache.get('warnings', [])])


def source_positions(path, step, encoding):
    result = {}
    with ODBSource(path, encoding) as source:
        for side, name in [('T', 'comp_+_top'), ('B', 'comp_+_bot')]:
            relative = 'steps/' + step.lower() + '/layers/' + name + '/components'
            if source.root + relative not in source.index: continue
            rows = source.text(relative)
            unit = next((v.split('=', 1)[1] for _, v in rows if v.startswith('UNITS=')), 'INCH')
            if unit not in ('INCH', 'MM'): raise ValueError('器件坐标单位未知')
            scale, ref = (25.4 if unit == 'INCH' else 1), None
            for _, line in rows:
                if line.split(None, 1)[0] not in ('CMP', 'TOP'): continue
                f = tokens(line)
                if f[0] == 'CMP': ref = f[6]
                else:
                    key = (ref, side + ':' + f[1])
                    if key in result: raise ValueError('源引脚身份重复')
                    result[key] = dict(x_mm=float(f[2]) * scale, y_mm=float(f[3]) * scale, label=f[8])
    return result


def convergence(text):
    rows = re.findall(r'^\s*(\d+):\s+([+\-\deE.]+)\s+([+\-\deE.]+)\s+([+\-\deE.]+)', text, re.M)
    if not rows: raise ValueError('未取得原生迭代记录，不能判定求解状态')
    n, loss, _, delta = rows[-1]
    values = [float(loss), float(delta)]
    if not all(math.isfinite(v) for v in values): raise ValueError('原生迭代记录包含无效数值')
    return dict(passes=int(n), power_loss_w=values[0], final_error_percent=abs(values[1]))


def plating_settings(text, thickness_um, through_ids=None, surface_ids=()):
    if through_ids is not None and not through_ids and not surface_ids:return text
    head, marker, tail = text.partition('B_VIA_PLATING_INFO')
    body, end, rest = tail.partition('E_VIA_PLATING_INFO')
    if not marker or not end or not re.search(r'^UNITS 0[.]001(?: |$)', text, re.M): raise ValueError('孔壁设置块缺失或单位不是mm')
    def update(match):
        identity=int(match[1])
        if identity in surface_ids:return match[1]+' 1 0'
        if through_ids is None or identity in through_ids:return match[1]+' '+str(thickness_um/1000)+' 1'
        return match[0]
    body, count = re.subn(r'(?m)^(\s*\d+) \S+ [01]$', update, body)
    if not count: raise ValueError('没有可配置的孔壁镀层记录')
    return head + marker + body + end + rest


def through_padstacks(text):
    # Same-layer pads are solid surface contacts, not drilled inter-layer vias.
    return {int(f[4]) for line in text.splitlines() if (f:=line.split()) and f[0]=='V' and len(f)>7 and f[2]!=f[3]}


def padstack_names(text,identities):
    rows=re.findall(r'(?m)^\s+(\d+) `([^`]+)` ',text.partition('B_PADSTACKS')[2].partition('E_PADSTACKS')[0])
    result=[]
    for identity in sorted(identities):
        names=[name for key,name in rows if int(key)==identity]
        if len(names)!=1:raise ValueError('焊盘栈身份缺失或重复：'+str(identity))
        result.append(names[0])
    return result


def source_results(path, expected_names):
    with Path(path).open() as stream:
        next(stream)
        rows=list(csv.DictReader(stream,delimiter='\t'))
    if len(rows)!=len(expected_names) or {r['Source Name'] for r in rows}!=set(expected_names):
        raise ValueError('导出结果的源身份或数量不一致')
    if not all(math.isfinite(float(v)) for r in rows for k,v in r.items() if k and k!='Source Name'):
        raise ValueError('导出结果包含非有限电压／电流数据')
    return rows


def test_capacitors(text,policy):
    """Plan model updates without reimporting component geometry."""
    replaced=[]
    for match in re.finditer(r'(?ms)^B_CAP .*?^E_CAP\r?\n',text):
        lines=match[0].splitlines()
        value=next((i for i,line in enumerate(lines) if line.startswith('"')),None)
        if value is not None and '???' not in lines[value]:continue
        ref,part=tokens(lines[0])[1:3]
        if policy!='test_100nf':raise ValueError('电容模型缺项：'+ref+'；请补齐实际参数或明确选择100nF流程测试替代')
        replaced.append(dict(ref=ref,part=part))
    return replaced


def poll_native(root,offset):
    """A busy Windows log is a missed observation, not a failed solver."""
    events=[];journal=root/'native-events.jsonl';state=None
    try:
        if journal.is_file():
            with journal.open(encoding='utf8') as stream:
                stream.seek(offset)
                while True:
                    line=stream.readline()
                    if not line.endswith('\n'):break
                    events.append(json.loads(line));offset=stream.tell()
    except PermissionError:pass
    try:
        path=root/'native-state.json'
        if path.is_file():state=json.loads(path.read_text(encoding='utf8'))
    except PermissionError:pass
    return events,offset,state


def execute(task, cache_path, workspace, progress, cancelled=lambda: False):
    """Use SIwave's official script entrypoint; no external COM or UI clicks."""
    from simulation_environment import installations
    from simulation_siwave_script import render
    task = load_task(task)
    prepared = prepare(task, cache_path)
    def phase(message, stage, timestamp=None):
        progress(dict(phase=message, native_stage=stage, **({'native_timestamp':timestamp} if timestamp is not None else {})))
    phase('重新读取ODB++并验证层、网络与源引脚', 'source')
    inv = source_inventory(prepared['design']['path'], task['design'].get('step', ''), task.get('design_input', {}).get('encoding', 'utf-8-sig'))
    if inv.get('state') != 'source_inventory_ready': raise ValueError('设计步骤尚未选择')
    positions = source_positions(prepared['design']['path'], inv['step'], inv['source_encoding'])
    executables = [Path(v['path']).with_name('siwave.exe') for v in installations() if v['version'] == task['project']['version']]
    if not executables or not executables[0].is_file(): raise ValueError('未找到目标SIwave：'+task['project']['version'])
    destination = Path(task['execution']['directory']) / ('dcir_' + uuid.uuid4().hex)
    # SIwave can solve in a Unicode path but lose the saved result/report. Stage the entire project.
    run = Path(destination.drive+'/AI_TempFile/siwave_runs')/destination.name
    run.mkdir(parents=True, exist_ok=False)
    project = run / ((task['project']['output_name'] if task['project']['output_name'].isascii() else 'simulation')+'.siw')
    shutil.copy2(prepared['cache_project'], project)
    atomic_json(run / 'frontend-task.json', task)
    progress(dict(native_directory=str(run)))
    receipt = dict(test_only=True, state='running', design=prepared['design'], task_sha256=prepared['task_sha256'], warnings=prepared['warnings'], project=str(project), output_directory=str(run), native_display=task['execution'].get('native_display','background'), backend='siwave_official_script')
    targets = {r['source_id']:r for r in prepared['cache']['layers']}
    aliases=prepared['cache'].get('net_mapping',{})
    request = dict(project=str(project), display=receipt['native_display'], nets=sorted({aliases.get(r[p+'net'],r[p+'net']) for r in task['dc_sources'] for p in ('','reference_')}), setup=task['setup'], layers=[dict(name=targets[task['mapping'][r['id']]]['native_name'],um=layer_um(r)) for r in task['layers']], owned_sources=prepared['cache'].get('owned_sources',[]))
    request['materials']=[dict(m,layer=targets[task['mapping'][m['layer_id']]]['native_name']) for m in layer_material_plan(task)]
    existing_materials=material_definitions(project.read_text(encoding='gb18030'))
    for material in request['materials']:
        kind='CONDUCTOR' if material['kind']=='conductor' else 'INSULATOR'
        name=material['source'].get('name','')
        properties=existing_materials.get((kind,name))
        if properties and all(math.isclose(float(properties[i]),v,rel_tol=1e-12,abs_tol=1e-12) for i,v in enumerate(material['values'])):
            material.update(name=name,reuse=True)
    atomic_json(run/'native-request.json',request)
    (run/'native.py').write_text(render(run/'native-request.json'),encoding='utf8')
    child=None;state={};plan=None
    labels={'inventory':'读取原生器件、引脚和孔壁设置','inventory_ready':'核对真实端子并生成执行计划','apply':'写入层厚、孔壁镀层与激励','configuration_saved':'核对已保存的参数','solve':'执行DCIR；无需操作SIwave窗口','export':'导出本次计算结果','reopen':'重新打开工程并核对结果','completed':'核对最终回执','failed':'原生脚本执行失败'}
    try:
        phase('启动SIwave官方脚本入口（首次启动可能较慢）','launch')
        startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow=0 if receipt['native_display']=='background' else 5
        with (run/'native-launch.log').open('w',encoding='utf8') as log:
            from simulation_runtime import native_process
            child=native_process([str(executables[0]),str(project),'-RunScriptAndExit',str(run/'native.py')],cwd=run,env=dict(os.environ,TEMP=str(run),TMP=str(run)),startupinfo=startup,stdout=log,stderr=log)
            receipt['native_pid']=child.pid
            atomic_json(run/'receipt.json',receipt)
            started=time.monotonic();last=None;stop=False;events_seen=0
            while True:
                if cancelled():
                    stop=True;(run/'native-stop.requested').touch()
                events,events_seen,new_state=poll_native(run,events_seen)
                for event in events:
                    phase(labels[event['stage']],event['stage'],event['timestamp']);last=event['stage']
                if new_state is not None:
                    state=new_state
                    stage=state['stage']
                    if stage!=last:phase(labels[stage],stage);last=stage
                    if stage=='failed': raise RuntimeError(state['error'])
                    if stage=='inventory_ready' and plan is None and not stop:
                        component_text=(run/'native-components.cmp').read_text(encoding='gb18030')
                        replaced=test_capacitors(component_text,task['execution'].get('capacitor_policy'))
                        receipt['test_capacitor_replacements']=replaced
                        membership={n:state['membership'][aliases.get(n,n)] for n in {r[p+'net'] for r in task['dc_sources'] for p in ('','reference_')}}
                        sources=source_endpoints(task,positions,component_positions((run/'native-components.cmp').read_text(encoding='gb18030')),membership,prepared['cache'].get('native_inventory',{}).get('component_mapping',{}))
                        ground=next(r['id'] for r in task['dc_sources'] if r.get('ground_terminal')=='negative')
                        plan=dict(sources=sources,setup=copy.deepcopy(task['setup']),ground_source_id=ground)
                        placements=[];original=saved_configuration(project.read_text(encoding='gb18030'))
                        for row in sources:
                            ends=[];groups=[]
                            for i,key in enumerate(('positive','reference')):
                                end=row[key];group='SIM_'+row['id'].replace('-','')+'_'+str(i)
                                if len(end['pins'])>1:
                                    if set(original['groups'].get(group,[]))!=set(end['pins']):
                                        group+='_'+run.name[-8:];groups.append(dict(end,name=group))
                                    ends.extend([1,end['part'],end['ref'],group])
                                else:ends.extend([0,end['part'],end['ref'],end['pins'][0]])
                            values=list(source_values(row['kind'],row['value']))
                            if row['kind']=='current':values[2]=float(task['execution']['current_parallel_ohm'])
                            placements.append(dict(groups=groups,args=[row['name'],'SIM_TRANSFER',5 if row['kind']=='voltage' else 4]+ends+values))
                        through_ids=through_padstacks(project.read_text(encoding='gb18030'))
                        surface_ids={int(f[4]) for line in project.read_text(encoding='gb18030').splitlines() if (f:=line.split()) and f[0]=='V' and len(f)>7 and f[2]==f[3]}-through_ids
                        receipt['plated_padstack_ids']=sorted(through_ids)
                        receipt['solid_surface_padstack_ids']=sorted(surface_ids)
                        padstacks=(run/'padstacks.sef').read_text(encoding='gb18030')
                        atomic_json(run/'execution-plan.json',plan)
                        atomic_json(run/'native-plan.json',dict(placements=placements,capacitor_parts=sorted({r['part'] for r in replaced}),via_padstacks=padstack_names(padstacks,through_ids),surface_padstacks=padstack_names(padstacks,surface_ids),via_plating_um=float(task['execution']['via_plating_um']),ground_name=next(r['name'] for r in sources if r['id']==ground)))
                    if stage=='configuration_saved' and not (run/'native-continue.json').exists() and not stop:
                        snapshot=saved_configuration(project.read_text(encoding='gb18030'));verify_configuration(plan,snapshot)
                        verify_material_plan(request,material_definitions(project.read_text(encoding='gb18030')),existing_materials,state.get('layer_materials',{}))
                        for row in sources:
                            expected=float(task['execution']['current_parallel_ohm']) if row['kind']=='current' else 0
                            if not math.isclose(snapshot['sources'][row['name']]['resistance'],expected,rel_tol=1e-12):raise ValueError('源并联电阻未保存')
                        atomic_json(run/'native-continue.json',dict(confirmed_task_sha256=prepared['task_sha256']))
                    if stage=='completed':break
                if child.poll() is not None:raise RuntimeError('SIwave提前退出；请查看 '+str(run/'native-launch.log'))
                if not state and time.monotonic()-started>180:raise TimeoutError('SIwave官方脚本启动超时（180秒）；未开始写入或求解')
                time.sleep(.1)
            receipt['native_exit_code']=child.wait(timeout=30)
            if receipt['native_exit_code']!=0:raise RuntimeError('SIwave脚本进程异常退出：'+str(receipt['native_exit_code']))
        if stop:raise InterruptedError('已在原生安全边界取消，本次输出未验收')
        verify_configuration(plan,saved_configuration(project.read_text(encoding='gb18030')))
        receipt['report_validation']=validate_html(run/'DCIR_report.htm')
        actual=material_definitions(project.read_text(encoding='gb18030'))
        before=material_definitions(Path(prepared['cache_project']).read_text(encoding='gb18030'))
        verify_material_plan(request,actual,before,state.get('layer_materials',{}))
        for layer in request['layers']:
            if not math.isclose(state['thickness'][layer['name']],layer['um'],rel_tol=1e-9,abs_tol=1e-6):raise ValueError('重开后层厚不一致')
        sef=(run/'padstacks.reopened.sef').read_text(encoding='gb18030')
        plating=[(value,mode) for identity,value,mode in re.findall(r'^\s*(\d+) (\S+) ([01])$',sef.partition('B_VIA_PLATING_INFO')[2].partition('E_VIA_PLATING_INFO')[0],re.M) if int(identity) in through_ids]
        if through_ids and (not plating or not all(mode=='1' and math.isclose(float(value)*1000,float(task['execution']['via_plating_um']),rel_tol=1e-9,abs_tol=1e-6) for value,mode in plating)):raise ValueError('重开后孔壁镀层未保存')
        surfaces={int(identity):(value,mode) for identity,value,mode in re.findall(r'^\s*(\d+) (\S+) ([01])$',sef.partition('B_VIA_PLATING_INFO')[2].partition('E_VIA_PLATING_INFO')[0],re.M) if int(identity) in surface_ids}
        ratios={int(identity):float(ratio) for identity,ratio in re.findall(r'(?m)^\s+(\d+) `[^`]+` "[^"]+" (\S+)',sef.partition('B_PADSTACKS')[2].partition('E_PADSTACKS')[0]) if int(identity) in surface_ids}
        if set(surfaces)!=surface_ids or set(ratios)!=surface_ids or any(mode!='0' for value,mode in surfaces.values()) or any(not math.isclose(value,1) for value in ratios.values()):raise ValueError('重开后实心表面焊盘参数不一致')
        if state['loop_code']!=0 or len(state['loop_names'])!=len(sources) or len(state['loop_values'])!=len(sources) or set(state['loop_names'])!={r['name'] for r in sources} or not all(float(v)>=0 for v in state['loop_values']):raise ValueError('重开后的源结果不一致')
        # Native loop resistance may be INF; actual voltage/current exports must remain finite.
        infinite_loops=[name for name,value in zip(state['loop_names'],state['loop_values']) if math.isinf(float(value))]
        if infinite_loops:receipt['warnings'].append('原生回路电阻为INF，需工程核查：'+'、'.join(infinite_loops))
        receipt['loop_resistance']={name:value for name,value in zip(state['loop_names'],state['loop_values'])}
        if (run/'voltage_sources.csv').read_bytes()!=(run/'voltage_sources.reopened.csv').read_bytes():raise ValueError('重开后电压源结果变化')
        refinements=list(project.with_suffix('.siwaveresults').rglob('*.refine'))
        if len(refinements)!=1:raise ValueError('未取得唯一迭代记录')
        receipt.update(convergence(refinements[0].read_text()),solver_code=state['solver_code'],solve_elapsed_s=state['solve_elapsed_s'])
        voltage_rows=source_results(run/'voltage_sources.csv',[r['name'] for r in sources if r['kind']=='voltage'])
        source_results(run/'current_sources.csv',[r['name'] for r in sources if r['kind']=='current'])
        if design_info(prepared['design']['path'])!=prepared['design']:raise ValueError('运行期间源ODB++变化')
        receipt.update(state='workflow_completed',workflow_passed=True,engineering_accepted=False,reopen_verified=True,sources=len(sources),layers=len(task['layers']),voltage_sources=voltage_rows,criterion_percent=float(task['setup']['energy_error']))
        receipt['converged']=receipt['final_error_percent']<=receipt['criterion_percent']
        phase('发布已核对的工程及结果到所选目录','publish')
        published=publish_run(run,destination,receipt)
        phase('流程测试完成；收敛状态单独记录','done')
        return published
    except Exception as exc:
        receipt.update(state='failed',workflow_passed=False,error=str(exc));raise
    finally:
        (run/'native-stop.requested').touch()
        if child is not None and child.poll() is None:
            try:child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                if state.get('stage')!='solve':child.terminate();child.wait(timeout=10)
        atomic_json(run/'receipt.json',receipt)
