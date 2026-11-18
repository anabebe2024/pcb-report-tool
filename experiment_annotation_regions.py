"""Independent feature-based experiment; sample identities select fixtures only."""
import copy,json,sqlite3,time
from pathlib import Path
from unittest.mock import patch
import slice_vision as vision
from slice_text import assign_annotations
from annotation_regions import reconcile

ROOT=Path(__file__).parent
OUT=ROOT/'数据处理工具/样本评估/20261109_表格与标注层序优化'


def main():
    source=ROOT/'PCB_Report_Tool_Offline_v15.8.3_Full';OUT.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect((source/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as c:
        t=json.loads(c.execute("SELECT data FROM image_group_view_cache WHERE json_extract(data,'$.result.pcb_key')='GC202510-2786' AND json_extract(data,'$.title')='B' AND json_extract(data,'$.kind')='image_stack'").fetchone()[0])
    original=vision.measure_image
    def measured(path,info,*args,**kwargs):
        image=original(path,info,*args,**kwargs)
        if image.get('annotation_only'):
            image['items'],image['annotation_region_events']=reconcile(image['items'],image['annotations'],image['calibration'].get('um_per_pixel'),image['height'])
            assign_annotations(image['items'],image['annotations'],scale=image['calibration'].get('um_per_pixel'),extent_px=image['height'])
        return image
    start=time.perf_counter()
    with patch.object(vision,'measure_image',side_effect=measured):result=vision.process_group([source/f['path'] for f in t['files'].values()],t['result'].get('guides',{}))
    (OUT/'独立实验.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print('seconds',time.perf_counter()-start,result['layer_matching'])
    for im in result['images']:print(im['file_name'],[(i['category'],i.get('layer_number'),i.get('measured')) for i in im['items']])


if __name__=='__main__':main()
