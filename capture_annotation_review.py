"""Exercise the actual E-group review and unit/statistics UI in a temporary restore."""
import json,tempfile,time
from pathlib import Path
from unittest.mock import patch
import pcb_report_app as gui
from build_visual_manual import capture_window
from library_store import LibraryStore
from slice_library import get_table
from slice_ui import SliceReview
from image_statistics import image_samples
from validate_annotation_reading import OUT,digest


def main():
    audit=OUT/'审核库/data/pcb_library.sqlite';before=digest(audit);errors=[]
    with tempfile.TemporaryDirectory(dir='E:/AI_TempFile') as tmp:
        root=Path(tmp)/'review';store=LibraryStore(root,register=False)
        store.import_bundle(OUT/'隔离审核资料备份.zip');store.close()
        with patch.object(gui,'dataset_path',return_value=root/gui.DATASET_NAME):app=gui.PcbReportApp()
        app.report_callback_exception=lambda typ,exc,tb:errors.append(str(exc))
        def settle():
            end=time.perf_counter()+.5
            while time.perf_counter()<end:app.update();time.sleep(.01)
        try:
            app._switch_view('image_stack');app.deiconify();app.geometry('1500x900+20+20');settle()
            row=next(r for r in app.rows if r.get('sn_code')=='GC202508-2690')
            table=next(t for t in row['image_stack_tables'] if t['title']=='E')
            review=SliceReview(app,row['row_id'],'image_stack',get_table(app.store,row['row_id'],table['table_id'],False))
            review.reset_layout();review.win.lift();settle()
            values=[review.tree.item(str(i),'values')[2] for i in range(7)]
            assert all(v and '候选' not in str(v) for v in values),values
            assert abs(float(values[0])-72.737)<.001,values
            capture_window(review.win).save(OUT/'E1_微米_实际界面.png')
            filters=dict(kind='image_stack',group_ids=[(row['row_id'],table['table_id'])],materials=['metal','dielectric'])
            samples,skipped=image_samples(app.rows,filters,app.overrides)
            assert len(samples)==19 and skipped==0,(len(samples),skipped)
            masks=[r for r in table['rows'] if r['category']=='solder_mask']
            assert len(masks)==2 and all(r['replacement_applied'] and r['values']['measured']['value']==25 for r in masks)
            headers,exported=app._export_rows_for_table()
            assert any('异常替代' in str(cell) for r in exported for cell in r)
            review.tree.yview_moveto(1);settle()
            mask_index=next(i for i,it in enumerate(review.image['items']) if it['category']=='solder_mask')
            assert '25' in review.tree.item(str(mask_index),'values')[2]
            assert 'replacement' in review.tree.item(str(mask_index),'tags')
            capture_window(review.win).save(OUT/'阻焊25替代_实际界面.png')
            review.tree.yview_moveto(0)
            assert image_samples(app.rows,{**filters,'basis':'geometry'},app.overrides)[0]==[]
            app._set_length_unit('mil');settle()
            assert abs(float(review.tree.item('0','values')[2])-2.86365)<=.000051,review.tree.item('0','values')
            assert len(image_samples(app.rows,filters,app.overrides)[0])==19
            capture_window(review.win).save(OUT/'E1_mil_实际界面.png')
            review.choice.current(3);review.load();review.reset_layout();settle()
            capture_window(review.win).save(OUT/'E4_实际界面.png')
            app.theme_manager.set_preferences(theme='dark',reduce_motion=True,high_contrast=True)
            review.win.geometry('1000x680+20+20');settle();capture_window(review.win).save(OUT/'深色窄窗口_实际界面.png')
            review.close();assert not errors,errors
            app.theme_manager.set_preferences(theme='light');app._set_length_unit('um')
            via=next(t for t in row['image_via_tables'] if t['title']=='B')
            review=SliceReview(app,row['row_id'],'image_via',get_table(app.store,row['row_id'],via['table_id'],False))
            review.reset_layout();review.win.lift();settle()
            diameter=next(i for i,item in enumerate(review.image['items']) if item['category']=='visible_diameter')
            review.tree.selection_set(str(diameter));review.select_measurement();settle()
            assert abs(float(review.tree.item(str(diameter),'values')[2])-135.071)<.001
            via_samples,_=image_samples(app.rows,dict(kind='image_via',via_metric='visible_diameter',group_ids=[(row['row_id'],via['table_id'])]),app.overrides)
            assert len(via_samples)==1 and abs(via_samples[0]['value']-135.070596)<1e-8
            capture_window(review.win).save(OUT/'ViaB_孔径标注_实际界面.png');review.close()
            assert not errors,errors
            result=dict(callback_errors=errors,first_photo_values=values,samples=len(samples),skipped=skipped,geometry_samples=0,units_checked=['um','mil'],themes_checked=['light','dark'],narrow_window=True,physical_dpi_test=False,audit_library_unchanged=digest(audit)==before)
            result['via_diameter_um']=via_samples[0]['value']
            assert result['audit_library_unchanged']
            (OUT/'实际界面联动验证.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
            print(result,flush=True)
        finally:app.destroy()


if __name__=='__main__':main()
