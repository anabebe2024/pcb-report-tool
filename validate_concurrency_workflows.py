"""Exercise real UI locks and background re-recognition in the isolated full store."""
import argparse,cProfile,json,time
from unittest.mock import patch
from pathlib import Path
from prepare_concurrency_validation import OUT,STAGE,ROOT


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--profile',action='store_true');args=parser.parse_args()
    import pcb_report_app as gui
    from slice_ui import SliceReview
    from build_visual_manual import capture_window
    from library_store import digest
    original=digest(ROOT/'数据处理工具/data/pcb_library.sqlite');errors=[]
    with patch.object(gui,'dataset_path',return_value=STAGE/gui.DATASET_NAME),patch('platform._wmi_query',side_effect=OSError('offline')):
        app=gui.PcbReportApp();app.geometry('1280x800');app.update()
    app.report_callback_exception=lambda *exc:errors.append(str(exc))
    reload=app._reload_data
    def profile_reload(*args,**kwargs):
        profile=cProfile.Profile();profile.enable()
        try:return reload(*args,**kwargs)
        finally:profile.disable();profile.dump_stats(str(OUT/'任务完成刷新.prof'))
    if args.profile:app._reload_data=profile_reload
    result={};gaps=[];running=True;last=time.perf_counter()
    def beat():
        nonlocal last
        if not running:return
        now=time.perf_counter();gaps.append(now-last);last=now;app.after(20,beat)
    def pump(until,timeout=120):
        deadline=time.perf_counter()+timeout
        while not until() and time.perf_counter()<deadline:app.update();time.sleep(.003)
        assert until(),'UI task timed out'
        app.update()
    beat()
    try:
        app._switch_view('image_stack');app.update()
        parent=next(p for p in app.rows if any(t['title']=='A' for t in p.get('image_stack_tables',[])))
        rid=parent['row_id'];table=next(t for t in parent['image_stack_tables'] if t['title']=='A');gid=table['table_id']
        view=app.store.get_state('view',{});app.store.set_state('view',{**view,'performance':{'mode':'low','preserve_unknown':True}})
        cell=None
        for unlock in (False,True):
            table=app._image_table(rid,gid);review=SliceReview(app,rid,'image_stack',table);app.update()
            pump(lambda:review.original is not None,10)
            index=next(i for i,it in enumerate(review.image['items']) if it['category']=='metal' and it.get('acquisition_eligible',True))
            review.tree.selection_set(str(index));review.select_measurement();row=review.row_for_item()
            item_id=row['item_id'];cell=f'{rid}|image_stack|{item_id}|image_stack.measured'
            start=time.perf_counter()
            with patch('slice_ui.simpledialog.askfloat',return_value=123.456):review.force_value(unlock=unlock)
            app.update();result['unlock_ms' if unlock else 'edit_lock_ms']=(time.perf_counter()-start)*1000
            if not unlock:assert app.overrides['cells'][cell]['locked']
            gaps.clear();last=time.perf_counter();start=last
            with patch('managed_library_ui.messagebox.showerror',side_effect=lambda *a,**k:errors.append(str(a))):
                review.reprocess();pump(lambda:not getattr(app,'_busy',False))
            current=app._image_table(rid,gid);row=next(r for r in current['rows'] if r['item_id']==item_id)
            result['unlocked_reprocess' if unlock else 'locked_reprocess']=dict(seconds=time.perf_counter()-start,max_ui_gap_ms=max(gaps,default=0)*1000)
            if unlock:
                assert cell not in app.overrides['cells'];assert float(row['values']['measured']['value'])!=123.456
            else:assert app.overrides['cells'][cell]['locked'] and float(app.overrides['cells'][cell]['value'])==123.456
        result['locked_value_preserved']=result['unlocked_value_refreshed']=True
        app._open_color_settings();app.update();settings=app.appearance_window
        from tkinter import ttk
        notebook=next(c for c in settings.winfo_children() if isinstance(c,ttk.Notebook));notebook.select(2);app.update()
        capture_window(settings).save(OUT/'运行性能设置.png');settings.tk.eval(settings.protocol('WM_DELETE_WINDOW'));app.update()
        for theme in ('light','dark'):
            app.theme_manager.set_preferences(theme=theme,reduce_motion=True,high_contrast=True)
            review=SliceReview(app,rid,'image_stack',app._image_table(rid,gid));app.update();pump(lambda:review.original is not None,10)
            pump(lambda:bool(getattr(review,'photo',None)),10);app.update()
            capture_window(review.win).save(OUT/(theme+'_图片审查.png'));review.close()
        result['callbacks']=errors;assert not errors,errors
        result['working_library_unchanged']=digest(ROOT/'数据处理工具/data/pcb_library.sqlite')==original;assert result['working_library_unchanged']
        result['performance_settings_preserved']=app.store.get_state('view')['performance']['preserve_unknown'];assert result['performance_settings_preserved']
    finally:
        running=False;app.destroy()
    (OUT/'真实操作验证.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(result),flush=True)


if __name__=='__main__':main()
