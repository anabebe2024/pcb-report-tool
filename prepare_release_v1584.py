"""Prepare an isolated full-data patch release without changing the working store."""
import html,json,shutil,sqlite3
from pathlib import Path
from library_store import LibraryStore,digest
from slice_library import reprocess
from build_visual_manual import font_for,wrap_lines
from PIL import Image,ImageDraw

ROOT=Path(__file__).parent
STAGE=Path('E:/AI_TempFile/pcb_v1584_validation')
OUT=ROOT/'数据处理工具/发布验证/v15.8.4'
AUDIT=ROOT/'数据处理工具/样本评估/20261109_表格与标注层序优化'

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    if STAGE.exists():raise FileExistsError('隔离库已存在，禁止覆盖')
    source=ROOT/'PCB_Report_Tool_Offline_v15.8.3_Full'
    before=digest(ROOT/'数据处理工具/data/pcb_library.sqlite')
    (STAGE/'data').mkdir(parents=True)
    print('备份冻结资料到隔离发布库',flush=True)
    with sqlite3.connect((source/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(STAGE/'data/pcb_library.sqlite') as dst:src.backup(dst)
    shutil.copytree(source/'library',STAGE/'library')
    store=LibraryStore(STAGE,register=False)
    try:
        targets=store.conn.execute("SELECT report_id,group_id,json_extract(data,'$.result.guides') FROM image_group_view_cache WHERE json_extract(data,'$.result.pcb_key')=? AND json_extract(data,'$.title')=? AND json_extract(data,'$.kind')='image_stack'",('GC202510-2786','B')).fetchall()
        assert len(targets)==1
        for rid,gid,raw in targets:
            print('更新已审核的标注识别结果',flush=True)
            t=reprocess(store,rid,gid,json.loads(raw) if raw else {})
            assert t['result']['layer_matching']['state']=='passed'
            assert t['result']['layer_matching']['unique']==4
        assert store.conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    finally:store.close()
    assert digest(ROOT/'数据处理工具/data/pcb_library.sqlite')==before
    (OUT/'原库保护.json').write_text(json.dumps({'working_sha256':before,'unchanged':True,'stage':str(STAGE)},indent=2),encoding='utf8')
    manual=ROOT/'数据处理工具/用户手册';sections=[];pages=[]
    cases=[('整列多选.png','整列与多列选择','单击表头选择整列，Ctrl切换不连续多列，Shift连续范围选择。排序和筛选从表头右键菜单进入。'),
           ('整行多选.png','整行选择与隐藏','点击序号区选整条子行，Ctrl或Shift多选。“编辑表格→隐藏所选行／列”作用于当前选区；“还原隐藏项”恢复当前视图行列。隐藏不删除数据，不改变统计口径。'),
           ('空白单元格编辑.png','空白编辑与尺寸拖动','右键编辑或双击编辑。补位空白有效提交才创建人工行，取消不创建。拖动表头边界调整列宽，序号区行边界调整行高；双击边界自适应。图片子行右键“审查图片组”打开审查。'),
           ('标注尺寸归属.png','标注照片与层序校验','尺寸标注照片直接读取值和层序，不运行几何测厚。尺寸线、材料标签与真实边界共同修复暗铜碎片拆层。几何列留空。缺层仍报警并暂停整组统计，不强行补层。')]
    for n,(file,title,text) in enumerate(cases,1):
        name=f'v1584_{n}.png';shutil.copy2(AUDIT/'screenshots'/file,manual/'images'/name)
        sections.append(f'<h2>{html.escape(title)}</h2><p>{html.escape(text)}</p><img src="images/{name}">')
        page=Image.new('RGB',(1654,2339),'white');draw=ImageDraw.Draw(page);y=70
        for line in wrap_lines('v15.8.4 '+title+'。'+text,font_for(30),1490):draw.text((80,y),line,font=font_for(30),fill='#202124');y+=48
        with Image.open(AUDIT/'screenshots'/file) as im:
            shot=im.convert('RGB');shot.thumbnail((1490,2100-y));page.paste(shot,(80,y+24))
        draw.text((80,2250),f'此软件仅供仿真与PCB设计团队使用。 {n}/{len(cases)}',font=font_for(23),fill='#59616c');pages.append(page)
    (manual/'v15.8.4更新说明.html').write_text('<!doctype html><meta charset="utf-8"><title>v15.8.4操作说明</title><style>body{font:16px Microsoft YaHei;max-width:1200px;margin:32px auto;line-height:1.8}img{max-width:100%}</style><h1>v15.8.4 更新操作说明</h1>'+''.join(sections),encoding='utf8')
    pages[0].save(manual/'v15.8.4更新说明.pdf',save_all=True,append_images=pages[1:],resolution=200)
    index=manual/'index.html';content=index.read_text(encoding='utf8')
    link='<p><strong>v15.8.4：</strong><a href="v15.8.4更新说明.html">行列编辑与标注层序（实际截图）</a> · <a href="v15.8.4更新说明.pdf">PDF</a></p>'
    if link not in content:index.write_text(content.replace('</h1>','</h1>'+link,1),encoding='utf8')
    shutil.copy2(AUDIT/'最终回归.txt',OUT/'发布前回归.txt')
    print('READY',STAGE,flush=True)

if __name__=='__main__':main()
