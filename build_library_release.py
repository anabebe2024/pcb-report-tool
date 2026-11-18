"""Build v13 empty/upgrade and full-data portable Windows releases, entirely offline."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import zipfile

from library_store import LibraryStore


def manifest_and_zip(folder,summary):
    hashes={}
    for p in folder.rglob('*'):
        if p.is_file() and p!=folder/'release_manifest.json':
            with p.open('rb') as stream:hashes[p.relative_to(folder).as_posix()]=hashlib.file_digest(stream,'sha256').hexdigest()
    (folder/'release_manifest.json').write_text(json.dumps({'built_at':datetime.now().isoformat(),'summary':summary,'sha256':hashes},ensure_ascii=False,indent=2),encoding='utf-8')
    path=folder.parent/(folder.name+'.zip')
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
        for p in sorted(folder.rglob('*')):
            if p.is_file():archive.write(p,p.relative_to(folder).as_posix())
    return {'package':str(path),'bytes':path.stat().st_size,**summary}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--version',default='v13');parser.add_argument('--store',type=Path)
    parser.add_argument('--refresh-program',action='store_true',help='Refresh program/docs only, preserving release data')
    parser.add_argument('--refresh-validation-data',action='store_true',help='Explicitly refresh ONLY a versioned Full release from a temporary validation store')
    args=parser.parse_args()
    if args.refresh_validation_data and (not args.refresh_program or not args.store or not args.store.resolve().is_relative_to(Path(r'E:\AI_TempFile').resolve())):
        raise ValueError('验证资料刷新需要--refresh-program及E盘临时验证库，不允许使用用户工作库')
    root=Path(__file__).resolve().parent;tool=root/'数据处理工具'
    empty=root/f'PCB_Report_Tool_Offline_{args.version}_Empty'
    full=root/f'PCB_Report_Tool_Offline_{args.version}_Full'
    if args.refresh_program:
        for folder in (empty,full):
            manifest=json.loads((folder/'release_manifest.json').read_text(encoding='utf-8'))
            if manifest['summary']['version']!=args.version:raise ValueError('发布目录版本不匹配')
    elif empty.exists() or full.exists():raise FileExistsError('目标发布目录已存在，请指定新版本号')
    work=Path(r'E:\AI_TempFile')/f'pcb_library_release_{args.version}_{datetime.now():%Y%m%d_%H%M%S}'
    work.mkdir(parents=True)
    icon=next((p for p in (tool/'pcb_report_logo.ico',root/'PCB_Report_Tool_Offline_v12.2'/'pcb_report_logo.ico') if p.is_file()),None)
    if icon is None:
        icon=work/'pcb_report_logo.ico'
        with zipfile.ZipFile(root/'PCB_Report_Tool_Offline_v9.zip') as archive:icon.write_bytes(archive.read('pcb_report_logo.ico'))
    env=dict(os.environ,TEMP=str(work),TMP=str(work),PYTHONDONTWRITEBYTECODE='1',PYINSTALLER_CONFIG_DIR=str(work/'config'))
    python=Path(r'D:\AI_Application\venvs\thermal_report_manager\Scripts\python.exe')
    vision=Path(r'D:\AI_Application\venvs\pdf2zh_next\Lib\site-packages')
    subprocess.run([str(python),'-B',str(root/'offline_build_entry.py'),'--noconfirm','--onedir','--windowed','--name','PCB_Report_Tool','--icon',str(icon),
                    '--paths',str(vision),'--hidden-import','cv2','--hidden-import','numpy',
                    '--distpath',str(work/'dist'),'--workpath',str(work/'build'),'--specpath',str(work/'spec'),str(root/'pcb_report_app.py')],cwd=root,env=env,check=True)
    if args.refresh_program:
        for folder in (empty,full):
            summary=json.loads((folder/'release_manifest.json').read_text(encoding='utf-8'))['summary']
            shutil.copytree(work/'dist'/'PCB_Report_Tool',folder,dirs_exist_ok=True)
            if folder==full and args.refresh_validation_data:
                source=LibraryStore(args.store,register=False)
                try:source.export_bundle(work/'validated_full.zip','full',True)
                finally:source.close()
                with zipfile.ZipFile(work/'validated_full.zip') as archive:
                    meta=json.loads(archive.read('backup_manifest.json'))
                    for name in meta['files']:
                        target=folder/name
                        if not target.resolve().is_relative_to(folder.resolve()):raise ValueError('备份路径越界')
                        target.parent.mkdir(parents=True,exist_ok=True)
                        with archive.open(name) as src,target.open('wb') as dst:shutil.copyfileobj(src,dst,1024*1024)
            for source,target in ((root/'assets',folder/'assets'),(tool/'用户手册',folder/'用户手册'),
                                  (tool/'稳健测量验证',folder/'稳健测量验证')):
                shutil.copytree(source,target,dirs_exist_ok=True,
                                ignore=lambda path,names:['交付包校验.json'] if Path(path).name==args.version else [])
            for name in ('IMAGE_METROLOGY.md',f'DELIVERY_{args.version}.md'):
                shutil.copy2(root/'docs'/name,folder/name)
            print(json.dumps(manifest_and_zip(folder,summary),ensure_ascii=False))
        return
    shutil.copytree(work/'dist'/'PCB_Report_Tool',empty)
    shutil.copytree(root/'assets',empty/'assets');shutil.copy2(icon,empty/'pcb_report_logo.ico')
    ocr=Path(r'D:\AI_Application\Tesseract-OCR');(empty/'ocr'/'tessdata').mkdir(parents=True)
    for path in [ocr/'tesseract.exe',*ocr.glob('*.dll')]:shutil.copy2(path,empty/'ocr'/path.name)
    shutil.copy2(ocr/'tessdata'/'eng.traineddata',empty/'ocr'/'tessdata'/'eng.traineddata')
    shutil.copytree(ocr/'tessdata'/'configs',empty/'ocr'/'tessdata'/'configs')
    shutil.copytree(ocr/'doc',empty/'ocr'/'doc')
    shutil.copy2(tool/'用户操作手册入口.txt',empty/'用户操作手册.txt')
    manual=tool/'用户手册'
    if not (manual/'index.html').is_file() or not (manual/'用户操作手册.pdf').is_file():
        raise FileNotFoundError('请先运行 build_visual_manual.py 生成实际截图手册')
    shutil.copytree(manual,empty/'用户手册')
    if (tool/'文档').is_dir():shutil.copytree(tool/'文档',empty/'文档')
    if (tool/'图片模块验证').is_dir():shutil.copytree(tool/'图片模块验证',empty/('历史图片模块验证_v14.0' if args.version!='v14.0' else '图片模块验证'))
    if (tool/'稳健测量验证').is_dir():shutil.copytree(tool/'稳健测量验证',empty/'稳健测量验证')
    shutil.copy2(root/'docs'/'UI_DESIGN_SYSTEM.md',empty/'UI_DESIGN_SYSTEM.md')
    for name in ('IMAGE_METROLOGY.md',f'DELIVERY_{args.version}.md'):
        if (root/'docs'/name).is_file():shutil.copy2(root/'docs'/name,empty/name)
    if (tool/'设计预览').is_dir():shutil.copytree(tool/'设计预览',empty/'设计预览')
    if (tool/'性能验证').is_dir():shutil.copytree(tool/'性能验证',empty/'性能验证')
    readme=f'''PCB报告数据处理工具 {args.version}\n\n双击 PCB_Report_Tool.exe。Windows 10/11 64位，离线运行，无需 Python 或 Office插件。\n内置Excel文本预览、切片原图审查无需 Office，系统打开Excel需有 Excel/WPS 等关联程序。\n\n空库软件包首次启动自动创建 data 和 library。该程序包不带用户数据库，亦可用于覆盖升级程序。\n覆盖升级时更新程序、_internal、ocr、assets和手册，保留原有data、library、backups。\n旧版JSON和source_files首次使用时会先备份，再迁入SQLite项目文件库。\n完整资料包适合解压到全新目录使用，不要用其data覆盖自己的用户库。\n\n导入报告会复制原件到项目文件库；图片导入在同一菜单内，LS与Via各字母组独立入库。\n图片数据双击打开审查，支持人工层号、ROI、比例尺及两点测量。图片模块是模板开发版，未闭合层序保留局部测量，不作计量认证，不自动进入Excel统计。\n导出可选完整备份（含原图）或轻量提取数据包（不含图片原件），缺图可重新导入原图按哈希补齐。\n编辑功能位于“编辑表格”，备份、恢复、回收站和导出位于“数据管理”。\n详细操作请阅读 用户手册/index.html 或 PDF。\n\n此软件仅供仿真与PCB设计团队使用。\n'''
    readme=readme.replace('图片数据双击打开审查','图片数据双击编辑，右键“审查图片组”打开审查')
    (empty/'README_离线使用说明.txt').write_text(readme,encoding='utf-8')
    shutil.copytree(empty,full)
    store=LibraryStore(args.store or tool,register=False)
    try:
        store.migrate_legacy((args.store or tool)/'pcb_report_dataset.json')
        bundle=work/'seed_full.zip';store.export_bundle(bundle,'full',True)
        with zipfile.ZipFile(bundle) as archive:
            meta=json.loads(archive.read('backup_manifest.json'))
            for name in meta['files']:
                target=full/name;target.parent.mkdir(parents=True,exist_ok=True)
                with archive.open(name) as src,target.open('wb') as dst:shutil.copyfileobj(src,dst,1024*1024)
        rows=store.dataset(include_history=False)['rows']
        summary={'version':args.version,'pcb_groups':len(rows),'projects':store.conn.execute('SELECT COUNT(*) FROM projects').fetchone()[0],
                 'original_files':store.conn.execute('SELECT COUNT(*) FROM sources').fetchone()[0],
                 'missing_originals':sum(not store.source(r[0])['available'] for r in store.conn.execute('SELECT id FROM sources')),
                 'migration_issues':len(store.get_state('migration_report',{}).get('issues',[]))}
        summary['image_groups']=sum(len(row.get(key,[])) for row in rows for key in ('image_stack_tables','image_via_tables'))
        # Expose the original migration backup when this is the initial conversion.
        migration=store.get_state('migration_report',{}).get('backup')
        if migration and Path(migration).is_file():
            (full/'backups').mkdir(exist_ok=True);shutil.copy2(migration,full/'backups'/Path(migration).name)
    finally:store.close()
    print(json.dumps(manifest_and_zip(empty,{'version':args.version,'package_type':'empty_or_upgrade','pcb_groups':0}),ensure_ascii=False))
    print(json.dumps(manifest_and_zip(full,{'package_type':'full',**summary}),ensure_ascii=False))


if __name__=='__main__':main()
