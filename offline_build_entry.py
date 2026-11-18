"""Use Python's local Windows information fallback during offline packaging."""
import platform
import runpy


def local_windows_fallback(*args):
    raise OSError('离线构建不等待WMI服务，使用Python本地Windows信息回退')


def prepare_isolated_child():
    import platform
    def fallback(*args):
        raise OSError('构建子进程使用本地Windows信息回退')
    platform._wmi_query=fallback


if __name__=='__main__':
    platform._wmi_query=local_windows_fallback
    from PyInstaller import isolated
    enter=isolated.Python.__enter__
    def enter_local(self):
        child=enter(self)
        if not self._already_isolated:self.call(prepare_isolated_child)
        return child
    isolated.Python.__enter__=enter_local
    runpy.run_module('PyInstaller',run_name='__main__')
