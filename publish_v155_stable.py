"""Freeze accepted program bytes into formal packages and add the editable sampling SOP."""
from datetime import datetime
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import zipfile


ROOT=Path(__file__).resolve().parent
OUT=ROOT/'正式发布_v15.5'
DOCS=OUT/'文档'
SOP_NAME='PCB切片图像拍照取样规范_v1.0.docx'
EXPECTED_EXE='a02a13cf4e36252ec31c02e490a34c70ad30ce17849ad417813ee fc3f0fec8f6'.replace(' ','')


def sha(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def release_notes():
    return '''PCB报告数据处理工具 v15.5 正式版
发布日期：2026-10-28
适用平台：Windows 10/11 64位
仅供仿真与PCB设计团队使用。

本次正式发布冻结已验收v15.5程序，不改变识别算法、数据库结构或业务功能。
保留候选版203项回归、24张模板图片验证和离线迁移验证结果；本次增加取样规范并检查发布包、程序同一性、Word排版及启动。
正式发布不等于跨设备、跨材料泛化验证或制造计量认证；阻焊25μm红字值是异常替代、非实测。

启动：完整解压后双击 PCB_Report_Tool.exe，不要只取出exe。
Python、图像处理及本地OCR运行资源已包含，无需另外配置，不需要联网。
系统打开Excel原件需有关联程序；内置预览不依赖Office。阅读DOCX请使用兼容的Word/WPS等阅读器。

升级包：不含用户data、library、backups。先通过软件导出完整备份并关闭软件，再更新程序与文档；保留原有data、library、backups，不用空库覆盖用户库。
完整资料包：带81个PCB、129份源Excel及24张切片模板图片等受管资料；解压到全新目录使用，不覆盖自己的工作库。
旧图片组不会自动重算；需要新规则时明确“重新识别本组”。完整／轻量备份行为保持不变。

文档：
1. 用户手册/index.html：52页真实截图操作手册；同目录有PDF。
2. 文档/PCB切片图像拍照取样规范_v1.0.docx：21页可编辑图文规范，含LS、Via、阻焊、重叠、边界、命名和交付检查表。
3. release_manifest.json：本包文件SHA-256、正式发布渠道及程序冻结信息。

取样规范为内部采集要求，不冒用IPC/ISO标准。原图示例仅对指定区域说明，不表示整张图全部合格。
'''


def write_package(source,target,summary):
    additions={f'文档/{p.name}':p for p in DOCS.iterdir() if p.is_file() and not p.name.startswith('~$')}
    updates={'README_离线使用说明.txt':release_notes().encode('utf-8'),
             '正式发布说明.txt':release_notes().encode('utf-8')}
    protected={};hashes={}
    with zipfile.ZipFile(source) as old,zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as new:
        baseline=json.loads(old.read('release_manifest.json'))
        assert hashlib.sha256(old.read('PCB_Report_Tool.exe')).hexdigest()==EXPECTED_EXE
        if 'IMAGE_METROLOGY.md' in old.namelist():
            prefix='''# v15.5正式版技术说明

本包发布渠道为stable。以下保留算法发展历史；历史条目中的开发阶段措辞不代表当前发布渠道。
正式发布不改变已验证模板范围、识别限制及计量边界。当前渠道与冻结校验见release_manifest.json。

'''
            updates['IMAGE_METROLOGY.md']=prefix.encode('utf-8')+old.read('IMAGE_METROLOGY.md')
        for info in old.infolist():
            name=info.filename
            if name.endswith('/') or name=='release_manifest.json' or name in updates or name in additions:continue
            h=hashlib.sha256()
            with old.open(name) as read,new.open(name,'w',force_zip64=True) as write:
                for block in iter(lambda:read.read(1024*1024),b''):write.write(block);h.update(block)
            hashes[name]=h.hexdigest()
            assert hashes[name]==baseline['sha256'][name],name
            if name=='PCB_Report_Tool.exe' or name.startswith(('_internal/','ocr/','assets/','data/','library/','backups/')):
                protected[name]=hashes[name]
        for name,data in updates.items():new.writestr(name,data);hashes[name]=hashlib.sha256(data).hexdigest()
        for name,path in additions.items():
            h=hashlib.sha256()
            with path.open('rb') as read,new.open(name,'w',force_zip64=True) as write:
                for block in iter(lambda:read.read(1024*1024),b''):write.write(block);h.update(block)
            hashes[name]=h.hexdigest()
        manifest=dict(built_at=datetime.now().astimezone().isoformat(timespec='seconds'),
            release=dict(version='v15.5',channel='stable',label='正式版',released_on='2026-10-28',
                platform='Windows 10/11 x64',engine_version=13,database_schema_version=4,image_schema_version=8,
                executable_sha256=EXPECTED_EXE,program_and_runtime_unchanged=True,sampling_document_version='1.0'),
            summary={**summary,'release_channel':'stable','sampling_document_pages':21},sha256=hashes)
        new.writestr('release_manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2).encode('utf-8'))
    with zipfile.ZipFile(target) as check:
        assert check.testzip() is None
        for name,digest in hashes.items():
            h=hashlib.sha256()
            with check.open(name) as read:
                for block in iter(lambda:read.read(1024*1024),b''):h.update(block)
            assert h.hexdigest()==digest,name
        if summary['package_type']=='empty_or_upgrade':
            assert not any(n.startswith(('data/','library/','backups/')) for n in check.namelist())
        else:assert check.getinfo('data/pcb_library.sqlite').file_size>0
        assert any(n.startswith('用户手册/') and n.endswith('.pdf') for n in check.namelist())
        assert '文档/'+SOP_NAME in check.namelist()
    return dict(file=target.name,bytes=target.stat().st_size,sha256=sha(target),
        executable_sha256=EXPECTED_EXE,manifest_verified=True,protected_files_unchanged=len(protected),**summary)


def startup_probe(package):
    runtime=Path(r'E:\AI_TempFile\pcb_v155_stable_smoke')
    if runtime.exists():raise FileExistsError('启动抽检目录已存在，不覆盖之前结果')
    runtime.mkdir()
    with zipfile.ZipFile(package) as archive:
        for name in archive.namelist():
            if name=='PCB_Report_Tool.exe' or name=='pcb_report_logo.ico' or name.startswith(('_internal/','ocr/','assets/')):
                target=runtime/name
                assert target.resolve().is_relative_to(runtime.resolve())
                target.parent.mkdir(parents=True,exist_ok=True)
                with archive.open(name) as source,target.open('wb') as dest:shutil.copyfileobj(source,dest)
    assert sha(runtime/'PCB_Report_Tool.exe')==EXPECTED_EXE
    env={k:v for k,v in os.environ.items() if k not in ('PYTHONPATH','PYTHONHOME','VIRTUAL_ENV','TESSDATA_PREFIX')}
    env.update(PATH=r'C:\Windows\System32;C:\Windows',TEMP=str(runtime),TMP=str(runtime))
    startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=0
    process=subprocess.Popen([str(runtime/'PCB_Report_Tool.exe')],cwd=runtime.parent,env=env,startupinfo=startup)
    user=ctypes.windll.user32;found=[];start=time.perf_counter()
    callback_type=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    def inspect(hwnd,_):
        pid=wintypes.DWORD();user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        if pid.value==process.pid:
            title=ctypes.create_unicode_buffer(512);kind=ctypes.create_unicode_buffer(100)
            user.GetWindowTextW(hwnd,title,512);user.GetClassNameW(hwnd,kind,100)
            if title.value.startswith('PCB报告数据处理工具') and 'Tk' in kind.value:found.append(hwnd)
        return True
    callback=callback_type(inspect)
    try:
        while time.perf_counter()-start<45 and process.poll() is None:
            user.EnumWindows(callback,0)
            if found:break
            time.sleep(.2)
        assert found,'正式版启动未出现主窗口'
        elapsed=time.perf_counter()-start;time.sleep(.5)
        user.PostMessageW(found[0],0x0010,0,0);process.wait(timeout=20)
        assert process.returncode==0
        return dict(passed=True,seconds=elapsed,clean_exit=True,empty_library=True,
                    python_on_path=False,network_used=False,location=str(runtime),physical_other_pc_test=False)
    finally:
        if process.poll() is None:process.terminate();process.wait(timeout=10)


def main():
    previous=json.loads((ROOT/'PCB_Report_Tool_v15.5_交付校验.json').read_text(encoding='utf-8'))
    word=json.loads((DOCS/'Word排版核验.json').read_text(encoding='utf-8'))
    layout=json.loads((DOCS/'图像与分页结构核验.json').read_text(encoding='utf-8'))
    assert word['passed'] and word['docx_unchanged'] and word['pages']==21
    assert layout['embedded_images_match_original_decoded_pixels'] and all(p['bounds_ok'] for p in layout['pages'])
    original_user=sha(ROOT/'数据处理工具'/'data'/'pcb_library.sqlite')
    assert original_user.upper()==previous['working_library_sha256']
    (OUT/'正式发布说明.txt').write_text(release_notes(),encoding='utf-8')
    results=[]
    for prior,label in zip(previous['packages'],('升级包','完整资料包')):
        source=Path(prior['package']);assert sha(source)==prior['sha256']
        summary={k:v for k,v in prior.items() if k not in ('package','bytes','sha256','manifest_verified')}
        target=OUT/f'PCB_Report_Tool_v15.5_正式版_{label}.zip'
        if target.exists():raise FileExistsError('正式发布包已存在，不覆盖：'+str(target))
        result=write_package(source,target,summary);results.append(result)
        print(json.dumps(result,ensure_ascii=False),flush=True)
    smoke=startup_probe(OUT/results[0]['file'])
    assert sha(ROOT/'数据处理工具'/'data'/'pcb_library.sqlite')==original_user
    logs=[dict(path=str(p),exists=p.exists()) for p in (Path.home()/'.codex'/'logs',Path(r'D:\AI_Application\codex-home\logs'))]
    report=dict(version='v15.5',release_channel='stable',released_on='2026-10-28',packages=results,
        executable_unchanged=True,executable_sha256=EXPECTED_EXE,user_database_unchanged=True,
        user_database_sha256=original_user,prior_regression_tests=203,current_algorithm_changes=False,
        sampling_document=dict(file='文档/'+SOP_NAME,sha256=sha(DOCS/SOP_NAME),pages=21,
            editable_tables=word['tables'],illustrations=word['inline_pictures'],word_readonly_check_passed=True),
        startup=smoke,logs=logs,dependencies_installed=False,license_verification_invoked=False)
    (OUT/'发布校验清单.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(startup=smoke,report=str(OUT/'发布校验清单.json')),ensure_ascii=False),flush=True)


if __name__=='__main__':main()
