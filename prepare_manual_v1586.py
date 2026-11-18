"""Append local, actual-UI instructions for the background execution release."""
import html,shutil
from prepare_concurrency_validation import ROOT,OUT


def main():
    manual=ROOT/'数据处理工具/用户手册';pictures=manual/'images';pictures.mkdir(exist_ok=True)
    cases=[('运行性能设置.png','选择运行性能','设置 → 运行性能。默认自动；低配置或希望降低资源争抢时选择低资源，点击保存。从下一次识别任务生效。低资源模式可能延长识别耗时。'),
           ('light_图片审查.png','图片审查与重新识别','图片在后台解码缩放。切图仅显示当前请求，等待期间保留测量数据和加载提示。重新识别使用独立计算进程，任务完成后刷新表格。锁定值保留，解锁后的自动字段可更新。'),
           ('dark_图片审查.png','主题、数据与迁移','深浅主题和测量证据开关保持原有用法。多线程和计算进程不改变层序、校准、标注优先和统计规则。完整与轻量备份继续保留人工修改及设置。')]
    sections=[]
    for filename,title,text in cases:
        target='v1586_'+filename;shutil.copy2(OUT/filename,pictures/target)
        sections.append(f'<section><h2>{html.escape(title)}</h2><p>{html.escape(text)}</p><img src="images/{html.escape(target)}" alt="实际软件界面"></section>')
    note='此处为本机实际运行截图。低资源模式限制计算线程，不等同于另一台低配电脑的实体测试。升级请先备份并关闭程序，使用Empty升级包，保留data、library、backups。Full完整包解压到新目录。'
    (manual/'v15.8.6更新说明.html').write_text('<!doctype html><meta charset="utf-8"><title>v15.8.6操作说明</title><style>body{font:16px Microsoft YaHei;line-height:1.8;max-width:1250px;margin:32px auto;padding:0 16px;color:#202124;background:white}img{max-width:100%;border:1px solid #d9dde3}section{margin:32px 0}</style><h1>v15.8.6 后台识别与响应优化</h1><p>'+html.escape(note)+'</p>'+''.join(sections)+'<p>此软件仅供仿真与PCB设计团队使用。</p>',encoding='utf8')
    index=manual/'index.html';content=index.read_text(encoding='utf8');link='<p><strong>v15.8.6：</strong><a href="v15.8.6更新说明.html">后台识别、低资源设置与图片审查（真实截图）</a></p>'
    if link not in content:index.write_text(content.replace('</h1>','</h1>'+link,1),encoding='utf8')


if __name__=='__main__':main()
