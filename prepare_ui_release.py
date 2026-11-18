"""Prepare the accepted real UI screenshots and release-specific manual supplement."""
import html,shutil
from pathlib import Path
from PIL import Image,ImageDraw
from build_visual_manual import font_for,wrap_lines

ROOT=Path(__file__).parent
OUT=ROOT/'数据处理工具/发布验证/v15.8.2'

if __name__=='__main__':
    OUT.mkdir(parents=True,exist_ok=True)
    source=ROOT/'数据处理工具/设计预览/20261108_工程测量工作台'
    manual=ROOT/'数据处理工具/用户手册';pictures=manual/'images'
    shots=[('主表_浅色.png','工作台与项目属性','左侧切换六类数据视图；表格默认呈现核心身份与厚度数据。勾选“展开项目属性”查看厂家、日期等字段，所有数据及锁定仍保留。窄窗口切回横向导航。'),
           ('图片审查_浅色.png','测量结果与完整诊断','双击图片数据打开审查。先查看当前层与几何值、曲线；需要详细质量依据时点击“展开质量指标与诊断”。采样轮次切换只改变查看内容，不修改测量。'),
           ('厚度统计_条件侧栏.png','筛选、统计图与来源样本','在左侧勾选条件并生成统计图，右侧查看来源样本。点击直方柱可联动高亮；“还原布局”恢复图表比例，统计条件和数值不变。'),
           ('厚度统计_深色窄窗口.png','窄窗口及外观','窗口较窄时筛选区转到上方，可上下滚动访问全部选项。图表与样本仍可横纵滚动。深浅色、增强对比及减少动态在设置中管理。'),
           ('外观设置_实际弹窗.png','升级与数据保留','关闭旧程序、导出完整备份后更新程序文件。保留原data、library、backups；Full资料包只能在新目录解压，不能覆盖用户库。旧图片不会自动重新识别。')]
    sections=[];pages=[]
    for number,(name,title,text) in enumerate(shots,1):
        filename=f'v1582_{number}.png';shutil.copy2(source/name,pictures/filename)
        sections.append(f'<section><h2>{title}</h2><p>{html.escape(text)}</p><img src="images/{filename}"></section>')
        page=Image.new('RGB',(1654,2339),'white');draw=ImageDraw.Draw(page)
        draw.text((80,70),'PCB工具 v15.8.2 更新操作说明',font=font_for(40,True),fill='#202124');y=160
        for line in wrap_lines(title+'。'+text,font_for(28),1490):draw.text((80,y),line,font=font_for(28),fill='#202124');y+=48
        image=Image.open(source/name).convert('RGB');image.thumbnail((1490,2100-y));page.paste(image,(80,y+24))
        draw.text((80,2250),f'此软件仅供仿真与PCB设计团队使用。 {number}/5',font=font_for(23),fill='#59616c');pages.append(page)
    (manual/'v15.8.2更新说明.html').write_text('<!doctype html><meta charset="utf-8"><title>v15.8.2更新说明</title><style>body{font:16px Microsoft YaHei,sans-serif;line-height:1.8;max-width:1200px;margin:32px auto}img{max-width:100%}section{margin:32px 0}</style><h1>v15.8.2 工作台操作说明</h1>'+''.join(sections)+'<p>UI方法参考unslop，Damir Sokolovsky（@heydamir），CC BY 4.0。未更改测量算法或统计口径。</p>',encoding='utf-8')
    pages[0].save(manual/'v15.8.2更新说明.pdf',save_all=True,append_images=pages[1:],resolution=200)
    index=manual/'index.html';content=index.read_text(encoding='utf-8')
    link='<p><strong>v15.8.2 UI工作台：</strong><a href="v15.8.2更新说明.html">真实截图说明</a> · <a href="v15.8.2更新说明.pdf">更新说明PDF</a></p>'
    if link not in content:index.write_text(content.replace('</h1>','</h1>'+link,1),encoding='utf-8')
    shutil.copy2(source/'完整回归追踪.txt',OUT/'317项回归.txt')
    print(OUT,flush=True)
