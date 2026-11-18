"""Render both desktop themes using an isolated copy of the actual library."""
import ctypes
import json
from pathlib import Path
import shutil
import statistics
import tempfile
import time
import tkinter as tk
from unittest.mock import patch

from PIL import ImageGrab
import pcb_report_app as gui


def main():
    try:ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError,OSError):pass
    root=Path(__file__).resolve().parent;output=root/'数据处理工具'/'设计预览';output.mkdir(exist_ok=True)
    scratch=Path(r'E:\AI_TempFile\pcb_theme_previews');scratch.mkdir(parents=True,exist_ok=True)
    report={'hardware_note':'Local Windows screen capture. Scaling tests are equivalent Tk scaling, not OS DPI changes.'}
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        isolated=Path(folder)
        for name in ('data','library'):shutil.copytree(root/'数据处理工具'/name,isolated/name)
        with patch.object(gui,'dataset_path',return_value=isolated/gui.DATASET_NAME):
            app=gui.PcbReportApp();app.geometry('1740x900+10+10');app.update()
            def capture(window,name):
                window.deiconify();window.lift();window.focus_force();window.update();time.sleep(.15);window.update()
                box=(window.winfo_rootx(),window.winfo_rooty(),window.winfo_rootx()+window.winfo_width(),window.winfo_rooty()+window.winfo_height())
                ImageGrab.grab(bbox=box,all_screens=True).save(output/name)
            try:
                for mode in ('light','dark'):
                    app.theme_manager.set_preferences(theme=mode)
                    capture(app,mode+'_main.png')
                    app._open_statistics_window();app.update()
                    win=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='厚度统计')
                    win.geometry('1480x860+10+10');capture(win,mode+'_statistics.png')
                    win.destroy()
                def timings():
                    values=[]
                    for _ in range(18):
                        start=time.perf_counter();app._draw();app.update_idletasks();values.append((time.perf_counter()-start)*1000)
                    return statistics.median(values[3:])
                themed=timings()
                # Isolate theme foreground cost against the preceding constant-foreground grid path.
                with patch.object(gui,'foreground_for',side_effect=lambda bg,preferred:preferred):baseline=timings()
                report.update(draw_median_ms=round(themed,3),constant_foreground_reference_ms=round(baseline,3),
                              reference_scope='Same build, same data and drawing path; constant foreground approximates old color handling, not a v13.3 executable benchmark.',
                              redraw_regression_passed=themed<=max(baseline*1.5,baseline+3))
                report['equivalent_scaling']=[]
                for factor in (1,1.5,2):
                    app.tk.call('tk','scaling',4/3*factor);app._set_zoom(factor);app.update()
                    assert app._row_h()>abs(app._font()[1])+3
                    report['equivalent_scaling'].append({'factor':factor,'row_height':app._row_h(),'font_px':abs(app._font()[1])})
                app.theme_manager.set_preferences(high_contrast=True,reduce_motion=True)
                app._set_zoom(1);app.geometry('1000x750');app.update()
                capture(app,'dark_high_contrast_narrow.png')
                report['screenshots']=5
            finally:app.destroy()
    (output/'主题验收记录.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
