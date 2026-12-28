"""Independent output-selection review; no solver, project writes or service integration."""
import json
import copy
from simulation_frontend import embedded_json
from simulation_postprocess_review_ui import CSS, BODY, SCRIPT
from simulation_postprocess import CATALOG, UNITS, default_config


def render_review(context,live=None,config=None):
    config=copy.deepcopy(config) if config else default_config()
    if not config['power_tree']['nodes']:config['power_tree']['nodes']=[dict(id=n['id'],current_limit='',voltage_mode='none',voltage_limit='') for n in context.get('power_tree_nodes',[])]
    data=dict(context=context,catalog=CATALOG,units=UNITS,config=config,live=live)
    body=BODY;script=SCRIPT
    if live:
        from simulation_postprocess_ui import decorate
        body,script=decorate(body,script,context)
    return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'self\'; script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; img-src \'self\' data:; base-uri \'none\'; form-action \'none\'"><title>后处理数据输出</title><style>'+CSS+'</style>'+body+'<script type="application/json" id="review-data">'+embedded_json(data)+'</script><script>'+script+'</script></html>'


def serve_review(root,context):
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    from pathlib import Path
    from simulation_io import atomic_json
    from simulation_postprocess import export_plan, validate_config
    root=Path(root).resolve()
    if root.drive.upper() not in ('D:','E:'):raise ValueError('审核文件应位于D/E盘')
    root.mkdir(parents=True,exist_ok=True)
    page=render_review(context).encode('utf8');(root/'index.html').write_bytes(page)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,status,data,content_type='application/json; charset=utf-8'):
            body=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode('utf8')
            self.send_response(status);self.send_header('Content-Type',content_type);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(body)
        def do_GET(self):
            if self.headers.get('Host')!=self.server.server_name+':'+str(self.server.server_port):return self.reply(403,dict(error='仅允许本机审核地址'))
            if self.path=='/':return self.reply(200,page,'text/html; charset=utf-8')
            self.reply(404,dict(error='审核资源不存在'))
        def do_POST(self):
            origin='http://127.0.0.1:'+str(self.server.server_port)
            if self.headers.get('Origin')!=origin or self.headers.get('Host')!=origin[7:]:return self.reply(403,dict(error='请求来源无效'))
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=1024*1024:raise ValueError('配置文件过大或为空')
                if self.headers.get('Content-Type')!='application/json':raise ValueError('仅接受JSON')
                data=validate_config(json.loads(self.rfile.read(length)));jobs=export_plan(data,context)
                if self.path=='/review/normalize':return self.reply(200,dict(config=data))
                if self.path=='/review/plan':return self.reply(200,dict(jobs=jobs))
                if self.path=='/review/save':
                    path=root/'output-selection.json';atomic_json(path,data)
                    return self.reply(200,dict(path=str(path)))
                self.reply(404,dict(error='审核操作不存在'))
            except (ValueError,KeyError,TypeError,OSError) as exc:self.reply(400,dict(error=str(exc)))
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    # HTTPServer resolves this to localhost; only the numeric loopback URL is exposed.
    server.server_name='127.0.0.1'
    print('http://127.0.0.1:'+str(server.server_port)+'/',flush=True)
    try:server.serve_forever()
    finally:server.server_close()


if __name__=='__main__':
    import argparse
    from pathlib import Path
    parser=argparse.ArgumentParser();parser.add_argument('--context',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();serve_review(args.output,json.loads(args.context.read_text('utf8')))
