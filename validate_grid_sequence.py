"""All-image routing/sequence regression plus a fresh focused review library."""
import copy,hashlib,json,sqlite3,time
from pathlib import Path
from unittest.mock import patch
import slice_vision as vision
import image_materials
from library_store import LibraryStore
from slice_library import import_images

ROOT=Path(__file__).parent
OUT=ROOT/'数据处理工具/样本评估/20261109_表格与标注层序优化'
SOURCE=ROOT/'PCB_Report_Tool_Offline_v15.8.3_Full'


def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def main():
    OUT.mkdir(parents=True,exist_ok=True);working=ROOT/'数据处理工具/data/pcb_library.sqlite'
    before=digest(working);packages={kind:digest(ROOT/f'PCB_Report_Tool_Offline_v15.8.3_{kind}.zip') for kind in ('Empty','Full')}
    targets=[]
    with sqlite3.connect((SOURCE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as c:
        groups=[json.loads(raw) for raw, in c.execute("SELECT json_object('id',group_id,'files',json_extract(data,'$.files'),'guides',json_extract(data,'$.result.guides'),'matching',json_extract(data,'$.result.layer_matching'),'title',json_extract(data,'$.title'),'sn',json_extract(data,'$.result.pcb_key'),'kind',json_extract(data,'$.kind')) FROM image_group_view_cache")]
    assert sum(len(g['files']) for g in groups)==201
    original=vision.measure_image
    def candidates(path,info,guides=None,candidate_only=False,prepared=None):
        return prepared if prepared is not None else original(path,info,guides,candidate_only=True)
    def extend_labels(result,paths):
        if result['kind']=='image_stack':
            for image in result['images']:
                if image.get('annotation_only'):image_materials.extend_annotations(result,image)
        return result
    rows=[];start=time.perf_counter()
    for n,g in enumerate(groups,1):
        paths=[SOURCE/f['path'] for f in g['files'].values()]
        with patch.object(vision,'measure_image',side_effect=candidates),patch.object(image_materials,'extend_group',side_effect=extend_labels):result=vision.process_group(paths,g.get('guides') or {})
        match=result.get('layer_matching',{});old=g.get('matching') or {}
        rows.append(dict(sn=g['sn'],group=g['title'],kind=g['kind'],images=len(paths),before=old,after=match,
                         routing=[dict(file=im['file_name'],annotation_only=im.get('annotation_only')) for im in result['images']],
                         validation=result.get('annotation_validation'),merges=sum(len(im.get('annotation_region_events',[])) for im in result['images'])))
        (OUT/'201张层序专项回归.json').write_text(json.dumps(dict(mode='候选识别、标注分流、配准与层序专项；不是完整几何复测',seconds=time.perf_counter()-start,groups=rows),ensure_ascii=False,indent=2),encoding='utf8')
        print(n,len(groups),g['sn'],g['title'],old.get('state'),'=>',match.get('state'),flush=True)
        if (g['sn'],g['title'],g['kind']) in (('GC202510-2786','B','image_stack'),('GC202606-3028','A','image_stack')):targets.extend(paths)
        del result
    assert len(targets)==8
    store=LibraryStore(OUT/'审核库_最终',register=False)
    try:
        report=import_images(store,targets);assert not report['failed'],report['failed']
        (OUT/'重点组完整导入.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        store.export_bundle(OUT/'隔离审核资料备份.zip','full')
    finally:store.close()
    assert before==digest(working)
    assert all(digest(ROOT/f'PCB_Report_Tool_Offline_v15.8.3_{kind}.zip')==sha for kind,sha in packages.items())
    (OUT/'原库与发布包校验.json').write_text(json.dumps(dict(working_sha256=before,packages=packages,unchanged=True),indent=2),encoding='utf8')
    print('DONE',len(rows),'groups',sum(r['images'] for r in rows),'images',flush=True)


if __name__=='__main__':main()
