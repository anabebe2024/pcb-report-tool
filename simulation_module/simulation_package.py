"""Build a private, portable DCIR workflow-test folder; never copy business libraries."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import shutil
import zipfile


def owned_modules(root):
    todo=['simulation_launcher','simulation_worker','simulation_picker','simulation_native','simulation_offline'];seen=set()
    while todo:
        name=todo.pop()
        if name in seen:continue
        seen.add(name)
        for node in ast.walk(ast.parse((root/(name+'.py')).read_text(encoding='utf-8-sig'))):
            names=[v.name.split('.')[0] for v in node.names] if isinstance(node,ast.Import) else [node.module.split('.')[0]] if isinstance(node,ast.ImportFrom) and node.module else []
            todo.extend(v for v in names if (root/(v+'.py')).is_file())
    return sorted(seen)


def build(output,python_base,site_packages,case):
    root=Path(__file__).parent;output=Path(output).resolve()
    if output.drive.upper() not in ('D:','E:') or output.exists():raise ValueError('请选择D/E盘全新的打包目录，不覆盖已有成果')
    output.mkdir(parents=True);runtime=output/'runtime';runtime.mkdir();app=output/'app';app.mkdir()
    ignore=shutil.ignore_patterns('__pycache__','*.pyc','site-packages','test','tests','idlelib','ensurepip')
    for name in ['Lib','DLLs','tcl']:
        src=Path(python_base)/name
        if src.exists():shutil.copytree(src,runtime/name,ignore=ignore)
    for src in Path(python_base).iterdir():
        if src.is_file() and (src.suffix.lower() in ('.exe','.dll') or src.name.lower().startswith('license')):shutil.copy2(src,runtime/src.name)
    target=runtime/'Lib/site-packages';target.mkdir(exist_ok=True)
    for pattern in ['win32','win32com','win32comext','pywin32_system32','pywin32*.dist-info','pythoncom.py','pywin32.pth','pywin32_bootstrap.py']:
        for src in Path(site_packages).glob(pattern):
            if src.is_dir():shutil.copytree(src,target/src.name,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            else:shutil.copy2(src,target/src.name)
    if not (target/'win32com/client/dynamic.py').is_file():raise ValueError('离线运行环境缺少已安装的pywin32')
    for name in owned_modules(root):shutil.copy2(root/(name+'.py'),app/(name+'.py'))
    shutil.copytree(case,output/'case')
    (output/'start.cmd').write_text('@echo off\r\nsetlocal\r\ncd /d "%~dp0"\r\nset "TEMP=%~dp0work\\temp"\r\nset "TMP=%TEMP%"\r\nif not exist "%TEMP%" mkdir "%TEMP%"\r\nset "PYTHONDONTWRITEBYTECODE=1"\r\n"%~dp0runtime\\python.exe" -B "%~dp0app\\simulation_offline.py" --bundle "%~dp0."\r\nif errorlevel 1 pause\r\n',encoding='ascii')
    (output/'README.txt').write_text('仿真模块 DCIR 离线流程测试版\n将整个目录放在D盘或E盘，双击start.cmd。包含独立Python及pywin32；不需要联网安装依赖。仍需本机安装SIwave 2025 R2并可正常使用。不会联网查验license。\n第5页填写孔壁与原生执行参数，选择前台／后台；两种模式均由SIwave官方脚本全自动执行，无需操作原生窗口。第6页检查执行参数，再确认运行；步骤、耗时、日志和错误实时显示，刷新页面可恢复监护。每次生成新的work/runs目录。停止服务前先保存任务；重新启动优先恢复最近保存任务。\n本案例包含私有ODB++及原生转换缓存，仅本地审核，不可上传GitHub。原生缓存与输入校验值绑定；其他设计需另行完成转换核验。\n25μm孔壁、100nF电容是已授权的流程测试参数，三轮计算可能未收敛。完成调用不代表工程精度通过。缓存的几何修复及材料模型差异详见case/cache.json。\n原生写入只在新副本执行。不改变PCB主软件。\n',encoding='utf8')
    manifest={str(f.relative_to(output)).replace('\\','/'):hashlib.sha256(f.read_bytes()).hexdigest() for f in output.rglob('*') if f.is_file()}
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
    archive=output.parent/(output.name+'.zip')
    if archive.exists():raise ValueError('目标压缩包已存在')
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for file in output.rglob('*'):
            if file.is_file():z.write(file,output.name+'/'+str(file.relative_to(output)))
    return archive


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);parser.add_argument('--python-base',type=Path,required=True);parser.add_argument('--site-packages',type=Path,required=True);parser.add_argument('--case',type=Path,required=True);args=parser.parse_args()
    print(build(args.output,args.python_base,args.site_packages,args.case))
