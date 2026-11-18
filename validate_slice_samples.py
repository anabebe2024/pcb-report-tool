"""Run supplied templates and report conservative limits against transcribed references."""
import csv
from datetime import datetime
import json
import math
from pathlib import Path
import sys

from library_store import LibraryStore
from slice_library import import_images, IMAGE_KEYS, reprocess

ROOT=Path(__file__).resolve().parent
SAMPLES=ROOT/'PCB切片样本图'/'PCB切片数据_20261019'/'PCB切片数据_20261019'

# Read from the supplied original pictures, not the OCR result. These are not certified ground truth.
ANNOTATIONS={('LS','E1',1):2.86365,('LS','E1',2):.51566,('LS','E1',3):2.32046,('LS','E1',4):2.26881,
             ('Via','B1','left_wall'):1.41262,('Via','B1','right_wall'):1.52472,('Via','B1','visible_diameter'):5.31774}
LAYER_STARTS={'A':[1,4,6,7],'B':[1,4,6,7],'C':[1,4,7],'D':[1,4,7],'E':[1,4,6,8]}
REFERENCE_LINES=[{'image':'E1','line':[220,53,220,196],'annotated_mil':2.86365},
                 {'image':'E1','line':[458,385,458,412],'annotated_mil':.51566},
                 {'image':'E1','line':[675,638,675,753],'annotated_mil':2.32046},
                 {'image':'E1','line':[850,1002,850,1119],'annotated_mil':2.26881},
                 {'image':'Via-B1','line':[658,965,730,965],'annotated_mil':1.41262},
                 {'image':'Via-B1','line':[1000,585,1077,585],'annotated_mil':1.52472},
                 {'image':'Via-B1','line':[730,858,1000,858],'annotated_mil':5.31774}]


def main():
    output=ROOT/'数据处理工具'/'图片模块验证';output.mkdir(exist_ok=True)
    store=LibraryStore(ROOT/'数据处理工具')
    try:
        if not any(row.get(key) for row in store.dataset()['rows'] for key in IMAGE_KEYS.values()):
            store.export_bundle(store.root/'backups'/f'before_images_{datetime.now():%Y%m%d_%H%M%S}.zip','full',True)
        summary=import_images(store,[SAMPLES])
        if '--reprocess' in sys.argv:
            for row in store.dataset()['rows']:
                for key in IMAGE_KEYS.values():
                    for table in row.get(key,[]):reprocess(store,row['row_id'],table['table_id'],table['result'].get('guides',{}))
        tables=[table for row in store.dataset()['rows'] for key in IMAGE_KEYS.values() for table in row.get(key,[])]
        inventory=[];measurements=[];references=[];resolved=correct=0
        for table in tables:
            result=table['result']
            for image in result['images']:
                inventory.append({'file':image['file_name'],'group':result['letter'],'kind':result['kind'],
                    'calibration_um_per_pixel':image['calibration'].get('um_per_pixel'),'candidates':len(image['items']),
                    'registered_component':image.get('registration_component',0)})
                suffix=Path(image['file_name']).stem.split('-')[-1]
                for item in image['items']:
                    record={'file':image['file_name'],'local_index':item['local_index'],'layer':item.get('layer_number'),
                        'category':item['category'],'main_um':item.get('measured'),'geometry_mean_um':item.get('geometry_um'),
                        'min_um':item.get('min_um'),'max_um':item.get('max_um'),'warnings':'；'.join(item['warnings'])}
                    if result['kind']=='image_stack':
                        expected=LAYER_STARTS[result['letter']][int(suffix[1:])-1]+item['local_index']-1
                        record['reference_layer']=expected
                        if item.get('layer_number'):
                            resolved+=1;correct+=int(item['layer_number']==expected)
                    key=('LS' if result['kind']=='image_stack' else 'Via',suffix,item['local_index'] if result['kind']=='image_stack' else item['category'])
                    if key in ANNOTATIONS:
                        reference=ANNOTATIONS[key]*25.4
                        record.update(reference_um=reference,annotation_absolute_error_um=abs(item.get('annotated_um',reference)-reference) if item.get('annotated_um') is not None else None,
                            geometry_absolute_difference_um=abs(item['geometry_um']-reference) if item.get('geometry_um') is not None else None,
                            geometry_relative_difference=abs(item['geometry_um']-reference)/reference if item.get('geometry_um') is not None else None)
                        references.append(record.copy())
                    measurements.append(record)
        reference_lines=[]
        for index,reference in enumerate(REFERENCE_LINES):
            record=dict(reference);via=reference['image'].startswith('Via')
            ending='Via-B1.jpg' if via else 'LS-L10-E1.jpg'
            image=next(im for table in tables for im in table['result']['images'] if im['file_name'].endswith(ending))
            category=('left_wall','right_wall','visible_diameter')[index-4] if via else 'metal'
            item=next(i for i in image['items'] if i['category']==category and (via or i['local_index']==index+1))
            line=reference['line'];scale=image['calibration'].get('um_per_pixel')
            record['manual_length_um']=math.dist(line[:2],line[2:])*scale if scale else None
            axis=1 if via else 0
            nearest=min(item['lines'],key=lambda p:abs(p[axis]-line[axis]))
            if abs(nearest[axis]-line[axis])<=12 and scale:
                record['nearby_auto_line']=nearest
                record['nearby_auto_length_um']=math.dist(nearest[:2],nearest[2:])*scale
                record['absolute_difference_um']=abs(record['nearby_auto_length_um']-record['manual_length_um'])
                record['relative_difference']=record['absolute_difference_um']/record['manual_length_um']
            else:record['diagnostic']='人工参考位置不在自动有效测线附近，不作同位置精度比较'
            reference_lines.append(record)
        data={'at':datetime.now().isoformat(),'import':summary,'images':inventory,'groups':[{'kind':t['kind'],'letter':t['title'],
              'candidate_regions':t['result']['physical_layers_found'],'rows':len(t['rows']),'warnings':t['result']['warnings']} for t in tables],
              'layer_reference':{'resolved':resolved,'correct':correct,'unresolved':sum(i['candidates'] for i in inventory if i['kind']=='image_stack')-resolved},
              'transcribed_annotations':references,'manual_reference_lines':reference_lines}
        (output/'样本验证明细.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
        fields=list(dict.fromkeys(key for m in measurements for key in m))
        with (output/'逐图逐层测量.csv').open('w',encoding='utf-8-sig',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader();writer.writerows(measurements)
        text=f'''# 图片模块验证记录

- 样本图片：{len(inventory)}；LS组：{sum(t['kind']=='image_stack' for t in tables)}；Via组：{sum(t['kind']=='image_via' for t in tables)}。
- 自动层号对照：已分配 {resolved} 个局部观测，其中人工参照一致 {correct} 个；未分配 {data['layer_reference']['unresolved']} 个。重叠照片中的局部观测不等同独立物理层数。
- 可用比例尺：{sum(i['calibration_um_per_pixel'] is not None for i in inventory)}/{len(inventory)}。
- 参考层号根据原图编号与拍摄顺序人工解释；参考标注为人工读图抄录，不由OCR生成。7条人工参考测线坐标见JSON，可复查；不是计量认证真值。
- 几何均值与标注值为独立结果；测量位置不完全一致，差值不是同位置的算法绝对精度。超过15%会提示，不静默平均。
- A/D等未闭合组保留局部数据，允许人工层号引导；不把候选数凑成十层。完整结果及未解决诊断见JSON和CSV。
- 这些图片来自同一物理样本，ABCDE是不同表现形式，不是五块独立PCB。本轮不能证明跨项目泛化、重复性或测量溯源。
- 新图片数据不进入原Excel厚度统计。无比例尺时只输出像素，不伪造um。
'''
        (output/'验证说明.md').write_text(text,encoding='utf-8')
        print(json.dumps({'output':str(output),'layer_reference':data['layer_reference'],'calibrated':sum(i['calibration_um_per_pixel'] is not None for i in inventory),'import':summary},ensure_ascii=False))
    finally:store.close()


if __name__=='__main__':main()
