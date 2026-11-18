"""Audit additions against unchanged metal/Via results in a temporary snapshot."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
from library_store import LibraryStore,APP_VERSION
from slice_library import reprocess,IMAGE_KEYS


def main():
    p=argparse.ArgumentParser();p.add_argument('--store',type=Path,required=True);p.add_argument('--baseline',type=Path,required=True);p.add_argument('--reprocess',action='store_true');args=p.parse_args()
    args.store=args.store.resolve()
    if not args.store.is_relative_to(Path(r'E:\AI_TempFile').resolve()):raise ValueError('只允许使用临时验证库')
    output=Path(__file__).parent/'数据处理工具'/'稳健测量验证'/APP_VERSION;output.mkdir(parents=True,exist_ok=True)
    import sqlite3
    c=sqlite3.connect((args.baseline/'data'/'pcb_library.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
    baseline={im['image_id']:{it['item_id']:it for it in im['items']} for raw, in c.execute('select data from reports')
              for key in IMAGE_KEYS.values() for t in json.loads(raw).get(key,[]) for im in t['result']['images']};c.close()
    store=LibraryStore(args.store,register=False);counts=Counter();details=[];old_verified=0
    try:
        for report in store.dataset()['rows']:
            for key in IMAGE_KEYS.values():
                for table in report.get(key,[]):
                    if args.reprocess:table=reprocess(store,report['row_id'],table['table_id'],table['result'].get('guides',{}))
                    for im in table['result']['images']:
                        for item in im['items']:
                            if item['category'] not in ('dielectric','solder_mask'):
                                old=baseline[im['image_id']][item['item_id']]
                                assert all(item.get(f)==old.get(f) for f in ('measured','geometry_um','layer_number','lines')),im['file_name']
                                old_verified+=1;continue
                            counts[(item['category'],'有效几何' if item.get('geometry_um') is not None else '未输出')]+=1
                            details.append(dict(image=im['file_name'],layer=item['display_name'],category=item['category'],
                                geometry_um=item.get('geometry_um'),primary_um=item.get('measured'),
                                eligible=item.get('acquisition_eligible'),reason='；'.join(item['warnings']),
                                source_metal_ids=';'.join(item.get('adjacent_metal_ids',[])),
                                physical_layer_id=item.get('physical_layer_id'),cross_image_measurement=False))
                    # A summary identity occurs only once; multiple observations remain traceable.
                    ids=[r['item_id'] for r in table['rows']];assert len(ids)==len(set(ids))
        report={'version':APP_VERSION,'unchanged_metal_and_via_observations':old_verified,
                'counts':{category+' / '+status:count for (category,status),count in counts.items()},
                'measurements':details,'limitations':['现有样本未可靠识别阻焊时保留空值，不以25μm填补。',
                  '绿色阻焊模型仅为保守初版，不能自动识别所有材料颜色；无独立实样计量真值，不声明实样认证精度。',
                  '层序未闭合的组仍保留未定位名称，需人工层号引导。']}
        (output/'图片材料验证.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        with (output/'介质与阻焊逐观测.csv').open('w',newline='',encoding='utf-8-sig') as f:
            writer=csv.DictWriter(f,fieldnames=list(details[0]) if details else []);writer.writeheader();writer.writerows(details)
        print(json.dumps({k:v for k,v in report.items() if k!='measurements'},ensure_ascii=False))
    finally:store.close()


if __name__=='__main__':main()
