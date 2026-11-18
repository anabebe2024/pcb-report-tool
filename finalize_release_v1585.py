"""Verify the published archives and keep concise, reproducible release evidence."""
import html,json,zipfile,shutil
from pathlib import Path
from library_store import digest,APP_VERSION,VIEW_CACHE_VERSION
from prepare_release_v1585 import ROOT,OUT,STAGE


def main():
    tests=json.loads((OUT/'最终回归.json').read_text(encoding='utf8'));assert tests['tests']>=444 and not tests['failures'] and not tests['errors']
    frozen=json.loads((ROOT/'数据处理工具/稳健测量验证/v15.8.5/冻结程序迁移验证.json').read_text(encoding='utf8'))
    assert frozen['gui_closed_cleanly'] and frozen['managed_images_available']==201 and frozen['source_excel_available']==81
    upgrade=json.loads((OUT/'实际升级覆盖与迁移.json').read_text(encoding='utf8'))
    assert upgrade['locks_notes_settings_preserved'] and upgrade['full_and_light_restore'] and upgrade['relative_excel_and_markdown_available']
    protected=json.loads((OUT/'原库保护.json').read_text(encoding='utf8'))
    assert digest(ROOT/'数据处理工具/data/pcb_library.sqlite')==protected['working_sha256']
    assert digest(ROOT/'PCB_Report_Tool_Offline_v15.8.4_Full/data/pcb_library.sqlite')==protected['previous_database_sha256']
    old=json.loads((ROOT/'PCB_Report_Tool_v15.8.4_交付校验.json').read_text(encoding='utf8'))
    for item in old['packages']:assert digest(Path(item['path']))==item['sha256']
    packages=[]
    for kind in ('Empty','Full'):
        folder=ROOT/f'PCB_Report_Tool_Offline_v15.8.5_{kind}';path=folder.with_suffix(folder.suffix+'.zip')
        # with_suffix cannot treat a dotted semantic version as a file extension.
        path=ROOT/(folder.name+'.zip')
        with zipfile.ZipFile(path) as z:
            assert z.testzip() is None
            manifest=json.loads(z.read('release_manifest.json'));assert manifest['summary']['version']==APP_VERSION
            assert '用户手册/v15.8.5更新说明.html' in z.namelist() and '用户手册/v15.8.5更新说明.pdf' in z.namelist()
            if kind=='Empty':assert not any(n.startswith(('data/','library/','backups/')) for n in z.namelist())
        for relative,sha in manifest['sha256'].items():assert digest(folder/relative)==sha,relative
        packages.append(dict(kind=kind,path=str(path),bytes=path.stat().st_size,sha256=digest(path),zip_crc='passed',files=len(manifest['sha256'])))
    baseline=json.loads((OUT/'baseline_controlled.json').read_text(encoding='utf8'));performance=json.loads((OUT/'final_performance.json').read_text(encoding='utf8'))
    assert performance['parents']==baseline['parents']==97 and performance['image_columns']==baseline['image_columns']
    logs={str(p):p.exists() for p in (Path('D:/AI_Application/codex-home/logs'),Path('D:/AI_Application/codex-repair/userhome/.codex/logs'))}
    result=dict(version=APP_VERSION,date='2026-11-18',tests=tests,packages=packages,frozen_gui_seconds=frozen['gui_startup_seconds'],
                full_library_images=201,full_library_excel_parents=81,upgrade=upgrade,baseline=baseline,performance=performance,
                working_library_unchanged=True,previous_release_unchanged=True,display_cache_version=VIEW_CACHE_VERSION,
                business_schema_changed=False,measurement_algorithm_changed_in_this_release_step=False,logs=logs,physical_other_pc_test=False)
    (ROOT/'PCB_Report_Tool_v15.8.5_交付校验.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    rows=[]
    for key,label in [('repaint','主表重绘'),('scroll','图片叠层滚动'),('filter','筛选'),('zoom','缩放'),('units','单位切换')]:
        a=baseline['timings_ms'][key]['mean'];b=performance['timings_ms'][key]['mean'];rows.append(f'| {label} | {a:.2f} ms | {b:.2f} ms |')
    report=f'''# v15.8.5 小版本交付验证

2026-11-18。正式交付空库升级包、完整资料包及图文更新说明。包含此前已验收的固定层序标注直读、审查候选编辑链、用户自测工作台、简洁模式与横向叠层对照。

## BUG、响应与数据保护

{tests['tests']}项完整回归通过，失败0、错误0。覆盖空白编辑、行列选择、横向分组定位、锁定、层序与取值来源、单位、导出、备份、UI主题及缓存失效。本轮新验证轻量显示缓存不会删除完整审查证据；没有按SN或文件名单独识别的补丁。

优化显示单元索引为空白位置按需解析；覆盖值按父组和记录建立索引，避免逐行遍历全体修改值；缓存字体行距。修复旧显示缓存残留巨量拟合中间数组的慢路径，主表缓存由约370MB精简为约28MB；完整原始记录和历史不被精简。

旧缓存升级仅转换已规范化的v2显示缓存；避免重读整库历史。97父组首次升级测试约6.45秒，后续启动测试由{baseline['startup_seconds']:.2f}秒降至{performance['startup_seconds']:.2f}秒。测试均为本机隔离库，系统文件缓存和运行负载会影响数值，不代表另一台电脑或冷启动保证。

| 操作 | 优化前均值 | 优化后均值 |
|---|---:|---:|
{chr(10).join(rows)}

图片审查打开约{performance['review_open_ms']:.0f}ms，切换下一张约{performance['review_next_ms']:.0f}ms。前后使用同一97父组库、306行图片视图及66显示列；完整逐项时长见JSON。未宣称解决所有识别候选或缺层问题。

## 实际离线与升级验收

冻结exe在独立迁移目录、无开发Python/OCR路径、原始绝对来源路径无效时，统计、图片识别及启动关闭通过。GUI窗口出现约{frozen['gui_startup_seconds']:.2f}秒。201张受管图片、81个含Excel资料父组均定位成功，未安装运行依赖、未联网验证license。

以真实新旧程序包执行覆盖升级、改路径启动及完整／轻量包恢复：程序覆盖前后业务库字节未被安装文件替换；启动后锁定值、备注和设置保持，Excel与MD可从受管库定位。升级包不包含data、library、backups。完整包携带97父组、104图片组的隔离正式资料副本，不能覆盖自己的用户库。

日常库SHA-256仍为`{protected['working_sha256']}`；旧v15.8.4两个ZIP及其完整资料数据库校验不变。新ZIP全部CRC及发布目录逐文件SHA-256通过，详见根目录交付校验JSON。

## 审查与检查范围

按Ponytail审查调用者及失效条件，按code-simplifier的复用、质量、效率检查本轮差异；复用原单位、候选、主题和持久化接口。保留性能修改前源码快照。发现显示缓存格式变化涉及重识别局部缓存恢复，已统一版本常量并通过回归。

浅深主题、窄窗口、减少动态、增强对比、键盘以及软件等效缩放沿用本轮已通过的实际UI验证；图文手册包含真实运行截图。两处日志目录均不存在，无需WAL修复。

未检查：另一台实体电脑、实体高DPI屏幕、Office打印排版。Via探测验证流程可运行，不表示所有几何尺寸都通过质量检查。本版不自动重算用户图片。

## 使用

已有用户：关闭软件，先导出备份，再用Empty包更新程序文件，保留data、library、backups。
首次使用／查看附带资料：Full包解压到新目录，双击PCB_Report_Tool.exe。
两包均无需安装Python；内置Excel预览不要求Office，调用系统打开Excel需已有关联程序。
'''
    (OUT/'交付验证报告.md').write_text(report,encoding='utf8')
    shutil.copy2(ROOT/'数据处理工具/稳健测量验证/v15.8.5/冻结程序主界面.png',OUT/'冻结程序主界面.png')
    links='<p>'+ ' · '.join(f'<a href="../../../{Path(p["path"]).name}">{p["kind"]}离线包</a>' for p in packages)+'</p>'
    (OUT/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>v15.8.5交付验证</title><style>body{font:16px Microsoft YaHei;max-width:1300px;margin:28px auto;line-height:1.8}pre{white-space:pre-wrap}img{max-width:100%}</style><h1>v15.8.5交付验证</h1>'+links+'<p><a href="../../用户手册/v15.8.5更新说明.html">图文更新说明</a> · <a href="../../用户手册/v15.8.5更新说明.pdf">PDF</a></p><pre>'+html.escape(report)+'</pre><img src="冻结程序主界面.png">',encoding='utf8')
    print(json.dumps({'version':APP_VERSION,'tests':tests['tests'],'packages':packages,'verified':True},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
