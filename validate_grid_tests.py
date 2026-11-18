"""Run the regression gate without writing results into the business library."""
import faulthandler,json,time,unittest
from unittest.mock import patch
from validate_grid_sequence import OUT

if __name__=='__main__':
    OUT.mkdir(parents=True,exist_ok=True);start=time.perf_counter()
    with (OUT/'最终回归.txt').open('w',encoding='utf8',buffering=1) as stream:
        faulthandler.dump_traceback_later(150,file=stream)
        with patch('platform._wmi_query',side_effect=OSError('local test fallback')),patch('tkinter.messagebox.showinfo',return_value='ok'):
            result=unittest.TextTestRunner(stream=stream,verbosity=2).run(unittest.defaultTestLoader.discover('.'))
        faulthandler.cancel_dump_traceback_later()
    (OUT/'最终回归.json').write_text(json.dumps(dict(tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),seconds=time.perf_counter()-start),indent=2),encoding='utf8')
    raise SystemExit(not result.wasSuccessful())
