"""Comparable local UI timings against the release's isolated full library."""
import argparse,cProfile,json,os,time,sys,types,zipfile
from pathlib import Path
from unittest.mock import patch
from prepare_release_v1585 import OUT,STAGE


def main():
    parser=argparse.ArgumentParser();parser.add_argument('label');parser.add_argument('--baseline',action='store_true');args=parser.parse_args()
    os.environ['TEMP']=os.environ['TMP']='E:/AI_TempFile'
    from library_store import LibraryStore
    store=LibraryStore(STAGE,register=False)
    view=store.get_state('view',{});view['presentation']={**view.get('presentation',{}),'mode':'detailed','manual_hidden':{}};view['display_units']={**view.get('display_units',{}),'length':'um'};store.set_state('view',view);store.close()
    if args.baseline:
        with zipfile.ZipFile(OUT/'性能修改前源码.zip') as archive:
            for name in ('measurement_ui','slice_ui','grid_editing','comparison_ui'):
                module=types.ModuleType(name);module.__file__=str(Path(__file__).parent/(name+'.py'));sys.modules[name]=module
                exec(compile(archive.read(name+'.py'),module.__file__,'exec'),module.__dict__)
    import pcb_report_app as gui
    started=time.perf_counter();init_profile=cProfile.Profile();init_profile.enable()
    with patch.object(gui,'dataset_path',return_value=STAGE/gui.DATASET_NAME),patch('platform._wmi_query',side_effect=OSError('offline fallback')):app=gui.PcbReportApp()
    init_profile.disable();init_profile.dump_stats(str(OUT/(args.label+'_startup.prof')))
    errors=[];app.report_callback_exception=lambda *e:errors.append(str(e))
    app.update();result={'startup_seconds':time.perf_counter()-started,'parents':len(app.rows),'timings_ms':{}}
    def measure(name,action,count=5):
        times=[]
        for _ in range(count):
            start=time.perf_counter();action();app.update_idletasks();times.append((time.perf_counter()-start)*1000)
        result['timings_ms'][name]={'mean':round(sum(times)/len(times),2),'max':round(max(times),2)}
    try:
        app.geometry('1440x850+5+5');app._switch_view('image_stack');app.hidden_columns.clear();app._column_cache_key=None;app._draw();app.update()
        result['image_view_rows']=len(app.visual_rows);result['image_columns']=len(app._visible_columns())
        profile=cProfile.Profile();profile.enable();measure('repaint',app._draw,10);profile.disable();profile.dump_stats(str(OUT/(args.label+'_profile.prof')))
        measure('scroll',lambda:(app._yview('scroll',3,'units'),app._draw()),10)
        measure('filter',app._apply_filters)
        measure('zoom',lambda:app._set_zoom(.9 if app.zoom==1 else 1),6)
        measure('compact_toggle',lambda:(app.mode_var.set('detailed' if app.presentation.get('mode')=='compact' else 'compact'),app._change_presentation()),6)
        measure('units',lambda:app._set_length_unit('mil' if app.length_unit=='um' else 'um'),6)
        from slice_ui import SliceReview
        parent=next(r for r in app.rows if r.get('image_stack_tables'))
        table=parent['image_stack_tables'][0];started=time.perf_counter()
        review=SliceReview(app,parent['row_id'],'image_stack',table);app.update()
        result['review_open_ms']=round((time.perf_counter()-started)*1000,2)
        started=time.perf_counter();review.navigate(1);app.update()
        result['review_next_ms']=round((time.perf_counter()-started)*1000,2)
        review.close();app.update()
        result['callbacks']=errors;assert not errors,errors
    finally:app.destroy()
    (OUT/(args.label+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
