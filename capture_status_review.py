"""Validate overview display on an unchanged legacy review backup, without recognition."""
import json,time
from pathlib import Path
from unittest.mock import patch
from library_store import LibraryStore
from launch_grid_review import application
from build_visual_manual import capture_window
from slice_ui import SliceReview

OUT=Path(__file__).parent/'数据处理工具/样本评估/20261112_审查状态一致性'

if __name__=='__main__':
    OUT.mkdir(parents=True,exist_ok=True);root=OUT/'截图隔离库';store=LibraryStore(root,register=False)
    try:store.import_bundle(OUT.parent/'20261111_固定层序模板/隔离审核资料.zip')
    finally:store.close()
    app=application(root)
    def settle():
        for _ in range(10):app.update();time.sleep(.04)
    try:
        settle();row=app.filtered_rows[0];table=row['image_stack_tables'][0]
        with patch('slice_library.process_group',side_effect=AssertionError('No recognition for a display fix')):
            review=SliceReview(app,row['row_id'],'image_stack',table);settle()
            overview=review.open_overview();settle()
            statuses={r['layer']:overview.tree.item(r['item_id'],'values')[1] for r in table['rows']}
            assert all('图中标注' in status and '读取失败' not in status for layer,status in statuses.items() if not layer.startswith('SolderMask'))
            capture_window(overview.win).save(OUT/'全组位置审查_修复后.png')
            (OUT/'状态验证.json').write_text(json.dumps(dict(statuses=statuses,recognition_run=False),ensure_ascii=False,indent=2),encoding='utf8')
            overview.close();review.close()
    finally:app.destroy()
