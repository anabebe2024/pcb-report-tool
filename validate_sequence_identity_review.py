"""Reprocess LS groups in a new snapshot; never migrate or build a release."""
import hashlib,json,shutil,sqlite3,time
from unittest.mock import patch
import pcb_report_app as gui
from library_store import LibraryStore
from slice_library import get_table,reprocess,observation_rank,image_path
from slice_text import measurement_value
from build_visual_manual import capture_window
from inspect_sequence_cases import ROOT,SOURCE,OUT
from validate_material_faces_review import summary

STORE=OUT/'审核库'

def save(name,value):
    (OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

def verify_selection(table):
    order={im['image_id']:n for n,im in enumerate(table['result']['images'])}
    images={im['image_id']:im for im in table['result']['images']}
    for row in table['rows']:
        if row.get('manual') or row.get('historical_unmatched') or row['category']=='solder_mask' or not row.get('observations'):continue
        choices=[]
        for ob in row['observations']:
            value,unit=measurement_value(ob,images[ob['image_id']]['calibration'])
            view=dict(values={'measured':{'value':value}},unit=unit,method={'candidate':'仅候选','excluded':'拍摄不全，已排除'}.get(ob['method'],ob['method']),acquisition_eligible=ob.get('acquisition_eligible',True))
            choices.append((observation_rank(view),order[ob['image_id']],ob['image_id'],ob['item_id']))
        wanted=max(choices)
        assert (row['image_id'],row['image_item_id'])==wanted[2:],(row['layer'],wanted,row['source_selection'])
    named=[(r['category'],r['layer_number']) for r in table['rows'] if r.get('layer_number') and r['category'] in ('metal','dielectric') and not r.get('manual') and not r.get('historical_unmatched')]
    assert len(named)==len(set(named)),'同层重复汇总行'

def main():
    OUT.mkdir(exist_ok=True);STORE.mkdir(exist_ok=True);(STORE/'data').mkdir(exist_ok=True)
    assert not (STORE/'data/pcb_library.sqlite').exists(),'审核快照已经存在，不覆盖；请单独复测失败项'
    original=ROOT/'数据处理工具/data/pcb_library.sqlite';original_hash=hashlib.sha256(original.read_bytes()).hexdigest()
    with sqlite3.connect((SOURCE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(STORE/'data/pcb_library.sqlite') as dst:src.backup(dst)
    shutil.copytree(SOURCE/'library',STORE/'library')
    with patch.object(gui,'dataset_path',return_value=STORE/gui.DATASET_NAME):app=gui.PcbReportApp()
    app.geometry('1440x900+10+10');app.deiconify();app.update()
    errors=[];app.report_callback_exception=lambda typ,exc,tb:errors.append(str(exc))
    before=summary(app.store);save('修改前组级结果.json',before)
    locks_before={k:v for k,v in app.store.get_state('overrides',{}).get('cells',{}).items() if v.get('locked')}
    events=[];completed=[];ticks=[];start=time.perf_counter();cpu=time.process_time()
    def operation(store):
        previous=store.progress
        def progress(event):events.append(dict(seconds=round(time.perf_counter()-start,3),**event));previous(event)
        store.progress=progress
        targets=[r for r in before if r['kind']=='image_stack']
        targets.sort(key=lambda r:(r['sn']!='GC202508-2690',r['sn'] not in ('GC202508-2718','GC202605-3002'),r['sn'],r['group']))
        failures=[];checked=[]
        for n,target in enumerate(targets,1):
            rid,gid=target['report_id'],target['group_id']
            print(n,len(targets),target['sn'],target['group'],flush=True)
            store.notify_import('重建层序与汇总优选',n-1,len(targets),target['sn']+' '+target['group'],busy=True)
            old=get_table(store,rid,gid,False)
            try:
                table=reprocess(store,rid,gid,old['result'].get('guides',{}));verify_selection(table)
                if target['sn']=='GC202508-2690':assert table['result']['layer_matching']['statistics_allowed'],'原L10组层序回归'
                if target['sn']=='GC202508-2718' and target['group']=='A':
                    numbers=[[i.get('layer_number') for i in im['items'] if i['category']=='metal'] for im in table['result']['images']]
                    assert numbers==[[1,2,3],[3,4]],numbers
                    dielectric=next(r for r in table['rows'] if r['layer']=='Dielectric-2')
                    assert isinstance(dielectric['values']['measured']['value'],(int,float))
                if target['sn']=='GC202605-3002' and target['group']=='B':
                    rows=[r for r in table['rows'] if r['layer']=='Metal-2'];assert len(rows)==1
                    assert rows[0]['sheet'].endswith('B1.jpg') and rows[0]['values']['measured']['value']==61.84
                checked.append(dict(sn=target['sn'],group=target['group'],state=table['result']['layer_matching']['state'],rows=len(table['rows'])))
            except Exception as exc:
                failures.append(dict(sn=target['sn'],group=target['group'],error=str(exc)))
                save('阶段失败.json',failures)
                raise
            save('阶段已验证.json',checked)
        after=summary(store);save('全部组级结果.json',after)
        locks_after=store.get_state('overrides',{}).get('cells',{})
        missing_locks=[k for k,v in locks_before.items() if locks_after.get(k)!=v]
        # Known duplicate-row locks can legitimately move only through a recorded alias.
        aliases={}
        for target in targets:
            table=get_table(store,target['report_id'],target['group_id'],False)
            for old,new in table.get('observation_row_aliases',{}).items():aliases[(target['report_id'],old)]=new
        for k in missing_locks:
            parts=k.split('|');parts[2]=aliases.get((parts[0],parts[2]),parts[2])
            assert locks_after.get('|'.join(parts),{}).get('value')==locks_before[k]['value'],'锁定值丢失'
        assert store.conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        count=0
        for attachment in store.conn.execute('SELECT path,sha256 FROM attachments'):
            path=store.checked(attachment[0])
            if path.is_file():assert hashlib.sha256(path.read_bytes()).hexdigest()==attachment[1];count+=1
        return dict(groups=len(targets),verified_groups=checked,verified_attachments=count,locked_before=len(locks_before),failures=failures)
    try:
        app._run_library_task('层序身份与观测优选验证',operation,completed.append)
        while app._busy:
            t=time.perf_counter();app.update();ticks.append(time.perf_counter()-t);time.sleep(.01)
        assert completed,errors
        save('运行验证.json',dict(seconds=time.perf_counter()-start,cpu_seconds=time.process_time()-cpu,max_tk_update_seconds=max(ticks),
            ui_errors=errors,original_unchanged=hashlib.sha256(original.read_bytes()).hexdigest()==original_hash,original_sha256=original_hash,**completed[0]))
        app._switch_view('image_stack');app.filters.clear();app.filters['sn_code']={'GC202508-2718','GC202605-3002'};app._apply_filters();app.update()
        capture_window(app).save(OUT/'修正后汇总表_实际界面.png')
        assert not errors
        print('AUDIT COMPLETE',OUT,flush=True)
    finally:app.destroy()

if __name__=='__main__':main()
