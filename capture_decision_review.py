"""Real UI and confirmation checks in a disposable restore of the isolated audit library."""
import hashlib,json,tempfile,time
from pathlib import Path
from unittest.mock import patch
import pcb_report_app as gui
from library_store import LibraryStore
from slice_library import get_table
from slice_ui import SliceReview
from build_visual_manual import capture_window
from image_statistics import image_samples

ROOT=Path(__file__).parent
OUT=ROOT/'数据处理工具/样本评估/20261109_统一发布判定与候选确认/交付审核'


def digest(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def main():
    audit=OUT/'审核库/data/pcb_library.sqlite';before=digest(audit);errors=[]
    with tempfile.TemporaryDirectory(dir='E:/AI_TempFile') as tmp:
        root=Path(tmp)/'review';restored=LibraryStore(root,register=False)
        restored.import_bundle(OUT/'审核库完整验证备份.zip');restored.close()
        with patch.object(gui,'dataset_path',return_value=root/gui.DATASET_NAME):app=gui.PcbReportApp()
        app.report_callback_exception=lambda typ,exc,tb:errors.append(str(exc))
        def settle():
            end=time.perf_counter()+.6
            while time.perf_counter()<end:app.update();time.sleep(.01)
        def review_for(sn,letter,photo):
            row=next(r for r in app.rows if r.get('sn_code')==sn)
            stub=next(t for t in row['image_stack_tables'] if t['title']==letter)
            table=get_table(app.store,row['row_id'],stub['table_id'],False)
            review=SliceReview(app,row['row_id'],'image_stack',table)
            review.choice.current(photo);review.load();review.reset_layout();settle()
            return row,review
        def select(review,category,number):
            i=next(i for i,it in enumerate(review.image['items']) if it['category']==category and it.get('layer_number')==number)
            review.tree.selection_set(str(i));review.select_measurement();review.win.lift();settle()
            return review.image['items'][i]
        try:
            app._switch_view('image_stack');app.deiconify();app.geometry('1500x900+20+20');settle()
            row,review=review_for('GC202508-2718','A',1);metal=select(review,'metal',4)
            assert abs(metal['geometry_um']-73.69007756786627)<.01,metal['geometry_um']
            assert metal['contour_measurement']['resampling']['selected_round']==3
            metal4_value=metal['geometry_um']
            capture_window(review.win).save(OUT/'Metal4_第三轮通过.png');review.close()
            row,review=review_for('GC202508-2690','B',3);metal=select(review,'metal',10)
            assert metal['decision']['status']=='candidate',metal['decision']
            assert str(review.confirm_candidate_button.cget('state'))=='normal'
            filters=dict(kind='image_stack',group_ids=[(row['row_id'],review.table['table_id'])],materials=['metal'])
            samples_before=image_samples(app.rows,filters,app.overrides)[0]
            capture_window(review.win).save(OUT/'候选值_确认前.png')
            review.confirm_candidate_button.invoke();settle()
            samples_after=image_samples(app.rows,filters,app.overrides)[0]
            assert len(samples_after)==len(samples_before)+1,(len(samples_before),len(samples_after))
            assert any(s['provenance']=='user_confirmed' for s in samples_after)
            capture_window(review.win).save(OUT/'候选值_测试确认锁定后.png')
            app.theme_manager.set_preferences(theme='dark',reduce_motion=True,high_contrast=True)
            review.win.geometry('1000x680+20+20');settle();capture_window(review.win).save(OUT/'候选确认_深色窄窗口.png')
            review.close()
            assert not errors,errors
            result=dict(errors=errors,metal4_um=metal4_value,
                automated_confirmation_test=True,candidate_um=metal['decision']['recommended_value'],
                samples_before=len(samples_before),samples_after=len(samples_after),audit_library_unchanged=digest(audit)==before,
                tested=['light','dark','narrow','reduced_motion','high_contrast','full_backup_restore'],physical_dpi_test=False)
            assert result['audit_library_unchanged']
            (OUT/'实际界面与确认验证.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
            print(json.dumps(result,ensure_ascii=False),flush=True)
        finally:app.destroy()


if __name__=='__main__':main()
