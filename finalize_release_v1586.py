"""Verify manifests, unchanged user data and measured responsiveness before delivery."""
import json,zipfile
from pathlib import Path
from library_store import APP_VERSION,digest
from prepare_concurrency_validation import ROOT,OUT


def read(name):return json.loads((OUT/name).read_text(encoding='utf8'))


def main():
    tests=read('最终回归.json');assert tests['tests']>=455 and tests['failures']==tests['errors']==0
    workflows=read('真实操作验证.json');assert workflows['locked_value_preserved'] and workflows['unlocked_value_refreshed'] and not workflows['callbacks']
    assert max(workflows[key]['max_ui_gap_ms'] for key in ('locked_reprocess','unlocked_reprocess'))<=500
    worker=read('冻结计算进程验证.json');assert worker['frozen_worker_passed'] and worker['one_and_two_threads_equal']
    upgrade=read('实际升级覆盖与迁移.json');assert upgrade['locks_notes_settings_preserved'] and upgrade['full_and_light_restore']
    frozen=json.loads((ROOT/'数据处理工具/稳健测量验证/v15.8.6/冻结程序迁移验证.json').read_text(encoding='utf8'))
    assert frozen['gui_closed_cleanly'] and frozen['managed_images_available']==201
    protected=read('原库保护.json');assert digest(ROOT/'数据处理工具/data/pcb_library.sqlite')==protected['working_sha256']
    previous=json.loads((ROOT/'PCB_Report_Tool_v15.8.5_交付校验.json').read_text(encoding='utf8'))
    for package in previous['packages']:assert digest(Path(package['path']))==package['sha256']
    packages=[]
    for kind in ('Empty','Full'):
        folder=ROOT/f'PCB_Report_Tool_Offline_{APP_VERSION}_{kind}';path=ROOT/(folder.name+'.zip')
        with zipfile.ZipFile(path) as archive:
            assert archive.testzip() is None
            manifest=json.loads(archive.read('release_manifest.json'));assert manifest['summary']['version']==APP_VERSION
            assert '用户手册/v15.8.6更新说明.html' in archive.namelist()
            if kind=='Empty':assert not any(n.startswith(('data/','library/','backups/')) for n in archive.namelist())
        for relative,sha in manifest['sha256'].items():assert digest(folder/relative)==sha,relative
        packages.append(dict(kind=kind,path=str(path),bytes=path.stat().st_size,sha256=digest(path),files=len(manifest['sha256']),zip_crc='passed'))
    baseline=read('baseline.json');auto=read('final_auto.json');low=read('final_low.json')
    assert baseline['compute']['sha256']==auto['compute']['sha256']==low['compute']['sha256']
    logs={str(p):p.exists() for p in (Path('D:/AI_Application/codex-home/logs'),Path('D:/AI_Application/codex-repair/userhome/.codex/logs'),Path.home()/'.codex/logs')}
    value=dict(version=APP_VERSION,tests=tests,packages=packages,baseline=baseline,automatic=auto,low_resource=low,
               workflows=workflows,frozen_worker=worker,upgrade=upgrade,working_library_unchanged=True,previous_release_unchanged=True,
               logs=logs,physical_other_pc_test=False,algorithm_changed=False,business_schema_changed=False)
    (ROOT/'PCB_Report_Tool_v15.8.6_交付校验.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
    report=f'''# v15.8.6 后台识别与响应优化验证

2026-11-18。交付Empty升级包和Full完整资料包。未安装新依赖，保持离线运行、业务数据版本5及测量引擎22。

## 已完成

- 模板预检、整组识别、工作台自动测量进入独立计算进程，每实例最多一个识别任务。自动模式按资源使用1～2个OpenCV线程；低资源固定1个。OCR及数值库额外线程受限。
- 单图预览、审查和全组位置审查后台解码缩放，丢弃过期请求，取消离开视区的排队缩略图；Tk对象仅在主线程创建。
- 候选编辑复用只读轮廓证据，任务结束复用后台显示快照，不再在界面线程重复读取全库。
- 自动计算结果、人工修改、锁定、解锁刷新及原选源规则保留。新增运行性能设置和真实截图操作说明。

## 同机隔离库测量

| 操作或指标 | 修改前 | 自动模式 | 低资源模式 |
|---|---:|---:|---:|
| 图片审查打开最大事件间隔 | {baseline['operations']['review_open']['max_gap_ms']:.1f} ms | {auto['operations']['review_open']['max_gap_ms']:.1f} ms | {low['operations']['review_open']['max_gap_ms']:.1f} ms |
| 切图最大事件间隔 | {baseline['operations']['next_image']['max_gap_ms']:.1f} ms | {auto['operations']['next_image']['max_gap_ms']:.1f} ms | {low['operations']['next_image']['max_gap_ms']:.1f} ms |
| 连续缩放最大事件间隔 | {baseline['operations']['zoom']['max_gap_ms']:.1f} ms | {auto['operations']['zoom']['max_gap_ms']:.1f} ms | {low['operations']['zoom']['max_gap_ms']:.1f} ms |
| 四张LS图片识别耗时 | {baseline['compute']['seconds']:.2f} s | {auto['compute']['seconds']:.2f} s | {low['compute']['seconds']:.2f} s |
| 同次识别主进程CPU时间 | {baseline['compute']['parent_cpu_s']:.2f} s | {auto['compute']['parent_cpu_s']:.2f} s | {low['compute']['parent_cpu_s']:.2f} s |

识别完整结果SHA-256三种路径完全一致：`{auto['compute']['sha256']}`。
主进程CPU降低表示计算已转入子进程，不代表整机CPU消耗同比降低。子进程峰值工作集约{auto['compute']['worker']['peak_working_set_bytes']/1024**2:.0f} MiB；低资源模式约{low['compute']['worker']['peak_working_set_bytes']/1024**2:.0f} MiB。低资源策略限制并发，不宣称减少该算法的基础内存需求。
审查打开测量包含真实Tk事件；最终采样额外保留了初始化函数剖析开销，数字仅用于本机观察，不是硬件最低配置或加速保证。

真实修改/锁定耗时{workflows['edit_lock_ms']:.1f} ms，解锁{workflows['unlock_ms']:.1f} ms；重识别含保存和界面刷新时，最大事件间隔分别为{workflows['locked_reprocess']['max_ui_gap_ms']:.1f} / {workflows['unlocked_reprocess']['max_ui_gap_ms']:.1f} ms，均低于本轮500 ms目标。锁定值保留、解锁值被新自动结果替换。

## 验收

- {tests['tests']}项完整回归通过，0失败、0错误。新增覆盖后台回调线程、过期结果、关闭窗口、异步错误、可视缩略图取消、并发任务串行、真实计算子进程、显示快照、设置合并及候选不改写原始证据。
- 冻结程序在无外部Python、OCR和视觉库PATH的环境中启动；真实Via图片的独立计算任务在1/2线程下结果一致。原件绝对路径置为不可用后，201张图片及Excel受管原件仍可定位。
- 实际升级覆盖、异路径启动、锁定/备注/设置保留、完整与轻量备份恢复通过。
- 运行性能设置、深浅主题实际截图已核对；窄窗口、键盘、增强对比度和减少动态效果通过现有回归。未进行其他电脑、物理高DPI屏幕或低配实体机器测试。
- 包内CRC、文件清单SHA-256、用户原库及v15.8.5发布包未变化检查通过。日志检查目录状态：`{json.dumps(logs,ensure_ascii=False)}`；目录均不存在时无需WAL修复。

## 使用与升级

设置 → 运行性能 → 自动/低资源 → 保存，下次识别生效。关闭旧程序并完整备份，使用Empty升级包覆盖程序，保留data、library、backups。Full包解压至新目录。详见包内`用户手册/v15.8.6更新说明.html`。

## 本轮代码审查

已保留修改前及简化评估前源码快照；只评估本轮差异的复用、质量与效率。移除不必要的轮廓深拷贝和重复全库读取，保留验证、例外、校准、锁定和事务。新增与原有回归通过后，未发现本轮阻断交付的问题。未对单个SN、文件名或图片添加特殊识别分支。

此软件仅供仿真与PCB设计团队使用。
'''
    (OUT/'交付验证报告.md').write_text(report,encoding='utf8')
    (OUT/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>v15.8.6验证</title><style>body{font:16px Microsoft YaHei;margin:32px;line-height:1.7}pre{white-space:pre-wrap}img{max-width:1100px;width:100%}</style><h1>v15.8.6 验证报告</h1><p><a href="交付验证报告.md">完整报告</a> · <a href="最终回归.txt">回归记录</a> · <a href="真实操作验证.json">真实操作数据</a></p><pre>'+__import__('html').escape(report)+'</pre><h2>实际运行截图</h2>'+''.join(f'<img src="{p}">' for p in ('运行性能设置.png','light_图片审查.png','dark_图片审查.png')),encoding='utf8')
    print(json.dumps(dict(verified=True,version=APP_VERSION,tests=tests,packages=packages),ensure_ascii=False),flush=True)


if __name__=='__main__':main()
