"""Reprocess an isolated snapshot; never replace the user's current image results."""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import zipfile
import shutil
import sqlite3

from library_store import LibraryStore
from slice_library import IMAGE_KEYS,reprocess,get_table
from validate_slice_samples import ANNOTATIONS,REFERENCE_LINES


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--target',type=Path,required=True)
    parser.add_argument('--source',type=Path);parser.add_argument('--output',type=Path);args=parser.parse_args()
    root=Path(__file__).resolve().parent;output=args.output or root/'数据处理工具'/'稳健测量验证';output.mkdir(parents=True,exist_ok=True)
    if args.target.exists():raise FileExistsError('请选择新的隔离验证目录，不能覆盖已有用户库')
    args.target.mkdir(parents=True)
    source_path=args.source or root/'数据处理工具'
    (args.target/'data').mkdir()
    source=sqlite3.connect((source_path/'data'/'pcb_library.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
    destination=sqlite3.connect(args.target/'data'/'pcb_library.sqlite')
    try:source.backup(destination)
    finally:destination.close();source.close()
    shutil.copytree(source_path/'library',args.target/'library')
    store=LibraryStore(args.target,register=False)
    rows=[];methods={};images=0;groups=0;guides=[];reference_lines=[]
    try:
        for report in store.dataset()['rows']:
            for key in IMAGE_KEYS.values():
                for table in report.get(key,[]):
                    replacement=reprocess(store,report['row_id'],table['table_id'],table['result'].get('guides',{}));groups+=1
                    old={(im['image_id'],i['category'],i['local_index']):i for im in table['result']['images'] for i in im['items']}
                    for image in replacement['result']['images']:
                        images+=1;suffix=Path(image['file_name']).stem.split('-')[-1]
                        for item in image['items']:
                            before=old.get((image['image_id'],item['category'],item['local_index']),{})
                            c=item['contour_measurement'];model=c['model'] if item.get('acquisition_eligible',True) else 'excluded';methods[model]=methods.get(model,0)+1
                            entry={'file':image['file_name'],'local_index':item['local_index'],'category':item['category'],
                                'layer':item.get('layer_number'),'old_geometry_um':before.get('geometry_um'),'new_geometry_um':item.get('geometry_um'),
                                'main_um':item.get('measured'),'source_method':item['method'],'model':model,
                                'acquisition_eligible':item.get('acquisition_eligible',True),'frame_clipping':item.get('frame_clipping',{}),
                                'profile_mean_px':c['statistics'].get('mean_px'),'raw_axis_min_px':c['axis_statistics'].get('min_px'),
                                'raw_axis_max_px':c['axis_statistics'].get('max_px'),**c['quality'],'warnings':'；'.join(item['warnings'])}
                            refkey=('LS' if replacement['kind']=='image_stack' else 'Via',suffix,item['local_index'] if replacement['kind']=='image_stack' else item['category'])
                            if item['category'] not in ('dielectric','solder_mask') and refkey in ANNOTATIONS:
                                reference=ANNOTATIONS[refkey]*25.4
                                entry['transcribed_annotation_um']=reference
                                for label,value in (('old',before.get('geometry_um')),('new',item.get('geometry_um'))):
                                    entry[label+'_absolute_difference_um']=abs(value-reference) if value is not None else None
                                    entry[label+'_relative_difference']=abs(value-reference)/reference if value is not None else None
                                guides.append(entry.copy())
                            rows.append(entry)
                        for index,reference in enumerate(REFERENCE_LINES):
                            if not image['file_name'].endswith('Via-B1.jpg' if index>=4 else 'LS-L10-E1.jpg'):continue
                            category=('left_wall','right_wall','visible_diameter')[index-4] if index>=4 else 'metal'
                            item=next(i for i in image['items'] if i['category']==category and (index>=4 or i['local_index']==index+1))
                            contour=item['contour_measurement'];line=reference['line'];t=line[1] if index>=4 else line[0]
                            nearby=min(contour['profile'],key=lambda v:abs(v['position_px']-t)) if contour['profile'] else None
                            entry={**reference,'file':image['file_name'],'diagnostic':'没有同位置有效法向测线，不能声称已验证精度'}
                            scale=image['calibration'].get('um_per_pixel')
                            if nearby and abs(nearby['position_px']-t)<=12 and scale:
                                import math
                                manual=math.dist(line[:2],line[2:])*scale
                                entry.update(manual_line_um=manual,nearby_line=nearby['line'],nearby_normal_um=nearby['thickness_px']*scale,
                                    absolute_difference_um=abs(nearby['thickness_px']*scale-manual),diagnostic='近邻位置与方向不完全相同，仅作读图参考，不是认证精度')
                            reference_lines.append(entry)
        data={'at':datetime.now().isoformat(),'engine_version':12,'images':images,'groups':groups,'observations':len(rows),'models':methods,
              'annotation_comparison':guides,'manual_reference_comparison':reference_lines,'measurements':rows,
              'existing_user_database_changed':False}
        (output/'新旧算法对照.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
        fields=list(dict.fromkeys(k for entry in rows for k in entry))
        with (output/'逐图逐层对照.csv').open('w',encoding='utf-8-sig',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader();writer.writerows(rows)
        text=f'''# 稳健轮廓测量实样对照

- 隔离快照验证：{images}张图、{groups}组、{len(rows)}个局部测量；未替换用户当前数据库中的旧结果。
- 模型结果：{json.dumps(methods,ensure_ascii=False)}。候选不生成可信几何代表厚度，有原标注时仍保留标注主值。
- 原始轴向厚度、法向厚度曲线、分位数、极值、低权重点和拟合线分别保存，不用残差代替厚度范围。
- 7项原图标注为人工抄录，仅用于比较差异，不是独立几何精度真值。近邻人工参考线比较及无法比较原因见JSON。
- 平行拟合联合使用同层真实铜面，保留原图坐标；断口与端面不产生测点，未知区域仍参与覆盖率检查。跨断口参考线仅为模型，不是缺口测量。台阶或局部差异不能通过排除数据强行抹平。
- 没有新增样本项目，本轮不证明跨项目泛化或制造计量能力。新旧差异变大的区域和被拒绝区域均保留在CSV，不隐藏。
'''
        (output/'对照说明.md').write_text(text,encoding='utf-8')
        print(json.dumps({'target':str(args.target),'images':images,'groups':groups,'observations':len(rows),'models':methods},ensure_ascii=False))
    finally:store.close()


if __name__=='__main__':main()
