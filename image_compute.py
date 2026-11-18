"""One isolated metrology process at a time; SQLite and Tk never cross this boundary."""
import ctypes,json,os,subprocess,sys,tempfile,time,threading
from pathlib import Path

_compute_lock=threading.Lock()


def thread_limit(profile='auto'):
    if profile=='low' or (os.cpu_count() or 1)<=4:return 1
    if os.name=='nt':
        class Memory(ctypes.Structure):
            _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(name,ctypes.c_ulonglong) for name in ('total','available','page_total','page_available','virtual_total','virtual_available','extended')]
        memory=Memory();memory.length=ctypes.sizeof(memory)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)) and memory.available<4*1024**3:return 1
    return 2


def compute(kind,paths,guides=None,profile='auto',metrics=None):
    with _compute_lock:return _compute(kind,paths,guides,profile,metrics)


def _compute(kind,paths,guides,profile,metrics):
    work=(Path(sys.executable).parent/'data/.work' if getattr(sys,'frozen',False) else Path(r'E:\AI_TempFile'))/'pcb_image_compute'
    work.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        folder=Path(tmp);request=folder/'request.json';output=folder/'result.json';log=folder/'worker.log'
        request.write_text(json.dumps(dict(kind=kind,paths=list(map(str,paths)),guides=guides or {},threads=thread_limit(profile)),ensure_ascii=False),encoding='utf8')
        command=[sys.executable] if getattr(sys,'frozen',False) else [sys.executable,'-B',str(Path(__file__).with_name('pcb_report_app.py'))]
        env=dict(os.environ,TEMP=str(folder),TMP=str(folder),OMP_THREAD_LIMIT='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',PYTHONDONTWRITEBYTECODE='1')
        with log.open('wb') as stream:
            child=subprocess.Popen([*command,'--vision-job',str(request),str(output)],env=env,stdout=stream,stderr=stream,
                                   creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
            try:
                while child.poll() is None:time.sleep(.05)
            finally:
                if child.poll() is None:child.terminate();child.wait()
        if not output.is_file():raise RuntimeError(f'图片计算进程退出（{child.returncode}）：'+log.read_text(encoding='utf8',errors='replace')[-2000:])
        value=json.loads(output.read_text(encoding='utf8'))
        if child.returncode or 'error' in value:raise RuntimeError(value.get('error','图片计算失败'))
        if metrics is not None:metrics.update(value.get('runtime',{}))
        return value['result']


def worker_main(request,output):
    cpu=time.process_time()
    try:
        data=json.loads(Path(request).read_text(encoding='utf8'))
        os.environ['PCB_VISION_THREADS']=str(max(1,min(2,int(data['threads']))))
        if data['kind']=='group':
            from slice_vision import process_group
            result=process_group(data['paths'],data['guides'])
        elif data['kind']=='preflight':
            from stack_templates import preflight
            result=preflight(list(map(Path,data['paths'])),data['guides'])
        elif data['kind']=='measurement':
            from self_measurement import automatic
            result=automatic(Path(data['paths'][0]),**data['guides'])
        else:raise ValueError('未知图片计算任务')
        runtime=dict(cpu_seconds=time.process_time()-cpu,native_threads=int(os.environ['PCB_VISION_THREADS']))
        if os.name=='nt':
            class Counters(ctypes.Structure):
                _fields_=[('cb',ctypes.c_ulong),('faults',ctypes.c_ulong)]+[(name,ctypes.c_size_t) for name in ('peak','working','page_peak','page','nonpage_peak','nonpage','pagefile','pagefile_peak')]
            counters=Counters();counters.cb=ctypes.sizeof(counters)
            process=ctypes.windll.kernel32.GetCurrentProcess
            process.restype=ctypes.c_void_p
            if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(process()),ctypes.byref(counters),counters.cb):runtime['peak_working_set_bytes']=counters.peak
        value={'result':result,'runtime':runtime};code=0
    except Exception as exc:value={'error':str(exc),'error_type':type(exc).__name__};code=1
    Path(output).write_text(json.dumps(value,ensure_ascii=False,separators=(',',':')),encoding='utf8')
    return code
