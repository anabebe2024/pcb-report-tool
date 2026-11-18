"""Capture running review windows against the isolated import, never the user store."""
import json,time
from pathlib import Path
from unittest.mock import patch
import pcb_report_app as gui
from slice_ui import SliceReview
from slice_library import get_table
from contour_review import edit_parameters
from build_visual_manual import capture_window

OUT=Path(__file__).parent/'数据处理工具/样本评估/20261109_轮廓过滤与标注直读/交付审核'


def main():
    store=OUT/'审核库';errors=[]
    with patch.object(gui,'dataset_path',return_value=store/gui.DATASET_NAME):app=gui.PcbReportApp()
    app.report_callback_exception=lambda typ,exc,tb:errors.append(str(exc))
    def settle():
        end=time.perf_counter()+.7
        while time.perf_counter()<end:app.update();time.sleep(.01)
    try:
        app.geometry('1500x900+20+20');app._switch_view('image_stack');app.deiconify();settle()
        row=next(r for r in app.rows if r.get('sn_code')=='GC202508-2718');rid=row['row_id']
        for letter in ('A','B'):
            stub=next(t for t in row['image_stack_tables'] if t['title']==letter)
            table=get_table(app.store,rid,stub['table_id'],False)
            review=SliceReview(app,rid,'image_stack',table);review.choice.current(1 if letter=='A' else 0)
            review.load();review.reset_layout();settle()
            selected=next(i for i,it in enumerate(review.image['items']) if it['category']=='metal' and it.get('layer_number')==(4 if letter=='A' else 2))
            review.tree.selection_set(str(selected));review.select_measurement();review.win.lift();settle()
            capture_window(review.win).save(OUT/f'实际审查_{letter}.png')
            if letter=='A':
                edit_parameters(review);settle()
                win=next(w for w in review.win.winfo_children() if hasattr(w,'title') and w.title()=='轮廓测量参数')
                win.lift();settle();capture_window(win).save(OUT/'第三轮参数_浅色.png');win.destroy()
                app.theme_manager.set_preferences(theme='dark',reduce_motion=True,high_contrast=True)
                review.win.geometry('1000x680+20+20');settle();capture_window(review.win).save(OUT/'实际审查_深色窄窗口.png')
                app.theme_manager.set_preferences(theme='light')
            review.close();settle()
        (OUT/'界面验证.json').write_text(json.dumps(dict(errors=errors,themes=['light','dark'],narrow=[1000,680],
            high_contrast=True,reduced_motion=True,physical_dpi_test=False),ensure_ascii=False,indent=2),encoding='utf8')
        assert not errors,errors
        print('UI verified',OUT,flush=True)
    finally:app.destroy()


if __name__=='__main__':main()
