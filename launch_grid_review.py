"""Open only the isolated review library; never select the daily business database."""
import os
from pathlib import Path
from unittest.mock import patch

os.environ['TEMP']=os.environ['TMP']=r'E:\AI_TempFile'
import pcb_report_app as gui
from validate_grid_sequence import OUT

def application(root=None):
    root=Path(root or OUT/'审核库_最终')
    if not (root/'data/pcb_library.sqlite').is_file():raise FileNotFoundError('隔离审核库尚未生成')
    with patch.object(gui,'dataset_path',return_value=root/gui.DATASET_NAME):app=gui.PcbReportApp()
    app.title('PCB开发审核 · 表格编辑与标注层序 · 非发布版')
    app._switch_view('image_stack')
    return app

if __name__=='__main__':application().mainloop()
