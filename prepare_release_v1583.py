"""Stage a new release from a read-only frozen store; never touch the working library."""
import html,json,shutil,sqlite3,time
from pathlib import Path
from PIL import Image,ImageDraw
from build_visual_manual import font_for,wrap_lines
from library_store import LibraryStore
from slice_library import reprocess

ROOT=Path(__file__).parent
OUT=ROOT/'数据处理工具/发布验证/v15.8.3'
STAGE=Path('E:/AI_TempFile/pcb_v1583_validation')
SOURCE=ROOT/'PCB_Report_Tool_Offline_v15.8.2_Full'
AUDIT=ROOT/'数据处理工具/样本评估/20261109_尺寸标注直读修复'


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    if STAGE.exists():raise FileExistsError('发布验证副本已存在，禁止覆盖')
    (STAGE/'data').mkdir(parents=True)
    print('复制冻结版资料到隔离副本',flush=True)
    with sqlite3.connect((SOURCE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(STAGE/'data/pcb_library.sqlite') as dst:src.backup(dst)
    shutil.copytree(SOURCE/'library',STAGE/'library')
    known=set()
    with sqlite3.connect((AUDIT/'审核库/data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as c:
        for key in ('image_stack_tables','image_via_tables'):
            for raw, in c.execute("SELECT json_extract(j.value,'$.files') FROM reports r,json_each(r.data,?) j",('$.'+key,)):
                known.update(f['sha256'] for f in json.loads(raw).values())
    store=LibraryStore(STAGE,register=False);updated=[];start=time.perf_counter()
    try:
        targets=[]
        for rid,gid,raw in store.conn.execute("SELECT report_id,group_id,json_object('files',json_extract(data,'$.files'),'guides',json_extract(data,'$.result.guides'),'title',json_extract(data,'$.title')) FROM image_group_view_cache"):
            t=json.loads(raw)
            if any(f['sha256'] in known for f in t['files'].values()):targets.append((rid,gid,t))
        assert len(targets)==12,len(targets)
        for index,(rid,gid,t) in enumerate(targets,1):
            print('重新识别',index,len(targets),t['title'],gid,flush=True)
            result=reprocess(store,rid,gid,t.get('guides') or {})
            updated.append(dict(report=rid,group=gid,title=t['title'],engine=result['result']['engine_version']))
        (OUT/'资料更新.json').write_text(json.dumps(dict(groups=updated,seconds=time.perf_counter()-start),ensure_ascii=False,indent=2),encoding='utf8')
    finally:store.close()
    manual=ROOT/'数据处理工具/用户手册';pictures=manual/'images';sections=[];pages=[]
    cases=[(AUDIT/'E1_微米_实际界面.png','有标注照片直接读数','导入后先判定尺寸标注。尺寸线和层序确定归属，已标注的微米、毫米、mil等值换算入主值，几何列留空；未知单位保留原文。'),
           (AUDIT/'E1_mil_实际界面.png','单位与数据来源','右下角可切换长度单位。换算只改变显示，统计样本和内部微米值不变。原图上的标注不改写。'),
           (AUDIT/'阻焊25替代_实际界面.png','阻焊25μm替代','整组层序通过后，未检出可靠阻焊值以红字25μm显示，明确异常替代、非实测，默认不进入统计。不会用替代值填写几何列。'),
           (ROOT/'数据处理工具/样本评估/20261109_统一发布判定与候选确认/交付审核/候选值_确认前.png','确认推荐值并锁定','仅候选不是自动合格实测。核对原图后点击确认推荐值并锁定，或手工修改后锁定；保存来源与确认记录。仅打开编辑框或普通锁定不构成确认。'),
           (ROOT/'数据处理工具/样本评估/20261109_统一发布判定与候选确认/交付审核/Metal4_第三轮通过.png','三轮采样与升级','首轮不平行允许后轮独立检查；最多三轮，第三轮默认保留首次扫描20%。局部代表厚度不等于整层最薄值。升级保留data、library、backups，旧图不自动重算。')]
    for n,(source,title,text) in enumerate(cases,1):
        name=f'v1583_{n}.png';shutil.copy2(source,pictures/name)
        sections.append(f'<section><h2>{html.escape(title)}</h2><p>{html.escape(text)}</p><img src="images/{name}"></section>')
        page=Image.new('RGB',(1654,2339),'white');draw=ImageDraw.Draw(page)
        draw.text((80,70),'PCB工具 v15.8.3 更新操作说明',font=font_for(40,True),fill='#202124');y=160
        for line in wrap_lines(title+'。'+text,font_for(28),1490):draw.text((80,y),line,font=font_for(28),fill='#202124');y+=48
        with Image.open(source) as image:
            shot=image.convert('RGB');shot.thumbnail((1490,2100-y));page.paste(shot,(80,y+24))
        draw.text((80,2250),f'此软件仅供仿真与PCB设计团队使用。 {n}/{len(cases)}',font=font_for(23),fill='#59616c');pages.append(page)
    (manual/'v15.8.3更新说明.html').write_text('<!doctype html><meta charset="utf-8"><title>v15.8.3更新说明</title><style>body{font:16px Microsoft YaHei;max-width:1200px;margin:32px auto;line-height:1.8}img{max-width:100%}</style><h1>v15.8.3 图片测量操作说明</h1>'+''.join(sections),encoding='utf8')
    pages[0].save(manual/'v15.8.3更新说明.pdf',save_all=True,append_images=pages[1:],resolution=200)
    index=manual/'index.html';content=index.read_text(encoding='utf8').replace('当前小版本v15.8.1','历史小版本v15.8.1')
    link='<p><strong>v15.8.3：</strong><a href="v15.8.3更新说明.html">图片测量修复与实际截图</a> · <a href="v15.8.3更新说明.pdf">更新说明PDF</a></p>'
    if link not in content:index.write_text(content.replace('</h1>','</h1>'+link,1),encoding='utf8')
    shutil.copy2(AUDIT/'阻焊修复回归.txt',OUT/'369项回归.txt')
    print('READY',STAGE,flush=True)


if __name__=='__main__':main()
