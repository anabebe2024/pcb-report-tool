"""Verify final overwrite policy and capture real review UI, only in the isolated store."""
import hashlib,json,time
from unittest.mock import patch
import pcb_report_app as gui
from slice_library import import_images,get_table
from slice_ui import SliceReview
from build_visual_manual import capture_window
from validate_material_faces_review import ROOT,OUT,STORE,SOURCE,summary,save

def main():
    assert (OUT/'全部组级结果.json').is_file() and (OUT/'重复导入验证.json').is_file(),'先完成整批识别验证'
    with patch.object(gui,'dataset_path',return_value=STORE/gui.DATASET_NAME):app=gui.PcbReportApp()
    errors=[];app.report_callback_exception=lambda typ,exc,tb:errors.append(str(exc))
    app.geometry('1440x900+10+10');app.deiconify();app.update()
    completed=[];ticks=[];start=time.perf_counter()
    def operation(store):
        before=summary(store);overrides=store.get_state('overrides',{})
        parents=store.conn.execute('SELECT COUNT(*) FROM reports').fetchone()[0]
        attachments=store.conn.execute('SELECT COUNT(*) FROM attachments').fetchone()[0]
        with patch('slice_library.process_group',side_effect=AssertionError('相同内容不得重复识别')):
            result=import_images(store,[SOURCE])
        assert summary(store)==before
        assert store.get_state('overrides',{})==overrides
        assert store.conn.execute('SELECT COUNT(*) FROM reports').fetchone()[0]==parents
        assert store.conn.execute('SELECT COUNT(*) FROM attachments').fetchone()[0]==attachments
        assert result['overwritten_originals']>0 and result['duplicate']==139
        assert not result['failed'] and not result['pending']
        from validate_material_faces_review import tables
        checked=0
        from slice_library import image_path
        for _,_,t in tables(store):
            for f in t['files'].values():
                assert hashlib.sha256(image_path(store,f).read_bytes()).hexdigest()==f['sha256'];checked+=1
        assert store.conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        result['verified_originals']=checked
        return result
    def done(value):
        completed.append(value)
        win=app._show_import_result(value,'重复原件覆盖验证');app.update()
        capture_window(win).save(OUT/'重复覆盖反馈_实际界面.png');win.destroy()
    try:
        app._run_library_task('重复文件覆盖与数据保留验证',operation,done)
        while app._busy:
            t=time.perf_counter();app.update();ticks.append(time.perf_counter()-t);time.sleep(.01)
        assert completed,errors
        save('重复覆盖最终验证.json',dict(seconds=time.perf_counter()-start,max_tk_update_seconds=max(ticks),result=completed[0],
                                     parent_groups_measurements_overrides_unchanged=True))
        app._switch_view('image_stack');app.filters['sn_code']={'GC202606-3028'};app._apply_filters();app.update()
        app.deiconify();app.update()
        capture_window(app).save(OUT/'3028汇总表_实际界面.png')
        pair=next((r['report_id'],r['group_id']) for r in summary(app.store) if r['sn']=='GC202606-3028' and r['group']=='B' and r['kind']=='image_stack')
        table=get_table(app.store,*pair,False);review=SliceReview(app,pair[0],'image_stack',table)
        index=next(i for i,im in enumerate(table['result']['images']) if im['file_name'].endswith('B2.jpg'))
        review.choice.current(index);review.load();review.reset_layout()
        deadline=time.perf_counter()+1.
        while time.perf_counter()<deadline:app.update();time.sleep(.01)
        selected=next(i for i,it in enumerate(review.image['items']) if it['category']=='dielectric' and it.get('layer_number')==3)
        review.tree.selection_set(str(selected));review.select_measurement();app.update()
        capture_window(review.win).save(OUT/'3028_B2介质边界_实际审查.png')
        app.theme_manager.set_preferences(theme='dark');review.win.geometry('1000x680+20+20');app.update()
        capture_window(review.win).save(OUT/'深色窄窗口_实际审查.png')
        review.close();app.theme_manager.set_preferences(theme='light');app.update()
        save('最终界面验证.json',dict(ui_errors=errors,theme_checks=['light','dark'],narrow_window='1000x680',physical_high_dpi_test=False))
        working_hash=hashlib.sha256((ROOT/'数据处理工具/data/pcb_library.sqlite').read_bytes()).hexdigest()
        assert working_hash=='408d327f8587e53539a2dfc45cecfe1427fbb03fb92528b33cefc667b5a8140f'
        save('原工作库检查.json',dict(unchanged=True,sha256=working_hash))
        assert not errors
    finally:app.destroy()

if __name__=='__main__':main()
