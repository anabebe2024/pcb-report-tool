"""Measure UI heartbeat and metrology on a private store, with real Tk events."""
import argparse,cProfile,json,threading,time
from pathlib import Path
from unittest.mock import patch
from prepare_concurrency_validation import OUT,STAGE


def main():
    parser=argparse.ArgumentParser();parser.add_argument('label');parser.add_argument('--compute',choices=['thread','process']);parser.add_argument('--profile',default='auto');args=parser.parse_args()
    import pcb_report_app as gui
    with patch.object(gui,'dataset_path',return_value=STAGE/gui.DATASET_NAME),patch('platform._wmi_query',side_effect=OSError('offline')):
        started=time.perf_counter();app=gui.PcbReportApp();app.geometry('1280x800');app.update()
    errors=[];app.report_callback_exception=lambda *e:errors.append(str(e))
    result=dict(startup_s=time.perf_counter()-started,operations={});gaps=[];running=True;last=time.perf_counter()
    def beat():
        nonlocal last
        if not running:return
        now=time.perf_counter();gaps.append(now-last);last=now;app.after(10,beat)
    def pump(seconds):
        end=time.perf_counter()+seconds
        while time.perf_counter()<end:app.update();time.sleep(.002)
    def measure(name,action):
        gaps.clear();start=time.perf_counter();action();pump(.15)
        result['operations'][name]=dict(seconds=time.perf_counter()-start,max_gap_ms=max(gaps,default=0)*1000)
    beat()
    try:
        app._switch_view('image_stack');app.update()
        parent=next(r for r in app.rows if r.get('image_stack_tables'));table=parent['image_stack_tables'][0]
        from slice_ui import SliceReview
        review=None
        def open_review():
            nonlocal review
            profile=cProfile.Profile();profile.enable()
            review=SliceReview(app,parent['row_id'],'image_stack',table)
            profile.disable();profile.dump_stats(str(OUT/(args.label+'_review.prof')))
        measure('review_open',open_review)
        measure('next_image',lambda:review.navigate(1))
        measure('zoom',lambda:[review.resize(1.08) for _ in range(6)])
        pump(.3);review.close()
        if args.compute:
            paths=sorted(STAGE.glob('library/**/originals/GC202508-2690*-LS-L10-A*.jpg'))
            assert len(paths)==4,len(paths)
            values=[];failures=[];metrics={}
            def work():
                try:
                    if args.compute=='thread':
                        from slice_vision import process_group
                        data=process_group(paths)
                    else:
                        from image_compute import compute
                        data=compute('group',paths,profile=args.profile,metrics=metrics)
                    values.append(data)
                except Exception as exc:failures.append(repr(exc))
            gaps.clear();last=time.perf_counter();start=last;cpu=time.process_time()
            task=threading.Thread(target=work);task.start()
            while task.is_alive():pump(.02)
            task.join();assert not failures,failures
            data=values[0]
            import hashlib
            # JSON includes all evidence; compare actual outputs, not OCR against itself.
            encoded=json.dumps(data,sort_keys=True,ensure_ascii=False).encode()
            result['compute']=dict(mode=args.compute,profile=args.profile,worker=metrics,seconds=time.perf_counter()-start,parent_cpu_s=time.process_time()-cpu,
                max_gap_ms=max(gaps,default=0)*1000,p95_gap_ms=sorted(gaps)[int(len(gaps)*.95)]*1000,heartbeats=len(gaps),sha256=hashlib.sha256(encoded).hexdigest())
        assert not errors,errors
        result['callbacks']=errors
    finally:
        running=False;app.destroy()
    OUT.mkdir(parents=True,exist_ok=True);(OUT/(args.label+'.json')).write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result),flush=True)


if __name__=='__main__':main()
