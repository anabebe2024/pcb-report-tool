"""Run the complete regression suite with local-only platform discovery."""
import faulthandler,json,time,unittest
from unittest.mock import patch
from prepare_concurrency_validation import OUT


if __name__=='__main__':
    OUT.mkdir(parents=True,exist_ok=True);start=time.perf_counter()
    with (OUT/'最终回归.txt').open('w',encoding='utf8',buffering=1) as stream:
        faulthandler.dump_traceback_later(150,file=stream,repeat=True)
        with patch('platform._wmi_query',side_effect=OSError('offline fallback')),patch('tkinter.messagebox.showinfo',return_value='ok'):
            result=unittest.TextTestRunner(stream=stream,verbosity=2).run(unittest.defaultTestLoader.discover('.'))
        faulthandler.cancel_dump_traceback_later()
    summary=dict(tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),seconds=time.perf_counter()-start)
    (OUT/'最终回归.json').write_text(json.dumps(summary,indent=2),encoding='utf8');print(summary,flush=True)
    raise SystemExit(not result.wasSuccessful())
