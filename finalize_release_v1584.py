"""Verify portable archives and record the release evidence without modifying user data."""
import html,json,zipfile,shutil
from pathlib import Path
from library_store import digest
from prepare_release_v1584 import ROOT,OUT,AUDIT

def main():
    tests=json.loads((AUDIT/'最终回归.json').read_text(encoding='utf8'))
    assert tests['tests']>=386 and not tests['errors'] and not tests['failures']
    frozen=json.loads((ROOT/'数据处理工具/稳健测量验证/v15.8.4/冻结程序迁移验证.json').read_text(encoding='utf8'))
    assert frozen['gui_closed_cleanly'] and frozen['managed_images_available']==201
    assert frozen['source_excel_available']==81
    protection=json.loads((OUT/'原库保护.json').read_text(encoding='utf8'))
    assert digest(ROOT/'数据处理工具/data/pcb_library.sqlite')==protection['working_sha256']
    old=json.loads((AUDIT/'原库与发布包校验.json').read_text(encoding='utf8'))
    assert all(digest(ROOT/f'PCB_Report_Tool_Offline_v15.8.3_{kind}.zip')==sha for kind,sha in old['packages'].items())
    packages=[]
    for kind in ('Empty','Full'):
        folder=ROOT/f'PCB_Report_Tool_Offline_v15.8.4_{kind}'
        path=ROOT/(folder.name+'.zip')
        with zipfile.ZipFile(path) as archive:
            assert archive.testzip() is None
            names=archive.namelist();manifest=json.loads(archive.read('release_manifest.json'))
            assert manifest['summary']['version']=='v15.8.4'
            assert '用户手册/v15.8.4更新说明.html' in names and '用户手册/v15.8.4更新说明.pdf' in names
            if kind=='Empty':assert not any(n.startswith(('data/','library/','backups/')) for n in names)
        for relative,expected in manifest['sha256'].items():assert digest(folder/relative)==expected,relative
        packages.append(dict(kind=kind,path=str(path),bytes=path.stat().st_size,sha256=digest(path),zip_crc='passed',manifest_files=len(manifest['sha256'])))
    logs=[dict(path=str(p),exists=p.exists()) for p in (Path.home()/'.codex/logs',Path('D:/AI_Application/codex-home/logs'))]
    result=dict(version='v15.8.4',release_date='2026-11-10',tests=tests,packages=packages,frozen=frozen,
                working_database_unchanged=True,previous_release_unchanged=True,logs=logs,physical_other_pc_test=False)
    (ROOT/'PCB_Report_Tool_v15.8.4_交付校验.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    shutil.copy2(AUDIT/'最终回归.txt',OUT/'386项回归.txt')
    report=f'''# v15.8.4 小版本交付验证

2026-11-10。已发布整行／整列单选、Ctrl不连续多选、Shift范围选择及按实际选区隐藏、锁定／解锁。隐藏不删除数据，不改变统计口径；还原隐藏项恢复当前视图行列。包含空白编辑、尺寸拖动、尺寸标注驱动暗铜碎片合并及层序校验。

{tests['tests']}项自动回归通过。历史201张／104组完成候选定位、标注分流及层序专项复核，不是201张的全部几何重测。2786-B的79.20μm正确归属，4层匹配通过；3028-A缺层报警与统计阻断保留。仍未闭合的6组详见此前专项审核报告，没有为发布强制补层。

离线exe在独立迁移目录、无开发Python或OCR路径、原绝对路径无效的条件下，统计探测、Via识别探测、201张受管图片及81个含Excel资料父组定位通过。GUI正常出现并关闭，本机单次窗口出现耗时{frozen['gui_startup_seconds']:.2f}秒；这不是另一台电脑的实测性能。

两个ZIP的CRC与发布目录逐文件SHA-256清单检查通过。Empty不包含data、library或backups，可用于升级；Full携带97个父组的完整资料，仅解压到新目录使用。升级保留自己的data、library、backups，勿以Full包数据库覆盖自己的库。

随包HTML/PDF更新操作说明含实际运行截图。日常数据库及旧v15.8.3两个发布包校验值未变。本轮没有安装依赖或联网验证license。日志目录检查见交付校验JSON。

未检查：另一台实体电脑、实体高DPI显示器；没有重测所有201张图片的几何厚度。识别限制与缺层组继续保留。
'''
    (OUT/'交付验证报告.md').write_text(report,encoding='utf8')
    (OUT/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>v15.8.4交付验证</title><style>body{font:16px Microsoft YaHei;max-width:1200px;margin:32px auto;line-height:1.8}pre{white-space:pre-wrap}img{max-width:100%}</style><pre>'+html.escape(report)+'</pre><img src="../../稳健测量验证/v15.8.4/冻结程序主界面.png">',encoding='utf8')
    print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__':main()
