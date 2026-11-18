"""Release notes with actual accepted UI screenshots, using installed offline tools."""
import html,shutil
from PIL import Image,ImageDraw
from build_visual_manual import font_for,wrap_lines
from prepare_release_v1585 import ROOT,OUT


def main():
    manual=ROOT/'数据处理工具/用户手册';pictures=manual/'images';pictures.mkdir(exist_ok=True)
    audit=ROOT/'数据处理工具/样本评估/20261117_横向叠层对照'
    self_audit=ROOT/'数据处理工具/样本评估/20261117_用户自测工作台'
    cases=[(audit/'01_报告与真实AB组对照.png','横向叠层对照','总汇总表和图片叠层按组横向排列。报告和各组共用Metal／Dielectric层序；缺项不挤占后续层。报告上下阻焊位置留空，不复制图片的25μm替代值。'),
           (audit/'03_简洁配置.png','详细／简洁模式','顶部切换详细／简洁；右键表格或切换按钮进入配置。勾选表示简洁模式隐藏，规则按类别应用于所有图片组。支持搜索、空格键切换、预览、保存与Esc放弃。手动隐藏列仅作用于选中通道。'),
           (audit/'05_窄窗口.png','定位、编辑和恢复显示','表格支持整行整列、Ctrl和Shift选区，右键编辑空白字段并拖动行高列宽。还原隐藏项只恢复手动隐藏；复原显示清除筛选并回到详细模式，保留简洁模板。隐藏字段上的筛选会提示，可单独清除。'),
           (self_audit/'image_stack_用户自测工具栏.png','审查子表与自测','选择右侧候选可在原图定位证据。用户自测工具栏通过自定义测量框选原图区域，进入独立工作台。子表和全组中间表可编辑、移动及选源；确认应用后主汇总表才更新。'),
           (self_audit/'image_via_手动画平行线_演示.png','自定义测量与升级','工作台支持自动轮廓、两点和两条平行线的垂直距离。缺少校准只记录像素；手动数据明确标识来源。更新软件前关闭旧程序并备份，使用空库升级包，保留data、library、backups；完整包只能解压到新目录。')]
    sections=[];pages=[]
    for n,(source,title,text) in enumerate(cases,1):
        name=f'v1585_{n}.png';shutil.copy2(source,pictures/name)
        sections.append(f'<section><h2>{n}. {html.escape(title)}</h2><p>{html.escape(text)}</p><img src="images/{name}"></section>')
        page=Image.new('RGB',(1654,2339),'white');draw=ImageDraw.Draw(page);draw.text((80,70),'PCB工具 v15.8.5 更新操作说明',font=font_for(40,True),fill='#202124');y=155
        for line in wrap_lines(title+'。'+text,font_for(28),1490):draw.text((80,y),line,font=font_for(28),fill='#202124');y+=48
        with Image.open(source) as original:
            shot=original.convert('RGB');shot.thumbnail((1490,2100-y));page.paste(shot,(80,y+24))
        draw.text((80,2250),f'此软件仅供仿真与PCB设计团队使用。 {n}/{len(cases)}',font=font_for(23),fill='#59616c');pages.append(page)
    note='<p>截图来自实际运行的开发验收界面，手动画线示例未提交到正式资料。历史红色异常按原样保留；本版不自动重算用户图片。启动时仅精简显示缓存，完整识别证据仍在图片审查按需读取。</p>'
    (manual/'v15.8.5更新说明.html').write_text('<!doctype html><meta charset="utf-8"><title>v15.8.5操作说明</title><style>body{font:16px Microsoft YaHei;line-height:1.8;max-width:1250px;margin:32px auto}img{max-width:100%}section{margin:32px 0}</style><h1>v15.8.5 更新操作说明</h1>'+note+''.join(sections),encoding='utf8')
    pages[0].save(manual/'v15.8.5更新说明.pdf',save_all=True,append_images=pages[1:],resolution=200)
    index=manual/'index.html';content=index.read_text(encoding='utf8');link='<p><strong>v15.8.5：</strong><a href="v15.8.5更新说明.html">简洁模式、横向对照与自测（真实截图）</a> · <a href="v15.8.5更新说明.pdf">PDF</a></p>'
    if link not in content:index.write_text(content.replace('</h1>','</h1>'+link,1),encoding='utf8')
    print('操作说明HTML/PDF已生成',flush=True)


if __name__=='__main__':main()
