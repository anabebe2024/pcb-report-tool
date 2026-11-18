"""Read-only historical routing assessment and a separate review import."""
import copy,json,sqlite3,time
from pathlib import Path
from stack_templates import preflight,annotated_group
from slice_vision import parse_name
from library_store import LibraryStore,digest
from slice_library import import_images,result_table

ROOT=Path(__file__).parent
SOURCE=ROOT/'PCB_Report_Tool_Offline_v15.8.4_Full'
OUT=ROOT/'数据处理工具/样本评估/20261111_固定层序模板'

def main():
    OUT.mkdir(parents=True,exist_ok=True);working=ROOT/'数据处理工具/data/pcb_library.sqlite';before=digest(working)
    with sqlite3.connect((SOURCE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as conn:
        groups=[json.loads(raw) for raw, in conn.execute("SELECT json_object('files',json_extract(data,'$.files'),'guides',json_extract(data,'$.result.guides'),'matching',json_extract(data,'$.result.layer_matching'),'title',json_extract(data,'$.title'),'sn',json_extract(data,'$.result.pcb_key'),'kind',json_extract(data,'$.kind')) FROM image_group_view_cache")]
    rows=[];selected=[];start=time.perf_counter();metal_selected=False
    for index,g in enumerate(groups,1):
        paths=[SOURCE/f['path'] for f in g['files'].values()]
        entry=dict(sn=g['sn'],group=g['title'],kind=g['kind'],images=len(paths),before=g['matching'])
        if g['kind']=='image_via':entry.update(mode='via_unchanged',state='not_remeasured')
        else:
            try:
                check=preflight(paths,g.get('guides') or {})
                entry.update(mode=check['mode'],annotations=sum(len(i['dimensions']) for i in check['images']))
                if check['mode']=='geometry':entry['state']='geometry_unchanged'
                else:
                    result=annotated_group(parse_name(paths[0]),check,g.get('guides') or {},paths)
                    table=result_table(result,'evaluation',g['files']);entry.update(state=result['layer_matching']['state'],matching=result['layer_matching'],
                        values=[dict(layer=r['layer'],value=r['values']['measured']['value'],geometry=r['geometry_um'],reason=r['remark']) for r in table['rows']])
                    if g['sn']=='GC202510-2786' and g['title']=='B' or check['mode']=='metal_only' and not metal_selected:
                        selected.extend(paths);metal_selected|=check['mode']=='metal_only'
            except ValueError as exc:entry.update(mode='rejected',state='rejected',reason=str(exc))
        rows.append(entry)
        (OUT/'历史201张模板复核.json').write_text(json.dumps(dict(seconds=time.perf_counter()-start,groups=rows),ensure_ascii=False,indent=2),encoding='utf8')
        print(index,len(groups),g['sn'],g['title'],entry['mode'],flush=True)
    assert len(groups)==104 and sum(len(g['files']) for g in groups)==201
    assert digest(working)==before
    store=LibraryStore(OUT/'审核库',register=False)
    try:
        report=import_images(store,selected)
        assert not report['failed'],report
        store.export_bundle(OUT/'隔离审核资料.zip','full')
        (OUT/'隔离导入.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    finally:store.close()
    (OUT/'原库校验.json').write_text(json.dumps(dict(sha256=before,unchanged=digest(working)==before),indent=2),encoding='utf8')
    print('DONE',flush=True)

if __name__=='__main__':main()
