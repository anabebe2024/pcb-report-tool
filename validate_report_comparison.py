"""Real import/comparison acceptance; never opens the user's working database."""
import argparse
import json
from pathlib import Path
import shutil
import time
from unittest.mock import patch

import pcb_report_app as gui
from library_store import LibraryStore,digest
from slice_library import import_images
from build_visual_manual import capture_window


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--scratch',type=Path,required=True);parser.add_argument('--source',type=Path,required=True);args=parser.parse_args()
    assert args.scratch.resolve().is_relative_to(Path(r'E:\AI_TempFile').resolve()) and not args.scratch.exists()
    assert args.source.resolve().is_relative_to(Path(r'E:\AI_TempFile').resolve())
    root=Path(__file__).parent;output=root/'数据处理工具/报告比较验证/v15.8';output.mkdir(parents=True,exist_ok=True)
    source=LibraryStore(args.source,register=False)
    try:
        parent=next(r for r in source.dataset(include_history=False)['rows'] if r.get('sn_code')=='GC202508-2690')
        reports=parent['source_files'];assert len(reports)==2
        store=LibraryStore(args.scratch,register=False)
        result=store.import_reports(reports);assert result['imported']==2 and not result['failed']
        rows=store.dataset(include_history=False)['rows'];assert len(rows)==2
        samples=root/'PCB切片样本图/PCB切片数据_20261019/PCB切片数据_20261019'
        parent=next(r for r in rows if r.get('hole_copper_tables'))
        item=parent['hole_copper_tables'][0]['rows'][0];col=next(iter(item['values']))
        key=f"{parent['row_id']}|hole|{item['item_id']}|hole.{col}"
        store.set_state('overrides',{'cells':{key:{'value':'999','locked':True}}});store.close()
        with patch.object(gui,'dataset_path',return_value=args.scratch/gui.DATASET_NAME):app=gui.PcbReportApp()
        try:
            app.geometry('1440x900+10+10');app._switch_view('all');app.update()
            completed=[];question_count=0
            app._run_library_task('验证报告日期归属选择',lambda s:import_images(s,[*samples.glob('*-LS-L10-A*.jpg'),*samples.glob('*-Via-C1.jpg')]),completed.append)
            start=time.perf_counter()
            while app._busy:
                app.update();time.sleep(.005)
                for candidate in list(app.winfo_children()):
                    if candidate.winfo_class()=='Toplevel' and candidate.title()=='选择图片组归属':
                        capture_window(candidate).save(output/'按报告日期选择归属.png')
                        assert not candidate.parent_choice_tree.selection()
                        iid=next(k for k,v in candidate.parent_choice_targets.items() if v==parent['row_id'])
                        candidate.parent_choice_tree.selection_set(iid);candidate.parent_choice_tree.event_generate('<<TreeviewSelect>>');app.update();candidate.parent_choice_confirm.invoke();question_count+=1
                if time.perf_counter()-start>180:raise TimeoutError('parent choice')
            assert completed and not completed[0]['failed'] and question_count==2
            assert len(app.rows)==2
            capture_window(app).save(output/'同SN报告独立录入.png')
            baseline=digest(app.store.db_path);overrides=app.store.get_state('overrides',{})
            win=app._open_report_comparison('GC202508-2690');win.geometry('1440x900+10+10');app.update()
            assert len(win.comparison_tabs.tabs())==6
            assert len(win.comparison_rows)==2
            assert any(v.get('raw')=='999' for rec in win.comparison_records['hole_copper_tables'] for v in rec['values'].values())
            for index in (0,2,4,5):
                win.comparison_tabs.select(index);app.update();capture_window(win).save(output/f'比较_{index}.png')
            win.destroy();app.update()
            assert app.store.get_state('overrides',{})==overrides and digest(app.store.db_path)==baseline
            source_rid=parent['row_id'];target_rid=next(r['row_id'] for r in app.rows if r['row_id']!=source_rid)
            table=next(r for r in app.rows if r['row_id']==source_rid)['image_stack_tables'][0]
            app._switch_view('image_stack');app.update()
            idx=next(i for i,v in enumerate(app.visual_rows) if v['row']['row_id']==source_rid and v.get('children',{}).get('image_stack'))
            app.selection={app._cell_key(idx,'image_stack.measured')};app._change_image_parent();app.update()
            chooser=next(w for w in app.winfo_children() if w.winfo_class()=='Toplevel' and w.title()=='选择图片组归属')
            iid=next(k for k,v in chooser.parent_choice_targets.items() if v==target_rid)
            chooser.parent_choice_tree.selection_set(iid);chooser.parent_choice_tree.event_generate('<<TreeviewSelect>>');app.update()
            capture_window(chooser).save(output/'导入后更换父组.png');chooser.parent_choice_confirm.invoke()
            start=time.perf_counter()
            while app._busy:
                app.update();time.sleep(.005)
                if time.perf_counter()-start>120:raise TimeoutError('move group')
            assert any(t['table_id']==table['table_id'] for r in app.rows if r['row_id']==target_rid for t in r.get('image_stack_tables',[]))
            assert app.store.get_state('overrides')['cells'][key]['locked']
            moved=app._open_report_comparison('GC202508-2690');moved.comparison_tabs.select(4);app.update();capture_window(moved).save(output/'更换归属后比较.png');moved.destroy()
            result=dict(independent_reports=2,categories=5,tabs=6,locked_effective_value=True,comparison_mutated_database=False,parent_choice_dialogs=question_count,group_reassignment=True)
        finally:app.destroy()
        with patch.object(gui,'dataset_path',return_value=args.source/gui.DATASET_NAME):app=gui.PcbReportApp()
        try:
            win=app._open_report_comparison('GC202508-2690');app.update()
            assert len(win.comparison_rows)>=3
            assert len({r['_parent_id'] for r in win.comparison_rows})==1
            capture_window(win).save(output/'旧合组按报告来源展开.png')
            result['legacy_source_expansion']=len(win.comparison_rows);win.destroy()
        finally:app.destroy()
        (output/'验收结果.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result),flush=True)
    finally:source.close()


if __name__=='__main__':main()
