"""Apply the actual upgrade program over a disposable old-version library and relocate it."""
import json,os,shutil,subprocess
from pathlib import Path
from unittest.mock import patch
from library_store import LibraryStore,digest
from test_library_store import workbook
from verify_library_migration import run_exe
from prepare_concurrency_validation import ROOT,OUT


def main():
    root=Path('E:/AI_TempFile/pcb_v1586_upgrade_acceptance')
    if root.exists():raise FileExistsError(root)
    root.mkdir();home=root/'software';original=root/'report.xlsx';workbook(original)
    shutil.copytree(ROOT/'PCB_Report_Tool_Offline_v15.8.5_Empty',home)
    store=LibraryStore(home,register=False)
    store.import_reports([original]);row=store.dataset(include_history=False)['rows'][0];rid=row['row_id'];sid=row['source_ids'][0]
    key=f'{rid}|parent|0|manufacturer';store.set_state('overrides',{'cells':{key:{'value':'升级验证厂家','locked':True}}})
    store.set_state('view',{'presentation':{'mode':'compact','hidden':['image_stack.method']},'upgrade_custom':123})
    store.set_state('sn_migration_checked',True);store.save_note('report',rid,'升级迁移验证备注');store.close()
    actual_popen=subprocess.Popen
    def hidden_popen(*args,**kwargs):
        startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=0
        return actual_popen(*args,**kwargs,startupinfo=startup)
    result={}
    with patch('verify_library_migration.subprocess.Popen',side_effect=hidden_popen):result['old_gui_seconds']=run_exe(home,root)
    before=digest(home/'data/pcb_library.sqlite');shutil.copytree(ROOT/'PCB_Report_Tool_Offline_v15.8.6_Empty',home,dirs_exist_ok=True)
    assert digest(home/'data/pcb_library.sqlite')==before;result['overlay_preserved_database_bytes']=True
    with patch('verify_library_migration.subprocess.Popen',side_effect=hidden_popen):result['upgraded_gui_seconds']=run_exe(home,root)
    moved=root/'relocated';shutil.copytree(home,moved);original.rename(root/'retired_input.xlsx')
    with LibraryStore(moved,register=False).conn as db:db.execute("UPDATE sources SET original_path='X:/missing/original.xlsx'")
    with patch('verify_library_migration.subprocess.Popen',side_effect=hidden_popen):result['relocated_gui_seconds']=run_exe(moved,root)
    store=LibraryStore(moved,register=False)
    try:
        assert store.get_state('overrides')['cells'][key]=={'value':'升级验证厂家','locked':True}
        assert store.get_note('report',rid)=='升级迁移验证备注'
        assert store.get_state('view')['upgrade_custom']==123
        assert store.get_state('view')['presentation']['mode']=='compact'
        assert store.source(sid)['available'] and store.source(sid)['markdown_available']
        assert digest(store.source(sid)['absolute_path'])==digest(root/'retired_input.xlsx')
        result.update(locks_notes_settings_preserved=True,relative_excel_and_markdown_available=True)
        for mode in ('full','light'):
            bundle=root/(mode+'.zip');store.export_bundle(bundle,mode);receiver=LibraryStore(root/(mode+'_restore'),register=False)
            try:
                receiver.import_bundle(bundle);assert receiver.get_state('overrides')['cells'][key]['locked']
                assert receiver.get_state('view')['upgrade_custom']==123
                assert receiver.source(sid)['available']==(mode=='full')
            finally:receiver.close()
        result['full_and_light_restore']=True
    finally:store.close()
    (OUT/'实际升级覆盖与迁移.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
