"""Publish the measured regression results and real screenshots for user review."""
import html,json
from collections import Counter
from pathlib import Path
from validate_grid_sequence import OUT,ROOT
from library_store import LibraryStore,digest

def esc(value):return html.escape(str(value))

if __name__=='__main__':
    data=json.loads((OUT/'201张层序专项回归.json').read_text(encoding='utf8'))
    tests=json.loads((OUT/'最终回归.json').read_text(encoding='utf8'))
    assert len(data['groups'])==104 and sum(g['images'] for g in data['groups'])==201
    assert tests['errors']==tests['failures']==0
    checks=json.loads((OUT/'原库与发布包校验.json').read_text(encoding='utf8'));assert checks['unchanged']
    assert digest(ROOT/'数据处理工具/data/pcb_library.sqlite')==checks['working_sha256']
    assert all(digest(ROOT/f'PCB_Report_Tool_Offline_v15.8.3_{kind}.zip')==value for kind,value in checks['packages'].items())
    store=LibraryStore(OUT/'审核库_最终',register=False)
    try:
        assert store.conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        # Read only the small isolated library; the user's large store is never decoded.
        tables=[t for raw, in store.conn.execute('SELECT data FROM reports') for t in json.loads(raw).get('image_stack_tables',[])]
        target=next(t for t in tables if t['result']['pcb_key']=='GC202510-2786')
        missing=next(t for t in tables if t['result']['pcb_key']=='GC202606-3028')
        assert target['result']['layer_matching']['state']=='passed'
        assert target['result']['layer_matching']['unique']==4
        metal=next(i for i in target['rows'] if i['layer']=='Metal-1')
        assert abs(float(metal['values']['measured']['value'])-79.2)<.000001
        assert metal.get('geometry_um') is None
        assert missing['result']['layer_matching']['unique']==7 and not missing['result']['layer_matching']['statistics_allowed']
    finally:store.close()
    changed=[g for g in data['groups'] if g['before'].get('state')!=g['after'].get('state')]
    blocked=[g for g in data['groups'] if g['kind']=='image_stack' and g['after'].get('state')!='passed']
    logs=[Path.home()/'.codex/logs',Path(r'D:\AI_Application\codex-home\logs')]
    log_check=[dict(path=str(p),exists=p.exists(),sqlite_files=[str(f) for f in p.glob('*.sqlite*')] if p.exists() else []) for p in logs]
    summary=dict(tests=tests,groups=104,images=201,changes=[dict(sn=g['sn'],group=g['group'],before=g['before'].get('state'),after=g['after'].get('state')) for g in changed],
                 remaining_blocked=[dict(sn=g['sn'],group=g['group'],matching=g['after']) for g in blocked],log_check=log_check,
                 working_library_and_release_unchanged=checks['unchanged'],isolated_sqlite_integrity='ok')
    (OUT/'验收汇总.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
    rows=''.join(f"<tr><td>{esc(g['sn'])}</td><td>{esc(g['group'])}</td><td>{esc(g['before'].get('state'))}</td><td>{esc(g['after'].get('state'))}</td></tr>" for g in changed)
    unresolved=''.join(f"<tr><td>{esc(g['sn'])}</td><td>{esc(g['group'])}</td><td>{esc(g['after'].get('message'))}</td></tr>" for g in blocked)
    figures=''.join(f'<figure><img src="screenshots/{esc(p.stem)}.png"><figcaption>{esc(p.stem)}（实际运行界面）</figcaption></figure>' for p in sorted((OUT/'screenshots').glob('*.png')))
    document=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>表格与标注层序优化审核</title>
<style>body{{font:16px/1.7 "Microsoft YaHei UI",sans-serif;max-width:1400px;margin:32px auto;padding:0 24px;color:#202124;background:#f5f6f8}}main{{background:white;padding:32px}}h1{{margin-top:0}}table{{border-collapse:collapse;width:100%;margin:20px 0}}th,td{{border:1px solid #d9dde3;text-align:left;padding:8px}}img{{width:100%;height:auto;border:1px solid #d9dde3}}figure{{margin:24px 0}}code{{word-break:break-all}}</style><main>
<h1>表格编辑、尺寸拖动与标注驱动层序审核</h1><p>开发代码审核版，内部测量引擎21；软件版本号仍为v15.8.3。本轮没有重新打包，也没有重算日常用户库。</p>
<h2>结果</h2><p>{tests['tests']}项单元与交互回归全部通过，耗时{tests['seconds']:.1f}秒。历史104组、201张图片完成候选定位、标注分流、配准及层序专项回归，耗时{data['seconds']:.1f}秒；这不是201张图片的完整几何厚度重测。</p>
<p>重点8张图片已在独立数据库中完成实际导入与测量流程。2786-B由5个冲突候选恢复为4个金属层，Metal-1标注值79.20μm正确录入，几何列为空；3028-A仍为预期8层／对应7层，继续报警并阻断整组统计，没有补层。</p>
<table><tr><th>SN</th><th>图片组</th><th>旧层序状态</th><th>当前层序状态</th></tr>{rows}</table>
<h2>通用程序改动</h2><ul><li>右键“编辑”及双击编辑；补位空白仅在有效提交后创建人工子行，取消和无效输入不建记录。锁定单元格先解锁。</li>
<li>拖动表头边界改列宽、拖动序号区行边界改子行高度；双击边界自适应，右键恢复默认。尺寸随视图和稳定ID保存，命中、编辑、选区、滚动和图片联动共用行坐标。</li>
<li>标注照片先读值及尺寸线，再定位材料与全组层序，不运行几何测厚。尺寸线、唯一可信材料标签及外边界共同约束暗铜碎片合并；不依据预期层数强行合并或补层。</li>
<li>结构化校验尺寸归属、材料类别和全局层号；弱OCR需相邻编号及位置佐证，越界OCR不作为强制冲突证据。合并旧记录的锁定值不一致时回滚并提示，不覆盖用户输入。</li>
<li>来源栏编辑的是显示说明，实际原件仍通过受管文件ID定位。编辑层名同时校验材料与编号，不清除原有组级统计阻断。</li></ul>
<h2>仍需人工处理的层序组</h2><p>以下是本轮专项回归仍未闭合的图片组，不等于这些组所有局部厚度都不可用。</p><table><tr><th>SN</th><th>组</th><th>原因</th></tr>{unresolved}</table>
<h2>如何审核</h2><p>关闭其他开发审核窗口后，双击本目录的“启动隔离审核.cmd”。该入口只连接“审核库_最终”，包含2个父组、8张受管原图。可筛选SN并选择图片行，通过右键“审查图片组”打开原图。图片双击现在用于单元格编辑。</p>
<p>可在“总汇总表”选择孔铜厚或阻焊空白格右键编辑，测试取消后无新增、提交后新增人工行；此操作只改变隔离审核库。要恢复初始审核状态，可导入“隔离审核资料备份.zip”。</p>
<h2>实际界面</h2>{figures}<h2>数据保护与范围</h2><p>日常数据库与两个冻结v15.8.3压缩包SHA-256校验未变化；隔离SQLite完整性检查通过。两处Codex日志目录均未发现，无WAL需要修复。截图与窄窗口检查来自本机实际运行；没有测试另一台电脑及实体高DPI屏幕。</p>
<p>本轮定位合并与尺寸处理没有加入SN、文件名或项目专用识别分支。评估脚本中的SN仅用于选择回归样本。原始图像、历史、人工修改与锁定规则继续保留。</p></main></html>'''
    (OUT/'index.html').write_text(document,encoding='utf8')
    (OUT/'启动隔离审核.cmd').write_text('@echo off\r\nchcp 65001 >nul\r\nset TEMP=E:\\AI_TempFile\r\nset TMP=E:\\AI_TempFile\r\nset PYTHONUTF8=1\r\ncd /d "'+str(ROOT)+'"\r\n"D:\\AI_Application\\venvs\\thermal_report_manager\\Scripts\\python.exe" -B launch_grid_review.py\r\nif errorlevel 1 pause\r\n',encoding='utf8',newline='')
    print(json.dumps(summary,ensure_ascii=False,indent=2))
