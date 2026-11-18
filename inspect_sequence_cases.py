"""Read-only evidence for cross-image numbering and duplicate summary rows."""
import json,sqlite3
from pathlib import Path
from collections import Counter

ROOT=Path(__file__).parent
SOURCE=ROOT/'数据处理工具/样本评估/20261106_边界与重复导入审核/审核库'
OUT=ROOT/'数据处理工具/样本评估/20261107_层序与观测优选审核'

def main():
    OUT.mkdir(exist_ok=True)
    conn=sqlite3.connect((SOURCE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True)
    for sn,letter in [('GC202508-2718','A'),('GC202605-3002','B')]:
        records=conn.execute("SELECT r.id,json_remove(t.value,'$.history') FROM reports r,json_each(r.data,'$.image_stack_tables') t WHERE json_extract(r.data,'$.sn_code')=? AND json_extract(t.value,'$.result.letter')=?",(sn,letter)).fetchall()
        for rid,raw in records:
            table=json.loads(raw);r=table['result'];details=[]
            print(sn,letter,r.get('layer_matching'),r.get('guides'),r.get('registrations'))
            for im in r['images']:
                print(im['file_name'],im['registration_component'],im['to_component_image'])
                for it in im['items']:
                    if it['category']!='metal':continue
                    c=it.get('contour_measurement',{});ls=it.get('localization_lines') or it.get('legacy_measurement',{}).get('lines',[])
                    print('metal',it['local_index'],it.get('layer_number'),it['center'],it.get('physical_layer_id'),it.get('measured'),it.get('geometry_um'),c.get('quality'),c.get('joint_fit',{}).get('reasons'))
                    details.append(dict(file=im['file_name'],**it))
                file=table['files'][im['file_name']]
                if sn=='GC202508-2718':
                    from PIL import Image
                    with Image.open(SOURCE/file['path']) as img:
                        img.thumbnail((1100,850));img.save(OUT/(im['file_name']+'.png'))
            (OUT/(sn+'_'+letter+'_原始表.json')).write_text(json.dumps(table,ensure_ascii=False),encoding='utf-8')
            for row in table['rows']:
                if row['category']=='metal':print('row',row['layer'],row['item_id'],row['image_id'],row['values']['measured']['value'],len(row.get('observations',[])),row.get('source_selection'))
    conn.close()

if __name__=='__main__':main()
