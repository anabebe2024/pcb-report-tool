"""Open only the explicitly isolated development review library."""
from pathlib import Path
import pcb_report_app as gui


if __name__=='__main__':
    root=Path(__file__).parent/'数据处理工具/样本评估/20261109_轮廓过滤与标注直读/交付审核/审核库'
    if not (root/'data/pcb_library.sqlite').is_file():raise FileNotFoundError('隔离审核库尚未生成')
    gui.dataset_path=lambda:root/gui.DATASET_NAME
    app=gui.PcbReportApp();app.title(gui.APP_TITLE+' · 开发审核（隔离库）')
    app._switch_view('image_stack');app.mainloop()
