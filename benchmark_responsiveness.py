"""Measure real Tk workflows on an explicitly isolated library, never the working store."""
import argparse
import json
from pathlib import Path
import time
from unittest.mock import patch
import pcb_report_app as gui
from slice_ui import SliceReview


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--store',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--reprocess',action='store_true');parser.add_argument('--unlock',action='store_true');args=parser.parse_args()
    assert args.store.resolve().is_relative_to(Path(r'E:\AI_TempFile').resolve())
    result={};start=time.perf_counter()
    with patch.object(gui,'dataset_path',return_value=args.store/gui.DATASET_NAME):
        app=gui.PcbReportApp();app.update();result['startup_s']=time.perf_counter()-start
        try:
            app._switch_view('image_stack');app.update()
            parent=next(r for r in app.rows if r.get('image_stack_tables'))
            table=parent['image_stack_tables'][0]
            start=time.perf_counter();review=SliceReview(app,parent['row_id'],'image_stack',table);app.update()
            result['review_open_s']=time.perf_counter()-start
            start=time.perf_counter()
            with patch('slice_ui.simpledialog.askfloat',return_value=25.):review.force_value()
            app.update();result['edit_lock_s']=time.perf_counter()-start
            assert any(c.get('locked') and str(c.get('value')) in ('25','25.0') for c in app.overrides['cells'].values())
            item_id=review.row_for_item()['item_id']
            cell=f"{parent['row_id']}|image_stack|{item_id}|image_stack.measured"
            if args.unlock:review.force_value(unlock=True)
            if args.reprocess:
                gaps=[];last=[time.perf_counter()];running=[True]
                def beat():
                    if not running[0]:return
                    now=time.perf_counter();gaps.append(now-last[0]);last[0]=now;app.after(20,beat)
                beat();start=time.perf_counter();cpu=time.process_time();review.reprocess()
                while getattr(app,'_busy',False):
                    app.update();time.sleep(.005)
                    if time.perf_counter()-start>180:raise TimeoutError('reprocess')
                app.update();running[0]=False
                result.update(reprocess_s=time.perf_counter()-start,process_cpu_s=time.process_time()-cpu,max_ui_gap_s=max(gaps,default=0),heartbeats=len(gaps))
                fresh=app._image_table(parent['row_id'],table['table_id'])
                item=next(r for r in fresh['rows'] if r['item_id']==item_id)
                result['refreshed_value']=item['values']['measured']['value']
                result['unlocked_refresh']=args.unlock
                if args.unlock:
                    assert cell not in app.overrides['cells']
                    assert float(result['refreshed_value'])!=25.
                else:assert app.overrides['cells'][cell]['locked']
            else:review.close()
            result['reports']=len(app.rows)
        finally:app.destroy()
    args.output.write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result),flush=True)


if __name__=='__main__':main()
