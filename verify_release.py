"""Audit extracted cells against source OOXML and smoke-test a relocated frozen app."""
from __future__ import annotations
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import zipfile
from xml.etree import ElementTree as ET

import excel_dataset_builder as b
from library_store import LibraryStore, digest


def release_data(root):
    if (root/'data'/'pcb_library.sqlite').is_file():
        store=LibraryStore(root,register=False)
        try:
            assert store.conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
            data=store.dataset()
            originals=list(store.conn.execute('SELECT id,sha256,path,md_path FROM sources'))
            for source in originals:
                assert store.checked(source['path']).is_file(),source['id']
                assert store.checked(source['md_path']).is_file(),source['md_path']
                assert digest(store.checked(source['path']))==source['sha256'],source['id']
            return data,{'sqlite_integrity':'ok','managed_originals_checked':len(originals),'managed_markdown_checked':len(originals)}
        finally:store.close()
    if (root/'pcb_report_dataset.json').is_file():return json.loads((root/'pcb_report_dataset.json').read_text(encoding='utf-8')),{}
    return {'rows':[]},{'empty_release':True}


def audit_cells(data,root):
    cache={};checked=0;formula_count=0;missing_cache=0
    for row in data['rows']:
        for kind in ('hole_copper_tables','solder_mask_tables'):
            for table in row.get(kind,[]):
                path=Path(table['source_file'])
                if not path.is_absolute():path=root/path
                if path not in cache:
                    with zipfile.ZipFile(path) as z:
                        shared=b.read_shared_strings(z);sheets={}
                        for name,target in b.read_sheet_map(z):
                            xml=ET.fromstring(z.read(target))
                            sheets[name]={c.attrib['r']:c for c in xml.findall('.//a:sheetData/a:row/a:c',b.NS)}
                        cache[path]=(shared,sheets)
                shared,sheets=cache[path]
                for item in table['rows']:
                    for value in item['values'].values():
                        cell=sheets[table['sheet']].get(value['cell'])
                        actual=b.cell_value(cell,shared) if cell is not None else ''
                        if value['value']!=actual:raise AssertionError(f"Value mismatch {path} {table['sheet']} {value['cell']}")
                        formula=cell.find('a:f',b.NS) if cell is not None else None
                        expected=formula.text or '' if formula is not None else ''
                        if value['formula']!=expected:raise AssertionError(f"Formula mismatch {value['cell']}")
                        formula_count+=formula is not None
                        missing_cache+=value['diagnostic']=='formula_without_cache'
                        checked+=1
    return {'source_workbooks_audited':len(cache),'measurement_cells_checked':checked,'formula_cells':formula_count,'formula_cells_without_cache':missing_cache,'mismatches':0}


def smoke_release(release,scratch):
    target=scratch/'moved_software';shutil.copytree(release,target)
    work=scratch/'unrelated_working_directory';work.mkdir()
    data,_=release_data(target)
    refs=[p for row in data['rows'] for p in row['source_files']]
    assert all((target/p).is_file() for p in refs)
    env=dict(os.environ,PATH=str(Path(os.environ['SystemRoot'])/'System32'),PYTHONPATH='',PYTHONHOME='',TEMP=str(scratch),TMP=str(scratch))
    proc=subprocess.Popen([str(target/'PCB_Report_Tool.exe')],cwd=work,env=env)
    user=ctypes.windll.user32;found=[]
    callback=ctypes.WINFUNCTYPE(ctypes.c_bool,wintypes.HWND,wintypes.LPARAM)
    @callback
    def enum(hwnd,_):
        pid=wintypes.DWORD();user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        if pid.value==proc.pid and user.IsWindowVisible(hwnd):found.append(hwnd)
        return True
    try:
        deadline=time.monotonic()+15
        while time.monotonic()<deadline and proc.poll() is None:
            found.clear();user.EnumWindows(enum,0)
            if found:break
            time.sleep(.1)
        if not found:raise AssertionError(f'Frozen app failed to open, exit={proc.poll()}')
        title=ctypes.create_unicode_buffer(512);user.GetWindowTextW(found[0],title,512)
        user.PostMessageW(found[0],0x10,0,0);proc.wait(timeout=10)
        assert proc.returncode==0
        if (target/'data'/'pcb_library.sqlite').is_file():
            check=LibraryStore(target,register=False)
            try:assert len(check.dataset()['rows'])==len(data['rows'])
            finally:check.close()
        return {'relocated_exe_started':True,'window_title':title.value,'clean_exit':True,'python_path_removed':True,'portable_source_references_checked':len(refs)}
    finally:
        if proc.poll() is None:proc.terminate();proc.wait(timeout=10)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('release',type=Path);args=parser.parse_args()
    release=args.release.resolve()
    manifest=json.loads((release/'release_manifest.json').read_text(encoding='utf-8'))
    for name,digest in manifest['sha256'].items():
        assert hashlib.sha256((release/name).read_bytes()).hexdigest()==digest,name
    data,storage=release_data(release)
    result={'release':release.name,'manifest_hashes_checked':len(manifest['sha256']),**storage,**audit_cells(data,release)}
    base=Path(r'E:\AI_TempFile\pcb_release_verification');base.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as folder:result.update(smoke_release(release,Path(folder)))
    report=release.parent/(release.name+'_验证报告.json')
    report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
