"""Exercise the display change against copied historical records, never the working store."""
import ast,copy,hashlib,html,json,os,shutil,sqlite3,time,zipfile
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'数据处理工具/样本评估/20261117_横向叠层对照'
FILES=['comparison_ui.py','stack_projection.py','grid_editing.py','measurement_ui.py','pcb_report_app.py','slice_ui.py','table_export.py']


def digest(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def copy_project(target,source,sn):
    db=sqlite3.connect('file:'+str(source/'data/pcb_library.sqlite').replace('\\','/')+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
    try:
        report=db.execute("SELECT * FROM reports WHERE json_extract(data,'$.sn_code')=? AND deleted IS NULL LIMIT 1",(sn,)).fetchone()
        rid=report['id'];project=db.execute('SELECT * FROM projects WHERE id=?',(report['project_id'],)).fetchone()
        cached=db.execute('SELECT data FROM report_view_cache WHERE report_id=?',(rid,)).fetchone()
        if not cached:raise RuntimeError('历史审核库缺少轻量视图缓存')
        data=json.loads(cached[0]);attachment_ids=set()
        for kind in ('image_stack_tables','image_via_tables'):
            tables=[]
            for summary in data.get(kind,[]):
                raw=db.execute('SELECT data FROM image_group_view_cache WHERE group_id=?',(summary['table_id'],)).fetchone()
                if not raw:raise RuntimeError('历史审核库缺少图片组缓存')
                table=json.loads(raw[0]);table.pop('history',None);tables.append(table)
                attachment_ids.update(f['attachment_id'] for f in table.get('files',{}).values())
            data[kind]=tables
        def insert(name,values):
            keys=list(values);target.conn.execute(f"INSERT OR REPLACE INTO {name} ({','.join(keys)}) VALUES({','.join('?' for _ in keys)})",tuple(values[k] for k in keys))
        def copy_file(relative):
            src=source/relative;dst=target.checked(relative)
            if src.is_file():dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst)
        with target.conn:
            insert('projects',dict(project));saved=dict(report);saved['data']=json.dumps(data,ensure_ascii=False);insert('reports',saved)
            for relation in db.execute('SELECT * FROM report_sources WHERE report_id=?',(rid,)):
                item=db.execute('SELECT * FROM sources WHERE id=?',(relation['source_id'],)).fetchone();insert('sources',dict(item));insert('report_sources',dict(relation))
                copy_file(item['path']);copy_file(item['md_path'])
            for aid in attachment_ids:
                item=db.execute('SELECT * FROM attachments WHERE id=?',(aid,)).fetchone()
                if item:insert('attachments',dict(item));copy_file(item['path'])
        return rid
    finally:db.close()


def main():
    import faulthandler
    faulthandler.dump_traceback_later(40,repeat=True)
    os.environ['TEMP']=os.environ['TMP']='E:/AI_TempFile'
    from library_store import LibraryStore
    from launch_grid_review import application
    from build_visual_manual import capture_window
    OUT.mkdir(parents=True,exist_ok=True)
    daily=ROOT/'数据处理工具/data/pcb_library.sqlite';before=digest(daily)
    with zipfile.ZipFile(OUT/'简化前源码.zip','w',zipfile.ZIP_DEFLATED) as z:
        for name in FILES:z.write(ROOT/name,name)
    for name in FILES:
        tree=ast.parse((ROOT/name).read_text(encoding='utf8'))
        for cls in [n for n in ast.walk(tree) if isinstance(n,ast.ClassDef)]:
            methods=[n.name for n in cls.body if isinstance(n,ast.FunctionDef)]
            assert len(methods)==len(set(methods)),(name,cls.name,'duplicate method')
    store=LibraryStore(OUT/'审核库',register=False)
    if not store.conn.execute('SELECT 1 FROM reports LIMIT 1').fetchone():
        copy_project(store,ROOT/'数据处理工具/样本评估/20261106_边界与重复导入审核/审核库','GC202508-2718')
        copy_project(store,ROOT/'数据处理工具/样本评估/20261117_用户自测工作台/审核库','GC202510-2786')
    store.close()
    with patch('platform._wmi_query',side_effect=OSError('offline')):app=application(OUT/'审核库')
    app.title('PCB开发审核 · 简洁模式与横向叠层对照 · 非发布版');errors=[]
    app.report_callback_exception=lambda *e:errors.append(str(e))
    def settle():
        for _ in range(5):app.update();time.sleep(.04)
    def capture(name):settle();capture_window(app).save(OUT/name)
    checks=[]
    try:
        app.geometry('1600x900+8+8');app._switch_view('all');app.filters={'sn_code':{'GC202508-2718'}};app._apply_filters();settle()
        original=json.dumps(app.rows,ensure_ascii=False,sort_keys=True)
        # Configure the compact template through the same state path as the checkbox editor.
        keep={'pcb_code','sn_code','alignment.layer','row_label','measured','unit','image_stack.layer','image_stack.measured','image_stack.unit'}
        app.presentation['hidden']=[k for k,l,w in app._comparison_columns if k not in keep]
        app.mode_var.set('compact');app._change_presentation();capture('01_报告与真实AB组对照.png')
        app.mode_var.set('detailed');app._change_presentation();capture('02_详细模式.png')
        win=app._open_compact_settings();settle();capture_window(win).save(OUT/'03_简洁配置.png');win.destroy()
        app.mode_var.set('compact');app._change_presentation()
        for theme in ('light','dark'):
            print('theme',theme,flush=True)
            app.theme_manager.set_preferences(theme=theme);capture('04_'+theme+'.png')
        for zoom in (.6,1,1.5,2):
            print('zoom',zoom,flush=True)
            app._set_zoom(zoom);settle();assert app.header.cget('height')==app._header_h() or int(app.header.cget('height'))==app._header_h()
            app._xview('moveto',.4);app._yview('moveto',.4);settle()
            for i in range(len(app.visual_rows)):assert app._row_at(app._row_top(i)+1)==i
        app._set_zoom(1);app._xview('moveto',0);app._yview('moveto',0)
        app.geometry('900x640+8+8');capture('05_窄窗口.png')
        app.geometry('1600x900+8+8');app.theme_manager.set_preferences(theme='light',reduce_motion=True,high_contrast=True);capture('06_增强对比度.png')
        app.theme_manager.set_preferences(theme='light',reduce_motion=False,high_contrast=False)
        assert json.dumps(app.rows,ensure_ascii=False,sort_keys=True)==original,'视图切换修改了测量数据'
        headers,rows=app._export_rows_for_table()
        app._write_xlsx(OUT/'当前可见对照表.xlsx',headers,rows);app._write_word_doc(OUT/'当前可见对照表.doc',headers,rows);app._write_pdf_table(OUT/'当前可见对照表.pdf',headers,rows)
        times=[]
        for _ in range(10):start=time.perf_counter();app._draw();times.append(time.perf_counter()-start)
        checks.append({'parents':len(app.rows),'visible_rows':len(app.visual_rows),'visible_columns':len(headers),'draw_ms_max':round(max(times)*1000,2),'draw_ms_average':round(sum(times)*100,2)})
        original_rows=app.rows;original_filters=app.filters
        benchmark=[]
        for i in range(81):
            parent=copy.deepcopy(original_rows[i%len(original_rows)]);parent['row_id']='benchmark-'+str(i);benchmark.append(parent)
        try:
            app.rows=benchmark;app.filters={};app._build_columns();app._apply_filters();settle()
            timings=[]
            for _ in range(5):start=time.perf_counter();app._draw();timings.append(time.perf_counter()-start)
            checks.append({'benchmark':'81父组显示压力测试，复制数据仅在内存，不入库','parents':81,'rows':len(app.visual_rows),'draw_ms_average':round(sum(timings)*200,2),'draw_ms_max':round(max(timings)*1000,2)})
        finally:app.rows=original_rows;app.filters=original_filters;app._build_columns();app._apply_filters()
        app._save_presentation();app.store.export_bundle(OUT/'隔离审核资料.zip','full');app.store.export_bundle(OUT/'轻量审核资料.zip','light')
        restored=LibraryStore(OUT/'备份恢复验证',register=False)
        try:
            restored.import_bundle(OUT/'轻量审核资料.zip');assert restored.get_state('view')['presentation']==app.store.get_state('view')['presentation']
            assert len(restored.dataset(include_history=False)['rows'])==len(app.rows)
        finally:restored.close()
        assert not errors,errors
    finally:app.destroy()
    assert digest(daily)==before,'日常库发生变化'
    manifest=json.loads((ROOT/'PCB_Report_Tool_v15.8.4_交付校验.json').read_text(encoding='utf8'))
    release=[]
    for package in manifest['packages']:
        path=Path(package['path']);assert digest(path)==package['sha256'],str(path)+'发布包哈希不一致';release.append(path.name)
    (OUT/'发布包保持校验.json').write_text(json.dumps(release,ensure_ascii=False,indent=2),encoding='utf8')
    (OUT/'界面验证.json').write_text(json.dumps({'checks':checks,'callback_errors':errors,'daily_sha256':before,'logs':{str(p):p.exists() for p in (Path('D:/AI_Application/codex-home/logs'),Path('D:/AI_Application/codex-repair/userhome/.codex/logs'))}},ensure_ascii=False,indent=2),encoding='utf8')
    cmd='@echo off\ncd /d '+chr(34)+str(ROOT)+chr(34)+'\nset TEMP=E:\\AI_TempFile\nset TMP=E:\\AI_TempFile\n'+chr(34)+'D:\\AI_Application\\venvs\\thermal_report_manager\\Scripts\\python.exe'+chr(34)+' -B launch_comparison_review.py\n'
    (OUT/'启动隔离审核.cmd').write_text(cmd,encoding='gbk')
    faulthandler.cancel_dump_traceback_later()


if __name__=='__main__':main()
