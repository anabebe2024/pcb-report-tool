"""Create only the isolated candidate-editor review artifacts; never build a release."""
import hashlib,html,json,os,time
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'数据处理工具/样本评估/20261112_候选编辑与中间汇总'
SOURCE=ROOT/'数据处理工具/样本评估/20261111_固定层序模板/隔离审核资料.zip'


def sha(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def main():
    os.environ['TEMP']=os.environ['TMP']=r'E:\AI_TempFile'
    from library_store import LibraryStore
    from slice_library import get_table
    from review_candidates import CandidateDraft,commit
    from launch_grid_review import application
    from slice_ui import SliceReview
    from build_visual_manual import capture_window
    OUT.mkdir(parents=True,exist_ok=True)
    daily=ROOT/'数据处理工具/data/pcb_library.sqlite';before=sha(daily)
    store=LibraryStore(OUT/'审核库',register=False)
    if not store.conn.execute('SELECT 1 FROM reports LIMIT 1').fetchone():store.import_bundle(SOURCE)
    checks=[]
    groups=store.conn.execute("SELECT r.id,json_extract(j.value,'$.table_id') FROM reports r,json_each(r.data,'$.image_stack_tables') j WHERE r.deleted IS NULL").fetchall()
    target=None
    for rid,gid in groups:
        table=get_table(store,rid,gid,False)
        if not table.get('review_editor'):
            draft=CandidateDraft(table,rid,store.get_state('overrides',{}).get('cells',{}))
            start=time.perf_counter();updated=commit(store,draft)
            checks.append(dict(report_id=rid,group_id=gid,candidates=len(draft.ids()),summary_rows=len(updated['rows']),apply_seconds=time.perf_counter()-start))
        if any('GC202510-2786' in name and '-B' in name for name in table['files']):target=(rid,gid)
    assert target,'审核资料中应包含真实2786-B组'
    store.export_bundle(OUT/'隔离审核资料.zip','full');store.close()
    with patch('platform._wmi_query',side_effect=OSError('local test fallback')):app=application(OUT/'审核库')
    app.title('PCB候选表编辑 · 隔离开发审核（非发布版）');app.geometry('1480x900+20+20')
    errors=[];app.report_callback_exception=lambda *error:errors.append(str(error))
    rid,gid=target
    app.filters={'sn_code':{'GC202510-2786'}};app._apply_filters()
    def settle():
        for _ in range(6):app.update();time.sleep(.05)
    def capture(win,name):settle();capture_window(win).save(OUT/name)
    try:
        app.theme_manager.set_preferences(theme='light');capture(app,'01_统一主汇总表.png')
        review=SliceReview(app,rid,'image_stack',get_table(app.store,rid,gid,False))
        review.win.geometry('1560x920+10+10');settle();review.reset_layout();settle()
        capture(review.win,'02_照片候选表.png')
        overview=review.open_overview();overview.win.geometry('1520x900+15+15');settle()
        capture(overview.win,'03_全组候选中间表.png')
        draft=review.candidate_draft
        cid=draft.add();draft.edit(cid,'layer','Metal-2');draft.edit(cid,'measured',62.1)
        draft.edit(cid,'remark','审核演示人工候选：同值比较，不是新增实测；尚未应用')
        panel=overview.candidate_panel;panel.tree.selection_set(cid);panel.tree.see(cid)
        capture(overview.win,'04_重复候选与来源优选_未应用草稿.png')
        draft.discard();overview.close()
        app.theme_manager.set_preferences(theme='dark',reduce_motion=True,high_contrast=True)
        review.win.geometry('900x650+10+10');settle();review.reset_layout();settle()
        capture(review.win,'05_深色窄窗口.png');review.close()
        assert not errors,errors
        app.theme_manager.set_preferences(theme='light',reduce_motion=False,high_contrast=False)
    finally:app.destroy()
    assert sha(daily)==before,'日常库不得改变'
    release=json.loads((ROOT/'PCB_Report_Tool_v15.8.4_交付校验.json').read_text(encoding='utf8'))
    frozen=[dict(path=p['path'],unchanged=sha(Path(p['path']))==p['sha256']) for p in release['packages']]
    assert all(p['unchanged'] for p in frozen)
    logs=[Path.home()/'.codex/logs',Path(r'D:\AI_Application\codex-home\logs')]
    previous=OUT/'隔离审核与原库校验.json'
    if not checks and previous.is_file():checks=json.loads(previous.read_text(encoding='utf8')).get('groups',[])
    audit=dict(daily_sha256=before,daily_unchanged=True,frozen=frozen,groups=checks,
               logs=[dict(path=str(p),exists=p.exists()) for p in logs],tk_callback_errors=errors)
    (OUT/'隔离审核与原库校验.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf8')
    command=f'@echo off\nchcp 65001 >nul\nset TEMP=E:\\AI_TempFile\nset TMP=E:\\AI_TempFile\ncd /d "{ROOT}"\n"D:\\AI_Application\\venvs\\thermal_report_manager\\Scripts\\python.exe" -B -c "from launch_grid_review import application; application(r\'{OUT / "审核库"}\').mainloop()"\n'
    (OUT/'启动隔离审核.cmd').write_text(command,encoding='utf8')
    flow='''flowchart TD
    A[原有识别算法：标注直读或几何测量] --> B[每张照片候选：稳定ID、区域、来源]
    B --> C[共享草稿：照片子表与全组中间表]
    D[组级人工候选：无伪造照片来源] --> C
    C --> E[编辑、增删、移动、锁定；移动不改层号]
    E --> F[预览采用值与来源变化]
    F --> G{明确应用？}
    G -- 否 --> C
    G -- 是 --> H[字段校验与事务保存；保留原观测和历史]
    H --> I[按中间表顺序汇集同材料、同层号候选]
    I --> J{有效值数量}
    J -- 多个 --> K[采用排序最后的有效候选]
    J -- 一个 --> K
    J -- 零个 --> L[该层缺失标红，保留原因]
    K --> M[唯一组级结果]
    L --> M
    M --> N[主汇总表、统计与导出读取同一结果]
    M --> O[两个审查表同步采用／备用状态]
    P[既有缺层或层序冲突] --> Q[允许保存整理；统计仍阻断]
'''
    (OUT/'数据链流程图.md').write_text('# 审查子表 → 中间表 → 主汇总表\n\n```mermaid\n'+flow+'```\n',encoding='utf8')
    tests=json.loads((OUT/'最终回归.json').read_text(encoding='utf8'))
    assert tests['failures']==tests['errors']==0,tests
    report=f'''# 候选编辑与统一映射验证报告

开发审核版本；不更新v15.8.4发布包，不修改日常业务库。真实样本来源为先前隔离资料包中的2786-B等组。

实现：review_candidates.py统一候选身份、共享草稿、排序、锁定及组级结果；review_table_ui.py复用同一编辑组件。主表编辑已应用组时，也写回该候选，不建立第二套独立图片选源。

规则：移动整条候选，不改名不补号；重复层名可保留；最后有效候选优先。候选锁定不固定选源。空值与未确认推荐值不会因为排在最后而成为有效实测。几何列不从另一候选补值。

草稿：切图不丢失，两个审查表共享内容；主表在应用前保持已保存结果。应用先预览，再事务提交；关闭或重识别时可应用、放弃、返回。原始观测不覆盖，删除为候选排除。表格修订历史完整保留且跨重新识别保存，快照不重复保存像素轮廓。

兼容：旧锁定和人工覆盖按来源迁移，无法唯一定位的覆盖保留为明确历史人工候选。重识别保留锁定、人工行和用户排序；解锁后自动候选可刷新。完整／轻量备份保留编辑状态。原层序统计门槛保持，不通过编辑厚度绕过。

验证：{tests['tests']}项回归，失败{tests['failures']}、错误{tests['errors']}；包含共享草稿、实际编辑弹窗、事务回滚、旧人工来源、几何不回退、重复候选、锁定与重排、解锁刷新、主表编辑、备份恢复和窄窗口。真实运行截图见本目录PNG。

审核库中的已保存结果使用真实样本；第04张截图是未应用的人工候选演示，已放弃，不混入审核库实测。截图为真实Tk窗口捕获。深色、增强对比度、减少动态、窄窗口已本机检查；未做另一台实体PC及多显示器DPI验证。

原库SHA-256：{before}。两份v15.8.4压缩包哈希与发布清单一致。日志目录检查见隔离审核与原库校验.json；不存在则无需SQLite/WAL修复。

操作：双击“启动隔离审核.cmd”，进入图片叠层并打开2786-B组；在照片表或全组表编辑／移动，点击“应用表格修改”预览并保存。中间表右侧还有横向滚动，备注、来源及锁定状态不会因窄窗口丢失。
'''
    (OUT/'验证报告.md').write_text(report,encoding='utf8')
    shots=['01_统一主汇总表.png','02_照片候选表.png','03_全组候选中间表.png','04_重复候选与来源优选_未应用草稿.png','05_深色窄窗口.png']
    pictures=''.join(f'<figure><figcaption>{html.escape(name)}</figcaption><a href="{name}"><img src="{name}"></a></figure>' for name in shots)
    diagram=''.join(f'<div class="node">{label}</div><div class="arrow">↓</div>' for label in ['原有图片识别与原始观测','照片审查子表 ⇄ 共享草稿 ⇄ 全组候选中间表','编辑、增删、移动、锁定（移动不改层号）','预览 → 明确应用 → 事务保存','同层最后有效值；没有有效值则标红','唯一组级结果 → 主汇总表 / 统计 / 导出'])
    page=f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>候选编辑与中间汇总审核</title><style>body{{font:16px/1.7 "Microsoft YaHei",sans-serif;max-width:1450px;margin:30px auto;padding:0 24px;background:#f5f6f8;color:#202124}}img{{width:100%;border:1px solid #d9dde3}}figure{{margin:24px 0}}pre{{white-space:pre-wrap;background:white;padding:24px}}.node{{background:white;border:1px solid #78828f;padding:12px;text-align:center}}.arrow{{text-align:center}}</style><h1>审查候选表与统一汇总 · 开发审核</h1><p><a href="启动隔离审核.cmd">启动隔离审核</a> · <a href="验证报告.md">验证报告</a> · <a href="数据链流程图.md">完整逻辑流程图</a> · <a href="最终回归.txt">回归明细</a></p><pre>{html.escape(report)}</pre><h2>数据链流程图</h2>{diagram}{pictures}</html>'
    (OUT/'index.html').write_text(page,encoding='utf8')
    print(json.dumps(dict(output=str(OUT),tests=tests,callback_errors=errors),ensure_ascii=False))


if __name__=='__main__':main()
