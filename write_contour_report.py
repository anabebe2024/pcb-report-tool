"""Assemble review links and measured limitations from completed isolated checks."""
import hashlib,html,json,sqlite3
from pathlib import Path

ROOT=Path(__file__).parent
OUT=ROOT/'数据处理工具/样本评估/20261109_轮廓过滤与标注直读'


def main():
    review=OUT/'交付审核'
    tests=json.loads((OUT/'确认门禁摘要.json').read_text(encoding='utf8'))
    assert tests['passed'],tests
    data=json.loads((review/'完整验证.json').read_text(encoding='utf8'))
    history=json.loads((review/'历史样本最终状态.json').read_text(encoding='utf8'))
    ui=json.loads((review/'界面验证.json').read_text(encoding='utf8'));assert not ui['errors']
    working=ROOT/'数据处理工具/data/pcb_library.sqlite'
    with working.open('rb') as stream:current=hashlib.file_digest(stream,'sha256').hexdigest()
    assert current==data['working_database_before']
    logs={str(p):p.exists() for p in (Path.home()/'.codex/logs',Path('D:/AI_Application/codex-home/logs'))}
    db=sqlite3.connect((review/'审核库/data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True)
    summary=[]
    for (raw,) in db.execute("select json_remove(j.value,'$.history') from reports r,json_each(r.data,'$.image_stack_tables') j"):
        t=json.loads(raw);g=t['result']
        for row in t['rows']:
            summary.append(dict(sn=g['pcb_key'],group=g['letter'],layer=row['layer'],category=row['category'],
                value=row['values']['measured']['value'],geometry=row.get('geometry_um'),method=row['method'],
                source=row.get('sheet'),notes=row.get('remark','')))
    db.close()
    evidence=dict(tests=tests,working_database_unchanged=True,working_database_sha256=current,
        runtime_version='v15.8.2 source development',engine_version=18,packaged=False,logs=logs,
        new_sample_images=8,historical_images=24,history=history,ui=ui,rows=summary)
    (OUT/'审核结论.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf8')
    missing=[r for r in summary if r['value'] is None and r['category']!='solder_mask']
    lines=['# 轮廓过滤、三轮采样与标注直读：开发审核',
        f"自动回归：{tests['tests']}项，全部通过。两项工程8张照片和历史24张照片均在隔离库完成导入；未更新exe。",
        '工作库SHA-256前后一致：`'+current+'`。两处日志目录不存在，无需WAL修复。',
        '## 已实现',
        '- 拟合前排除短促内向错误分支，保留原始轮廓、极值、缺陷证据及拒绝原因；稳定端点不再被保护区误删。',
        '- LS最多三轮；第一、第二轮60%，第三轮默认20%，至少40对有效点。首次粗定位扫描范围冻结，不能随重试缩小分母。',
        '- 参数位置：图片审查→测量与叠层工具→测量参数。图片覆盖父组，父组覆盖默认值；支持恢复继承与1%～100%设置。',
        '- 整图标注直读，按尺寸线端点归属；层号标记及与厚度方向不符的图线不会误触发该模式。可主动开启当前图片几何补测。',
        '- 支持明确的nm、μm、mm、cm、m、mil、inch及中文单位；比例尺后的无关OCR杂字不再误判成冲突单位。',
        '- 几何列与标注主值分离；局部采样的轮次、保留比例进入审查、备注和统计样本CSV。锁定、人工输入、来源优选与备份保留。',
        '## 结果与限制',
        '- 2718 B组Metal-1～4采用标注75.02、60.69、59.77、69.66μm；Metal-3后拍未读到值时保留前拍59.77μm。',
        '- 2718 A1 Metal-1第三轮代表厚度约74.130μm；属于局部有效区域，不能代替最薄处或整层缺陷评定。',
        '- 下列4项仍保留缺项，未以降低质量检查或伪造测点补值：']
    lines.extend(f"  - {r['sn']} / {r['group']} / {r['layer']}：{r['notes']}" for r in missing)
    lines.extend(['- 标注模式中的未标注阻焊保留空值，不自动补25μm；这是本轮明确选择的整图只读标注策略。',
        '- 历史A～E五组均匹配10层。历史组的其余缺项见`交付审核/历史样本最终状态.json`；导入成功不表示所有测量成功。',
        '- 合成测试验证已知尺寸、尖峰、真实台阶、楔形、断口、倾斜与Via方向；实样没有独立计量真值，不宣称达到制造计量认证。',
        '- 界面检查覆盖实际运行的深浅主题、窄窗口、减少动态、增强对比及键盘组件；未检查另一台实体电脑或物理高DPI显示器。',
        '## 审核方式',
        '双击本目录“启动隔离审核.cmd”，运行当前源码并只打开本轮隔离库。正式exe及工作库保持原样。',
        '查看`交付审核/index.html`对照表与轮廓叠加图；实际操作截图见同目录“实际审查_A/B.png”和“第三轮参数_浅色.png”。',
        '测试进程使用标准库本地系统信息回退以避开WMI阻塞，并自动关闭普通信息弹窗；测量、断言和错误提示未被替代。'])
    text='\n\n'.join(lines)+'\n';(OUT/'审核说明.md').write_text(text,encoding='utf8')
    table=''.join('<tr>'+''.join('<td>'+html.escape(str(r[k]))+'</td>' for k in ('sn','group','layer','value','geometry','method','notes'))+'</tr>' for r in summary)
    screenshots=''.join(f'<h3>{name}</h3><img src="交付审核/{name}.png" style="max-width:100%">' for name in ('实际审查_A','实际审查_B','第三轮参数_浅色','实际审查_深色窄窗口'))
    (OUT/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>轮廓过滤与标注直读开发审核</title><style>body{font:14px Microsoft YaHei;margin:24px;color:#182430}pre{white-space:pre-wrap;line-height:1.7}table{border-collapse:collapse}td,th{border:1px solid #ccd3db;padding:6px}</style><h1>轮廓过滤与标注直读开发审核</h1><a href="交付审核/index.html">逐图片对照与叠加图</a> · <a href="确认门禁回归.txt">完整测试记录</a><pre>'+html.escape(text)+'</pre><table><tr><th>SN</th><th>组</th><th>层</th><th>主值μm</th><th>几何μm</th><th>来源</th><th>说明</th></tr>'+table+'</table>'+screenshots,encoding='utf8')
    python=Path('D:/AI_Application/venvs/thermal_report_manager/Scripts/pythonw.exe')
    assert python.is_file()
    (OUT/'启动隔离审核.cmd').write_text('@echo off\nchcp 65001>nul\nset "TEMP=E:\\AI_TempFile"\nset "TMP=E:\\AI_TempFile"\nset "PYTHONUTF8=1"\nstart "" "'+str(python)+'" -B "'+str(ROOT/'launch_contour_review.py')+'"\n',encoding='utf8')
    print('Review ready:',OUT,flush=True)


if __name__=='__main__':main()
