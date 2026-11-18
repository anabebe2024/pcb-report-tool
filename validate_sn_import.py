"""Real-source import/GUI acceptance. Writes only an explicit E-drive scratch store."""
import argparse
import json
from pathlib import Path
import shutil
import sqlite3
import time
from unittest.mock import patch

import pcb_report_app as gui
from library_store import LibraryStore,digest
from slice_library import import_images,image_path
from import_feedback_ui import show_result
from build_visual_manual import capture_window
from test_library_store import workbook


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--scratch',type=Path,required=True);parser.add_argument('--migrate',type=Path)
    parser.add_argument('--performance-only',action='store_true')
    args=parser.parse_args();scratch=args.scratch.resolve()
    assert scratch.is_relative_to(Path(r'E:\AI_TempFile').resolve()) and not scratch.exists()
    scratch.mkdir(parents=True);root=Path(__file__).parent
    output=root/'数据处理工具/SN归组验证/v15.7';output.mkdir(parents=True,exist_ok=True)
    samples=root/'PCB切片样本图/PCB切片数据_20261019/PCB切片数据_20261019'
    ls=sorted(samples.glob('*-LS-L10-A*.jpg'));via=list(samples.glob('*-Via-C1.jpg'))
    assert len(ls)==4 and len(via)==1
    excel=scratch/'report.xlsx';workbook(excel,code='GC202508-2690-GS3303EPB_BIB_V1-ZJY')
    if args.migrate:
        source=LibraryStore(args.migrate,register=False)
        try:
            parent=next(row for row in source.dataset(include_history=False)['rows'] if row.get('sn_code')=='GC202508-2690')
            shutil.copy2(parent['source_files'][0],excel)
        finally:source.close()
    results=[]
    for first in (('report',) if args.performance_only else ('report','LS','Via')):
        folder=scratch/first;store=LibraryStore(folder,register=False);store.set_state('initialized',True)
        def perform(kind):return store.import_reports([excel]) if kind=='report' else import_images(store,ls if kind=='LS' else via)
        summary=perform(first);assert not summary['failed'];rows=store.dataset(include_history=False)['rows'];assert len(rows)==1
        rid=rows[0]['row_id'];assert rows[0]['sn_code']=='GC202508-2690';store.close()
        with patch.object(gui,'dataset_path',return_value=folder/gui.DATASET_NAME):app=gui.PcbReportApp()
        try:
            app._switch_view({'report':'stack','LS':'image_stack','Via':'image_via'}[first]);app.update()
            capture_window(app).save(output/f'{first}_独立首建父组.png')
            result_window=show_result(app,summary);app.update();capture_window(result_window).save(output/f'{first}_导入结果.png');result_window.destroy()
            if first=='report':
                # Exercise the actual threaded import controller, not a fake progress animation.
                done=[];gaps=[];last=[time.perf_counter()];events=[];cpu_start=time.process_time();phase_start=time.perf_counter()
                def operation(s):
                    publish=s.progress
                    def event(value):
                        events.append(dict(phase=value['phase'],elapsed_s=time.perf_counter()-phase_start,process_cpu_s=time.process_time()-cpu_start))
                        publish(value)
                    s.progress=event
                    return import_images(s,ls)
                def beat():
                    now=time.perf_counter();gaps.append(now-last[0]);last[0]=now
                    if not done:app.after(20,beat)
                beat();app._run_library_task('验证图片导入',operation,lambda value:done.append(value))
                start=time.perf_counter();captured=False
                while app._busy:
                    app.update();time.sleep(.005)
                    if not captured and time.perf_counter()-start>.6:
                        win=next(w for w in app.winfo_children() if w.winfo_class()=='Toplevel' and w.title()=='验证图片导入')
                        capture_window(win).save(output/'后台导入阶段进度.png');captured=True
                    if time.perf_counter()-start>180:raise TimeoutError('import')
                assert done and not done[0]['failed'];summary=done[0]
                performance=dict(seconds=time.perf_counter()-start,process_cpu_seconds=time.process_time()-cpu_start,max_ui_gap_seconds=max(gaps),phase_events=events)
                assert performance['max_ui_gap_seconds']<=.5,performance
                app.destroy();app=None
                store=LibraryStore(folder,register=False);remaining=['Via']
            else:
                app.destroy();app=None;store=LibraryStore(folder,register=False);remaining=[k for k in ('report','LS','Via') if k!=first];performance={}
            for kind in remaining:
                value=perform(kind);assert not value['failed'],value
            rows=store.dataset(include_history=False)['rows'];assert len(rows)==1 and rows[0]['row_id']==rid
            row=rows[0]
            assert (row['stackup_table'] or not args.migrate) and row['hole_copper_tables'] and row['solder_mask_tables'] and row['image_stack_tables'] and row['image_via_tables']
            assert len(store.report_sources(rid))==1
            for key in ('image_stack_tables','image_via_tables'):
                for table in row[key]:
                    assert all(image_path(store,f).is_file() for f in table['files'].values())
            (output/f'{first}_目录树.txt').write_text('\n'.join(str(p.relative_to(folder)) for p in sorted((folder/'library').rglob('*'))),encoding='utf-8')
            results.append(dict(first=first,parent_count=1,five_categories=True,folder=store.relative(store.report_folder(rid)),**performance))
            store.close()
        finally:
            if app is not None:app.destroy()
    if args.migrate and not args.performance_only:
        source=args.migrate.resolve();assert source.is_relative_to(Path(r'E:\AI_TempFile').resolve())
        folder=scratch/'release_seed';(folder/'data').mkdir(parents=True)
        src=sqlite3.connect((source/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True);dst=sqlite3.connect(folder/'data/pcb_library.sqlite');src.backup(dst);src.close();dst.close()
        shutil.copytree(source/'library',folder/'library');store=LibraryStore(folder,register=False)
        before={s['id']:s['sha256'] for s in store.conn.execute('SELECT id,sha256 FROM sources')};count=store.conn.execute('SELECT COUNT(*) FROM reports WHERE deleted IS NULL').fetchone()[0]
        state=store.get_state('overrides',{});migration=store.migrate_sn_library()
        assert count==store.conn.execute('SELECT COUNT(*) FROM reports WHERE deleted IS NULL').fetchone()[0]
        assert state==store.get_state('overrides',{})
        for sid,sha in before.items():assert digest(store.source(sid)['absolute_path'])==sha
        assert store.conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        results.append(dict(migration=migration,parents=count,original_files=len(before),backup_exists=Path(migration['backup']).is_file()))
        for parent in store.dataset(include_history=False)['rows']:
            for key in ('image_stack_tables','image_via_tables'):
                for table in parent.get(key,[]):
                    for file in table['files'].values():assert image_path(store,file).name==file['name']
        store.close()
    (output/('导入响应时间.json' if args.performance_only else '验收结果.json')).write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(results,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
