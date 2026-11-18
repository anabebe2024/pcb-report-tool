"""Synchronize final evidence, rebuild ZIP manifests, and verify every packaged file."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import zipfile

from build_library_release import manifest_and_zip
from library_store import APP_VERSION


def main():
    root=Path(__file__).resolve().parent;evidence=root/'数据处理工具'/'稳健测量验证'
    shutil.copy2(root/f'PCB_Report_Tool_Offline_{APP_VERSION}_Full_迁移验收报告.json',evidence/APP_VERSION/'升级迁移验收.json')
    results=[]
    for suffix in ('Empty','Full'):
        folder=root/f'PCB_Report_Tool_Offline_{APP_VERSION}_{suffix}'
        summary=json.loads((folder/'release_manifest.json').read_text(encoding='utf-8'))['summary']
        assert summary['version']==APP_VERSION
        shutil.copytree(evidence,folder/'稳健测量验证',dirs_exist_ok=True,
                        ignore=lambda path,names:['交付包校验.json'] if Path(path).name==APP_VERSION else [])
        shutil.copytree(root/'数据处理工具'/'用户手册',folder/'用户手册',dirs_exist_ok=True)
        shutil.copytree(root/'数据处理工具'/'设计预览',folder/'设计预览',dirs_exist_ok=True)
        if (root/'数据处理工具'/'性能验证').is_dir():
            shutil.copytree(root/'数据处理工具'/'性能验证',folder/'性能验证',dirs_exist_ok=True)
        shutil.copy2(root/'docs'/'UI_DESIGN_SYSTEM.md',folder/'UI_DESIGN_SYSTEM.md')
        shutil.copy2(root/'docs'/f'DELIVERY_{APP_VERSION}.md',folder/f'DELIVERY_{APP_VERSION}.md')
        package=manifest_and_zip(folder,summary);path=Path(package['package'])
        with zipfile.ZipFile(path) as archive:
            manifest=json.loads(archive.read('release_manifest.json'));names=set(archive.namelist())
            assert names==set(manifest['sha256'])|{'release_manifest.json'}
            for name,digest in manifest['sha256'].items():
                assert hashlib.sha256(archive.read(name)).hexdigest()==digest,name
            if suffix=='Empty':assert not any(n.startswith(('data/','library/','backups/')) for n in names)
            html=archive.read('用户手册/index.html').decode('utf-8')
            pictures=re.findall(r'<img src="([^"]+)"',html);assert len(pictures)>=40
            assert all('用户手册/'+name in names for name in pictures)
            assert archive.read('用户手册/用户操作手册.pdf').startswith(b'%PDF')
        results.append({**package,'files_verified':len(names),'manual_screenshots':len(pictures),
                        'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    report={'verified_at':datetime.now().isoformat(),'packages':results,
            'limit':'本机离线与路径迁移验证；未使用独立实体电脑或洁净虚拟机。'}
    (evidence/APP_VERSION/'交付包校验.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
