"""Offline, application-local repair and explicitly selected Microsoft prerequisites."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import zipfile

from simulation_environment import machine_info,installations,storage_info,probe_metadata,environment_report
from simulation_io import atomic_json


def checked_resource(root,row):
    path=(Path(root)/row['path']).resolve()
    if not path.is_relative_to(Path(root).resolve()) or not path.is_file():raise ValueError('离线资源缺失：'+row['path'])
    with path.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
    if actual!=row['sha256']:raise ValueError('离线资源校验失败：'+row['path'])
    return path


def inspect(application):
    app=Path(application).resolve()
    if app.drive.upper() not in ('D:','E:') or not app.is_dir():raise ValueError('请选择D/E盘已解压的软件目录')
    os.environ['SIMULATION_SETTINGS']=str(app/'settings.json')
    installed=installations();version=installed[0]['version'] if installed else '2025.2'
    report=environment_report(version,'siwave_dcir',probe_metadata(),machine_info(),installed,storage_info(app),native_workflow=True)
    manifest=app/'files.sha256.json'
    damaged=[]
    if manifest.is_file():
        for name,expected in json.loads(manifest.read_text('utf8')).items():
            file=(app/name).resolve()
            if not file.is_relative_to(app):raise ValueError('软件校验清单路径无效')
            if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest()!=expected:damaged.append(name)
    else:damaged.append('files.sha256.json')
    report['damaged_files']=damaged
    report['checks'].append(dict(key='application',title='软件文件完整性',status='missing' if damaged else 'pass',observed='；'.join(damaged) if damaged else '校验通过',required='与发行清单一致',action='勾选软件修复，保留任务和设置'))
    return report


def configure_ansys(application,executable):
    from simulation_environment import executable_version
    path=Path(executable).resolve();app=Path(application).resolve()
    if app.drive.upper() not in ('D:','E:') or not app.is_dir():raise ValueError('先选择D/E盘软件目录')
    from simulation_parameters import VERSIONS
    if path.name.lower()!='ansysedt.exe' or not path.with_name('siwave.exe').is_file() or executable_version(path) not in VERSIONS:raise ValueError('请选择2020及以上已登记版本的ansysedt.exe，且同目录须有siwave.exe')
    file=app/'settings.json';value=json.loads(file.read_text('utf8')) if file.is_file() else {}
    value['ansys_directory']=str(path.parent);atomic_json(file,value)
    os.environ['SIMULATION_SETTINGS']=str(file)


def deploy(root,application,selected,progress=lambda text:None):
    root=Path(root).resolve();app=Path(application).resolve()
    if app.drive.upper() not in ('D:','E:') or not app.is_dir():raise ValueError('软件目录须在D/E盘')
    manifest=json.loads((root/'resources.json').read_text('utf8'));out=[]
    for key in selected:
        try:
            row=manifest[key];progress(row['title'])
            if key!='repair':
                runtime=machine_info()['runtimes']
                present=runtime.get('vc_x64') if key=='vc' else (runtime.get('dotnet_release') or 0)>=528040
                if present:out.append(dict(key=key,state='already_installed'));continue
            path=checked_resource(root,row)
            if key=='repair':
                # The repair archive contains only immutable application files, never work/settings.
                with zipfile.ZipFile(path) as archive:
                    for entry in archive.infolist():
                        target=(app/entry.filename).resolve()
                        if not target.is_relative_to(app) or target.relative_to(app).parts[0] in ('work','settings.json'):raise ValueError('修复包含禁止覆盖的路径')
                    backup=app/'repair-backups'/__import__('datetime').datetime.now().strftime('%Y%m%d_%H%M%S_%f')
                    for entry in archive.infolist():
                        if entry.is_dir():continue
                        target=app/entry.filename
                        if target.is_file():
                            saved=backup/entry.filename;saved.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,saved)
                        target.parent.mkdir(parents=True,exist_ok=True)
                        with archive.open(entry) as source,target.open('wb') as destination:shutil.copyfileobj(source,destination)
                out.append(dict(key=key,state='completed',backup=str(backup)))
            else:
                # Invoke only the hash-verified offline installers supplied in the signed release.
                import ctypes
                from ctypes import wintypes
                class Execute(ctypes.Structure):
                    _fields_=[('cbSize',wintypes.DWORD),('fMask',wintypes.ULONG),('hwnd',wintypes.HWND),('lpVerb',wintypes.LPCWSTR),('lpFile',wintypes.LPCWSTR),('lpParameters',wintypes.LPCWSTR),('lpDirectory',wintypes.LPCWSTR),('nShow',ctypes.c_int),('hInstApp',wintypes.HINSTANCE),('lpIDList',ctypes.c_void_p),('lpClass',wintypes.LPCWSTR),('hkeyClass',wintypes.HKEY),('dwHotKey',wintypes.DWORD),('hIcon',wintypes.HANDLE),('hProcess',wintypes.HANDLE)]
                value=Execute();value.cbSize=ctypes.sizeof(value);value.fMask=0x40;value.lpVerb='runas';value.lpFile=str(path);value.lpParameters='/install /passive /norestart' if key=='vc' else '/passive /norestart';value.nShow=1
                ctypes.windll.shell32.ShellExecuteExW.argtypes=[ctypes.POINTER(Execute)]
                ctypes.windll.kernel32.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD]
                ctypes.windll.kernel32.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)]
                ctypes.windll.kernel32.CloseHandle.argtypes=[wintypes.HANDLE]
                if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(value)):raise OSError('安装未启动或用户取消管理员授权')
                try:
                    ctypes.windll.kernel32.WaitForSingleObject(value.hProcess,0xFFFFFFFF)
                    code=wintypes.DWORD();ctypes.windll.kernel32.GetExitCodeProcess(value.hProcess,ctypes.byref(code))
                finally:ctypes.windll.kernel32.CloseHandle(value.hProcess)
                runtime=machine_info()['runtimes']
                detected=runtime.get('vc_x64') if key=='vc' else (runtime.get('dotnet_release') or 0)>=528040
                out.append(dict(key=key,state='restart_required' if code.value in (3010,1641) else 'completed' if code.value in (0,1638) and detected else 'failed',exit_code=code.value,detected_after_install=bool(detected)))
        except Exception as exc:out.append(dict(key=key,state='failed',error=str(exc)))
    atomic_json(app/'environment-deployment.json',dict(actions=out,recheck=inspect(app)))
    return out


def main(root=None):
    import queue
    import threading
    import tkinter as tk
    from tkinter import ttk,filedialog,messagebox
    from types import SimpleNamespace
    from simulation_runtime import app_root
    from ui_design_system import ThemeManager,command_button,clamp_window
    root=Path(root or app_root());window=tk.Tk();window.title('仿真模块 · 离线环境配置器');clamp_window(window,1000,700)
    module=SimpleNamespace(dataset_path=lambda:root/'environment.json',read_json=lambda p:json.loads(p.read_text('utf8')),write_json=atomic_json)
    window.theme=ThemeManager(window,module)
    body=ttk.Frame(window,padding=20);body.pack(fill='both',expand=True)
    ttk.Label(body,text='检测 → 选择缺项 → 部署 → 复检',style='Title.TLabel').pack(anchor='w')
    ttk.Label(body,text='ANSYS须已安装。不检测授权，不修改PATH；系统组件安装会请求管理员权限，可能写入系统盘。',wraplength=900).pack(anchor='w',pady=10)
    path=tk.StringVar(value=str(root.parent/'仿真模块'))
    line=ttk.Frame(body);line.pack(fill='x');ttk.Entry(line,textvariable=path).pack(side='left',fill='x',expand=True)
    command_button(line,'选择软件目录',lambda:path.set(filedialog.askdirectory() or path.get())).pack(side='left')
    def choose_ansys():
        executable=filedialog.askopenfilename(title='选择AEDT 2025 R2的ansysedt.exe',filetypes=[('AEDT','ansysedt.exe')])
        if not executable:return
        try:configure_ansys(path.get(),executable);status.set('安装路径已保存到软件本地设置，请复检。')
        except (OSError,ValueError) as exc:messagebox.showerror('路径未保存',str(exc))
    command_button(body,'ANSYS未被找到？指定已安装位置',choose_ansys).pack(anchor='w',pady=6)
    table=ttk.Frame(body);table.pack(fill='both',expand=True,pady=12);table.rowconfigure(0,weight=1);table.columnconfigure(0,weight=1)
    tree=ttk.Treeview(table,columns=('status','observed'),show='tree headings',height=12);tree.heading('#0',text='检查项');tree.heading('status',text='状态');tree.heading('observed',text='本机情况');tree.column('#0',width=200);tree.column('status',width=100);tree.column('observed',width=550);tree.grid(row=0,column=0,sticky='nsew')
    vertical=ttk.Scrollbar(table,orient='vertical',command=tree.yview);vertical.grid(row=0,column=1,sticky='ns')
    horizontal=ttk.Scrollbar(table,orient='horizontal',command=tree.xview);horizontal.grid(row=1,column=0,sticky='ew');tree.configure(yscrollcommand=vertical.set,xscrollcommand=horizontal.set)
    selected={key:tk.BooleanVar(value=False) for key in ('repair','vc','net')}
    choices=ttk.Frame(body);choices.pack(fill='x')
    for key,title in [('repair','修复软件依赖（保留任务）'),('vc','VC++ x64运行库'),('net','.NET Framework 4.8')]:ttk.Checkbutton(choices,text=title,variable=selected[key]).pack(side='left',padx=8)
    status=tk.StringVar(value='先选择仿真模块.exe所在目录，再检测。');ttk.Label(body,textvariable=status,wraplength=900).pack(anchor='w',pady=10)
    events=queue.Queue();busy=[False]
    def work(action):
        if busy[0]:return
        application=path.get();keys=[key for key,value in selected.items() if value.get()]
        if action=='deploy' and not messagebox.askokcancel('确认部署','只部署勾选项。Microsoft组件可能写入系统盘并要求重启；不会自动重启。请先关闭仿真模块。'):return
        busy[0]=True;status.set('处理中…')
        def run():
            try:
                result=deploy(root,application,keys,lambda text:events.put(('status',text))) if action=='deploy' else None
                events.put(('result',(inspect(application),result)))
            except Exception as exc:events.put(('error',str(exc)))
        threading.Thread(target=run,daemon=True).start()
    buttons=ttk.Frame(body);buttons.pack(fill='x');command_button(buttons,'检测 / 复检',lambda:work('inspect')).pack(side='left');command_button(buttons,'一键部署所选项',lambda:work('deploy'),primary=True).pack(side='left',padx=10)
    timer=[None]
    def poll():
        while not events.empty():
            kind,value=events.get()
            if kind=='status':status.set(value)
            elif kind=='error':busy[0]=False;status.set(value)
            else:
                busy[0]=False;report,result=value;tree.delete(*tree.get_children())
                labels=dict(pass_='通过',missing='缺失',warning='提示',blocked='不支持',not_checked='未检查',completed='完成',already_installed='已安装，跳过',restart_required='需要重启',failed='失败')
                for row in report['checks']:tree.insert('','end',text=row['title'],values=(labels.get('pass_' if row['status']=='pass' else row['status'],row['status']),row['observed']))
                status.set('检测完成。'+('；'.join(r['key']+'：'+labels.get(r['state'],r['state'])+(' '+r['error'] if r.get('error') else '') for r in result) if result else '勾选需要部署的项目。'))
        timer[0]=window.after(100,poll)
    window.protocol('WM_DELETE_WINDOW',lambda:messagebox.showinfo('正在部署','请等待当前操作结束。') if busy[0] else window.destroy())
    timer[0]=window.after(100,poll)
    try:window.mainloop()
    finally:
        if timer[0]:window.after_cancel(timer[0])
    return 0


if __name__=='__main__':raise SystemExit(main())
