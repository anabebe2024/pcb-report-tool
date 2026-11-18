"""Reprocess real samples only inside an isolated portable-library copy."""
import hashlib
import argparse
import json
from pathlib import Path
import shutil
import sqlite3
import time

from library_store import LibraryStore
from slice_library import reprocess


def main():
    source=Path(r'E:\AI_TempFile\pcb_v154_final')
    target=Path(r'E:\AI_TempFile\pcb_v155_validation')
    parser=argparse.ArgumentParser();parser.add_argument('--resume',action='store_true');args=parser.parse_args()
    baseline={}
    if target.exists():
        if not args.resume:raise FileExistsError('验证目录已存在，避免覆盖先前验证数据')
        baseline={(r['kind'],r['group']):r['old_count'] for r in json.loads((target/'layer_validation.json').read_text(encoding='utf-8'))}
    else:
        (target/'data').mkdir(parents=True)
        conn=sqlite3.connect((source/'data'/'pcb_library.sqlite').as_uri()+'?mode=ro',uri=True)
        dest=sqlite3.connect(target/'data'/'pcb_library.sqlite');conn.backup(dest);dest.close();conn.close()
        shutil.copytree(source/'library',target/'library')
    report=[];store=LibraryStore(target,register=False)
    try:
        groups=[]
        for rid,data in store.conn.execute('SELECT id,data FROM reports WHERE deleted IS NULL AND purged=0'):
            row=json.loads(data)
            groups.extend((rid,t['table_id'],t['title'],t['kind'],t.get('result',{}).get('physical_layers_found'))
                for key in ('image_stack_tables','image_via_tables') for t in row.get(key,[]))
        for rid,gid,title,kind,old_count in groups:
            start=time.perf_counter();table=reprocess(store,rid,gid,{})
            result=table['result']
            entry=dict(group=title,kind=kind,old_count=baseline.get((kind,title),old_count),new_count=result['physical_layers_found'],
                matching=result.get('layer_matching'),seconds=time.perf_counter()-start,
                images=[dict(file=im['file_name'],component=im['registration_component'],
                    layers=[dict(local=i['local_index'],number=i.get('layer_number'),
                        measured=i.get('measured'),geometry=i.get('geometry_um'),eligible=i.get('acquisition_eligible'))
                            for i in im['items'] if i['category']=='metal']) for im in result['images']],
                rows=[dict(layer=r['layer'],value=r['values']['measured']['value'],geometry=r.get('geometry_um'),
                           replacement=r.get('replacement_applied'),source=r.get('sheet'),observations=len(r.get('observations',[])))
                      for r in table['rows']])
            report.append(entry);print(json.dumps(entry,ensure_ascii=False),flush=True)
            (target/'layer_validation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:store.close()


if __name__=='__main__':main()
