"""Copy the frozen full library for validation; never reprocess the working library."""
import json,shutil,sqlite3,zipfile
from pathlib import Path
from library_store import digest,LibraryStore

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'数据处理工具/发布验证/v15.8.5'
STAGE=Path('E:/AI_TempFile/pcb_v1585_validation')


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    if STAGE.exists():raise FileExistsError('隔离发布库已存在，不覆盖')
    previous=ROOT/'PCB_Report_Tool_Offline_v15.8.4_Full'
    before=digest(ROOT/'数据处理工具/data/pcb_library.sqlite')
    with zipfile.ZipFile(OUT/'性能修改前源码.zip','w',zipfile.ZIP_DEFLATED) as z:
        for name in ('comparison_ui.py','grid_editing.py','measurement_ui.py','slice_ui.py','library_store.py'):z.write(ROOT/name,name)
    (STAGE/'data').mkdir(parents=True)
    with sqlite3.connect((previous/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(STAGE/'data/pcb_library.sqlite') as dst:src.backup(dst)
    shutil.copytree(previous/'library',STAGE/'library')
    with sqlite3.connect(STAGE/'data/pcb_library.sqlite') as db:assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    assert digest(ROOT/'数据处理工具/data/pcb_library.sqlite')==before
    (OUT/'原库保护.json').write_text(json.dumps({'working_sha256':before,'stage':str(STAGE),'previous_database_sha256':digest(previous/'data/pcb_library.sqlite')},indent=2),encoding='utf8')
    print('READY',STAGE,flush=True)


if __name__=='__main__':main()
