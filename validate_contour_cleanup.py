"""Import two affected projects into a new isolated library and emit review evidence."""
import hashlib,html,json,sqlite3,time
from pathlib import Path
from evaluate_contour_cleanup import ROOT,OUT,STORE


def main():
    import sys
    global OUT
    if len(sys.argv)>1:OUT=OUT/sys.argv[1]
    from library_store import LibraryStore
    from slice_library import import_images
    from PIL import Image,ImageDraw
    OUT.mkdir(parents=True,exist_ok=True)
    working=ROOT/'数据处理工具/data/pcb_library.sqlite'
    def sha(path):
        with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
    before=sha(working);paths=[];old={}
    conn=sqlite3.connect((STORE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True)
    for (raw,) in conn.execute("select data from image_group_view_cache where json_extract(data,'$.kind')='image_stack'"):
        table=json.loads(raw);group=table['result']
        if not any(sn in group['pcb_code'] for sn in ('GC202508-2718','GC202602-2936')):continue
        for image in group['images']:
            path=STORE/table['files'][image['file_name']]['path']
            if not path.is_file():raise FileNotFoundError(path)
            paths.append(path)
            for item in image['items']:
                old[(group['pcb_key'],group['letter'],image['file_name'],item['category'],item.get('layer_number'))]=item
    conn.close()
    isolated=OUT/'审核库'
    if (isolated/'data/pcb_library.sqlite').exists():raise ValueError('隔离库已存在；不可覆盖已有审核结果')
    start=time.perf_counter();store=LibraryStore(isolated,register=False)
    store.notify_import=lambda *args,**kw:print(args[:4],flush=True)
    try:
        summary=import_images(store,paths);entries=[];pictures=[]
        for (raw,) in store.conn.execute("select json_remove(j.value,'$.history') from reports r,json_each(r.data,'$.image_stack_tables') j"):
            table=json.loads(raw);group=table['result']
            for image in group['images']:
                full=Image.open(isolated/table['files'][image['file_name']]['path']).convert('RGB');draw=ImageDraw.Draw(full)
                for item in image['items']:
                    previous=old.get((group['pcb_key'],group['letter'],image['file_name'],item['category'],item.get('layer_number')),{})
                    contour=item.get('contour_measurement',{});sampling=contour.get('resampling',{})
                    entries.append(dict(file=image['file_name'],category=item['category'],layer=item.get('layer_number'),
                        annotation_only=image.get('annotation_only',False),before=previous.get('measured'),after=item.get('measured'),
                        before_geometry=previous.get('geometry_um'),geometry=item.get('geometry_um'),method=item.get('method'),
                        annotation=item.get('annotation'),annotation_status=item.get('annotation_status'),
                        decision=item.get('decision'),
                        round=sampling.get('selected_round',1),quality=contour.get('quality'),
                        reasons=contour.get('joint_fit',{}).get('reasons',[]),warnings=item.get('warnings',[])))
                    for edge in contour.get('raw_boundaries',[]):
                        for point,state in zip(edge,contour.get('validity',[])):
                            if point and all(v is not None for v in point):
                                x,y=point;draw.ellipse((x-1,y-1,x+1,y+1),fill='red' if state!='valid' else 'cyan')
                    for line in contour.get('joint_fit',{}).get('fit_lines',[]):draw.line(line,fill='lime',width=2)
                full.thumbnail((1400,1000));name=f'叠加_{len(pictures)+1}.png';full.save(OUT/name);pictures.append((image['file_name'],name))
        report=dict(elapsed_seconds=time.perf_counter()-start,summary=summary,measurements=entries,
                    working_database_before=before,working_database_after=sha(working),pictures=pictures)
        assert report['working_database_after']==before
        (OUT/'完整验证.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        rows=''.join('<tr>'+''.join('<td>'+html.escape(str(value))+'</td>' for value in (e['file'],e['category'],e['layer'],e['before'],e['after'],e['geometry'],e['round'],'；'.join(e['reasons'])))+'</tr>' for e in entries)
        images=''.join(f'<h3>{html.escape(title)}</h3><img src="{name}" style="max-width:100%">' for title,name in pictures)
        (OUT/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>轮廓过滤与标注直读审核</title><style>body{font:14px Microsoft YaHei;margin:24px;color:#182430}table{border-collapse:collapse}td,th{border:1px solid #ccd3db;padding:6px}</style><h1>轮廓过滤与标注直读审核</h1><p>隔离库验证；未更改工作库。青色有效轮廓、红色排除点、绿色拟合参考线；原图未修改。</p><table><tr><th>图片</th><th>类别</th><th>层号</th><th>原主值</th><th>新主值</th><th>新几何值</th><th>采样轮次</th><th>质量原因</th></tr>'+rows+'</table>'+images,encoding='utf-8')
        print('DONE',len(entries),'measurements',report['elapsed_seconds'],'seconds',flush=True)
    finally:store.close()


if __name__=='__main__':main()
