"""Capture the real unresolved-parent chooser without making a routing decision."""
import time
from unittest.mock import patch
import pcb_report_app as gui
from build_visual_manual import capture_window
from validate_material_faces_review import OUT,STORE

def main():
    with patch.object(gui,'dataset_path',return_value=STORE/gui.DATASET_NAME):app=gui.PcbReportApp()
    try:
        app.geometry('1440x900+10+10');app.deiconify();app.update()
        candidates=app.store.parent_candidates('GC202506-2611')
        win=app._choose_import_parent_dialog(dict(sn='GC202506-2611',group_name='A / LS',
            source_names=['GC202506-2611-SAD197EO_BD_LHB-BIB-V1-WZJ-LS-L4-A1.jpg']),candidates,lambda value:None)
        deadline=time.perf_counter()+.4
        while time.perf_counter()<deadline:app.update();time.sleep(.01)
        capture_window(win).save(OUT/'待选择父组_最终实际界面.png');win.destroy()
        invalid=OUT/'失败截图记录';invalid.mkdir(exist_ok=True)
        for p in OUT.glob('待选择父组_[1-4].png'):
            if p.stat().st_size<100:p.replace(invalid/p.name)
    finally:app.destroy()

if __name__=='__main__':main()
