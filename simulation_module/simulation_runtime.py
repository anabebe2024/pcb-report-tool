"""Application-local configuration and frozen process entrypoints."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

_launch_lock=threading.Lock()


def app_root():
    return Path(sys.executable).parent if getattr(sys,'frozen',False) else Path(__file__).parent


def settings():
    path=Path(os.environ.get('SIMULATION_SETTINGS',app_root()/'settings.json'))
    return json.loads(path.read_text('utf8')) if path.is_file() else {}


def command(role,*args,python=None):
    executable=str(python or sys.executable)
    if getattr(sys,'frozen',False) and Path(executable).resolve()==Path(sys.executable).resolve():
        return [executable,'--'+role,*map(str,args)]
    return [executable,'-B',str(Path(__file__).with_name('simulation_'+role+'.py')),*map(str,args)]


def native_process(argv,**kwargs):
    """Do not let bundled DLL paths override SIwave's own libraries."""
    env=dict(kwargs.pop('env',os.environ))
    if getattr(sys,'frozen',False):
        bundle=Path(getattr(sys,'_MEIPASS',app_root())).resolve()
        env['PATH']=os.pathsep.join(p for p in env.get('PATH','').split(os.pathsep) if p and not Path(p).resolve().is_relative_to(bundle))
    with _launch_lock:
        if os.name!='nt' or not getattr(sys,'frozen',False):return subprocess.Popen(argv,env=env,**kwargs)
        buffer=ctypes.create_unicode_buffer(32768)
        ctypes.windll.kernel32.GetDllDirectoryW(len(buffer),buffer)
        ctypes.windll.kernel32.SetDllDirectoryW(None)
        try:return subprocess.Popen(argv,env=env,**kwargs)
        finally:ctypes.windll.kernel32.SetDllDirectoryW(buffer.value or None)


def network_check(local_port):
    """Explicit release self-test only; send no data and never contact a license host."""
    import socket
    result={}
    for name,host,port in [('loopback','127.0.0.1',local_port),('external_tcp','1.1.1.1',443)]:
        try:
            with socket.create_connection((host,port),timeout=3):result[name]=True
        except OSError as exc:result[name]=False;result[name+'_error']=str(exc)
    return result
