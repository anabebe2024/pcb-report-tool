"""Create a private release-validation store and a recoverable source snapshot."""
import json,shutil,sqlite3,zipfile
from pathlib import Path
from library_store import digest

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'数据处理工具/发布验证/v15.8.6'
STAGE=Path('E:/AI_TempFile/pcb_v1586_validation')


def main():
    if STAGE.exists():raise FileExistsError(STAGE)
    OUT.mkdir(parents=True,exist_ok=True)
    source=ROOT/'PCB_Report_Tool_Offline_v15.8.5_Full'
    with zipfile.ZipFile(OUT/'修改前源码.zip','w',zipfile.ZIP_DEFLATED) as archive:
        for name in ('image_preview_cache.py','slice_ui.py','slice_library.py','slice_vision.py','managed_library_ui.py','measurement_ui.py','pcb_report_app.py','library_store.py'):
            archive.write(ROOT/name,name)
    before=digest(ROOT/'数据处理工具/data/pcb_library.sqlite')
    (STAGE/'data').mkdir(parents=True)
    with sqlite3.connect((source/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(STAGE/'data/pcb_library.sqlite') as dst:src.backup(dst)
    shutil.copytree(source/'library',STAGE/'library')
    assert digest(ROOT/'数据处理工具/data/pcb_library.sqlite')==before
    (OUT/'原库保护.json').write_text(json.dumps(dict(working_sha256=before,stage=str(STAGE)),indent=2),encoding='utf8')
    print('READY',STAGE,flush=True)


if __name__=='__main__':main()
