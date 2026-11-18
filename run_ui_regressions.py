"""Log each test's start directly to disk so slow tests can be identified."""
import faulthandler,time,unittest
from unittest.mock import patch
from pathlib import Path

if __name__=='__main__':
    path=Path('数据处理工具/设计预览/20261108_工程测量工作台/完整回归追踪.txt')
    with path.open('w',encoding='utf-8',buffering=1) as log:
        class TimedResult(unittest.TextTestResult):
            def startTest(self,test):
                self.started=time.monotonic()
                self.stream.write('\nSTART '+test.id()+'\n');self.stream.flush()
                super().startTest(test)
            def stopTest(self,test):
                self.stream.write(f'\nELAPSED {time.monotonic()-self.started:.3f}s\n');self.stream.flush()
                super().stopTest(test)
        faulthandler.dump_traceback_later(90,repeat=True,file=log)
        # NumPy testing imports platform.machine(); avoid a stalled WMI service,
        # using Python's existing local Windows fallback instead.
        with patch('platform._wmi_query',side_effect=OSError('测试进程禁用WMI，使用本地系统信息回退')),patch('tkinter.messagebox.showinfo',return_value='ok'):
            result=unittest.TextTestRunner(stream=log,verbosity=2,resultclass=TimedResult).run(unittest.defaultTestLoader.discover('.'))
        faulthandler.cancel_dump_traceback_later()
        print('tests',result.testsRun,'success',result.wasSuccessful(),flush=True)
        raise SystemExit(not result.wasSuccessful())
