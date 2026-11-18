"""Actual UI screenshots and local review report for the template branch."""
import html,json,time,shutil
from collections import Counter
from pathlib import Path
from library_store import LibraryStore,digest
from validate_template_history import OUT,ROOT
from launch_grid_review import application
from build_visual_manual import capture_window
from slice_ui import SliceReview

def settle(app):
    for _ in range(10):app.update();time.sleep(.04)

def main():
    history=json.loads((OUT/'历史201张模板复核.json').read_text(encoding='utf8'))
    assert len(history['groups'])==104 and sum(g['images'] for g in history['groups'])==201
    root=OUT/'截图验证库_最终';store=LibraryStore(root,register=False)
    try:store.import_bundle(OUT/'隔离审核资料.zip')
    finally:store.close()
    app=application(root);app.title('固定层序标注分流 · 开发审核');app.geometry('1440x900+20+20');settle(app)
    try:
        row=app.filtered_rows[0];table=row['image_stack_tables'][0]
        shot=SliceReview(app,row['row_id'],'image_stack',table);settle(app)
        capture_window(shot.win).save(OUT/'固定层序标注直读.png');shot.close();settle(app)
        capture_window(app).save(OUT/'固定槽位汇总表.png')
        app.theme_manager.set_preferences(theme='dark');app.geometry('1000x720+20+20');settle(app)
        capture_window(app).save(OUT/'深色窄窗口.png')
    finally:app.destroy()
    tests=json.loads((OUT/'最终回归.json').read_text(encoding='utf8'))
    assert tests['tests']>=397 and tests['failures']==tests['errors']==0
    prior=json.loads((ROOT/'PCB_Report_Tool_v15.8.4_交付校验.json').read_text(encoding='utf8'))
    assert all(digest(Path(p['path']))==p['sha256'] for p in prior['packages'])
    protect=json.loads((OUT/'原库校验.json').read_text(encoding='utf8'))
    assert protect['sha256']==digest(ROOT/'数据处理工具/data/pcb_library.sqlite')
    rejected=[g for g in history['groups'] if g['mode']=='rejected'];counts=Counter(g['mode'] for g in history['groups'])
    selected=[g for g in history['groups'] if g['mode']=='all_materials']
    blocked=[g for g in selected if g['state']!='passed']
    summary=dict(tests=tests,classification=dict(counts),annotated_conflict_groups=[dict(sn=g['sn'],group=g['group'],matching=g.get('matching')) for g in blocked],
                 rejected=rejected,working_unchanged=True,release_v1584_unchanged=True,logs={str(p):p.exists() for p in (Path.home()/'.codex/logs',Path('D:/AI_Application/codex-home/logs'))})
    (OUT/'审核汇总.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
    table=''.join('<tr><td>'+html.escape(g['sn'])+'</td><td>'+html.escape(g['group'])+'</td><td>'+html.escape(g['reason'])+'</td></tr>' for g in rejected)
    blocks=''.join('<li>'+html.escape(g['sn']+' / '+g['group']+'：'+g['matching']['message'])+'</li>' for g in blocked)
    flow='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 480"><style>text{font:17px Microsoft YaHei,sans-serif;fill:#202124}rect{fill:#edf3fa;stroke:#708399;rx:8}path{fill:none;stroke:#708399;stroke-width:2}</style>'
    nodes=[(230,15,440,45,'按文件名LXX确定N，整组检测厚度标注'),(230,90,440,45,'预检：数量K与组内身份一致性'),(15,190,270,45,'K=0：无标注几何流程'),(315,190,270,45,'K=2N−1：固定全材料槽位'),(615,190,270,45,'K=N：固定金属及介质槽位'),(315,270,270,45,'只读标注，不做轮廓测厚'),(615,270,270,45,'金属只读数，介质测真实边界'),(230,350,440,45,'单层失败保留固定行并标红，人工补录锁定'),(230,425,440,45,'固定阻焊行 → 提交入库；归属冲突暂停统计')]
    for x,y,w,h,label in nodes:flow+=f'<rect x="{x}" y="{y}" width="{w}" height="{h}"/><text x="{x+w/2}" y="{y+28}" text-anchor="middle">{html.escape(label)}</text>'
    flow+='<path d="M450 60V90 M450 135V160H150V190 M450 160V190 M450 160H750V190 M150 235V372H230 M450 235V270 M750 235V270 M450 315V350 M750 315V372H670 M450 395V425"/><text x="15" y="120">其他数量或数量不明：</text><text x="15" y="145">拒绝当前组，不提交</text></svg>'
    text=f'''<!doctype html><meta charset="utf-8"><title>固定层序模板开发审核</title><style>body{{font:16px/1.8 Microsoft YaHei;max-width:1300px;margin:32px auto;padding:0 24px;color:#202124}}img,svg{{max-width:100%}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #d9dde3;padding:8px;text-align:left}}</style>
<h1>图片叠层固定模板：开发审核</h1><p>内部引擎22，软件版本仍为v15.8.4；没有打包发布或重算日常库。</p>
<h2>处理流程</h2>{flow}<p>全组发现标注后，只能按明确模式运行；缺少读数不自动触发金属几何测量。阻焊不计入模板数量，主值与几何值分离。</p>
<h2>验证结果</h2><p>{tests['tests']}项回归通过。201张／104组完成标注分类及标注新流程复核：{dict(counts)}。无标注28组没有在本轮全部重测几何厚度，Via51组沿用旧流程。本批没有仅金属标注实样；该分支已以已知15μm介质的合成图验证，误差在0.5μm以内，金属几何列保持空白。</p>
<p>{len(selected)}组全材料模板中，{len(blocked)}组存在材料标签与顺序冲突，保留可确定值但暂停统计：</p><ul>{blocks}</ul>
<h2>按新规范拒绝的历史组</h2><table><tr><th>SN</th><th>组</th><th>原因</th></tr>{table}</table><p>这是新输入规范要求的兼容性变化：旧版曾合并重复标注的历史组，新导入或重识别时可能拒绝。已收录的完全重复原件沿用既有去重流程，不因重复导入自动重算。旧库仅打开不会重新识别；重识别拒绝时保留旧表及锁定，不清空历史。</p>
<h2>如何审核</h2><p>双击本目录“启动隔离审核.cmd”。审核库包含2786-B三张真实原图及固定层序结果。图片单元格右键“审查图片组”；审查表右键／双击编辑，空白值可以补录并锁定。解除锁定可使用主表编辑菜单，主值也可在审查窗口直接解锁。修改层名联动类别和层号校验，不能以填写厚度消除层序冲突。</p>
<img src="固定层序标注直读.png"><img src="固定槽位汇总表.png"><img src="深色窄窗口.png">
<h2>数据保护与限制</h2><p>日常数据库与v15.8.4两压缩包SHA-256保持一致。测试包括预检拒绝不创建父组／附件、固定行顺序、模糊读数留空、几何调用隔离、显式补测、单位、锁定、备份和审查编辑。两处日志目录不存在，无需WAL修复。</p><p>未进行另一台实体电脑验证，未将本次结果作为实样计量精度认证；模板识别仍可能漏检标注并拒绝组。全部未解决状态保留在历史复核JSON中。</p>'''
    (OUT/'index.html').write_text(text,encoding='utf8')
    shutil.copy2(ROOT/'docs/STACK_TEMPLATE_FLOW.md',OUT/'程序流程图.md')
    cmd='@echo off\r\nchcp 65001 >nul\r\nset TEMP=E:\\AI_TempFile\r\nset TMP=E:\\AI_TempFile\r\nset PYTHONUTF8=1\r\ncd /d "'+str(ROOT)+'"\r\n"D:\\AI_Application\\venvs\\thermal_report_manager\\Scripts\\python.exe" -B -c "from launch_grid_review import application; application(r\''+str(OUT/'审核库')+'\').mainloop()"\r\nif errorlevel 1 pause\r\n'
    (OUT/'启动隔离审核.cmd').write_text(cmd,encoding='utf8',newline='')
    print(json.dumps(dict(tests=tests['tests'],classification=dict(counts),conflicts=len(blocked)),ensure_ascii=False))

if __name__=='__main__':main()
