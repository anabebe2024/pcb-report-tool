"""Render measured experiment evidence; no application or database mutation."""
import csv,hashlib,html,json,re
from pathlib import Path
from evaluate_resampling import OUT,ROOT


def main():
    data=json.loads((OUT/'三轮评估结果.json').read_text(encoding='utf-8'))
    lines=[];csvrows=[]
    for case in data['cases']:
        first=case['rounds'][0];last=case['rounds'][-1]
        value=last['representative_px']*case['scale'] if last['representative_px'] is not None and case['scale'] else None
        label='首次保留' if first['accepted'] else '二次采样恢复' if last['accepted'] else '不发布，保留候选'
        name=f"{case['sn']} {case['group']} / {case['file'].split('-')[-1]} / Metal-{case['layer']}"
        lines.append(f"| {name} | {len(case['rounds'])} | {label} | {value:.3f} | {last['original_scan_coverage']:.1%} |")
        for r in case['rounds']:
            csvrows.append(dict(SN=case['sn'],组=case['group'],文件=case['file'],层号=case['layer'],轮次=r['round'],可发布=r['accepted'],
                候选厚度_um=r['representative_px']*case['scale'] if r['representative_px'] is not None and case['scale'] else '',
                原扫描覆盖率=r['original_scan_coverage'],模型=r['model'],原因='；'.join(r['reasons']),
                真实变化保护=r['extra'].get('supported_variation_requires_review',False),采样区间=json.dumps(r['regions'])))
    with (OUT/'逐轮结果.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(csvrows[0]));w.writeheader();w.writerows(csvrows)
    md='''# 三轮重采样：修改计划与独立评估

完成日期：2026-11-08。评估跨夜进行，资料目录保留启动时的20261107标签。

## 结论

用户提出的“缩小不可靠区域、最多三轮采样”具有实际价值，但必须附带原始长度覆盖率及真实变化保护。6条实图观测中，原来失败的4条有2条恢复了可发布候选，2条原本有效的对照保持首次结果。另2条因真实变化疑点或有效长度不足继续不发布。此为当前小样本实验结论，不是跨项目准确率。

主案例3093 B2 Metal-7在第二轮得到几何候选70.165μm；有效点占原始扫描长度68.7%。首次有效覆盖70.8%，重采样没有通过缩小分母制造更高覆盖率。修复的是影响方向检查的边界区域，而不是放宽检查门槛。该值尚未经过独立人工参考边界精度核验，不等同于已证实的真实厚度。

## 一、定制修改计划

### 1. 固定三轮，不以一定出值为目标

| 轮次 | 采样策略 | 停止条件 |
|---|---|---|
| 第一次 | 现有全范围轮廓提取、拟合与检查 | 合格即返回，已有可靠结果不重采样 |
| 第二次 | 从首次上下边界均有效的连续区域选取样区；每区去除3px端部后至少保留40px；在原图重新提取，不只是删点重拟合 | 质量检查、至少40点、原始长度覆盖至少60%同时通过才发布 |
| 第三次 | 仅在第二轮留下的有效区域继续收缩；每区去除9px端部后至少保留80px，重新提取 | 合格则返回；仍失败则停止，保留候选及原因 |

这里的40/80px连续区域长度、3/9px端部缩进是本轮固定工程初值，不是行业规范；没有按文件名、SN或标注厚度特判。

### 2. 采样资格与保护

- 沿用原图坐标，允许多个有效区间共同拟合；不平移拼接，不跨断口或遮挡生成采样点。
- 排除仅依据边界提取状态、上下配对资格及连续有效长度，不按厚度均值或拟合残差排名删点。原始轮廓和各轮范围完整保存。
- 本轮采用更保守的固定分母：整个首次扫描长度，包含未知和断口；任何后续轮次均不得换成缩小后的ROI长度。软件接入时如需区分已证实的物理断口，可另列指标，但不能改变初始分母而不说明。
- 存在可靠台阶、非平行或局部厚度差异证据时，缩区结果不得自动替代整层；保留候选，进入真实边界复核。若首次完整数据已经能输出变厚度结果，保留该完整口径。
- 拍摄截断且采样资格不合格时直接停止，不通过缩区补齐不存在的边界。
- 第三轮后仍不合格保留红色空值；不会无限重试。若后续发布缩区结果，界面应明确“有效区域代表厚度”，不能暗示涵盖被剔除区域。

### 3. 接入范围（尚未执行）

保持首次算法不变，在轮廓测量模块增加有界重采样入口；共用原图预处理，最多追加两轮。调用方保留每轮区域、覆盖率、拒绝原因、最终取值轮次和原始结果。现有层序、原标注优先、后拍优选、人工锁定及单位换算口径不变。

审查窗口增加采样轮次切换、保留区/排除区叠加；不把每轮试算添加成新的汇总子行。后台执行，支持进度，避免在UI线程反复解码原图。

## 二、实图独立结果

表内“不发布”的数值只是试算候选，绝不能填入生产汇总表。采用同一套区域规则，未按案例分别调参。

| 案例 | 总轮数 | 结论 | 最后一轮数值/候选μm | 原始长度有效覆盖 |
|---|---:|---|---:|---:|
'''+ '\n'.join(lines)+'''

主案例图片对照依次为：原图、首次有效轮廓、第二轮有效轮廓。绿色为上边界、青色为下边界；这是独立实验叠加，不是已经更新的软件截图。各轮未采样的位置不补线。

![主案例逐轮对照](GC202609-3093_B_7_6.png)

![3028另一恢复案例](GC202606-3028_B_4_2.png)

## 三、反例验证及风险发现

共12种合成场景：平直、倾斜、暗区、真实断口、真实台阶、楔形、标注遮挡、照片截断、低置信度、少量可靠铜面、真实台阶与断口、少数真实台阶与断口。内置断言均通过。

- 已知30px的平直层为30.000px，倾斜层为29.982px，误差小于1px。
- 真实台阶及楔形保留变厚度口径，不作为单一平行等厚层发布；断口内没有生成厚度采样点。
- 低置信度和少量可靠铜面均执行到第三轮后停止，不因ROI缩小而通过；照片截断直接不采样。
- 特别反例“少数真实台阶与断口”：单纯去除短区间后会得到一个看似完美的30px平行结果，但真实的少量厚铜面被丢掉了。最终策略识别到首次已有真实变化证据，阻止发布这一错误的整层结果。这说明不加保护的“缩到能出值”为止不可采用。

## 四、验证过程与数据边界

最终一次评估约33秒，包含库内目标遍历、6条实图逐轮提取、12种合成场景及结果写出，不是单层耗时基准。生产识别模块、原工作数据库及独立审核数据库执行前后SHA-256均一致，检查记录保存在“三轮评估结果.json”。

没有运行生产全量回归或批量重识别：本轮仅评估未接入的实验脚本。尚未完成独立人工参考边界误差验证、跨项目泛化验证和UI交互接入。下一阶段应先核准实图边界与候选值，再接入共享模块，运行现有311项回归、全部LS/Via样本及锁定/来源回归；不直接重写用户数据。

## 五、交付

逐轮结果.csv包含轮次、原始覆盖率、区间、拟合原因及保护状态。完整原始/重提取轮廓保存在各案例JSON中。生产模块与数据库未修改，未发布、未打包。
'''
    (OUT/'修改计划与评估报告.md').write_text(md,encoding='utf-8')
    parts=[];table=False
    for line in md.splitlines():
        if line.startswith('|'):
            if not table:parts.append('<table>');table=True
            cells=line.strip('|').split('|')
            if all(set(c.strip())<=set('-:') for c in cells):continue
            parts.append('<tr>'+''.join('<td>'+html.escape(c.strip())+'</td>' for c in cells)+'</tr>');continue
        if table:parts.append('</table>');table=False
        if line.startswith('!['):
            alt,src=re.match(r'!\[(.*?)\]\((.*?)\)',line).groups();parts.append(f'<figure><img src="{src}"><figcaption>{html.escape(alt)}</figcaption></figure>')
        elif line.startswith('#'):
            level=len(line)-len(line.lstrip('#'));parts.append(f'<h{level}>{html.escape(line[level:].strip())}</h{level}>')
        elif line:parts.append('<p>'+html.escape(line)+'</p>')
    if table:parts.append('</table>')
    (OUT/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>三轮重采样独立评估</title><style>body{font:16px Microsoft YaHei,sans-serif;max-width:1250px;margin:32px auto;background:#f5f6f8;color:#202124;line-height:1.75}table{border-collapse:collapse;width:100%;background:white}td{border:1px solid #d9dde3;padding:8px}img{max-width:100%}figure{margin:24px 0}</style>'+''.join(parts)+'<p><a href="逐轮结果.csv">逐轮CSV</a> · <a href="三轮评估结果.json">完整检查记录</a></p>',encoding='utf-8')
    for previous in ['20261107_暗铜轮廓方案验证','20261107_层序与观测优选审核']:
        path=OUT.parent/previous/'index.html';content=path.read_text(encoding='utf-8')
        link='<p><a href="../20261107_三轮重采样评估/index.html">查看三轮重采样计划与最终独立评估（2026-11-08）</a></p>'
        if link not in content:path.write_text(content+link,encoding='utf-8')
    logs=[Path.home()/'.codex/logs',Path('D:/AI_Application/codex-home/logs')]
    (OUT/'日志检查.json').write_text(json.dumps({str(p):p.exists() for p in logs},ensure_ascii=False,indent=2),encoding='utf-8')
    print('REPORT',OUT)


if __name__=='__main__':main()
