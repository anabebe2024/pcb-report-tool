"""Resume the compiled patch's interrupted archive copy using bounded memory."""
import json,shutil,zipfile
from pathlib import Path
from build_library_release import manifest_and_zip

def main():
    root=Path(__file__).parent
    empty=root/'PCB_Report_Tool_Offline_v15.8.1_Empty'
    full=root/'PCB_Report_Tool_Offline_v15.8.1_Full'
    bundle=Path('E:/AI_TempFile/pcb_library_release_v15.8.1_20261108_204122/seed_full.zip')
    with zipfile.ZipFile(bundle) as archive:
        meta=json.loads(archive.read('backup_manifest.json'))
        for name in meta['files']:
            target=full/name
            if not target.resolve().is_relative_to(full.resolve()):raise ValueError('备份路径越界')
            target.parent.mkdir(parents=True,exist_ok=True)
            with archive.open(name) as src,target.open('wb') as dst:shutil.copyfileobj(src,dst,1024*1024)
    for folder,kind in [(empty,'empty_or_upgrade'),(full,'full')]:
        result=manifest_and_zip(folder,dict(version='v15.8.1',package_type=kind,validation_store='isolated',image_groups=0 if kind=='empty_or_upgrade' else 104))
        print(json.dumps(result,ensure_ascii=False),flush=True)

if __name__=='__main__':main()
