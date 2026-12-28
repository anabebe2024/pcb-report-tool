"""Project task persistence and bounded process execution, independent of Tk."""
import copy
import json
import os
from pathlib import Path
import subprocess
import time
import uuid
from simulation_io import atomic_json,load_task
from simulation_adapter import native_error
from simulation_runtime import command


class WorkerFailure(RuntimeError):
    """Keep the structured worker receipt available to the job API."""
    def __init__(self, receipt, job):
        self.details=dict(receipt)
        self.details.update(code=receipt.get('error_code','WORKER_ERROR'),message=receipt.get('error','工作进程失败'),job_directory=str(job))
        self.details['diagnostic_files']=[str(p) for p in (job/'response.json',job/'exception.log',job/'worker.log') if p.is_file() and p.stat().st_size]
        super().__init__(self.details['code']+'：'+self.details['message']+'\n诊断资料：'+'；'.join(self.details['diagnostic_files']))


def export_diagnostics(job, directory):
    """Export a fixed error-only whitelist, never design/task/result files."""
    import zipfile
    target=Path(directory);target.mkdir(parents=True,exist_ok=True)
    output=target/('diagnostics-'+job['id']+'-'+uuid.uuid4().hex[:8]+'.zip')
    error=job.get('error',{})
    roots=[('worker',error.get('job_directory') or job.get('log_directory')),
           ('conversion',error.get('native_directory') or job.get('native_directory'))]
    names={'response.json','exception.log','worker.log','launch.log','native-launch.log','native-events.jsonl','native-state.json','receipt.json','component-correspondence.json'}
    with zipfile.ZipFile(output,'x',zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('error.json',json.dumps(dict(job_id=job['id'],phase=job.get('phase'),error=error),ensure_ascii=False,indent=2))
        for label,folder in roots:
            if not folder:continue
            root=Path(folder).resolve()
            for name in sorted(names):
                path=root/name
                if path.is_file() and not path.is_symlink() and path.stat().st_size:archive.write(path,label+'/'+name)
    return str(output)


def save_task(store,task):
    value=load_task(task)
    state=store.get_state('simulation_transfer',{})
    state.setdefault('tasks',{})[value['task_id']]=value
    store.set_state('simulation_transfer',state)


def saved_tasks(store,parent_id):
    return [copy.deepcopy(v) for v in store.get_state('simulation_transfer',{}).get('tasks',{}).values() if v.get('parent_id')==parent_id]


def run_worker(python,request,cancel=None,timeout=120,workspace=None,progress=None):
    python=Path(python)
    if not python.is_file():raise ValueError('请选择独立Python解释器')
    base=Path(workspace or 'E:/AI_TempFile/pcb_simulation')
    source=request.get('design',{}).get('path')
    if source and Path(source).is_dir() and base.resolve().is_relative_to(Path(source).resolve()):
        raise ValueError('工作目录不能位于源设计内')
    job=base/uuid.uuid4().hex;job.mkdir(parents=True,exist_ok=False)
    if progress:progress(dict(log_directory=str(job),phase='工作进程已创建'))
    input_file=job/'request.json';response=job/'response.json';atomic_json(input_file,request)
    env=dict(os.environ,TEMP=str(job),TMP=str(job),PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8')
    child=None
    with (job/'worker.log').open('w',encoding='utf8') as stream:
        try:
            child=subprocess.Popen(command('worker',input_file,response,python=python),
                cwd=job,env=env,stdout=stream,stderr=stream,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            start=time.monotonic()
            last_progress=None
            stop_reason=None
            while child.poll() is None:
                progress_file=job/'progress.json'
                value=None
                if progress_file.is_file():
                    for attempt in range(10):
                        try:value=progress_file.read_text(encoding='utf8');break
                        except PermissionError as exc:
                            if getattr(exc,'winerror',None) not in (5,32,33):raise
                            if attempt==9:
                                stream.write('Progress monitor sharing conflict; native task continues: '+str(progress_file)+'\n');stream.flush()
                                if progress:progress(dict(phase='进度文件短暂被系统占用，任务仍在执行；恢复后自动更新'))
                                break
                            time.sleep(.02)
                connecting=request.get('action')=='dcir_run' and (value is None or json.loads(value).get('phase') in ('重新读取ODB++并验证层、网络与源引脚','打开独立SIwave工程副本'))
                if connecting and time.monotonic()-start>60:raise TimeoutError('SIwave连接超时（60秒），尚未写入参数或开始求解；请检查原生启动提示及桌面会话，诊断：'+str(job/'worker.log'))
                requested=cancel is not None and cancel.is_set()
                expired=time.monotonic()-start>timeout
                if requested or expired:
                    if request.get('action') in ('dcir_run','postprocess_export'):
                        if stop_reason is None:
                            stop_reason=InterruptedError('已在安全边界取消；输出未验收') if requested else TimeoutError('任务超时；已在安全边界停止，输出未验收')
                            (job/'cancel.requested').touch()
                            if progress:progress(dict(phase='已请求停止，等待本次原生调用结束；不会强杀其他软件'))
                    elif requested:raise InterruptedError('已请求取消；本次输出不可作为成功成果；日志：'+str(job/'worker.log'))
                    else:raise TimeoutError('适配器超时；本次输出未验证；日志：'+str(job/'worker.log'))
                if progress is not None and value is not None:
                    if value!=last_progress:progress(json.loads(value));last_progress=value
                time.sleep(.05)
            if stop_reason is not None and request.get('action')!='postprocess_export':raise stop_reason
            if not response.is_file():
                stream.flush()
                error_code,message=native_error((job/'worker.log').read_text(encoding='utf8',errors='replace'))
                if request.get('action') in ('dcir_run','dcir_preview') and error_code=='EDB_NATIVE_ERROR':error_code='DCIR_WORKER_ERROR'
                raise WorkerFailure(dict(error_code=error_code,error=message+'；工作进程没有有效回执'),job)
            try:
                result=json.loads(response.read_text(encoding='utf8'))
                if not isinstance(result,dict):raise ValueError('回执须为JSON对象')
            except (ValueError,OSError) as exc:
                raise WorkerFailure(dict(error_code='WORKER_RECEIPT_INVALID',error='工作进程回执无法读取：'+str(exc)),job) from exc
            if child.returncode or not result.get('ok'):
                stream.flush()
                if not result.get('error'):
                    code,message=native_error((job/'worker.log').read_text(encoding='utf8',errors='replace'))
                    result.update(error_code=code,error=message)
                raise WorkerFailure(result,job)
            return dict(result=result['result'],workspace=str(job),state='completed_native_workflow' if request.get('action')=='dcir_run' else 'completed_inventory_or_probe_only')
        finally:
            if child is not None and child.poll() is None:
                if os.name=='nt':
                    subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'],capture_output=True,
                                   creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),timeout=15)
                else:child.terminate()
                child.wait(timeout=15)
