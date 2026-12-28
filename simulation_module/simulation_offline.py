"""Portable offline-test entrypoint; paths are resolved relative to its bundle."""
import argparse
import json
import os
from pathlib import Path

from simulation_io import load_task
from simulation_launcher import main as launch


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--bundle',type=Path,required=True);parser.add_argument('--no-open',action='store_true');args=parser.parse_args()
    root=args.bundle.resolve()
    if root.drive.upper() not in ('D:','E:'):raise ValueError('请先将整个离线测试目录放在D盘或E盘')
    work=root/'work';(work/'temp').mkdir(parents=True,exist_ok=True)
    os.environ.update(TEMP=str(work/'temp'),TMP=str(work/'temp'),PYTHONDONTWRITEBYTECODE='1')
    task=load_task(json.loads((root/'case/task.json').read_text(encoding='utf8')))
    saved=work/'service/tasks'/(task['task_id']+'.json')
    if saved.exists():task=load_task(json.loads(saved.read_text(encoding='utf8')))
    # Move the bundle without making the case's absolute paths a second identity.
    task['design']['path']=str(root/'case/input.zip')
    task.setdefault('design_input',{})['path']=task['design']['path']
    task['execution']['directory']=str(work/'runs')
    prepared=work/'startup-task.json';prepared.write_text(json.dumps(task,ensure_ascii=False,indent=2),encoding='utf8')
    import sys
    argv=['--serve','--output',str(work/'service'),'--task',str(prepared),'--native-python',sys.executable,'--native-cache',str(root/'case/cache.json')]
    if args.no_open:argv.append('--no-open')
    return launch(argv)


if __name__=='__main__':raise SystemExit(main())
