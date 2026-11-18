"""Reproducible local packaging, with portable source paths and bundled Tk runtime."""
from __future__ import annotations
import argparse
import copy
import csv
import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path
from datetime import datetime


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--version',default='v12')
    args=parser.parse_args()
    root=Path(__file__).resolve().parent
    tool=root/'数据处理工具'
    scratch=Path(r'E:\AI_TempFile')/f'pcb_release_{args.version}_{datetime.now():%Y%m%d_%H%M%S}'
    scratch.mkdir(parents=True,exist_ok=True)
    release=root/f'PCB_Report_Tool_Offline_{args.version}'
    if release.exists():raise FileExistsError(f'Release exists: {release}; choose a new version')
    python=Path(r'D:\AI_Application\venvs\thermal_report_manager\Scripts\python.exe')
    env=dict(os.environ,TEMP=str(scratch),TMP=str(scratch),PYTHONDONTWRITEBYTECODE='1',PYINSTALLER_CONFIG_DIR=str(scratch/'pyinstaller_config'))
    icon=next((p for p in (tool/'pcb_report_logo.ico',root/'PCB_Report_Tool_Offline_v11'/'pcb_report_logo.ico',Path(r'E:\AI_TempFile\pcb_report_logo.ico')) if p.is_file()),None)
    if icon is None:
        with zipfile.ZipFile(root/'PCB_Report_Tool_Offline_v9.zip') as archive:
            icon=scratch/'pcb_report_logo.ico'
            icon.write_bytes(archive.read('pcb_report_logo.ico'))
    subprocess.run([str(python),'-B','-m','PyInstaller','--noconfirm','--onedir','--windowed','--name','PCB_Report_Tool',
                    '--icon',str(icon),'--distpath',str(scratch/'dist'),'--workpath',str(scratch/'build'),
                    '--specpath',str(scratch/'spec'),str(root/'pcb_report_app.py')],env=env,cwd=root,check=True)
    shutil.copytree(scratch/'dist'/'PCB_Report_Tool',release)
    shutil.copytree(root/'assets',release/'assets')
    shutil.copy2(icon,release/'pcb_report_logo.ico')
    data=json.loads((tool/'pcb_report_dataset.json').read_text(encoding='utf-8'))
    original_source=Path(data.get('source_root') or root/'源数据2')
    if not original_source.is_absolute():original_source=tool/original_source
    if not original_source.is_dir():original_source=root/'源数据2'
    copied=0
    for src in sorted(original_source.rglob('*.xlsx')):
        if src.name.startswith('~$'):continue
        target=release/'source_files'/src.relative_to(original_source)
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,target);copied+=1
    def portable(value,relative=''):
        try:rel=Path(value).relative_to(original_source)
        except ValueError:
            try:rel=Path(value).relative_to(tool/'source_files')
            except ValueError:rel=Path(relative or Path(value).name)
        if (release/'source_files'/rel).is_file():return 'source_files/'+rel.as_posix()
        return value
    for row in data['rows']:
        for key in ('source_pdf','review_md'):row[key]=portable(row.get(key,''),row.get('relative_path',''))
        row['source_files']=[portable(p) for p in row.get('source_files',[])]
        row['document_dir']=str(Path(row['source_pdf']).parent)
        for kind in ('hole_copper_tables','solder_mask_tables'):
            for table in row.get(kind,[]):
                table['source_file']=portable(table['source_file'],table.get('source_relative',''))
                for item in table['rows']:item['source_file']=table['source_file']
    data.update(schema_version=2,source_root='source_files',release_version=args.version)
    (release/'pcb_report_dataset.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    for name in ('pcb_report_user_overrides.json','pcb_ounce_thresholds.json','pcb_report_dataset.csv','pcb_report_stackup_tables.csv','pcb_view_settings.json','pcb_report_logo.ico'):
        if (tool/name).is_file():shutil.copy2(tool/name,release/name)
    if not (release/'pcb_view_settings.json').exists():
        (release/'pcb_view_settings.json').write_text(json.dumps({'colors':{'stack':'#E8F5F2','hole':'#E8F1FE','mask':'#F1EBFA'}},indent=2),encoding='utf-8')
    for name in ('hole_copper_tables','solder_mask_tables'):
        fields=['PCB编码','项目名称','厂家','测试点','孔类别','测量子列','要求','实测值','单位','原始判定','汇总行','来源文件','Sheet','单元格','公式','诊断']
        filename='pcb_hole_copper_tables.csv' if name=='hole_copper_tables' else 'pcb_solder_mask_tables.csv'
        with (release/filename).open('w',encoding='utf-8-sig',newline='') as stream:
            writer=csv.writer(stream);writer.writerow(fields)
            for row in data['rows']:
                for table in row[name]:
                    for item in table['rows']:
                        for col in table['columns']:
                            info=item['values'].get(col['key'],{})
                            writer.writerow([row.get('pcb_code',''),row.get('project_name',''),row.get('manufacturer',''),item['point'],col.get('hole_type',''),col.get('measurement_column','实测结果'),item['requirement'],info.get('value',''),item['unit'],item['status'],item['is_summary'],table['source_file'],table['sheet'],info.get('cell',''),info.get('formula',''),info.get('diagnostic','')])
    projects={}
    for row in data['rows']:projects.setdefault(row.get('project_name',''),[]).append(row)
    (release/'pcb_report_tree.json').write_text(json.dumps({'projects':[{'project_name':name,'boards':boards} for name,boards in projects.items()]},ensure_ascii=False,indent=2),encoding='utf-8')
    summary={'release':args.version,'pcb_groups':len(data['rows']),'source_files':copied}
    for name in ('hole_copper_tables','solder_mask_tables'):
        summary[name]={'boards':sum(bool(r[name]) for r in data['rows']),'tables':sum(len(r[name]) for r in data['rows']),'rows':sum(len(t['rows']) for r in data['rows'] for t in r[name])}
    (release/'excel_extract_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    shutil.copy2(tool/'v12_用户操作手册.txt',release/'用户操作手册.txt')
    readme=f'''PCB报告数据处理工具 {args.version} 离线版\n\n完整解压，双击 PCB_Report_Tool.exe。\n支持 Windows 10/11 64位；无需 Python 或 Office 插件，运行不联网。\n请保留 _internal、source_files、assets 和同目录数据文件；不要只复制 exe。\n内置文本预览无需 Office，系统打开源文件需已关联 Excel/WPS 等查看器。\n升级前使用“导出数据库”，升级后“导入数据库”可恢复修改、锁定、源文件和设置。\n孔铜厚与阻焊厚度页底部提供“数据采样示意图”，按 Esc 关闭图片。\n请阅读 用户操作手册.txt。\n\n此软件仅供仿真与PCB设计团队使用。\n'''
    (release/'README_离线使用说明.txt').write_text(readme,encoding='utf-8')
    hashes={p.relative_to(release).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in release.rglob('*') if p.is_file()}
    (release/'release_manifest.json').write_text(json.dumps({'built_at':datetime.now().isoformat(),'summary':summary,'sha256':hashes},ensure_ascii=False,indent=2),encoding='utf-8')
    archive=release.parent/(release.name+'.zip')
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for p in sorted(release.rglob('*')):
            if p.is_file():z.write(p,p.relative_to(release).as_posix())
    print(json.dumps({'package':str(archive),'bytes':archive.stat().st_size,**summary},ensure_ascii=False))


if __name__=='__main__':main()
