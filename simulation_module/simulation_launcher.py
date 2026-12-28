"""Independent frontend-review launcher. Does not import or open the PCB application."""
import argparse
import json
from pathlib import Path
import webbrowser
from simulation_frontend import render_preview,sample_task
from simulation_io import load_task
from simulation_materials import load_local_materials


def prepare_page(output, task_file=None, material_root=None):
    output=Path(output).resolve()
    if output.drive.upper() not in ('D:','E:'):raise ValueError('仿真模块审核页请保存到D盘或E盘')
    task=load_task(json.loads(Path(task_file).read_text(encoding='utf-8-sig'))) if task_file else sample_task()
    output.mkdir(parents=True,exist_ok=True)
    catalog=load_local_materials(material_root)
    page=output/'index.html';page.write_text(render_preview(task,catalog),encoding='utf8')
    return page


def main(argv=None):
    parser=argparse.ArgumentParser(description='仿真模块 · 独立界面审核启动器')
    parser.add_argument('--task',type=Path,help='可选：v1或v2任务JSON，只读复制为v2审核草稿')
    parser.add_argument('--output',type=Path,default=Path('E:/AI_TempFile/simulation_module'))
    parser.add_argument('--no-open',action='store_true',help='仅生成离线审核页')
    parser.add_argument('--material-root',type=Path,help='可选：本机含AMAT文件的材料库目录；默认只读发现本地AEDT')
    parser.add_argument('--native-python',type=Path,help='环境预检使用的D/E盘独立python.exe；不加载ANSYS SDK')
    parser.add_argument('--native-cache',type=Path,help='可选：经核验的SIwave转换缓存清单；只开放绑定设计的DCIR流程测试')
    parser.add_argument('--serve',action='store_true',help='独立本机服务：真实ODB++源清单读取，不执行原生转换或写入')
    parser.add_argument('--design',type=Path,help='本机服务的初始ODB++路径；仍需用户点击读取')
    parser.add_argument('--encoding',choices=['auto','utf-8-sig','gb18030'],default='auto',help='严格检测UTF-8/GB18030；也可明确指定')
    args=parser.parse_args(argv)
    if args.serve:
        from simulation_model import new_task
        from simulation_parameters import upgrade_task
        from simulation_server import ReviewServer
        task=load_task(json.loads(args.task.read_text('utf-8-sig'))) if args.task else upgrade_task(new_task())
        if args.design:task['design_input']=dict(path=str(args.design),encoding=args.encoding,step='')
        server=ReviewServer(args.output,task,load_local_materials(args.material_root),native_python=args.native_python,native_cache=args.native_cache)
        from simulation_io import atomic_json
        atomic_json(Path(args.output)/'endpoint.json',dict(origin=server.origin,pid=__import__('os').getpid()))
        print(server.origin+'/',flush=True)
        try:
            if not args.no_open and not webbrowser.open(server.origin+'/'):raise RuntimeError('浏览器未打开，请手动打开本机服务地址')
            server.serve_forever(poll_interval=.1)
        except KeyboardInterrupt:pass
        finally:server.close()
        return 0
    page=prepare_page(args.output,args.task,args.material_root)
    if not args.no_open and not webbrowser.open(page.as_uri()):raise RuntimeError('浏览器未打开，请直接打开 '+str(page))
    print(page)
    return 0


if __name__=='__main__':raise SystemExit(main())
