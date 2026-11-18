"""Exercise real frozen executables across legacy upgrade, relocation and light exchange."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

import excel_dataset_builder as builder
from library_store import LibraryStore, digest
from test_library_store import workbook


def run_exe(folder,scratch):
    work=scratch/'unrelated_cwd';work.mkdir(exist_ok=True)
    env=dict(os.environ,PATH=str(Path(os.environ['SystemRoot'])/'System32'),PYTHONHOME='',PYTHONPATH='',TEMP=str(scratch),TMP=str(scratch))
    started=time.monotonic();process=subprocess.Popen([str(folder/'PCB_Report_Tool.exe')],cwd=work,env=env)
    user=ctypes.windll.user32;windows=[]
    callback=ctypes.WINFUNCTYPE(ctypes.c_bool,wintypes.HWND,wintypes.LPARAM)
    @callback
    def enum(hwnd,_):
        pid=wintypes.DWORD();user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        if pid.value==process.pid and user.IsWindowVisible(hwnd):windows.append(hwnd)
        return True
    try:
        deadline=time.monotonic()+20
        while time.monotonic()<deadline and process.poll() is None:
            windows.clear();user.EnumWindows(enum,0)
            if windows:break
            time.sleep(.1)
        if not windows:raise AssertionError(f'没有正常启动软件，返回值 {process.poll()}')
        ready=time.monotonic()-started
        user.PostMessageW(windows[0],0x10,0,0);process.wait(timeout=15)
        if process.returncode!=0:raise AssertionError(f'软件退出错误: {process.returncode}')
        return ready
    finally:
        if process.poll() is None:process.terminate();process.wait(timeout=10)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('empty',type=Path);parser.add_argument('full',type=Path);args=parser.parse_args()
    empty=args.empty.resolve();full=args.full.resolve()
    base=Path(r'E:\AI_TempFile\pcb_library_acceptance');base.mkdir(parents=True,exist_ok=True)
    report={}
    with tempfile.TemporaryDirectory(dir=base) as folder:
        scratch=Path(folder);legacy=scratch/'legacy_software'
        shutil.copytree(empty,legacy)
        raw=legacy/'source_files';raw.mkdir();source=raw/'report.xlsx';workbook(source)
        original_hash=digest(source)
        row=builder.asdict(builder.build_rows(raw)[0]);rid=row['row_id']
        old_path=r'Z:\old_computer\report.xlsx'
        row.update(source_pdf=old_path,source_files=[old_path],relative_path='report.xlsx')
        for kind in ('hole_copper_tables','solder_mask_tables'):
            for table in row[kind]:table['source_file']=old_path
        data={'schema_version':2,'source_root':r'Z:\old_computer','rows':[row]}
        old_json=legacy/'pcb_report_dataset.json';old_json.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
        before=digest(old_json)
        key=f'{rid}|parent|0|manufacturer'
        (legacy/'pcb_report_user_overrides.json').write_text(json.dumps({'cells':{key:{'value':'升级前的厂家','locked':True}}},ensure_ascii=False),encoding='utf-8')
        run_exe(legacy,scratch)
        store=LibraryStore(legacy,register=False)
        try:
            assert len(store.dataset()['rows'])==1
            sid=store.dataset()['rows'][0]['source_ids'][0]
            assert store.source(sid)['available']
            assert digest(store.source(sid)['absolute_path'])==original_hash
            assert store.get_state('overrides',{})['cells'][key]['value']=='升级前的厂家'
            assert digest(old_json)==before
            store.save_note('report',rid,'程序升级和换电脑后保留这段备注')
        finally:store.close()
        report['legacy_upgrade_preserved_json_locks_and_excel']=True
        # An empty program package contains no business database and must not replace it.
        database=legacy/'data'/'pcb_library.sqlite';before=digest(database)
        shutil.copytree(empty,legacy,dirs_exist_ok=True)
        assert digest(database)==before
        run_exe(legacy,scratch)
        store=LibraryStore(legacy,register=False)
        try:assert store.get_note('report',rid)=='程序升级和换电脑后保留这段备注'
        finally:store.close()
        report['program_overlay_did_not_replace_user_database']=True
        shutil.rmtree(raw)
        moved=scratch/'another_computer';shutil.copytree(legacy,moved);shutil.rmtree(legacy)
        run_exe(moved,scratch)
        store=LibraryStore(moved,register=False)
        try:
            source=store.source(sid)
            assert source['available'] and Path(source['absolute_path']).is_relative_to(moved)
            assert source['markdown_available']
            assert store.get_state('overrides',{})['cells'][key]['locked']
        finally:store.close()
        report['relocation_without_input_directory_passed']=True
        # Real 81-report database exchanged without its original Excel payloads.
        real=LibraryStore(full,register=False);light=scratch/'real_light.zip'
        try:
            real.export_bundle(light,'light',False)
            expected=len(real.dataset()['rows'])
        finally:real.close()
        receiver=scratch/'light_receiver';shutil.copytree(empty,receiver)
        store=LibraryStore(receiver,register=False)
        try:
            store.import_bundle(light)
            assert len(store.dataset()['rows'])==expected
            sources=list(store.conn.execute('SELECT id FROM sources'))
            assert all(not store.source(s[0])['available'] and store.source(s[0])['markdown_available'] for s in sources)
            report['light_package_reports']=expected;report['light_originals_absent_and_md_available']=len(sources)
        finally:store.close()
        report['light_package_startup_seconds']=run_exe(receiver,scratch)
        report['light_package_runs_without_originals_or_python_path']=True
    target=full.parent/(full.name+'_迁移验收报告.json')
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
