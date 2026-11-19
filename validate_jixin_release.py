"""Isolated acceptance checks for header-driven Excel report extraction."""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time
import unittest
from unittest.mock import patch
import zipfile
from xml.etree import ElementTree as ET

ROOT=Path(__file__).resolve().parent
SOURCE=ROOT/'源数据3/吉芯报告/吉芯报告'
OUT=ROOT/'数据处理工具/发布验证/v15.8.7'
STAGE=Path('E:/AI_TempFile/pcb_v1587_validation')


def save(name,value):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')


def audit():
    import excel_dataset_builder as b
    from library_store import LibraryStore,digest
    from measurement_units import scalar_um
    original=ROOT/'数据处理工具/data/pcb_library.sqlite'
    protected=digest(original)
    if STAGE.exists():raise FileExistsError(STAGE)
    (STAGE/'data').mkdir(parents=True)
    seed=ROOT/'PCB_Report_Tool_Offline_v15.8.6_Full'
    with sqlite3.connect((seed/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(STAGE/'data/pcb_library.sqlite') as dst:src.backup(dst)
    shutil.copytree(seed/'library',STAGE/'library')
    # Compare the old extraction contract on every previously managed Excel.
    spec=importlib.util.spec_from_file_location('before_jixin',OUT/'before/excel_dataset_builder.py')
    old=importlib.util.module_from_spec(spec);sys.modules[spec.name]=old;spec.loader.exec_module(old)
    history=[]
    for p in seed.glob('library/**/*.xlsx'):
        ov,os_,orr=old.read_workbook(p);nv,ns,nr=b.read_workbook(p)
        fields=('row_label','layer_type','requirement','unit','measured','comparator')
        same=[tuple(getattr(i,k) for k in fields) for i in os_]==[tuple(getattr(i,k) for k in fields) for i in ns]
        assert same, f'历史叠层退化: {p.name}'
        assert ov==nv and orr==nr, f'历史身份变化: {p.name}'
        history.append(p.name)
    store=LibraryStore(STAGE,register=False)
    start=time.perf_counter();cpu=time.process_time();summary=store.import_reports([SOURCE])
    elapsed=time.perf_counter()-start;used=time.process_time()-cpu
    assert not summary['failed'] and summary['pending']==0, summary
    imported_ids={item['report_id'] for item in summary['details']}
    rows=store.dataset(include_history=False)['rows'];new=[r for r in rows if r['row_id'] in imported_ids]
    assert len(new)==13,(len(new),summary)
    findings=[];checked=0
    for row in new:
        sid=row['source_ids'][0];source=store.source(sid);p=Path(source['absolute_path'])
        checks=[]
        with zipfile.ZipFile(p) as z:
            shared=b.read_shared_strings(z)
            maps={n:{c.attrib['r']:c for c in ET.fromstring(z.read(t)).findall('.//a:sheetData/a:row/a:c',b.NS)} for n,t in b.read_sheet_map(z)}
            for item in row['stackup_table']:
                cell=maps[item['sheet']][item['source_cell']]
                assert item['measured']==b.cell_value(cell,shared)
                req=maps[item['sheet']][item['requirement_cell']]
                assert item['requirement']==b.cell_value(req,shared)
                assert scalar_um(item['measured'],item['unit']) is not None
                checks.append(dict(layer=item['row_label'],kind=item['layer_type'],value=item['measured'],unit=item['unit'],sheet=item['sheet'],cell=item['source_cell']))
                checked+=1
        layers={int(re.search(r'\d+',i['row_label'])[0]) for i in row['stackup_table'] if i['layer_type']=='metal'}
        if layers:
            assert layers==set(range(1,row['metal_layer_count']+1))
            assert not row['warnings'],row['warnings']
        else:
            assert row['warnings'],'缺表未提示'
        assert source['available'] and source['markdown_available']
        md=Path(store.checked(source['md_path'])).read_text(encoding='utf8')
        for item in checks:assert item['cell'] in md
        findings.append(dict(file=source['name'],sn=row['sn_code'],layers=row['metal_layer_count'],
            stack_rows=len(checks),unique_metal_layers=len(layers),manufacturer=row['manufacturer'],
            issue_date=row['report_issue_date'],warnings=row['warnings'],source_sha256=digest(p),
            hole_summaries=sum(i['is_summary'] for t in row['hole_copper_tables'] for i in t['rows']),
            hole_points=sum(not i['is_summary'] for t in row['hole_copper_tables'] for i in t['rows']),
            mask_points=sum(not i['is_summary'] for t in row['solder_mask_tables'] for i in t['rows']),
            cells=checks))
    sources_before=store.conn.execute('SELECT count(*) FROM sources').fetchone()[0]
    duplicate=store.import_reports([SOURCE]);assert duplicate['duplicate']==13 and duplicate['imported']==0
    assert store.conn.execute('SELECT count(*) FROM sources').fetchone()[0]==sources_before
    store.set_state('sn_migration_checked',True)
    store.close()
    (STAGE/'validation_complete.json').write_text('{"validated":true}',encoding='utf8')
    assert digest(original)==protected
    save('提取逐单元格核对.json',dict(summary=summary,seconds=elapsed,cpu_seconds=used,checked_cells=checked,
        files=findings,historical_workbooks_unchanged=len(history),duplicate=duplicate,working_sha256=protected))
    print(dict(files=len(new),checked_cells=checked,seconds=elapsed,history=len(history),duplicate=duplicate['duplicate']),flush=True)


def tests():
    OUT.mkdir(parents=True,exist_ok=True);start=time.perf_counter()
    with (OUT/'回归测试.txt').open('w',encoding='utf8',buffering=1) as stream:
        with patch('platform._wmi_query',side_effect=OSError('offline fallback')),patch('tkinter.messagebox.showinfo',return_value='ok'):
            result=unittest.TextTestRunner(stream=stream,verbosity=2).run(unittest.defaultTestLoader.discover('.'))
    summary=dict(tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),seconds=time.perf_counter()-start)
    save('回归测试.json',summary);print(summary,flush=True)
    raise SystemExit(not result.wasSuccessful())


def ui():
    import pcb_report_app as gui
    from library_store import LibraryStore,digest
    from build_visual_manual import capture_window
    home=Path('E:/AI_TempFile/pcb_v1587_ui')
    if home.exists():raise FileExistsError(home)
    store=LibraryStore(home,register=False);store.set_state('sn_migration_checked',True);store.close()
    errors=[];messages=[];gaps=[];running=True;last=time.perf_counter()
    with patch.object(gui,'dataset_path',return_value=home/gui.DATASET_NAME),patch('platform._wmi_query',side_effect=OSError('offline')):
        app=gui.PcbReportApp()
    app.geometry('1420x880');app.update()
    app.report_callback_exception=lambda *args:errors.append(str(args))
    def beat():
        nonlocal last
        if not running:return
        now=time.perf_counter();gaps.append(now-last);last=now;app.after(20,beat)
    def pump(seconds=0,condition=None):
        deadline=time.perf_counter()+(120 if condition else seconds)
        while time.perf_counter()<deadline:
            app.update();time.sleep(.003)
            if condition and condition():return
        if condition:raise TimeoutError('导入任务未完成')
    results={};beat();start=time.perf_counter();cpu=time.process_time()
    try:
        with patch('tkinter.messagebox.showerror',side_effect=lambda *a,**k:messages.append(a)):
            app._run_library_task('吉芯报告适配验证',lambda s:s.import_reports([SOURCE]),lambda value:results.update(import_result=value))
            pump(.2)
            capture_window(app).save(OUT/'实际批量导入进度.png')
            pump(condition=lambda:not app._busy)
        results.update(import_seconds=time.perf_counter()-start,cpu_seconds=time.process_time()-cpu,
                       max_ui_gap_ms=max(gaps)*1000)
        assert not errors and not messages,(errors,messages)
        assert results['import_result']['imported']==13
        assert len(app.rows)==13
        app._switch_view('stack');app.search_var.set('GC202609-CP0033');app._apply_filters();pump(.2)
        parent=next(r for r in app.rows if r['sn_code']=='GC202609-CP0033')
        assert len(parent['stackup_table'])==31
        assert all(i['source_cell'] for i in parent['stackup_table'])
        samples,skipped=app._statistics_samples(dict(kind='stack',sn_code=['GC202609-CP0033']))
        assert len(samples)==16,(len(samples),skipped)
        holes,_=app._statistics_samples(dict(kind='hole',sn_code=['GC202609-CP0033']))
        assert not holes,'报告汇总误入逐测点统计'
        results['sn_filtered_metal_samples']=len(samples);results['summary_point_samples']=len(holes)
        for theme in ('light','dark'):
            app.theme_manager.set_preferences(theme=theme);pump(.25)
            capture_window(app).save(OUT/f'{theme}_新模板叠层实际界面.png')
        timings={}
        for name,operation in [('scroll',lambda:app._yview('moveto',.5)),('zoom',lambda:app._set_zoom(1.5)),
                               ('filter',lambda:app._apply_filters())]:
            t=time.perf_counter();operation();app.update();timings[name]=1000*(time.perf_counter()-t)
        results['interaction_ms']=timings
        app._set_zoom(1);app.theme_manager.set_preferences(theme='light')
        headers,rows=app._export_rows_for_table()
        app._write_xlsx(OUT/'新模板表格导出.xlsx',headers,rows)
        app._write_word_doc(OUT/'新模板表格导出.doc',headers,rows)
        app._write_pdf_table(OUT/'新模板表格导出.pdf',headers,rows)
        assert all((OUT/('新模板表格导出.'+ext)).stat().st_size>500 for ext in ('xlsx','doc','pdf'))
        app._set_length_unit('mil');pump(.1)
        count,_=app._statistics_samples(dict(kind='stack',sn_code=['GC202609-CP0033']))
        assert len(count)==16 and count[0]['value']==samples[0]['value']
        app._set_length_unit('um')
        # A real report-backed lock and the new provenance survive refresh and portable backups.
        rid=parent['row_id'];key=f'{rid}|stack|{parent["stackup_table"][0]["item_id"]}|measured'
        overrides=app.store.get_state('overrides',{});overrides.setdefault('cells',{})[key]=dict(value='88',locked=True)
        app.store.save_overrides(overrides)
        # Limit refresh acceptance to this small 13-report test store.
        refreshed=app.store.refresh();assert not refreshed.get('failed'),refreshed
        assert app.store.get_state('overrides')['cells'][key]['value']=='88'
        for mode in ('full','light'):
            package=home/(mode+'.zip');app.store.export_bundle(package,mode)
            target=LibraryStore(home/(mode+'_restore'),register=False)
            try:
                target.import_bundle(package)
                assert target.get_state('overrides')['cells'][key]['locked']
                source=target.source(parent['source_ids'][0])
                assert source['available']==(mode=='full') and source['markdown_available']
            finally:target.close()
        results.update(lock_refresh_backup_restore=True,errors=errors)
        save('实际界面与性能验证.json',results);print(results,flush=True)
    finally:
        running=False;app.destroy()


def upgrade():
    import os,subprocess
    from library_store import LibraryStore,digest
    from test_library_store import workbook
    from verify_library_migration import run_exe
    root=Path('E:/AI_TempFile/pcb_v1587_upgrade')
    if root.exists():raise FileExistsError(root)
    root.mkdir();home=root/'software';original=root/'report.xlsx';workbook(original)
    shutil.copytree(ROOT/'PCB_Report_Tool_Offline_v15.8.6_Empty',home)
    store=LibraryStore(home,register=False);store.import_reports([original])
    row=next(row for row in store.dataset(include_history=False)['rows'] if row['pcb_code'].startswith('GC202401-100-'))
    rid=row['row_id'];sid=next(sid for sid in row['source_ids'] if store.source(sid)['name']=='report.xlsx')
    key=f'{rid}|parent|0|manufacturer'
    store.save_overrides({'cells':{key:{'value':'升级保留测试','locked':True}}})
    store.set_state('view',{'performance':{'mode':'low','unknown':123},'other_setting':True})
    store.save_note('report',rid,'升级备注');store.set_state('sn_migration_checked',True);store.close()
    popen=subprocess.Popen
    def hidden(*args,**kwargs):
        startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=0
        return popen(*args,**kwargs,startupinfo=startup)
    with patch('verify_library_migration.subprocess.Popen',side_effect=hidden):old_time=run_exe(home,root)
    before=digest(home/'data/pcb_library.sqlite')
    shutil.copytree(ROOT/'PCB_Report_Tool_Offline_v15.8.7_Empty',home,dirs_exist_ok=True)
    assert digest(home/'data/pcb_library.sqlite')==before
    with patch('verify_library_migration.subprocess.Popen',side_effect=hidden):new_time=run_exe(home,root)
    original.rename(root/'retired.xlsx')
    store=LibraryStore(home,register=False)
    try:
        assert store.get_state('overrides')['cells'][key]=={'value':'升级保留测试','locked':True}
        assert store.get_state('view')['performance']=={'mode':'low','unknown':123}
        assert store.get_state('view')['other_setting']
        assert store.get_note('report',rid)=='升级备注'
        assert store.source(sid)['available'] and store.source(sid)['markdown_available']
        assert digest(store.source(sid)['absolute_path'])==digest(root/'retired.xlsx')
    finally:store.close()
    save('实际升级验证.json',dict(old_start_seconds=old_time,new_start_seconds=new_time,
                                locks_notes_settings_preserved=True,source_and_md_available=True))
    print('upgrade passed',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=('audit','tests','ui','upgrade'));args=p.parse_args()
    globals()[args.action]()
