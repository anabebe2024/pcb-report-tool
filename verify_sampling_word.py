"""Private, offline, read-only Word pagination check with bounded dialog monitoring."""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


ROOT=Path(__file__).resolve().parent
DOC=ROOT/'正式发布_v15.5'/'文档'/'PCB切片图像拍照取样规范_v1.0.docx'
WORK=Path(r'E:\AI_TempFile\pcb_v155_sampling_word')
PROGRESS=WORK/'word_progress.json'


def digest(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def word_pids():
    class Entry(ctypes.Structure):
        _fields_=[('size',wintypes.DWORD),('usage',wintypes.DWORD),('pid',wintypes.DWORD),
            ('heap',ctypes.c_size_t),('module',wintypes.DWORD),('threads',wintypes.DWORD),
            ('parent',wintypes.DWORD),('priority',wintypes.LONG),('flags',wintypes.DWORD),('exe',wintypes.WCHAR*260)]
    kernel=ctypes.windll.kernel32
    kernel.CreateToolhelp32Snapshot.restype=wintypes.HANDLE
    kernel.Process32FirstW.argtypes=[wintypes.HANDLE,ctypes.POINTER(Entry)]
    kernel.Process32NextW.argtypes=[wintypes.HANDLE,ctypes.POINTER(Entry)]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.CreateToolhelp32Snapshot(2,0);entry=Entry();entry.size=ctypes.sizeof(entry);pids=set()
    try:
        ok=kernel.Process32FirstW(handle,ctypes.byref(entry))
        while ok:
            if entry.exe.lower()=='winword.exe':pids.add(entry.pid)
            ok=kernel.Process32NextW(handle,ctypes.byref(entry))
    finally:kernel.CloseHandle(handle)
    return pids


def worker():
    import pythoncom
    import win32com.client.dynamic
    pythoncom.CoInitialize();app=None;doc=None;settings={}
    try:
        previous=word_pids()
        dispatch=pythoncom.CoCreateInstance('Word.Application',None,pythoncom.CLSCTX_LOCAL_SERVER,pythoncom.IID_IDispatch)
        app=win32com.client.dynamic.Dispatch(dispatch)
        created=word_pids()-previous
        pid=wintypes.DWORD(next(iter(created)) if len(created)==1 else 0)
        PROGRESS.write_text(json.dumps(dict(word_pid=pid.value,phase='created')),encoding='utf-8')
        app.Visible=False;settings['DisplayAlerts']=app.DisplayAlerts;app.DisplayAlerts=0
        settings['AutomationSecurity']=app.AutomationSecurity;app.AutomationSecurity=3
        settings['UpdateLinksAtOpen']=app.Options.UpdateLinksAtOpen;app.Options.UpdateLinksAtOpen=False
        app.ScreenUpdating=False
        doc=app.Documents.Open(str(DOC),ConfirmConversions=False,ReadOnly=True,
            AddToRecentFiles=False,Visible=False,OpenAndRepair=False,NoEncodingDialog=True)
        PROGRESS.write_text(json.dumps(dict(word_pid=pid.value,phase='opened')),encoding='utf-8')
        doc.Fields.Update();doc.Repaginate()
        source=json.loads((DOC.parent/'取样规范_来源与结构校验.json').read_text(encoding='utf-8'))
        headings=[]
        for title in source['sections']:
            region=doc.Content.Duplicate;found=region.Find.Execute(FindText=title,Forward=True,Wrap=0,MatchWildcards=False)
            if not found:raise ValueError('Word中未找到章节：'+title)
            headings.append(dict(title=title,page=int(region.Information(3))))
        pictures=[]
        for index in range(1,doc.InlineShapes.Count+1):
            picture=doc.InlineShapes(index);r=picture.Range
            pictures.append(dict(index=index,page=int(r.Information(3)),width_pt=float(picture.Width),height_pt=float(picture.Height)))
        report=dict(opened_read_only=bool(doc.ReadOnly),pages=int(doc.ComputeStatistics(2)),
            tables=int(doc.Tables.Count),inline_pictures=int(doc.InlineShapes.Count),headings=headings,pictures=pictures,
            pdf=str(WORK/'排版检查.pdf'),license_or_network_check_invoked=False)
        doc.ExportAsFixedFormat(str(WORK/'排版检查.pdf'),17,OpenAfterExport=False)
        (WORK/'word_layout.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:
        if doc is not None:doc.Close(SaveChanges=0)
        if app is not None:
            try:
                for key in ('DisplayAlerts','AutomationSecurity'):
                    if key in settings:setattr(app,key,settings[key])
                if 'UpdateLinksAtOpen' in settings:app.Options.UpdateLinksAtOpen=settings['UpdateLinksAtOpen']
                app.Quit(SaveChanges=0)
            except Exception:pass
        pythoncom.CoUninitialize()


def activation_dialog(pid):
    user=ctypes.windll.user32;found=[]
    callback_type=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    def inspect(hwnd,_):
        owner=wintypes.DWORD();user.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
        if owner.value==pid:
            text=ctypes.create_unicode_buffer(1024);user.GetWindowTextW(hwnd,text,1024)
            title=text.value.lower()
            if any(term in title for term in ('激活','activation','activate','许可证','license','登录','sign in')):found.append(text.value)
        return True
    user.EnumWindows(callback_type(inspect),0);return found


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--worker',action='store_true');args=parser.parse_args()
    WORK.mkdir(parents=True,exist_ok=True)
    if args.worker:return worker()
    before=digest(DOC)
    if PROGRESS.exists():PROGRESS.unlink()
    env={**os.environ,'TEMP':str(WORK),'TMP':str(WORK),'PYTHONDONTWRITEBYTECODE':'1'}
    startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=0
    report={};owned_pid=None
    with (WORK/'worker_output.txt').open('w',encoding='utf-8') as output:
        process=subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve()),'--worker'],env=env,
            stdout=output,stderr=subprocess.STDOUT,startupinfo=startup,cwd=WORK)
        started=time.monotonic()
        try:
            while process.poll() is None:
                if PROGRESS.exists():
                    try:owned_pid=json.loads(PROGRESS.read_text(encoding='utf-8')).get('word_pid')
                    except (ValueError,OSError):pass
                dialogs=activation_dialog(owned_pid) if owned_pid else []
                if dialogs:raise RuntimeError('检测到激活／许可／登录提示，已停止排版检查：'+str(dialogs))
                if time.monotonic()-started>100:raise TimeoutError('Word排版检查超过100秒，停止等待')
                time.sleep(.3)
            if process.returncode:raise RuntimeError((WORK/'worker_output.txt').read_text(encoding='utf-8'))
            report=json.loads((WORK/'word_layout.json').read_text(encoding='utf-8'))
            report['passed']=True
        except Exception as exc:
            report=dict(passed=False,error=str(exc),license_or_network_check_invoked=False)
            if process.poll() is None:process.terminate();process.wait(timeout=10)
            if owned_pid:
                # Only the Word instance created by this worker, never pre-existing user windows.
                kernel=ctypes.windll.kernel32;handle=kernel.OpenProcess(1,False,owned_pid)
                if handle:kernel.TerminateProcess(handle,1);kernel.CloseHandle(handle)
        finally:
            report.update(original_docx_sha256=before,docx_unchanged=digest(DOC)==before,
                          temporary_directory=str(WORK),checked_with='local Word, private read-only instance')
    (DOC.parent/'Word排版核验.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False),flush=True)
    if not report.get('passed'):raise SystemExit(1)


if __name__=='__main__':main()
