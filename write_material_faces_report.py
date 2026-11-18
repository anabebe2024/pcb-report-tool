"""Build the review report from saved measurements and verification evidence."""
import csv,hashlib,html,json,sqlite3
from collections import Counter
from pathlib import Path
from validate_material_faces_review import ROOT,OUT,STORE,SOURCE,save

def read(name):return json.loads((OUT/name).read_text('utf-8'))

def main():
    groups=read('全部组级结果.json');imported=read('新增导入反馈.json');repeat=read('重复覆盖最终验证.json')
    new_ids={g['id'] for g in imported['groups']};new=[g for g in groups if g['group_id'] in new_ids]
    blocked=[g for g in new if g['kind']=='image_stack' and g['state']!='passed']
    rows=[dict(sn=g['sn'],group=g['group'],kind=g['kind'],sequence_state=g['state'],**r) for g in groups for r in g['rows']]
    with (OUT/'逐行审核清单.csv').open('w',newline='',encoding='utf-8-sig') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    with sqlite3.connect(STORE/'data/pcb_library.sqlite') as conn:
        active=conn.execute('SELECT COUNT(*) FROM reports WHERE deleted IS NULL AND purged=0').fetchone()[0]
        problems=json.loads(conn.execute("SELECT value FROM state WHERE key='import_problems'").fetchone()[0])
        pending=[dict(id=k,name=p['original_name'],reason=p['error'],files=len(p.get('files',[p['path']]))) for k,p in problems.items()]
    old_root=ROOT/'数据处理工具/样本评估/2026110501_v15.8/开发审核/审核库'
    def locks(root):
        with sqlite3.connect((root/'data/pcb_library.sqlite').resolve().as_uri()+'?mode=ro',uri=True) as c:
            value=c.execute("SELECT value FROM state WHERE key='overrides'").fetchone()
            return {k:v for k,v in json.loads(value[0] if value else '{}').get('cells',{}).items() if v.get('locked')}
    prior_locks=locks(old_root);after_locks=locks(STORE)
    assert all(after_locks.get(k)==v for k,v in prior_locks.items())
    cmd='@echo off\nchcp 65001 >nul\nset TEMP=E:\\AI_TempFile\nset TMP=E:\\AI_TempFile\nstart "" "D:\\AI_Application\\venvs\\thermal_report_manager\\Scripts\\pythonw.exe" -B "'+str(ROOT/'review_slice_optimization.py')+'" --store "%~dp0审核库"\n'
    (OUT/'打开本轮审核界面.cmd').write_text(cmd,encoding='utf-8')
    elapsed=read('导入阶段.json')[-1]['seconds']
    text=f'''# 2026-11-06 边界识别与重复导入审核

本轮仅修改开发代码及独立审核库，软件仍为v15.8，内部图片算法标识15；未构建exe或发布包。启动入口为“打开本轮审核界面.cmd”，依赖本机已安装环境，不能当作跨电脑离线包。

## 建议审核顺序

1. 打开本轮审核界面，进入图片叠层，按SN筛选GC202606-3028。
2. B组Dielectric-3已从空值恢复为129.682μm。B2中的Metal-3虽然整层拍摄截断，但其完整下表面可独立用于介质测量。
3. B组汇总Metal-5采用后拍B3中的合格观测，主值与几何值均为26.571μm；B2本图的Metal-5仍为候选，不用OCR或其他照片的数值冒充本图几何值。
4. 3028组的全局层序仍未闭合，局部测量保留，但不放开整组统计。新增异常组见下表，不能据此直接认定用户漏拍。
5. 导入报告 → 统一SN管理 → 待处理导入问题，可对2611的4组/6张图片按报告出具时间选择归属。不自动归并父组。

## 本轮数据

- 新目录输入139张，121种不同文件内容，其中6种已收录。
- 首轮新增收录{imported['imported']}张、{len(imported['groups'])}组；重复输入{imported['duplicate']}次；4组/6张待选择归属；收录或识别执行失败{len(imported['failed'])}组。
- 新建父组{imported['created']}个；审核库有效父组{active}个，图片组{len(groups)}组，已核对原图哈希{repeat['result']['verified_originals']}份。旧审核库中的人工锁定单元格{len(prior_locks)}个全部保留。
- 新增32个LS组中18个层序通过、14个未闭合；新增已识别图片均取得标尺校准。新增结果仍有196行缺少微米主值，包含候选/占位行，不等于196个执行异常。
- 原L10样本ABCDE五组均继续匹配10层，既有21个LS组的18通过/2冲突/1不足的状态未改变。

## 重复文件最终规则与验证

同一源文件按SHA-256内容判定，先比对哈希，再解析文件名。相同内容覆盖受管原件，复用父组和测量组；不重新识别未变化的图片，不增加表格行，保留人工修改及锁定。改名后的同内容文件同样适用。不同内容不覆盖旧原件；多个同SN父组时等待用户选择。已删除的记录不会因重复导入而自动恢复。

对139张再次执行最终覆盖规则：139次重复、139次原件覆盖，0新增父组/图片组、0新增待处理、0执行失败。已有2611待选择资料仍保留；父组、资料数量、测量结果及用户覆盖值不变。已补充同名不同内容、改名重复、已删除记录和显式重试等自动回归。

## 架构修改

- material_faces.py独立保存单侧材料界面的真实坐标、有效性与遮挡/截断原因。滤波只辅助候选定位；仍逐点检查原图两侧材料对比，不把拟合参考线当作边界。
- 对普通/暗铜包络要求两侧真实材料阶跃支持，避免凭零散亮颗粒扩张铜层。
- 几何结果未通过时，独立表面证据经原有拟合质量检查后才可成为替代几何候选；原候选轮廓、质量记录和历史保留。
- 金属一侧截断不再连带抹掉另一完整表面；相邻介质复用各自需要的表面，仍不跨图推算缺失厚度。
- 哈希重复判断在文件名解析前，修复改名后重复图片进入错误列表的问题；待选择资料支持重复覆盖及显式选择后的重试。

## 验证与限制

302项unittest回归通过；原工作库哈希未变。实际浅色、深色、1000×680窄审查窗口及图片显示已检查，无记录到的Tk回调错误；未进行另一台实体电脑或实体高DPI屏幕测试。

复测既有图片及首次新增导入、校验合计约{elapsed:.1f}秒。首次自动截图遇到窗口尺寸读取失败，补齐Win32接口类型检查后已补拍实际窗口；该轮CPU及UI峰值没有完整留存，不宣称识别提速。最终重复覆盖核验约{repeat['seconds']:.1f}秒，最长单次Tk更新{repeat['max_tk_update_seconds']:.3f}秒；该值不是另一台电脑输入响应的保证。

当前改善以实际轮廓和质量证据为准，不能将“校准成功”或“有数值”当作测厚精度已获认证。14个新增组仍有多层候选或跨图关联冲突，继续标红及阻断统计，供用户标定；未按预期层数强行删层。

## 新增层序异常组

|SN|组|预期金属层|唯一候选|状态|
|---|---|---:|---:|---|
'''
    for g in blocked:text+=f"|{g['sn']}|{g['group']}|{g['expected']}|{g['unique']}|{g['state']}|\n"
    text+='\n逐行值、来源及原因见逐行审核清单.csv；完整JSON、测试日志和真实截图均位于同目录。原工作库及旧正式包保持原样。\n'
    (OUT/'审核报告.md').write_text(text,encoding='utf-8')
    parts=[];in_table=False
    for line in text.splitlines():
        if not line:continue
        if line.startswith('|'):
            if line.startswith('|---'):continue
            if not in_table:parts.append('<table border="1" cellspacing="0" cellpadding="8">');in_table=True
            parts.append('<tr>'+''.join('<td>'+html.escape(c.strip())+'</td>' for c in line.strip('|').split('|'))+'</tr>');continue
        if in_table:parts.append('</table>');in_table=False
        if line.startswith('## '):parts.append('<h2>'+html.escape(line[3:])+'</h2>')
        elif line.startswith('# '):parts.append('<h1>'+html.escape(line[2:])+'</h1>')
        else:parts.append('<p>'+html.escape(line)+'</p>')
    if in_table:parts.append('</table>')
    body=''.join(parts)
    shots=''.join(f'<figure><img src="{name}" alt="{name}" style="max-width:100%"><figcaption>{name}</figcaption></figure>' for name in ('3028_B2介质边界_实际审查.png','重复覆盖反馈_实际界面.png','待选择父组_最终实际界面.png','深色窄窗口_实际审查.png'))
    (OUT/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>边界与重复导入审核</title><style>body{font:16px/1.7 "Microsoft YaHei",sans-serif;max-width:1400px;margin:32px auto;padding:0 24px;background:#f5f6f8;color:#202124}p{margin:.6em 0}figure{margin:24px 0}</style><h1>开发审核 · 2026-11-06</h1><p><a href="打开本轮审核界面.cmd">打开审核软件</a> · <a href="逐行审核清单.csv">逐行数据CSV</a> · <a href="审核报告.md">完整报告</a> · <a href="重复覆盖最终验证.json">重复覆盖证据</a></p>'+body+shots,encoding='utf-8')
    legacy=ROOT/'数据处理工具/样本评估/2026110501_v15.8/开发审核/index.html'
    old=legacy.read_text('utf-8')
    if '20261106_边界与重复导入审核' not in old:
        notice='<p><strong>2026-11-06：已有新一轮独立审核库，含本次新增样本。</strong><a href="../../20261106_边界与重复导入审核/index.html">打开最新审核报告及软件入口</a>。本页与原启动脚本保留作历史审核。</p>'
        legacy.write_text(old.replace('<h1>',notice+'<h1>',1),encoding='utf-8')
    files=['material_faces.py','contour_metrology.py','image_materials.py','slice_library.py','sn_library.py','slice_vision.py','slice_text.py','image_calibration.py','slice_ui.py','import_feedback_ui.py','build_visual_manual.py']
    save('最终代码与数据检查.json',dict(app_version='v15.8',engine_version=15,tests=302,active_parents=active,groups=len(groups),
        preserved_locked_cells=len(prior_locks),pending=pending,files={f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files},
        original_database=read('原工作库检查.json'),logs={str(p):p.exists() for p in (Path.home()/'.codex/logs',Path('D:/AI_Application/codex-home/logs'))}))
    print(json.dumps(dict(active=active,groups=len(groups),images=repeat['result']['verified_originals'],pending=pending),ensure_ascii=False))

if __name__=='__main__':main()
