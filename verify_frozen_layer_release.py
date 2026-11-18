"""Exercise the frozen application with no Python, OCR, or vision directories on PATH."""
import ctypes
import argparse
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import time
from types import SimpleNamespace

from build_visual_manual import capture_window


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--version',default='v15.5');parser.add_argument('--store',type=Path,default=Path(r'E:\AI_TempFile\pcb_v155_validation'));parser.add_argument('--run-id',default='');args=parser.parse_args()
    if args.run_id and not args.run_id.isalnum():raise ValueError('验证批次只允许字母和数字')
    root=Path(__file__).resolve().parent
    package=root/f'PCB_Report_Tool_Offline_{args.version}_Empty'
    runtime=Path(r'E:\AI_TempFile')/('pcb_'+args.version.replace('.','')+'_portable_perf'+('_'+args.run_id if args.run_id else ''))
    if runtime.exists():raise FileExistsError('迁移测试目录已存在，不覆盖')
    runtime.mkdir()
    for name in ('_internal','ocr','assets','用户手册'):
        shutil.copytree(package/name,runtime/name)
    for name in ('PCB_Report_Tool.exe','pcb_report_logo.ico'):
        shutil.copy2(package/name,runtime/name)
    source=args.store.resolve()
    if not source.is_relative_to(Path(r'E:\AI_TempFile').resolve()):raise ValueError('只允许使用E盘隔离验证库')
    shutil.copytree(source/'library',runtime/'library');(runtime/'data').mkdir()
    conn=sqlite3.connect((source/'data'/'pcb_library.sqlite').as_uri()+'?mode=ro',uri=True)
    dest=sqlite3.connect(runtime/'data'/'pcb_library.sqlite');conn.backup(dest);conn.close()
    dest.execute("UPDATE sources SET original_path='X:\\unavailable_originals\\missing.xlsx'");dest.commit();dest.close()
    env={k:v for k,v in os.environ.items() if k not in ('PYTHONPATH','PYTHONHOME','VIRTUAL_ENV','TESSDATA_PREFIX','OPENCV_VIDEOIO_PLUGIN_PATH')}
    env.update(PATH=r'C:\Windows\System32;C:\Windows',TEMP=str(runtime/'data'),TMP=str(runtime/'data'))
    unrelated=Path(r'E:\AI_TempFile')
    results=dict(version=args.version,python_on_path=False,network_used=False,original_absolute_paths_unavailable=True)
    exe=runtime/'PCB_Report_Tool.exe'
    subprocess.run([str(exe),'--statistics-probe',str(runtime),str(runtime/'statistics.json')],
                   cwd=unrelated,env=env,check=True,timeout=90)
    stats=json.loads((runtime/'statistics.json').read_text(encoding='utf-8'));assert 'error' not in stats
    results['statistics']=stats
    original=next(p for p in (root/'PCB切片样本图'/'PCB切片数据_20261019'/'PCB切片数据_20261019').glob('*Via-C1.jpg'))
    path=runtime/original.name;shutil.copy2(original,path)
    subprocess.run([str(exe),'--image-probe',str(path),str(runtime/'image.json')],cwd=unrelated,env=env,check=True,timeout=90)
    image=json.loads((runtime/'image.json').read_text(encoding='utf-8'));assert 'error' not in image
    assert len(image['items'])==3 and image['calibration']['um_per_pixel']>0
    results['image_probe']=dict(file=path.name,items=3,geometry=[i.get('geometry_um') for i in image['items']])
    from library_store import LibraryStore
    from slice_library import image_path
    store=LibraryStore(runtime,register=False)
    try:
        rows=store.dataset(include_history=False)['rows'];images=0
        for parent in rows:
            assert all(p.is_file() for p in map(Path,parent.get('source_files',[])))
            for key in ('image_stack_tables','image_via_tables'):
                for table in parent.get(key,[]):
                    for file in table['files'].values():assert image_path(store,file).is_file();images+=1
        results['managed_images_available']=images
        results['source_excel_available']=sum(bool(r['source_files']) for r in rows)
    finally:store.close()
    user=ctypes.windll.user32;process=None
    startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=0
    start=time.perf_counter()
    try:
        process=subprocess.Popen([str(exe)],cwd=unrelated,env=env,startupinfo=startup)
        hwnds=[];callback_type=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
        def find(hwnd,_):
            pid=wintypes.DWORD();user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
            title=ctypes.create_unicode_buffer(512);user.GetWindowTextW(hwnd,title,512)
            if pid.value==process.pid and title.value.startswith('PCB报告数据处理工具'):hwnds.append(hwnd)
            return True
        callback=callback_type(find)
        while time.perf_counter()-start<90 and process.poll() is None:
            user.EnumWindows(callback,0)
            if hwnds:break
            time.sleep(.2)
        assert hwnds,'冻结GUI未出现'
        results['gui_startup_seconds']=time.perf_counter()-start
        time.sleep(1)
        shot=capture_window(SimpleNamespace(winfo_id=lambda:hwnds[0]))
        assert min(shot.size)>300;shot.save(runtime/'frozen_main.png')
        user.PostMessageW(hwnds[0],0x0010,0,0);process.wait(timeout=30)
        assert process.returncode==0
        results['gui_closed_cleanly']=True
    finally:
        if process is not None and process.poll() is None:process.terminate();process.wait(timeout=15)
    output=root/'数据处理工具'/'稳健测量验证'/args.version;output.mkdir(parents=True,exist_ok=True)
    (output/'冻结程序迁移验证.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    shutil.copy2(runtime/'frozen_main.png',output/'冻结程序主界面.png')
    print(json.dumps(results,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
