"""Re-import the prior 32 images into an isolated store and compare annotation routing."""
import csv,hashlib,json,sqlite3,time
from pathlib import Path
from library_store import LibraryStore
from slice_library import import_images
from slice_text import dimension_evidence

ROOT=Path(__file__).parent
OUT=ROOT/'数据处理工具/样本评估/20261109_尺寸标注直读修复'
SOURCE=ROOT/'数据处理工具/样本评估/20261109_统一发布判定与候选确认/交付审核/审核库'


def digest(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def main():
    working=ROOT/'数据处理工具/data/pcb_library.sqlite';before=digest(working)
    if (OUT/'审核库/data/pcb_library.sqlite').exists():raise ValueError('隔离库已存在，禁止覆盖')
    paths=[];previous={}
    with sqlite3.connect((SOURCE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as conn:
        for raw, in conn.execute('SELECT data FROM reports WHERE deleted IS NULL AND purged=0'):
            report=json.loads(raw)
            for key in ('image_stack_tables','image_via_tables'):
                for table in report.get(key,[]):
                    for image in table['result']['images']:
                        paths.append(SOURCE/table['files'][image['file_name']]['path'])
                        previous[image['file_name']]=image
    assert len(paths)==32
    start=time.perf_counter();store=LibraryStore(OUT/'审核库',register=False)
    store.notify_import=lambda *args,**kw:print(args[:4],flush=True)
    try:
        imported=import_images(store,paths);assert not imported['failed'],imported['failed']
        rows=[];groups=[];geometry_changes=[]
        for raw, in store.conn.execute('SELECT data FROM reports WHERE deleted IS NULL AND purged=0'):
            report=json.loads(raw)
            for key in ('image_stack_tables','image_via_tables'):
                for table in report.get(key,[]):
                    axis='x' if key=='image_stack_tables' else 'y'
                    images=table['result']['images'];labels=[a for im in images for a in im['annotations'] if dimension_evidence(a,axis)]
                    groups.append(dict(sn=report['sn_code'],kind=key,group=table['title'],images=len(images),labels=len(labels),accepted=sum(a.get('assignment_status')=='accepted' for a in labels),state=table['result'].get('layer_matching',{}).get('state')))
                    for im in images:
                        old=previous[im['file_name']]
                        if im.get('annotation_only'):
                            assert all(i.get('geometry_um') is None and 'contour_measurement' not in i for i in im['items'])
                        elif not old.get('annotation_only'):
                            now=[(i['category'],i.get('layer_number'),i.get('geometry_um')) for i in im['items']]
                            earlier=[(i['category'],i.get('layer_number'),i.get('geometry_um')) for i in old['items']]
                            if now!=earlier:geometry_changes.append(im['file_name'])
                        for a in im['annotations']:
                            if not dimension_evidence(a,axis):continue
                            prior=next((v for v in old['annotations'] if v['bbox']==a['bbox']),{})
                            owner=next((i for i in im['items'] if i['item_id']==a.get('owner_item_id')),None)
                            from image_materials import layer_name
                            rows.append(dict(file=im['file_name'],layer=layer_name(owner) if owner else '',before=prior.get('annotated_um'),before_status=prior.get('assignment_status'),value_um=a.get('annotated_um'),raw_unit=a.get('raw_unit'),status=a.get('assignment_status'),text=a.get('text'),reason=a.get('validation_reason',''),line=a.get('dimension_line')))
        e=next(g for g in groups if g['sn']=='GC202508-2690' and g['group']=='E')
        assert (e['labels'],e['accepted'])==(23,23),e
        assert not geometry_changes,geometry_changes
        with (OUT/'标注前后对照.csv').open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
        result=dict(elapsed=time.perf_counter()-start,imported=imported,groups=groups,geometry_changes=geometry_changes,working_before=before,working_after=digest(working),measurements=rows)
        assert result['working_after']==before
        (OUT/'32张导入验证.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        store.export_bundle(OUT/'隔离审核资料备份.zip','full')
        print('DONE',len(paths),'images',groups,flush=True)
    finally:store.close()


if __name__=='__main__':main()
