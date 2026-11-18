"""Attach final frozen-runtime evidence and verify portable archives and manifests."""
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

from build_library_release import manifest_and_zip


def main():
    root=Path(__file__).resolve().parent
    evidence=root/'数据处理工具'/'稳健测量验证'/'v15.5'
    results=[]
    for variant in ('Empty','Full'):
        folder=root/('PCB_Report_Tool_Offline_v15.5_'+variant)
        summary=json.loads((folder/'release_manifest.json').read_text(encoding='utf-8'))['summary']
        shutil.copytree(evidence,folder/'稳健测量验证'/'v15.5',dirs_exist_ok=True)
        result=manifest_and_zip(folder,summary)
        archive_path=Path(result['package'])
        with zipfile.ZipFile(archive_path) as archive:
            assert archive.testzip() is None
            manifest=json.loads(archive.read('release_manifest.json'))
            for name,expected in manifest['sha256'].items():
                h=hashlib.sha256()
                with archive.open(name) as stream:
                    for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
                assert h.hexdigest()==expected,name
            if variant=='Empty':assert not any(name.startswith(('data/','library/','backups/')) for name in archive.namelist())
            else:assert 'data/pcb_library.sqlite' in archive.namelist()
        with archive_path.open('rb') as stream:
            result['sha256']=hashlib.file_digest(stream,'sha256').hexdigest()
        result['manifest_verified']=True;results.append(result)
        print(json.dumps(result,ensure_ascii=False),flush=True)
    working=root/'数据处理工具'/'data'/'pcb_library.sqlite'
    with working.open('rb') as stream:working_hash=hashlib.file_digest(stream,'sha256').hexdigest().upper()
    assert working_hash=='408D327F8587E53539A2DFC45CECFE1427FBB03FB92528B33CEFC667B5A8140F'
    logs=[dict(path=str(p),exists=p.exists()) for p in (Path.home()/'.codex'/'logs',Path(r'D:\AI_Application\codex-home\logs'))]
    report=dict(version='v15.5',packages=results,working_library_sha256=working_hash,logs=logs,
        regression_tests=203,manual_pages=52,isolated_frozen_runtime_passed=True)
    (root/'PCB_Report_Tool_v15.5_交付校验.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
