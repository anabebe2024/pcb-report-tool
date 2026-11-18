"""Real UI screenshots and bounded/scrolled layout checks on an isolated read-only snapshot."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
import tkinter as tk
from unittest.mock import patch
from build_visual_manual import capture_window
from library_store import APP_VERSION
import pcb_report_app as gui
from slice_ui import SliceReview
from slice_library import get_table


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--store',type=Path,required=True);args=parser.parse_args()
    root=Path(__file__).resolve().parent;out=root/'数据处理工具'/'设计预览'/APP_VERSION;out.mkdir(parents=True,exist_ok=True)
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError,OSError):pass
    scratch=Path(r'E:\AI_TempFile\pcb_ui_acceptance');scratch.mkdir(exist_ok=True)
    checks=[];errors=[]
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        isolated=Path(folder);(isolated/'data').mkdir()
        a=sqlite3.connect((args.store/'data'/'pcb_library.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
        b=sqlite3.connect(isolated/'data'/'pcb_library.sqlite');a.backup(b);a.close();b.close()
        shutil.copytree(args.store/'library',isolated/'library')
        with patch.object(gui,'dataset_path',return_value=isolated/gui.DATASET_NAME):
            app=gui.PcbReportApp();app.report_callback_exception=lambda *exc:errors.append(str(exc));app.geometry('1280x800+0+0');app.update()
            row=next(r for r in app.rows if r.get('sn_code')=='GC202508-2690')
            rid=row['row_id'];table=next(t for t in row['image_stack_tables'] if t['title']=='E')
            app._switch_view('image_stack');app.filters={'sn_code':{row['sn_code']}};app._apply_filters();app.update()
            idx=next(i for i,v in enumerate(app.visual_rows) if (v['children'].get('image_stack') or {}).get('_table',{}).get('table_id')==table['table_id'])
            app.selection={app._cell_key(idx,'image_stack.measured')}
            base=float(app.tk.call('tk','scaling'))
            try:
                for theme in ('light','dark'):
                    app.theme_manager.set_preferences(theme=theme,reduce_motion=True,high_contrast=theme=='dark');app.update()
                    app._toggle_main_filters();app.update()
                    app._xview('moveto',0);app._draw();app.update()
                    capture_window(app).save(out/f'main_{theme}.png')
                    app.geometry('640x640+0+0');app.update();time.sleep(.15);app.update()
                    assert app.winfo_width()<=650
                    toolbar=app.winfo_children()[0]
                    for bar in toolbar.winfo_children()[:1]:
                        for control in bar.winfo_children():
                            assert control.winfo_rootx()+control.winfo_width()<=app.winfo_rootx()+app.winfo_width()
                    capture_window(app).save(out/f'main_narrow_{theme}.png')
                    app.geometry('1280x800+0+0');app.update();time.sleep(.1);app.update()
                    app._toggle_main_filters();app._toggle_preview();app.update()
                    controls=app.image_preview_controls
                    controls['show'](1);app.update();assert controls['choice'].current()==1
                    assert app._linked_visual_indices() and app.canvas.find_withtag('image_link')
                    capture_window(app).save(out/f'preview_{theme}.png')
                    app._toggle_preview()
                    review=SliceReview(app,rid,'image_stack',get_table(app.store,rid,table['table_id']));review.win.geometry('960x640+0+0');app.update();time.sleep(.15);app.update();review.fit();app.update()
                    assert review.original.width*review.zoom>100
                    assert review.canvas.winfo_width()>200 and review.canvas.find_all()
                    review.panes.sashpos(0,0);review.reset_button.invoke();app.update()
                    assert review.canvas.winfo_width()>200
                    assert abs(review.panes.sashpos(0)/review.panes.winfo_width()-.57)<.02
                    capture_window(review.win).save(out/f'review_{theme}.png')
                    overview=review.open_overview();overview.win.geometry('1000x640+0+0');app.update()
                    assert overview.photos and overview.tiles
                    choice=next((key for key,row in overview.rows.items() if row.get('category')=='dielectric' and row.get('observations')),next(iter(overview.rows)))
                    overview.tree.selection_set(choice);overview.select_row();app.update()
                    assert overview.selected==choice
                    capture_window(overview.win).save(out/f'group_overview_{theme}.png')
                    overview.close()
                    for scale in (1,1.5,2):
                        app.tk.call('tk','scaling',base*scale);app.update()
                        review.navigate(1 if review.choice.current()==0 else -1);app.update()
                        assert review.details_scroll.ybar.winfo_ismapped()
                        assert review.header_scroll.xbar.winfo_ismapped()
                        assert review.tree.winfo_width()>0 and review.canvas.winfo_height()>0 and review.canvas.winfo_width()>150
                        checks.append({'theme':theme,'equivalent_scale':scale,'review_client':[review.win.winfo_width(),review.win.winfo_height()],
                            'right_scroll':review.details_scroll.viewport.yview(),'tree_horizontal_scroll':bool(review.tree.cget('xscrollcommand'))})
                    app.tk.call('tk','scaling',base);review.close();app.update()
                    app._open_statistics_window();app.update()
                    win=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='厚度统计')
                    win.geometry('1000x700+0+0');app.update();win.run_statistics();app.update()
                    assert win.statistics_snapshot['filters']['kind']=='image_stack'
                    assert len(win.statistics_snapshot['filters']['group_ids'])==1
                    capture_window(win).save(out/f'statistics_{theme}.png')
                    win.tk.eval(win.protocol('WM_DELETE_WINDOW'));app.update()
                assert not errors,errors
            finally:app.destroy()
    result={'version':APP_VERSION,'checks':checks,'callback_errors':errors,
        'limit':'Windows本机实际窗口；缩放为等效Tk测试，未作为实体显示器DPI验证。'}
    (out/'layout_verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
