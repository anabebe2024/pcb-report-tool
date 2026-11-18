"""Capture actual widgets using a disposable copy restored from the review backup."""
import json,time
from types import SimpleNamespace
from library_store import LibraryStore,digest
from launch_grid_review import application
from validate_grid_sequence import OUT
from build_visual_manual import capture_window
from slice_ui import SliceReview

def settle(app):
    for _ in range(12):app.update();time.sleep(.04)

if __name__=='__main__':
    root=OUT/'截图验证库';store=LibraryStore(root,register=False)
    try:store.import_bundle(OUT/'隔离审核资料备份.zip')
    finally:store.close()
    images=OUT/'screenshots';images.mkdir(exist_ok=True)
    app=application(root);app.geometry('1440x900+20+20');settle(app)
    evidence=[]
    try:
        for sn,title in [('GC202510-2786','标注尺寸归属'),('GC202606-3028','缺层报警保留')]:
            app.filters={'sn_code':{sn}};app._apply_filters();settle(app)
            row=app.filtered_rows[0];table=row['image_stack_tables'][0]
            review=SliceReview(app,row['row_id'],'image_stack',table);settle(app)
            capture_window(review.win).save(images/(title+'.png'))
            evidence.append(dict(sn=sn,matching=table['result']['layer_matching'],rows=[dict(layer=i['layer'],measured=i.get('values'),geometry=i.get('geometry_um')) for i in table['rows']]))
            review.close();settle(app)
        app.filters={};app._apply_filters();settle(app)
        key='image_stack.layer';pos=next(p for p in app._column_positions() if p[0]==key)
        app._grid_header_press(SimpleNamespace(x=pos[2]+pos[3]));app._grid_release(SimpleNamespace(x=pos[2]+pos[3]+60))
        height=app._row_top(1);app._cell_click(SimpleNamespace(x=4,y=height));app._grid_release(SimpleNamespace(y=height+34));settle(app)
        capture_window(app).save(images/'行列拖动_浅色.png')
        app.theme_manager.set_preferences(theme='dark');settle(app);capture_window(app).save(images/'行列拖动_深色.png')
        app.theme_manager.set_preferences(theme='light');app.geometry('980x720+20+20');app._switch_view('all');settle(app)
        idx=0;key='mask.measured';app._start_edit(idx,key);settle(app)
        capture_window(app).save(images/'空白单元格编辑.png');app.edit_widget.event_generate('<Escape>');settle(app)
        (OUT/'实际界面验证.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf8')
    finally:app.destroy()
