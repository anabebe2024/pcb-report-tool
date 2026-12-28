"""Local metadata-only preflight; never imports an SDK or contacts licensing."""
import ctypes
from importlib import metadata
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import sys
import tempfile
from simulation_adapter import capabilities


def probe_metadata():
    result=capabilities()
    for name in ('clr_loader','cffi'):
        try:result['versions'][name]=metadata.version(name)
        except metadata.PackageNotFoundError:result['versions'][name]=None
    result['python']=dict(executable=sys.executable,version=platform.python_version(),bits=struct.calcsize('P')*8,implementation=platform.python_implementation())
    result['sdk_imported']=False;result['license_checked']=False
    return result


def windows_runtime():
    result=dict(dotnet_release=None,vc_x64=None,errors=[])
    if os.name!='nt':return result
    import winreg
    for key,name,field in [(r'SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full','Release','dotnet_release'),(r'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64','Installed','vc_x64')]:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,key,0,winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as handle:result[field]=winreg.QueryValueEx(handle,name)[0]
        except OSError as exc:result['errors'].append(dict(field=field,error=str(exc)))
    return result


def machine_info():
    result=dict(system=platform.system(),os=platform.platform(),cpu=platform.processor(),logical_cpus=os.cpu_count(),architecture=platform.machine(),memory_total=None,memory_available=None,runtimes=windows_runtime())
    if os.name=='nt':
        class Memory(ctypes.Structure):
            _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(name,ctypes.c_ulonglong) for name in ('total','available','page_total','page_available','virtual_total','virtual_available','extended')]
        value=Memory();value.length=ctypes.sizeof(value)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):result.update(memory_total=value.total,memory_available=value.available)
    return result


def executable_version(path):
    from ctypes import wintypes
    api=ctypes.windll.version
    api.GetFileVersionInfoSizeW.argtypes=[wintypes.LPCWSTR,ctypes.POINTER(wintypes.DWORD)]
    api.GetFileVersionInfoW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p]
    api.VerQueryValueW.argtypes=[ctypes.c_void_p,wintypes.LPCWSTR,ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(wintypes.UINT)]
    size=api.GetFileVersionInfoSizeW(str(path),None)
    if not size:raise OSError('无法读取软件版本')
    data=ctypes.create_string_buffer(size);pointer=ctypes.c_void_p();length=wintypes.UINT()
    if not api.GetFileVersionInfoW(str(path),0,size,data) or not api.VerQueryValueW(data,'\\',ctypes.byref(pointer),ctypes.byref(length)):raise OSError('软件版本信息无效')
    values=ctypes.cast(pointer,ctypes.POINTER(wintypes.DWORD))
    return str(values[2]>>16)+'.'+str(values[2]&65535)


def installations():
    candidates=[];preferred=None
    from simulation_runtime import settings
    configured=settings().get('ansys_directory')
    if configured:
        executable=Path(configured)/'ansysedt.exe'
        try:
            major,minor=executable_version(executable).split('.');candidates.append((major[-2:]+minor,executable));preferred=str(executable.resolve()).casefold()
        except OSError:pass
    for key,value in os.environ.items():
        match=re.fullmatch(r'ANSYSEM_ROOT(\d{3})',key,re.I)
        if match:candidates.append((match[1],Path(value)/'ansysedt.exe'))
    for base in ('D:/Program Files','E:/Program Files','C:/Program Files'):
        for pattern in ('ANSYSEM*/ANSYS Inc/v*/AnsysEM/ansysedt.exe','ANSYS Inc/v*/AnsysEM/ansysedt.exe'):
            for path in Path(base).glob(pattern):
                match=next((re.fullmatch(r'v(\d{3})',part,re.I) for part in path.parts if re.fullmatch(r'v\d{3}',part,re.I)),None)
                if match:candidates.append((match[1],path))
    unique={}
    for code,path in candidates:
        if path.is_file():unique[str(path.resolve()).casefold()]=dict(version='20'+code[:2]+'.'+code[2],path=str(path.resolve()))
    return sorted(unique.values(),key=lambda r:(r['path'].casefold()!=preferred,r['version'],r['path']))


def storage_info(root):
    root=Path(root);result=dict(path=str(root),writable=False,free_bytes=None,error='')
    try:
        result['free_bytes']=shutil.disk_usage(root).free
        with tempfile.TemporaryFile(dir=root) as stream:stream.write(b'preflight');stream.flush()
        result['writable']=True
    except OSError as exc:result['error']=str(exc)
    return result


def environment_report(version,engine,probe,machine,installed,storage,native_workflow=False):
    rows=[]
    def add(key,title,status,observed,required,action):rows.append(dict(key=key,title=title,status=status,observed=observed,required=required,action=action))
    python=probe['python'];packages=probe['versions']
    add('os','操作系统','pass' if machine['system']=='Windows' else 'missing',machine['os'],'本模块原生试点为Windows；具体版本须核对目标AEDT平台要求','使用受目标AEDT支持的Windows版本；检测未认证系统版本／版本类别')
    add('python64','自包含运行环境','pass' if python['bits']==64 else 'missing',str(python['bits'])+'位 / '+python['version'],'64位运行环境；EXE已内置，不要求用户安装Python','文件缺失请使用环境配置器修复软件')
    add('cpu','CPU与线程','pass',str(machine.get('cpu') or machine['architecture'])+' / '+str(machine['logical_cpus'])+'逻辑处理器','资源信息；任务规模及求解器决定需求','后续按机器资源设置核数，不据此承诺大设计性能')
    ram=machine.get('memory_total');available=machine.get('memory_available')
    add('ram','物理内存','warning' if ram is None or ram<8*1024**3 else 'pass',('无法读取' if ram is None else f'{ram/1024**3:.1f} GiB，总可用 {available/1024**3:.1f} GiB' if available is not None else f'{ram/1024**3:.1f} GiB'),'8 GiB仅为资源预警参考，不是全部版本或版图的充分条件','按版图与网格规模留足内存；低于参考值建议升级或减小任务')
    add('storage','任务目录读写','pass' if storage['writable'] else 'missing',storage['path']+'；'+(str(round(storage['free_bytes']/1024**3,1))+' GiB空闲' if storage['free_bytes'] is not None else storage['error']),'当前服务资料目录须可写；本次仅创建并移除临时探针文件','检查目录权限和空间；后续任务输出目录需另外核验')
    match=[r for r in installed if r['version']==version]
    add('aedt','目标AEDT安装','pass' if match else 'missing','；'.join(r['path'] for r in match) or '未在环境变量或常用安装目录发现目标版本',version+'的ansysedt.exe须存在；不启动程序','安装对应版本或配置ANSYSEM_ROOTxxx；自定义路径未发现不等于确定未安装')
    from simulation_parameters import VERSIONS
    cli=native_workflow and version in VERSIONS and engine=='siwave_dcir'
    for name in (() if cli else ('pyaedt','pyedb','ansys-pythonnet','pywin32','clr_loader','cffi')):
        add(name,name,'pass' if packages.get(name) else 'missing',packages.get(name) or '未发现安装元数据','当前.NET适配路线的独立环境依赖；存在不代表可成功加载','使用匹配Python和平台的完整离线wheel集合安装；不要只复制单个包')
    runtimes=machine['runtimes']
    for key,title,found in [('dotnet_release','.NET Framework 4.8及以上',(runtimes.get('dotnet_release') or 0)>=528040),('vc_x64','VC++ x64运行库',runtimes.get('vc_x64'))]:
        add(key,title,'pass' if found else 'warning',('已安装；Release '+str(runtimes['dotnet_release']) if key=='dotnet_release' else '已安装') if found else '本地注册表未发现或无法读取','检查安装元数据；并未加载原生DLL或确认版本兼容','按目标AEDT安装指南准备运行库；注册表不可读时先人工核对')
    if cli:
        found=any(Path(r['path']).with_name('siwave.exe').is_file() for r in match)
        add('siwave_script','SIwave官方脚本入口','pass' if found else 'missing','已发现siwave.exe' if found else '未发现siwave.exe','所选版本的官方脚本入口；不依赖PyEDB或外部COM连接','缺少时检查SIwave安装；实际运行结果在第6页查看')
    add('version_matrix','本测试版适配范围','pass' if cli and version=='2025.2' else 'warning' if cli else 'blocked',version+' / '+engine,'2020—2026按所选安装版本调用；2025 R2已原生验证，其他版本执行前检查接口','缺少必要接口时停止并列出接口名，不能视为已通过原生验收')
    add('native_load','原生DLL加载／授权','not_checked','未加载SDK、未启动AEDT、未检查license','原生操作需要后续单独验收；本轮不触碰授权','环境元数据检查不能排除DLL冲突，也不能证明本地授权可用')
    add('adapter','自动仿真执行能力','warning' if cli else 'blocked','已开放ODB++转换及DCIR流程测试' if cli else '此目标未开放原生执行','本机预检不运行求解器，不能代表本次任务执行通过','第6页检查参数并运行，以新任务的求解、导出和重开回执判断' if cli else '当前可审核配置及ODB++源资料')
    return dict(target=dict(version=version,engine=engine),machine=machine,python=python,installations=installed,storage=storage,checks=rows,
                missing=sum(r['status']=='missing' for r in rows),warnings=sum(r['status']=='warning' for r in rows),can_apply=False,can_simulate=False,native_verified=False,license_checked=False,sdk_imported=False,
                summary='本机预检完成；实际执行结果请查看第6页任务回执' if cli else '本机预检完成；仍有缺项或未验证能力，当前不能执行自动仿真',
                references=['https://aedt.docs.pyansys.com/version/stable/Getting_started/Installation.html','https://ansyshelp.ansys.com/public/views/secured/corp/v252/en/installation/win_sysprereqs.html'])
