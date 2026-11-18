"""Isolated development audit. Never builds a release or opens the working catalogue."""
import csv,hashlib,json,shutil,sqlite3,time
from pathlib import Path
from unittest.mock import patch
import pcb_report_app as gui
from slice_library import reprocess,import_images,get_table,image_path
from library_store import LibraryStore
from build_visual_manual import capture_window

ROOT=Path(__file__).parent
OLD=ROOT/'数据处理工具/样本评估/2026110501_v15.8/开发审核/审核库'
OUT=ROOT/'数据处理工具/样本评估/20261106_边界与重复导入审核'
STORE=OUT/'审核库'
SOURCE=ROOT/'PCB切片样本图/邓正芳_PCB切片数据20261105'

def save(name,value):
    (OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

def tables(store):
    for field in ('image_stack_tables','image_via_tables'):
        for rid,sn,value in store.conn.execute("SELECT r.id,json_extract(r.data,'$.sn_code'),json_remove(t.value,'$.history') FROM reports r,json_each(r.data,?) t WHERE r.deleted IS NULL",('$.'+field,)):
            yield rid,sn,json.loads(value)

def summary(store):
    result=[]
    for rid,sn,t in tables(store):
        r=t['result'];matching=r.get('layer_matching',{})
        result.append(dict(report_id=rid,sn=sn,group=r['letter'],kind=r['kind'],group_id=t['table_id'],
            images=len(r['images']),state=matching.get('state','via'),expected=r.get('expected_layers'),unique=matching.get('unique'),
            calibrated=sum(bool(im['calibration'].get('um_per_pixel')) for im in r['images']),
            rows=[dict(id=i['item_id'],layer=i['layer'],category=i['category'],value=i['values']['measured']['value'],geometry=i.get('geometry_um'),
                       unit=i['unit'],source=i['sheet'],method=i['method'],remarks=i['remark']) for i in t['rows']]))
    return result

def main():
    OUT.mkdir(exist_ok=True);STORE.mkdir(exist_ok=True);(STORE/'data').mkdir(exist_ok=True)
    original=ROOT/'数据处理工具/data/pcb_library.sqlite'
    before=hashlib.sha256(original.read_bytes()).hexdigest()
    if not (STORE/'data/pcb_library.sqlite').exists():
        with sqlite3.connect((OLD/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(STORE/'data/pcb_library.sqlite') as dst:src.backup(dst)
        shutil.copytree(OLD/'library',STORE/'library')
    with patch.object(gui,'dataset_path',return_value=STORE/gui.DATASET_NAME):app=gui.PcbReportApp()
    errors=[];app.report_callback_exception=lambda typ,exc,tb:errors.append(str(exc))
    app.geometry('1440x900+10+10');app.title('PCB开发审核 · 边界与重复导入验证');app.update()
    existing=summary(app.store);save('修改前组级结果.json',existing)
    events=[];ticks=[];dialogs=0;start=time.perf_counter();cpu=time.process_time()
    def operation(store):
        prior=store.progress
        def progress(value):
            events.append(dict(seconds=round(time.perf_counter()-start,3),**value));prior(value)
            if value.get('busy'):print(value.get('phase'),value.get('file',''),flush=True)
        store.progress=progress
        targets=[(r['report_id'],r['group_id']) for r in existing]
        for n,(rid,gid) in enumerate(targets,1):
            table=get_table(store,rid,gid,False)
            store.notify_import('复测既有图片组',n-1,len(targets),table['result']['pcb_code']+' '+table['title'],busy=True)
            reprocess(store,rid,gid,table['result'].get('guides',{}))
        save('既有图片复测结果.json',summary(store))
        imported=import_images(store,[SOURCE]);save('新增导入反馈.json',imported)
        before_repeat=dict(parents=store.conn.execute('SELECT COUNT(*) FROM reports').fetchone()[0],
                           attachments=store.conn.execute('SELECT COUNT(*) FROM attachments').fetchone()[0],
                           groups=len(summary(store)),overrides=store.get_state('overrides',{}))
        then=time.perf_counter()
        with patch('slice_library.process_group',side_effect=AssertionError('重复导入不应重新识别')):
            repeated=import_images(store,[SOURCE])
        after_repeat=dict(parents=store.conn.execute('SELECT COUNT(*) FROM reports').fetchone()[0],
                          attachments=store.conn.execute('SELECT COUNT(*) FROM attachments').fetchone()[0],
                          groups=len(summary(store)),overrides=store.get_state('overrides',{}))
        assert before_repeat==after_repeat,'重复导入改变父组、资料、测量组或人工输入'
        save('重复导入验证.json',dict(seconds=time.perf_counter()-then,result=repeated,counts_unchanged=True,
                                   parents=after_repeat['parents'],attachments=after_repeat['attachments'],groups=after_repeat['groups']))
        assert store.conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        checks=[]
        for _,_,table in tables(store):
            for f in table['files'].values():
                p=image_path(store,f);checks.append(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==f['sha256'])
        assert all(checks),'原件缺失或哈希不一致'
        return dict(imported=imported,verified_originals=len(checks))
    complete=[]
    try:
        app._run_library_task('边界算法与新增样本审核',operation,complete.append)
        while app._busy:
            t=time.perf_counter();app.update();ticks.append(time.perf_counter()-t);time.sleep(.01)
            for win in list(app.winfo_children()):
                if win.winfo_class()=='Toplevel' and win.title()=='选择图片组归属':
                    dialogs+=1;capture_window(win).save(OUT/f'待选择父组_{dialogs}.png')
                    win.tk.call(win.protocol('WM_DELETE_WINDOW'))
        assert complete,errors
        save('全部组级结果.json',summary(app.store));save('导入阶段.json',events)
        app._switch_view('image_stack');app.update();capture_window(app).save(OUT/'实际审核主界面.png')
        save('运行验证.json',dict(seconds=time.perf_counter()-start,cpu_seconds=time.process_time()-cpu,
            max_tk_update_seconds=max(ticks),ui_errors=errors,choice_dialogs=dialogs,**complete[0],
            original_unchanged=hashlib.sha256(original.read_bytes()).hexdigest()==before,original_sha256=before))
        assert not errors
        assert hashlib.sha256(original.read_bytes()).hexdigest()==before
        print('AUDIT COMPLETE',OUT,flush=True)
    finally:app.destroy()

if __name__=='__main__':main()
