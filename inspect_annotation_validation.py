"""Save focused evidence for a changed annotation admission result."""
import json,sqlite3
from validate_grid_sequence import SOURCE,OUT
from slice_vision import process_group

if __name__=='__main__':
    with sqlite3.connect((SOURCE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as c:
        raw=c.execute("SELECT data FROM image_group_view_cache WHERE json_extract(data,'$.result.pcb_key')=? AND json_extract(data,'$.title')='B' AND json_extract(data,'$.kind')='image_stack'",('GC202609-3094',)).fetchone()[0]
    old=json.loads(raw);result=process_group([SOURCE/f['path'] for f in old['files'].values()],old['result'].get('guides') or {})
    (OUT/'归属校验复核.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    for image in result['images']:
        print(image['file_name'])
        for label in image['annotations']:
            print({k:label.get(k) for k in ('text','label_index','confidence','bbox','dimension_line','owner_item_id','assignment_status')})
        print('items',[(i['item_id'],i['category'],i.get('layer_number')) for i in image['items']])
