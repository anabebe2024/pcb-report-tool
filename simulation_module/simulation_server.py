"""Session-scoped loopback service for ODB source review; bounded native workflow-test jobs."""
import copy
import base64
import zipfile
import hmac
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import sys
import os
import subprocess
import threading
import time
from urllib.parse import urlsplit,parse_qs,unquote
import mimetypes

from simulation_frontend import render_preview
from simulation_io import atomic_json,design_info,load_task,read_table,write_table
from simulation_circuit import FIELDS
from simulation_materials import load_local_materials
from simulation_exchange import read_stack,read_dcir,scheme,stack_export,dcir_export,import_plan
from simulation_model import fingerprint,new_task
from simulation_parameters import upgrade_task
from simulation_guidance import VERSIONS
from simulation_environment import machine_info,installations,storage_info,environment_report
from simulation_service import run_worker
from simulation_runtime import command
from simulation_postprocess import default_config,validate_config,export_plan
from simulation_postprocess_run import read_run,verify_run


class ReviewServer(ThreadingHTTPServer):
    daemon_threads=True

    def __init__(self,root,task=None,materials=None,native_python=None,native_cache=None):
        self.root=Path(root).resolve()
        if self.root.drive.upper() not in ('D:','E:'):raise ValueError('服务任务目录须位于D/E盘')
        self.root.mkdir(parents=True,exist_ok=True)
        native=Path(native_python or sys.executable)
        if native_python and (not native.is_absolute() or native.drive.upper() not in ('D:','E:') or native.name.lower()!='python.exe'):raise ValueError('仿真Python须为D/E盘python.exe绝对路径')
        self.interpreters={'service':Path(sys.executable),'native':native}
        self.native_cache=Path(native_cache).resolve() if native_cache else None
        self.token=secrets.token_urlsafe(32);self.lock=threading.Lock();self.jobs={};self.active=None;self.thread=None;self.stopping=False
        self.task=load_task(task if task is not None else upgrade_task(new_task()))
        self.runs={p.stem:json.loads(p.read_text('utf8')) for p in (self.root/'results').glob('*.json')}
        for p in (self.root/'receipts').glob('*.json'):
            saved=json.loads(p.read_text('utf8'))
            if saved.get('action')=='postprocess_export':
                if saved.get('state')=='running':saved.update(state='failed',error=dict(message='服务曾中断，请核对已生成文件后重试'))
                saved['cancel']=threading.Event();self.jobs[saved['id']]=saved
        self.materials=load_local_materials() if materials is None else materials
        user_catalog=self.root/'user_materials'/'catalog.json'
        if user_catalog.exists():
            self.materials=copy.deepcopy(self.materials)
            self.materials['materials'].update(json.loads(user_catalog.read_text('utf8')))
        super().__init__(('127.0.0.1',0),ReviewHandler)
        self.origin='http://127.0.0.1:'+str(self.server_port)
        self.page=render_preview(self.task,self.materials,bridge=dict(protocol=1,token=self.token,dcir_workflow_test=True)).encode('utf8')

    def submit(self,payload):
        if payload.get('action') not in ('source_inventory','environment_check','dcir_preview','dcir_run','postprocess_export'):raise ValueError('不支持该作业类型')
        request_id=payload.get('request_id')
        if not isinstance(request_id,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}',request_id):raise ValueError('请求身份无效')
        if payload['action']=='postprocess_export':
            run=self.runs.get(payload.get('run_id'))
            if not run:raise ValueError('请选择已登记的运行结果')
            verify_run(run);validate_config(payload.get('config'));export_plan(payload['config'],run['context'])
            directory=Path(payload.get('directory','')).resolve()
            source=Path(run['receipt_path']).parent
            if directory.drive.upper() not in ('D:','E:') or directory.is_relative_to(source) or source.is_relative_to(directory):raise ValueError('输出目录必须与源工程独立并位于D/E盘')
            if payload.get('retry_job'):
                old=self.job(payload['retry_job'])
                if old.get('action')!='postprocess_export' or old.get('state')!='completed':raise ValueError('原导出作业尚未完成，不能重试')
                if old['result']['run_id']!=run['id'] or old['result']['config']!=validate_config(payload['config']):raise ValueError('重试期间不能改变运行或方案')
        elif payload['action'] in ('dcir_preview','dcir_run'):
            task=load_task(payload.get('task'))
            if payload['action']=='dcir_run':
                preview=self.job(payload.get('preview_job',''))
                if preview.get('state')!='completed' or preview.get('action')!='dcir_preview' or preview.get('result',{}).get('task_sha256')!=fingerprint(task):
                    raise ValueError('修改预览缺失或配置已变化，请重新检查执行参数')
        elif payload['action']=='environment_check':
            if payload.get('version') not in VERSIONS or payload.get('engine') not in ('siwave_dcir','hfss_3d_layout'):raise ValueError('请选择有效的目标AEDT版本与分析引擎')
            if payload.get('interpreter') not in self.interpreters or not self.interpreters[payload['interpreter']].is_file():raise ValueError('所选Python未配置或不存在；请在启动器用 --native-python 指定独立环境')
        else:
            path=Path(payload.get('path',''))
            if not path.is_absolute() or path.drive.upper() not in ('D:','E:'):raise ValueError('请选择D/E盘绝对路径')
            if path.is_dir() and self.root.is_relative_to(path.resolve()):raise ValueError('服务工作目录不能位于源设计内')
            encoding=payload.get('encoding','utf-8-sig')
            if encoding not in ('auto','utf-8-sig','gb18030'):raise ValueError('源文本编码无效')
        signature=fingerprint(payload)
        with self.lock:
            if self.stopping:raise RuntimeError('服务正在关闭，不再接收新作业')
            if request_id in self.jobs:
                if self.jobs[request_id].get('signature')!=signature:raise ValueError('同一请求身份不能替换内容')
                return request_id
            if self.active is not None:raise RuntimeError('已有作业运行，请等待完成或取消')
            cancel=threading.Event()
            self.jobs[request_id]=dict(id=request_id,signature=signature,action=payload['action'],run_id=payload.get('run_id'),task_id=payload.get('task',{}).get('task_id'),state='running',phase='检查输入身份',started=time.time(),cancel=cancel)
            self.active=request_id
            self.thread=threading.Thread(target=self._run,args=(request_id,dict(payload)),daemon=True)
            self.thread.start()
        return request_id

    def register_run(self,path):
        run=read_run(path)
        with self.lock:
            atomic_json(self.root/'results'/(run['id']+'.json'),run);self.runs[run['id']]=run
        return run

    def _run(self,job_id,payload):
        job=self.jobs[job_id]
        def progress(value):
            with self.lock:
                if value.get('phase') and (not job.get('timeline') or job['timeline'][-1]['phase']!=value['phase']):
                    job.setdefault('timeline',[]).append(dict(at=value.get('native_timestamp',time.time()),phase=value['phase'],stage=value.get('native_stage','')))
                job.update(copy.deepcopy(value))
                if job['action']=='postprocess_export':atomic_json(self.root/'receipts'/(job_id+'.json'),{k:v for k,v in job.items() if k not in ('cancel','signature')})
        try:
            if payload['action']=='postprocess_export':
                atomic_json(self.root/'postprocess'/(payload['run_id']+'.json'),dict(config=validate_config(payload['config']),directory=payload['directory']))
                previous=self.job(payload['retry_job'])['result'] if payload.get('retry_job') else None
                request=dict(action='postprocess_export',run=self.runs[payload['run_id']],config=payload['config'],directory=payload['directory'],previous=previous)
                result=run_worker(sys.executable,request,cancel=job['cancel'],timeout=14400,workspace=self.root/'jobs',progress=progress)
                outcome=dict(state='failed' if result['result'].get('state')=='failed' else 'completed',phase='后处理导出已停止；成功文件保留' if result['result'].get('state')=='cancelled' else '后处理导出完成；各项结果分别记录',result=result['result'],workspace=result['workspace'])
            elif payload['action'] in ('dcir_preview','dcir_run'):
                task=load_task(payload['task'])
                cache=str(self.native_cache) if self.native_cache else None
                if payload['action']=='dcir_run':cache=self.job(payload['preview_job'])['result'].get('conversion_cache',cache)
                request=dict(action=payload['action'],task=task,cache=cache,design=task['design'])
                result=run_worker(self.interpreters['native'],request,cancel=job['cancel'],timeout=float(task['execution'].get('timeout_s',3600)),workspace=self.root/'jobs',progress=progress)
                outcome=dict(state='completed',phase='执行参数检查通过' if payload['action']=='dcir_preview' else 'DCIR流程测试完成；收敛状态另列',result=result['result'],workspace=result['workspace'])
                if payload['action']=='dcir_run':
                    try:
                        registered=self.register_run(Path(result['result']['output_directory'])/'receipt.json')
                        post=task.get('postprocess',{})
                        if post.get('config',{}).get('trigger')=='after_solve':
                            exported=run_worker(sys.executable,dict(action='postprocess_export',run=registered,config=post['config'],directory=post['directory']),cancel=job['cancel'],timeout=14400,workspace=self.root/'jobs',progress=progress)
                            outcome['result']['postprocess']=exported['result']
                    except Exception as exc:outcome['result']['postprocess_error']=str(exc)
            elif payload['action']=='environment_check':
                if job['cancel'].is_set():raise InterruptedError('已取消')
                progress(dict(phase='读取所选Python安装元数据（不加载SDK）'))
                probe=run_worker(self.interpreters[payload['interpreter']],dict(action='environment_metadata'),cancel=job['cancel'],timeout=20,workspace=self.root/'jobs',progress=progress)
                progress(dict(phase='核对本机硬件、安装路径与任务目录'))
                report=environment_report(payload['version'],payload['engine'],probe['result'],machine_info(),installations(),storage_info(self.root),native_workflow=True)
                if job['cancel'].is_set():raise InterruptedError('已取消；未接纳输出')
                outcome=dict(state='completed',phase='环境预检完成；非自动仿真验收',result=report,workspace=probe['workspace'])
            else:
                source=design_info(payload['path'])
                if source['format']!='odb++':raise ValueError('EDB输入已搁置，请选择ODB++资料')
                if job['cancel'].is_set():raise InterruptedError('已取消')
                result=run_worker(sys.executable,dict(action='source_inventory',design=dict(source,step=payload.get('step','')),encoding=payload.get('encoding','utf-8-sig')),
                                  cancel=job['cancel'],timeout=120,workspace=self.root/'jobs',progress=progress)
                inventory=result['result']
                if job['cancel'].is_set():raise InterruptedError('已取消；未接纳输出')
                outcome=dict(state='completed',phase='源清单读取完成',result=dict(design=source,inventory=inventory),workspace=result['workspace'])
        except Exception as exc:
            outcome=dict(state='cancelled' if isinstance(exc,InterruptedError) else 'failed',phase='读取已取消' if isinstance(exc,InterruptedError) else '环境检测失败' if payload['action']=='environment_check' else 'DCIR执行失败' if payload['action']=='dcir_run' else '执行参数检查失败' if payload['action']=='dcir_preview' else '后处理导出失败' if payload['action']=='postprocess_export' else '源读取失败',error=dict(code=type(exc).__name__,message=str(exc),phase=job['phase']))
            if getattr(exc,'details',None):
                outcome['error'].update(exc.details)
                outcome['phase']=outcome['error'].get('phase',job['phase'])+'：失败，后续步骤未执行'
        finally:
            finished=time.time()
            progress(dict(phase=outcome.get('phase','作业失败')))
            with self.lock:
                value={k:v for k,v in job.items() if k not in ('cancel','signature')};value.update(outcome,finished=finished)
            try:atomic_json(self.root/'receipts'/(job_id+'.json'),value)
            except OSError as exc:outcome=dict(state='failed',error=dict(code='ReceiptStorageError',message='作业回执保存失败：'+str(exc),phase=job['phase']))
            with self.lock:job.update(outcome,finished=finished);self.active=None

    def job(self,job_id):
        with self.lock:
            if job_id not in self.jobs:raise KeyError('作业不存在')
            return copy.deepcopy({k:v for k,v in self.jobs[job_id].items() if k not in ('cancel','signature')})

    def cancel(self,job_id):
        with self.lock:
            if job_id not in self.jobs:raise KeyError('作业不存在')
            self.jobs[job_id]['cancel'].set()

    def close(self):
        with self.lock:
            for job in self.jobs.values():job['cancel'].set()
            thread=self.thread
        if thread is not None:thread.join(timeout=20)
        self.server_close()


class ReviewHandler(BaseHTTPRequestHandler):
    server_version='SimulationReview/1'

    def log_message(self,*args):pass  # Session tokens and private paths are not HTTP logs.

    def reply(self,status,value,html=False):
        data=value if html else json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf8')
        self.send_response(status);self.send_header('Content-Type','text/html; charset=utf-8' if html else 'application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Security-Policy',"frame-ancestors 'self'" if self.path.startswith('/postprocess/') else "frame-ancestors 'none'")
        self.end_headers();self.wfile.write(data)

    def authorized(self):
        if self.headers.get('Host')!='127.0.0.1:'+str(self.server.server_port):return False
        origin=self.headers.get('Origin')
        if origin is not None and origin!=self.server.origin:return False
        return hmac.compare_digest(self.headers.get('X-Simulation-Token','').encode('utf8'),self.server.token.encode('ascii'))

    def do_GET(self):
        if self.path=='/' and self.headers.get('Host')=='127.0.0.1:'+str(self.server.server_port):return self.reply(200,self.server.page,True)
        parsed=urlsplit(self.path)
        if parsed.path=='/postprocess/' and self.headers.get('Host')=='127.0.0.1:'+str(self.server.server_port):
            from simulation_postprocess_preview import render_review
            run_id=parse_qs(parsed.query).get('run',[''])[-1]
            if run_id and run_id not in self.server.runs:return self.reply(404,dict(error='运行记录不存在，请重新选择'))
            run=self.server.runs.get(run_id) or next(reversed(self.server.runs.values()),None)
            context=run['context'] if run else dict(name='请载入已完成的运行',run_id='',networks=[],result_networks=[],layers=[],capabilities={})
            saved_path=self.server.root/'postprocess'/((run['id'] if run else 'empty')+'.json')
            saved=json.loads(saved_path.read_text('utf8')) if saved_path.exists() else {}
            latest=next((v['id'] for v in reversed(list(self.server.jobs.values())) if v['action']=='postprocess_export' and v.get('run_id')==context['run_id']),None)
            return self.reply(200,render_review(context,dict(token=self.server.token,run_id=context['run_id'],job_id=latest,directory=saved.get('directory')),saved.get('config')).encode('utf8'),True)
        if parsed.path.startswith('/api/postprocess/artifact/'):
            try:
                job_id,_,rel=parsed.path.split('/api/postprocess/artifact/',1)[1].partition('/')
                self.valid_id(job_id)
                from http.cookies import SimpleCookie
                cookies=SimpleCookie(self.headers.get('Cookie',''));key='simulation_export_'+job_id
                supplied=parse_qs(parsed.query).get('token',[''])[-1]
                cookie=cookies[key].value if key in cookies else ''
                if self.headers.get('Host')!='127.0.0.1:'+str(self.server.server_port) or not (hmac.compare_digest(supplied,self.server.token) or hmac.compare_digest(cookie,self.server.token)):return self.reply(403,dict(error='成果访问令牌无效'))
                job=self.server.job(job_id);base=Path(job['result']['directory']).resolve();path=(base/unquote(rel)).resolve()
                if not path.is_relative_to(base) or not path.is_file():raise ValueError('成果文件不存在')
                self.send_response(200);self.send_header('Set-Cookie',key+'='+self.server.token+'; HttpOnly; SameSite=Strict; Path=/api/postprocess/artifact/'+job_id+'/');self.send_header('Content-Type',mimetypes.guess_type(path.name)[0] or 'application/octet-stream');self.send_header('Content-Security-Policy',"default-src 'none'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; sandbox allow-same-origin");self.send_header('Content-Length',str(path.stat().st_size));self.end_headers()
                with path.open('rb') as stream:
                    import shutil
                    shutil.copyfileobj(stream,self.wfile)
                return
            except (KeyError,ValueError,OSError):return self.reply(404,dict(error='成果文件不可用'))
        if not self.authorized():return self.reply(403,dict(error='会话或来源验证失败'))
        try:
            if self.path=='/api/postprocess/runs':return self.reply(200,dict(runs=[dict(id=v['id'],name=v['context']['name']) for v in self.server.runs.values()]))
            if self.path=='/api/environment':
                with self.server.lock:
                    latest=next((dict(job_id=v['id'],task_id=v.get('task_id')) for v in reversed(list(self.server.jobs.values())) if v['action']=='dcir_run'),None)
                return self.reply(200,dict(protocol=1,native_job=latest,source_reader=True,native_verified=False,can_apply=False,dcir_workflow_test=True,status='可用能力以本次参数检查与原生回执为准',environment_check=True,interpreters=[dict(id=k,path=str(v),available=v.is_file(),label='自包含运行环境' if k=='native' else '页面服务环境') for k,v in self.server.interpreters.items()]))
            if self.path.startswith('/api/jobs/'):
                return self.reply(200,self.server.job(self.path.removeprefix('/api/jobs/')))
            if self.path.startswith('/api/tasks/'):
                task_id=self.path.removeprefix('/api/tasks/');self.valid_id(task_id)
                path=self.server.root/'tasks'/(task_id+'.json')
                if not path.is_file():raise KeyError('任务不存在')
                return self.reply(200,load_task(json.loads(path.read_text('utf8'))))
            self.reply(404,dict(error='接口不存在'))
        except (KeyError,ValueError) as exc:self.reply(404,dict(error=str(exc)))
        except OSError as exc:self.reply(500,dict(error='本机资料读取失败：'+str(exc)))

    @staticmethod
    def valid_id(value):
        if not isinstance(value,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}',value):raise ValueError('任务身份无效')

    def do_POST(self):
        if not self.authorized():return self.reply(403,dict(error='会话或来源验证失败'))
        try:
            if self.headers.get('Content-Type','').split(';')[0]!='application/json':raise ValueError('请求须为JSON')
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<=16*1024*1024:raise ValueError('请求大小无效')
            data=json.loads(self.rfile.read(length))
            if not isinstance(data,dict):raise ValueError('请求须为对象')
            if self.path=='/api/exchange':return self.reply(200,self.exchange(data))
            if self.path=='/api/postprocess/register':
                run=self.server.register_run(data.get('path',''));return self.reply(200,dict(id=run['id'],context=run['context']))
            if self.path in ('/api/postprocess/plan','/api/postprocess/save','/api/postprocess/normalize'):
                run=self.server.runs.get(data.get('run_id'))
                if not run:raise ValueError('请先载入已完成的运行')
                config=validate_config(data.get('config'));jobs=export_plan(config,run['context'])
                if self.path.endswith('/plan'):return self.reply(200,dict(jobs=jobs))
                if self.path.endswith('/normalize'):return self.reply(200,dict(config=config))
                path=self.server.root/'postprocess'/(run['id']+'.json');atomic_json(path,dict(config=config,directory=data.get('directory','')))
                return self.reply(200,dict(path=str(path)))
            if self.path=='/api/pick-design':
                mode=data.get('mode','file')
                if mode not in ('file','directory'):raise ValueError('选择方式无效')
                folder=self.server.root/'picker';folder.mkdir(exist_ok=True)
                response=folder/(secrets.token_hex(12)+'.json')
                subprocess.run(command('picker',response,mode),check=True,timeout=300,
                    env=dict(os.environ,TEMP=str(folder),TMP=str(folder),PYTHONDONTWRITEBYTECODE='1'),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                result=json.loads(response.read_text('utf8'))
                if result.get('error'):raise ValueError(result['error'])
                return self.reply(200,result)
            if self.path=='/api/design-candidates':
                from simulation_picker import design_candidates
                return self.reply(200,dict(candidates=design_candidates(data.get('path',''))))
            if self.path=='/api/design-browser':
                from simulation_picker import browse_designs
                return self.reply(200,browse_designs(data.get('path','')))
            if self.path=='/api/component-table':
                folder=self.server.root/'component_tables';folder.mkdir(exist_ok=True)
                path=folder/(secrets.token_hex(12)+'.xlsx')
                if data.get('operation')=='read':
                    if not str(data.get('name','')).lower().endswith('.xlsx'):raise ValueError('仅接受标准XLSX')
                    content=base64.b64decode(data.get('content',''),validate=True)
                    if len(content)>8*1024*1024:raise ValueError('Excel超过8MiB')
                    path.write_bytes(content)
                    with zipfile.ZipFile(path) as archive:
                        if sum(e.file_size for e in archive.infolist())>64*1024*1024:raise ValueError('Excel解压文本超过64MiB')
                    return self.reply(200,dict(rows=read_table(path)))
                if data.get('operation')=='write':
                    rows=data.get('rows')
                    if not isinstance(rows,list) or not all(isinstance(r,dict) for r in rows):raise ValueError('器件表应为记录列表')
                    write_table(path,FIELDS,rows);return self.reply(200,dict(path=str(path)))
                raise ValueError('器件表操作无效')
            if self.path=='/api/shutdown':
                with self.server.lock:
                    if self.server.active is not None:raise ValueError('仍有作业运行，请先请求停止并等待安全退出后关闭服务')
                    self.server.stopping=True
                self.reply(200,dict(stopping=True));threading.Thread(target=self.server.shutdown,daemon=True).start();return
            if self.path=='/api/jobs':return self.reply(202,dict(job_id=self.server.submit(data)))
            if self.path.startswith('/api/jobs/') and self.path.endswith('/diagnostics'):
                from simulation_service import export_diagnostics
                job=self.server.job(self.path[len('/api/jobs/'):-len('/diagnostics')])
                if job.get('state')=='running':raise ValueError('请等待作业停止后导出诊断')
                return self.reply(200,dict(path=export_diagnostics(job,self.server.root/'diagnostics')))
            if self.path.startswith('/api/jobs/') and self.path.endswith('/cancel'):
                self.server.cancel(self.path[len('/api/jobs/'):-len('/cancel')]);return self.reply(200,dict(cancel_requested=True))
            if self.path=='/api/tasks':
                task=load_task(data);self.valid_id(task.get('task_id'));task['confirmations']={}
                if isinstance(task.get('net_review'),dict):task['net_review'].pop('confirmed_state',None)
                if task.get('inventory'):task['inventory']['origin']='external_unverified';task['inventory']['native_verified']=False
                atomic_json(self.server.root/'tasks'/(task['task_id']+'.json'),task)
                return self.reply(200,dict(task_id=task['task_id'],state='saved_draft_revalidation_required'))
            self.reply(404,dict(error='接口不存在'))
        except RuntimeError as exc:self.reply(409,dict(error=str(exc)))
        except KeyError as exc:self.reply(404,dict(error=str(exc)))
        except (ValueError,TypeError) as exc:self.reply(400,dict(error=str(exc)))
        except OSError as exc:self.reply(500,dict(error='本机资料保存失败：'+str(exc)))
        except (subprocess.SubprocessError,zipfile.BadZipFile) as exc:self.reply(400,dict(error='本机文件操作未完成：'+str(exc)))

    def exchange(self,data):
        operation=data.get('operation');kind=data.get('kind')
        if kind not in ('stack','dcir','materials'):raise ValueError('交换类别无效')
        if operation=='material_detail' and kind=='materials':
            record=self.server.materials.get('materials',{}).get(data.get('id'))
            if record is None:raise ValueError('材料记录不存在，请重新载入材料库')
            return dict(record=record)
        if operation=='parse':
            try:content=base64.b64decode(data.get('content',''),validate=True)
            except ValueError:raise ValueError('文件编码无效') from None
            if len(content)>8*1024*1024:raise ValueError('交换文件超过8MiB')
            if kind=='stack':return read_stack(content,str(data.get('name','')))
            if kind=='dcir':return read_dcir(content)
            from simulation_materials import read_amat
            from hashlib import sha256
            folder=self.server.root/'user_materials'/'files';folder.mkdir(parents=True,exist_ok=True)
            path=folder/(sha256(content).hexdigest()+'.amat')
            if not str(data.get('name','')).lower().endswith('.amat'):raise ValueError('请选择AEDT AMAT材料库')
            path.write_bytes(content)
            records,receipt=read_amat(path)
            for r in records:
                r['material_origin']='user_library';r['library_origin']['original_file_name']=str(data['name'])
            return dict(records=records,receipt=receipt)
        if operation=='plan':
            incoming=data.get('scheme')
            if not isinstance(incoming,dict) or incoming.get('kind')!=kind:raise ValueError('方案类型不匹配')
            from simulation_exchange import read_scheme
            incoming=read_scheme(json.dumps(incoming,ensure_ascii=False),kind)
            return import_plan(load_task(data.get('task')),incoming,data.get('mode','update'),data.get('mapping'),data.get('conflicts','keep'))
        if operation=='export':
            task=load_task(data.get('task'));target=data.get('target')
            if target=='module':return dict(content=json.dumps(scheme(task,kind),ensure_ascii=False,indent=2,allow_nan=False),extension='json',losses=[])
            if kind=='stack':return stack_export(task,target,data.get('partial') is True)
            if kind=='dcir':return dcir_export(task,data.get('partial') is True)
            from simulation_materials import export_amat
            return dict(content=export_amat(data.get('records',[])),extension='amat',losses=[])
        if operation=='save_materials':
            from simulation_materials import constant_material
            path=self.server.root/'user_materials'/'catalog.json'
            with self.server.lock:
                catalog=json.loads(path.read_text('utf8')) if path.exists() else {}
                incoming=data.get('records',[])
                if not isinstance(incoming,list) or len(incoming)>10000:raise ValueError('材料列表无效')
                result=[]
                for record in incoming:
                    if data.get('custom') is True:r=constant_material(record)
                    else:
                        # Re-read the staged original instead of trusting browser-provided model definitions.
                        from simulation_materials import read_amat
                        sha=record.get('library_origin',{}).get('sha256','')
                        if not re.fullmatch('[a-f0-9]{64}',sha):raise ValueError('用户材料来源缺失')
                        parsed,_=read_amat(self.server.root/'user_materials'/'files'/(sha+'.amat'))
                        r=next((m for m in parsed if m['id']==record.get('id')),None)
                        if r is None:raise ValueError('材料来源与记录不符')
                        r['material_origin']='user_library'
                    existing=[m for m in catalog.values() if m['name']==r['name'] and m['id']!=r['id']]
                    if existing and data.get('conflicts') not in ('keep','replace','keep_both'):raise ValueError('用户材料同名不同定义：'+r['name'])
                    if existing and data.get('conflicts')=='keep':continue
                    if existing and data.get('conflicts')=='replace':
                        for m in existing:catalog.pop(m['id'],None)
                    catalog[r['id']]=r;result.append(r)
                atomic_json(path,catalog)
                for key,m in list(self.server.materials['materials'].items()):
                    if m.get('material_origin') in ('user_library','custom') and key not in catalog:self.server.materials['materials'].pop(key)
                self.server.materials['materials'].update(catalog)
                self.server.page=render_preview(self.server.task,self.server.materials,bridge=dict(protocol=1,token=self.server.token,dcir_workflow_test=True)).encode('utf8')
            return dict(records=result,catalog=catalog)
        raise ValueError('交换操作无效')
