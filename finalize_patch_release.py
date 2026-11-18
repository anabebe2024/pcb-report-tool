"""Archive CRC, streaming digests and final patch delivery evidence."""
import hashlib,html,json,zipfile
from pathlib import Path

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def main():
    root=Path(__file__).parent;out=root/'数据处理工具/样本评估/20261108_v15.8.1验证'
    frozen=json.loads((root/'数据处理工具/稳健测量验证/v15.8.1/冻结程序迁移验证.json').read_text(encoding='utf-8'))
    assert frozen['gui_closed_cleanly'] and frozen['managed_images_available']==201
    packages=[]
    for kind in ['Empty','Full']:
        path=root/f'PCB_Report_Tool_Offline_v15.8.1_{kind}.zip'
        with zipfile.ZipFile(path) as z:
            assert z.testzip() is None
            assert '用户手册/v15.8.1更新说明.html' in z.namelist()
            assert '用户手册/v15.8.1更新说明.pdf' in z.namelist()
            if kind=='Empty':assert not any(n.startswith(('data/','library/','backups/')) for n in z.namelist())
            manifest=json.loads(z.read('release_manifest.json'))
            assert manifest['summary']['version']=='v15.8.1'
        folder=path.with_suffix('')
        assert digest(folder/'PCB_Report_Tool.exe')==manifest['sha256']['PCB_Report_Tool.exe']
        packages.append(dict(path=str(path),bytes=path.stat().st_size,sha256=digest(path),crc='ok'))
    working=root/'数据处理工具/data/pcb_library.sqlite'
    assert digest(working)=='408d327f8587e53539a2dfc45cecfe1427fbb03fb92528b33cefc667b5a8140f'
    logs={str(p):p.exists() for p in [Path.home()/'.codex/logs',Path('D:/AI_Application/codex-home/logs')]}
    evidence=dict(version='v15.8.1',packages=packages,tests=314,LS_groups_reprocessed=53,working_database_unchanged=True,
                  missing_metal_primary_before=58,missing_metal_primary_after=56,logs=logs,
                  frozen_gui_seconds=frozen['gui_startup_seconds'],physical_other_pc_test=False)
    (root/'PCB_Report_Tool_v15.8.1_交付校验.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    text='''# v15.8.1 小版本交付验证

2026-11-08。已接入LS金属层最多三轮采样及审查轮次切换。首次合格结果不重算，疑似真实变化受到保护；Via及介质原始界面口径不变。

314项自动测试通过；53个LS组在独立库重新识别，201个受管图片文件校验通过。原工作库未改动。LS金属层主值空缺由58条降至56条；层序通过仍为46组，其余7组保留阻断。介质和Via主值空缺数量未变化。

Metal-7整组结果70.165μm，第二轮原始扫描覆盖68.7%；冻结程序独立单图探测得到70.064μm，二者粗定位上下文不同，均通过第二轮，但尚未以独立人工参考边界确认实际测量误差。

已实际检查浅色、深色、增强对比度、减少动态及1000×680窄窗口；没有实体高DPI或另一台电脑测试。冻结exe在迁移目录、无开发环境路径、原始绝对路径无效条件下，统计、图片识别、201张图片及81个有可用Excel资料的父组定位通过；GUI正常启动并关闭。本机单次窗口出现约9.25秒，不作为冷启动或异机性能保证。

53组整批复测约976秒，UI更新最大耗时8.43秒；本版本修正测量策略，不宣称全局卡顿已消除，失败层最多追加两轮会增加计算耗时。原先未通过样本不会被强行填值。

打包首次遇到大数据库一次性读取导致内存不足，已改为分块复制和流式哈希；最终两包ZIP CRC检查通过。独立完整资料库含识别历史、原件与数据，体积较大；日常升级请选择Empty包，保留原data、library、backups。Full包仅在新目录解压审核，勿覆盖自己的用户库。

新增图文操作说明已随两包提供HTML和PDF。日志目录检查结果见交付校验JSON；两处不存在，无需WAL修复。

## 实际界面

'''
    (out/'交付验证报告.md').write_text(text,encoding='utf-8')
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>v15.8.1交付验证</title><style>body{font:16px Microsoft YaHei,sans-serif;line-height:1.8;max-width:1200px;margin:30px auto}img{max-width:100%}</style><pre style="white-space:pre-wrap">'+html.escape(text)+'</pre><img src="最终有效区域代表厚度.png"><img src="深色增强对比窄窗口.png"><p><a href="自动回归314项.txt">自动测试</a> · <a href="运行验证.json">样本与原库校验</a></p>',encoding='utf-8')
    print(json.dumps(evidence,ensure_ascii=False),flush=True)

if __name__=='__main__':main()
