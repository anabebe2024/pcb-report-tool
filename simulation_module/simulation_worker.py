"""Explicit subprocess protocol for optional solver-library probing and import."""
import argparse
import json
import traceback
from pathlib import Path
from simulation_adapter import capabilities,read_inventory,native_error
from simulation_io import atomic_json


def record_progress(root,value):
    path=root/'progress.json'
    if 'native_directory' not in value and path.is_file():
        try:previous=json.loads(path.read_text('utf8'))
        except (OSError,ValueError):previous={}
        if previous.get('native_directory'):value=dict(value,native_directory=previous['native_directory'])
    atomic_json(path,value)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('request');parser.add_argument('response');args=parser.parse_args()
    request={}
    try:
        request=json.loads(Path(args.request).read_text(encoding='utf8'))
        if not isinstance(request,dict):
            request={};raise ValueError('工作进程请求须为JSON对象')
        if request['action']=='probe':value=capabilities(request.get('backend','ansys'))
        elif request['action']=='environment_metadata':
            from simulation_environment import probe_metadata
            value=probe_metadata()
        elif request['action']=='inventory':value=read_inventory(request,Path(args.response).parent/'converted')
        elif request['action']=='source_inventory':
            from simulation_odb import read_source_inventory
            progress=lambda value:record_progress(Path(args.response).parent,value)
            value=read_source_inventory(request,Path(args.response).parent/'source',progress)
        elif request['action']=='postprocess_export':
            from simulation_postprocess_run import execute
            root=Path(args.response).parent
            value=execute(request['run'],request['config'],request['directory'],root,
                          lambda v:record_progress(root,v),lambda:(root/'cancel.requested').exists(),request.get('previous'))
        elif request['action'] in ('dcir_preview','dcir_run'):
            from simulation_native import prepare,execute,preflight
            root=Path(args.response).parent
            progress=lambda value:record_progress(root,value)
            progress(dict(phase='检查执行参数；尚未启动SIwave'))
            request['task'],_=preflight(request['task'])
            if request.get('cache'):
                from simulation_odb import SOURCE_BINDING_VERSION
                previous=json.loads(Path(request['cache']).read_text('utf8'))
                if previous.get('generic_conversion') and previous.get('source_binding_version') != SOURCE_BINDING_VERSION:
                    progress(dict(phase='旧转换缓存需更新引脚关联，保留旧工程并重新转换'))
                    request['cache']=None
            if not request.get('cache'):
                from simulation_conversion import convert
                task=request['task'];converted=convert(task['design']['path'],task['design'].get('step',''),task.get('design_input',{}).get('encoding','utf-8-sig'),root,progress,lambda:(root/'cancel.requested').exists(),target_version=task['project']['version'])
                request['cache']=converted['cache']
            progress(dict(phase='转换已完成，检查执行参数；尚未写入或求解'))
            value=prepare(request['task'],request['cache']) if request['action']=='dcir_preview' else execute(
                request['task'],request['cache'],root,progress,lambda:(root/'cancel.requested').exists())
            value['conversion_cache']=request['cache']
        else:raise ValueError('不支持的适配器操作')
        result=dict(ok=True,result=value);code=0
    except Exception as exc:
        error_code,message=('ODB_SOURCE_ERROR',str(exc)) if request.get('action')=='source_inventory' else ('DCIR_NATIVE_ERROR',str(exc)) if request.get('action') in ('dcir_run','dcir_preview') else native_error(exc)
        root=Path(args.response).parent
        trace=root/'exception.log'
        trace.write_text(traceback.format_exc(),encoding='utf8')
        progress_file=root/'progress.json'
        try:progress_value=json.loads(progress_file.read_text('utf8'))
        except (OSError,ValueError):progress_value={}
        stage=progress_value.get('phase','工作进程初始化')
        result=dict(ok=False,error=message,error_code=error_code,error_detail=str(exc),error_type=type(exc).__name__,
                    phase=stage,native_directory=progress_value.get('native_directory',''),action=request.get('action'),diagnostic_files=[str(Path(args.response)),str(trace)])
        code=1
    atomic_json(args.response,result)
    return code


if __name__=='__main__':raise SystemExit(main())
