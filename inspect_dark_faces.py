"""Read-only diagnostics for an isolated contour experiment; no business writes."""
import json,sqlite3
from pathlib import Path
from collections import Counter

ROOT=Path(__file__).parent
STORE=ROOT/'数据处理工具/样本评估/20261107_层序与观测优选审核/审核库'
OUT=ROOT/'数据处理工具/样本评估/20261107_暗铜轮廓方案验证'

def main():
    from PIL import Image
    OUT.mkdir(exist_ok=True)
    conn=sqlite3.connect((STORE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True)
    evidence=[]
    for sn,raw in conn.execute("SELECT json_extract(r.data,'$.sn_code'),json_remove(t.value,'$.history') FROM reports r,json_each(r.data,'$.image_stack_tables') t WHERE r.deleted IS NULL"):
        table=json.loads(raw)
        for im in table['result']['images']:
            for item in im['items']:
                if item['category']!='metal':continue
                c=item.get('contour_measurement',{});faces=c.get('independent_faces',{})
                if not c:continue
                target=sn=='GC202609-3093' and table['result']['letter']=='B' and item.get('layer_number')==7
                if target or (item.get('geometry_um') is None and faces.get('upper')):
                    entry=dict(sn=sn,group=table['result']['letter'],file=im['file_name'],layer=item.get('layer_number'),target=target,
                        source=str(STORE/table['files'][im['file_name']]['path']),item_id=item['item_id'],
                        geometry_um=item.get('geometry_um'),measured=item.get('measured'),scale=im['calibration'],
                        quality=c['quality'],reasons=c.get('joint_fit',{}).get('reasons'),
                        extraction=c.get('edge_extraction'),face_details={k:v for k,v in faces.items() if k not in ('positions','upper','lower','upper_validity','lower_validity')},
                        upper_states=dict(Counter(faces.get('upper_validity',[]))),lower_states=dict(Counter(faces.get('lower_validity',[]))))
                    evidence.append(entry)
                    if target:
                        (OUT/'目标观测.json').write_text(json.dumps(dict(item=item,image={k:v for k,v in im.items() if k!='items'}),ensure_ascii=False),encoding='utf-8')
                        img=Image.open(entry['source']);img.thumbnail((1400,1000));img.save(OUT/'3093_B2原图缩略.png')
    conn.close()
    (OUT/'候选诊断.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps([x for x in evidence if x['target']],ensure_ascii=False,indent=2))
    print('候选观测数',len(evidence))

if __name__=='__main__':main()
