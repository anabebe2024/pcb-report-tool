"""Time real preview interactions on a private database/library snapshot."""
import argparse
import json
from pathlib import Path
import shutil
import sqlite3
import statistics
import tempfile
import time
from unittest.mock import patch
import pcb_report_app as gui
from slice_ui import SliceReview


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--store',type=Path,required=True);parser.add_argument('--tag',required=True);args=parser.parse_args()
    scratch=Path(r'E:\AI_TempFile\pcb_preview_benchmark');scratch.mkdir(parents=True,exist_ok=True)
    output=Path(__file__).parent/'数据处理工具'/'性能验证';output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        folder=Path(tmp);(folder/'data').mkdir()
        source=sqlite3.connect((args.store/'data/pcb_library.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
        target=sqlite3.connect(folder/'data/pcb_library.sqlite');source.backup(target);source.close();target.close()
        shutil.copytree(args.store/'library',folder/'library')
        with patch.object(gui,'dataset_path',return_value=folder/gui.DATASET_NAME):
            app=gui.PcbReportApp();app.geometry('1280x800');app.update()
            try:
                app._switch_view('image_stack');app.update()
                indices=[i for i,r in enumerate(app.visual_rows) if (r['children'].get('image_stack') or {}).get('_table',{}).get('title')=='E']
                timings={}
                def measure(name,operation,n=4):
                    times=[]
                    for i in range(n):
                        start=time.perf_counter();operation(i);app.update();times.append((time.perf_counter()-start)*1000)
                    timings[name]={'milliseconds':times,'median_ms':statistics.median(times),'max_ms':max(times)}
                app.selection={app._cell_key(indices[0],'image_stack.measured')};app._toggle_preview();app.update()
                def select(i):
                    app.selection={app._cell_key(indices[i%len(indices)],'image_stack.measured')};app._update_preview();app.update()
                measure('select_preview_row',select)
                controls=app.image_preview_controls
                measure('switch_preview_image',lambda i:controls['show'](1 if controls['choice'].current()==0 else -1),8)
                rid,kind,item=app._selected_slice()
                from slice_library import get_table
                table=app._image_table(rid,item['_table']['table_id']) if hasattr(app,'_image_table') else get_table(app.store,rid,item['_table']['table_id'])
                review=SliceReview(app,rid,kind,table);app.update();time.sleep(.1);app.update();review.fit();app.update()
                measure('review_overlay_repaint',lambda i:review.paint(),8)
                measure('review_switch_image',lambda i:review.navigate(1 if review.choice.current()==0 else -1),8)
                review.close()
            finally:app.destroy()
    result={'tag':args.tag,'version':gui.measurement_ui.G.APP_VERSION if hasattr(gui.measurement_ui.G,'APP_VERSION') else args.tag,
            'timings':timings,'limit':'同机真实Tk窗口，包含事件处理；不是跨设备性能保证。'}
    (output/(args.tag+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
