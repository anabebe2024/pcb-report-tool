"""Real statistics/sidebar screenshots in the existing isolated UI store."""
import json,time
from unittest.mock import patch
from pathlib import Path
from tkinter import Toplevel
import pcb_report_app as gui
from build_visual_manual import capture_window
from ui_design_system import clamp_window

OUT=Path(__file__).parent/'数据处理工具/设计预览/20261108_工程测量工作台'
STORE=Path('E:/AI_TempFile/pcb_v1581_portable_perf')

if __name__=='__main__':
    with patch.object(gui,'dataset_path',return_value=STORE/gui.DATASET_NAME):app=gui.PcbReportApp()
    errors=[];app.report_callback_exception=lambda typ,exc,tb:errors.append(str(exc))
    def settle():
        end=time.perf_counter()+1
        while time.perf_counter()<end:app.update();time.sleep(.01)
    try:
        app.deiconify();app.theme_manager.set_preferences(theme='light');clamp_window(app,1500,850)
        app._switch_view('image_stack');app.filters.clear();app.filters['sn_code']={'GC202609-3093'};app._apply_filters()
        app.selection={app._cell_key(0,'image_stack.measured')};app._open_statistics_window();settle()
        win=next(w for w in app.winfo_children() if isinstance(w,Toplevel) and w.title()=='厚度统计')
        win.run_statistics();settle();capture_window(win).save(OUT/'厚度统计_条件侧栏.png')
        app.theme_manager.set_preferences(theme='dark',high_contrast=True,reduce_motion=True)
        win.geometry('1000x680+10+10');settle();capture_window(win).save(OUT/'厚度统计_深色窄窗口.png')
        win.close_statistics();app.theme_manager.set_preferences(theme='light');app._open_color_settings();settle()
        settings=next(w for w in app.winfo_children() if isinstance(w,Toplevel) and 'ui_variables' in w.__dict__)
        capture_window(settings).save(OUT/'外观设置_实际弹窗.png');settings.event_generate('<Escape>');settle()
        app._open_project_resources();settle()
        resources=next((w for w in app.winfo_children() if isinstance(w,Toplevel) and w.title().startswith('项目资料')),None)
        if resources:
            capture_window(resources).save(OUT/'项目资料_实际弹窗.png');resources.destroy()
        assert not errors,errors
        (OUT/'统计与设置检查.json').write_text(json.dumps(dict(errors=errors,narrow=[1000,680],themes=['light','dark']),ensure_ascii=False,indent=2),encoding='utf-8')
        print('UI CHECK OK',flush=True)
    finally:app.destroy()
