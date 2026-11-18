"""Capture the real desktop UI in an existing isolated migration test store."""
import hashlib,json,time
from pathlib import Path
from unittest.mock import patch
import pcb_report_app as gui
from slice_ui import SliceReview
from slice_library import get_table
from build_visual_manual import capture_window
from ui_design_system import clamp_window

ROOT=Path(__file__).parent
OUT=ROOT/'数据处理工具/设计预览/20261108_工程测量工作台'
STORE=Path('E:/AI_TempFile/pcb_v1581_portable_perf')

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    working=ROOT/'数据处理工具/data/pcb_library.sqlite'
    with working.open('rb') as f:before=hashlib.file_digest(f,'sha256').hexdigest()
    with patch.object(gui,'dataset_path',return_value=STORE/gui.DATASET_NAME):app=gui.PcbReportApp()
    errors=[];app.report_callback_exception=lambda typ,exc,tb:errors.append(str(exc))
    def settle():
        end=time.perf_counter()+.8
        while time.perf_counter()<end:app.update();time.sleep(.01)
    try:
        app.theme_manager.set_preferences(theme='light');clamp_window(app,1680,940);app.deiconify()
        app._switch_view('image_stack');app.filters.clear();app.filters['sn_code']={'GC202609-3093'};app._apply_filters();settle()
        capture_window(app).save(OUT/'主表_浅色.png')
        row=next(r for r in app.rows if r.get('sn_code')=='GC202609-3093')
        rid=row['row_id'];stub=next(t for t in row['image_stack_tables'] if t['title']=='B')
        table=get_table(app.store,rid,stub['table_id'],False);review=SliceReview(app,rid,'image_stack',table)
        review.choice.current(1);review.load();review.reset_layout();settle()
        index=next(i for i,it in enumerate(review.image['items']) if it['category']=='metal' and it.get('layer_number')==7)
        review.tree.selection_set(str(index));review.select_measurement();settle()
        capture_window(review.win).save(OUT/'图片审查_浅色.png')
        app.theme_manager.set_preferences(theme='dark',reduce_motion=True,high_contrast=True)
        review.win.geometry('1000x680+10+10');settle()
        capture_window(review.win).save(OUT/'图片审查_深色窄窗口.png')
        review.close();app.geometry('800x640+10+10');settle()
        assert all(w.winfo_ismapped() for w in (app.length_unit_control,app.main_filter_button))
        assert not errors,errors
        with working.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==before
        logs={str(p):p.exists() for p in [Path.home()/'.codex/logs',Path('D:/AI_Application/codex-home/logs')]}
        (OUT/'界面检查.json').write_text(json.dumps(dict(errors=errors,working_database_unchanged=True,logs=logs,
            physical_high_dpi_test=False,themes=['light','dark'],reduce_motion=True,high_contrast=True,narrow=[1000,680]),ensure_ascii=False,indent=2),encoding='utf-8')
        print(OUT,flush=True)
    finally:app.destroy()

if __name__=='__main__':main()
