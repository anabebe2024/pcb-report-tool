"""Single frozen executable for the loopback UI and explicit child roles."""
import json
import os
from pathlib import Path
import sys


def main(argv=None):
    args=list(sys.argv[1:] if argv is None else argv)
    from simulation_runtime import app_root,settings
    root=app_root();os.environ.setdefault('SIMULATION_SETTINGS',str(root/'settings.json'))
    config=settings();work=Path(config.get('work_directory',root/'work')).resolve()
    if work.drive.upper() not in ('D:','E:'):raise ValueError('工作目录须位于D/E盘')
    (work/'temp').mkdir(parents=True,exist_ok=True)
    os.environ.update(TEMP=str(work/'temp'),TMP=str(work/'temp'),PYTHONDONTWRITEBYTECODE='1')
    if args and args[0] in ('--worker','--picker'):
        role=args.pop(0)[2:];sys.argv=[role,*args]
        if role=='worker':
            from simulation_worker import main as run
        else:
            from simulation_picker import main as run
        return run() or 0
    if args and args[0]=='--network-check':
        from simulation_runtime import network_check
        Path(args[2]).write_text(json.dumps(network_check(int(args[1])),ensure_ascii=False),'utf8');return 0
    if args and args[0]=='--self-test':
        import PIL,docx,openpyxl
        from simulation_environment import machine_info,installations
        value=dict(ok=True,application=str(root),frozen=bool(getattr(sys,'frozen',False)),machine=machine_info(),installations=installations(),dependencies=dict(Pillow=PIL.__version__,python_docx=docx.__version__,openpyxl=openpyxl.__version__))
        Path(args[1]).write_text(json.dumps(value,ensure_ascii=False,indent=2),'utf8');return 0
    if args and args[0]=='--setup-inspect':
        from simulation_setup import inspect
        Path(args[2]).write_text(json.dumps(inspect(args[1]),ensure_ascii=False,indent=2),'utf8');return 0
    if (args and args[0]=='--configure') or (not args and Path(sys.executable).stem=='环境配置器'):
        from simulation_setup import main as run
        return run(root)
    from simulation_launcher import main as launch
    native=['--serve','--output',str(work/'service')]
    return launch(native+args)


if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception:
        import traceback
        from simulation_runtime import app_root
        error=traceback.format_exc();(app_root()/'startup-error.txt').write_text(error,'utf8')
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,error,'仿真模块启动失败',16)
        raise SystemExit(1)
