"""Capture the corrected cases and publish evidence from the isolated review store."""
import csv, hashlib, html, json, time
from collections import Counter
from unittest.mock import patch
from pathlib import Path
import pcb_report_app as gui
from slice_library import get_table
from slice_ui import SliceReview
from build_visual_manual import capture_window
from inspect_sequence_cases import ROOT, OUT
from validate_sequence_identity_review import verify_selection
from validate_material_faces_review import summary


def main():
    store = OUT/'审核库'
    with patch.object(gui, 'dataset_path', return_value=store/gui.DATASET_NAME):
        app = gui.PcbReportApp()
    errors=[]
    app.report_callback_exception=lambda typ, exc, tb: errors.append(str(exc))
    def settle():
        end=time.perf_counter()+1
        while time.perf_counter()<end:
            app.update();time.sleep(.01)
    try:
        app.geometry('1440x900+10+10');app.deiconify();settle()
        data=summary(app.store)
        for group in data:
            if group['kind']=='image_stack':
                verify_selection(get_table(app.store,group['report_id'],group['group_id'],False))
        for sn,letter in [('GC202508-2718','A'),('GC202605-3002','B')]:
            app._switch_view('image_stack');app.filters.clear();app.filters['sn_code']={sn};app._apply_filters();settle()
            capture_window(app).save(OUT/(sn+'_汇总表.png'))
            group=next(x for x in data if x['sn']==sn and x['group']==letter and x['kind']=='image_stack')
            table=get_table(app.store,group['report_id'],group['group_id'],False)
            review=SliceReview(app,group['report_id'],'image_stack',table);review.reset_layout();settle()
            capture_window(review.win).save(OUT/(sn+'_单图审查.png'))
            if sn.endswith('2718'):
                overview=review.open_overview();settle()
                capture_window(overview.win).save(OUT/'2718_层序修正_全组审查.png')
                overview.win.destroy()
            app.theme_manager.set_preferences(theme='dark');review.win.geometry('1000x680+20+20');settle()
            capture_window(review.win).save(OUT/(sn+'_深色窄窗口.png'))
            review.close();app.theme_manager.set_preferences(theme='light');settle()
        assert not errors,errors
        checksum=hashlib.sha256((ROOT/'数据处理工具/data/pcb_library.sqlite').read_bytes()).hexdigest()
        assert checksum=='408d327f8587e53539a2dfc45cecfe1427fbb03fb92528b33cefc667b5a8140f'
        logs=[Path.home()/'.codex/logs',Path('D:/AI_Application/codex-home/logs')]
        checks=dict(ui_errors=errors,working_database_unchanged=True,sha256=checksum,
                    integrity=app.store.conn.execute('PRAGMA integrity_check').fetchone()[0],
                    physical_high_dpi_test=False,log_directories={str(p):p.exists() for p in logs})
        (OUT/'最终检查.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
        rows=[dict(SN=g['sn'],组=g['group'],状态=g['state'],预期=g['expected'],匹配=g['unique'],
                   层=r['layer'],类别=r['category'],数值=r['value'],单位=r['unit'],来源=r['source'])
              for g in data if g['kind']=='image_stack' for r in g['rows']]
        with (OUT/'逐行审核清单.csv').open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
        states=Counter(g['state'] for g in data if g['kind']=='image_stack')
        unresolved=[f"| {g['sn']} | {g['group']} | {g['state']} | {g['expected']} | {g['unique']} |" for g in data if g['kind']=='image_stack' and g['state']!='passed']
        text='''# 层序、材料边界与观测优选审核

仅更新独立开发审核库，软件仍为v15.8；未构建或替换正式离线包，原工作数据库哈希未变。

## 原因及修正

- 2718 A：可靠的纹理配准已存在，但旧同层关联依赖受铜内颗粒干扰的轮廓。重叠层没有合并，随后按候选排序编号，使首张第三层误成Metal-4。现在用独立材料边界参与关联；候选过多时不按排序强行补号。实际两图层序为1/2/3与3/4，Dielectric-2恢复。
- 轮廓：高亮颗粒曾被当作铜外边界。现在在铜与基材的局部颜色和梯度证据上提取外界面，保留断口和遮挡；保留原始候选、质量门槛及失败原因。没有可信几何值时仍留空，不用标注值伪装几何值。
- 3002 B：同一个Metal-2被存成两个物理身份，汇总优选从未在同一候选集合内执行。现在结合可信原图层号与拍摄顺序建立受约束的物理关联，禁止同图不同铜面被合并。汇总只保留一条Metal-2，前图主值61.84μm，后图空观测保留在追溯记录中。
- 优选规则统一为有效值优先，同等级有效值选后拍；均无有效值仅留一个空缺汇总行，数值单元格红色提示。人工修改和锁定优先；历史重复行有冲突锁定值时停止重处理，事务回滚，避免丢失数据。

## 验证结果

311项自动测试全部通过。53个LS组均已重处理并核对汇总来源、同层去重与原件哈希；现有Via数据保留。深浅主题与1000×680窄窗口进行了实际运行检查，未发现Tk回调异常。未执行另一台电脑或实体高DPI屏幕测试。

LS层序通过由36组增至46组；其余7组保留层序阻断，不强行凑齐层数。2718的Metal-4仍没有通过可靠几何检查，保留红色空值供审查。2718的Metal-3按规则选后拍，前后观测存在差异，两者均可追溯，不视作计量精度认证。

2675 A由旧“通过”变为“层数不足”：原先把重叠铜面重复计数凑齐四层；新版去重后仅识别三层。原图首张右上方存在局部铜面，当前粗候选检测尚未纳入。此为剩余识别限制，未将已知错误计数恢复为通过。

本轮运行约697秒；UI更新最大耗时记录为7.57秒，因此不能宣称所有长任务已无卡顿，此次重点修复识别与汇总正确性。

## 尚未通过的组

| SN | 组 | 状态 | 预期层数 | 当前唯一候选 |
|---|---|---|---:|---:|
'''+ '\n'.join(unresolved)+'''

## 审核方式

运行同目录“打开本轮审核界面.cmd”，查看独立审核库。汇总表只显示所选观测；单图审查仍展示该张照片的观测，便于对照。旧审核目录及原工作库保留。

实际截图：

![2718全组层序](2718_层序修正_全组审查.png)

![2718材料轮廓](GC202508-2718_单图审查.png)

![3002汇总去重](GC202605-3002_汇总表.png)

![深色窄窗口](GC202605-3002_深色窄窗口.png)

完整逐行清单见“逐行审核清单.csv”；算法运行及原库检查见“运行验证.json”和“最终检查.json”。日志目录不存在时无需SQLite/WAL修复，未执行任何日志数据库修改。
'''
        (OUT/'审核报告.md').write_text(text,encoding='utf-8')
        paragraphs=[]
        import re
        for line in text.splitlines():
            if line.startswith('!['):
                alt,src=re.match(r'!\[(.*?)\]\((.*?)\)',line).groups();paragraphs.append(f'<figure><img src="{html.escape(src)}"><figcaption>{html.escape(alt)}</figcaption></figure>')
            elif line.startswith('#'):
                n=len(line)-len(line.lstrip('#'));paragraphs.append(f'<h{n}>{html.escape(line[n:].strip())}</h{n}>')
            elif line:paragraphs.append('<p>'+html.escape(line)+'</p>')
        (OUT/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>层序与观测优选审核</title><style>body{font:16px Microsoft YaHei,sans-serif;max-width:1250px;margin:36px auto;color:#202124;background:#f5f6f8;line-height:1.7}img{max-width:100%;border:1px solid #d9dde3}figure{margin:24px 0}h1,h2{color:#202124}p{white-space:pre-wrap}</style>'+''.join(paragraphs)+'<p><a href="逐行审核清单.csv">逐行审核CSV</a> · <a href="自动测试记录.txt">311项测试记录</a> · <a href="最终检查.json">原库与日志检查</a></p>',encoding='utf-8')
        (OUT/'打开本轮审核界面.cmd').write_text('@echo off\nchcp 65001 >nul\nset TEMP=E:\\AI_TempFile\nset TMP=E:\\AI_TempFile\nstart "" "D:\\AI_Application\\venvs\\thermal_report_manager\\Scripts\\pythonw.exe" -B "'+str(ROOT/'review_slice_optimization.py')+'" --store "%~dp0审核库"\n',encoding='utf-8-sig')
        print('FINAL',states,checks,flush=True)
    finally:
        app.destroy()


if __name__=='__main__':main()
