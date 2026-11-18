"""Final CRC/digests and evidence for the accepted UI patch."""
import hashlib,json,zipfile,html
from pathlib import Path

def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

if __name__=='__main__':
    root=Path(__file__).parent;out=root/'数据处理工具/发布验证/v15.8.2'
    frozen=json.loads((root/'数据处理工具/稳健测量验证/v15.8.2/冻结程序迁移验证.json').read_text(encoding='utf-8'))
    assert frozen['gui_closed_cleanly'] and frozen['managed_images_available']==201
    result={'version':'v15.8.2','tests':317,'packages':[],'runtime_python_on_path':False,
            'physical_other_pc_test':False,'schema_changed':False,'algorithm_changed':False,
            'gui_startup_seconds':frozen['gui_startup_seconds']}
    for kind in ['Empty','Full']:
        package=root/f'PCB_Report_Tool_Offline_v15.8.2_{kind}.zip'
        with zipfile.ZipFile(package) as archive:
            assert archive.testzip() is None
            manifest=json.loads(archive.read('release_manifest.json'))
            assert manifest['summary']['version']=='v15.8.2'
            assert all('用户手册/v15.8.2更新说明.'+ext in archive.namelist() for ext in ['html','pdf'])
            if kind=='Empty':assert not any(n.startswith(('data/','library/','backups/')) for n in archive.namelist())
        folder=package.with_suffix('')
        assert sha(folder/'PCB_Report_Tool.exe')==manifest['sha256']['PCB_Report_Tool.exe']
        result['packages'].append(dict(path=str(package),bytes=package.stat().st_size,sha256=sha(package),crc='ok'))
    original=sha(root/'数据处理工具/data/pcb_library.sqlite')
    assert original=='408d327f8587e53539a2dfc45cecfe1427fbb03fb92528b33cefc667b5a8140f'
    result['working_database_unchanged']=True
    expected={'Empty':'09c0be8939a90cbcc819c2283a0fe6973f08a6585f8f624c0e6a6e082ed56be6',
              'Full':'0e058e5aa29a28644da17e05cb319541b12407228d86d651eed415018e3f2034'}
    result['v15.8.1_packages_unchanged']=all(sha(root/f'PCB_Report_Tool_Offline_v15.8.1_{kind}.zip')==digest for kind,digest in expected.items())
    assert result['v15.8.1_packages_unchanged']
    result['logs']={str(p):p.exists() for p in [Path.home()/'.codex/logs',Path('D:/AI_Application/codex-home/logs')]}
    (root/'PCB_Report_Tool_v15.8.2_交付校验.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    body='''v15.8.2 UI工作台小版本，2026-11-09。
317项回归通过；原工作库及v15.8.1压缩包校验不变，识别算法、统计口径和数据库结构未更改。
空库包用于升级程序，保留原data、library、backups；完整资料包仅在新目录解压审核。
冻结exe已在E盘迁移目录、无开发Python路径、原始绝对来源路径不可用条件下，检查统计、图片识别、201张受管图片和81个具有可用Excel原件的父组定位，GUI正常启动并关闭。
实际UI已检查主表、图片审查、统计、设置与资料弹窗，覆盖深浅主题及窄窗口。没有另一台电脑或实体高DPI验证，不以本机单次启动时间代表冷启动或异机性能。
两包包含真实截图的HTML/PDF更新说明；ZIP CRC和SHA-256校验完成。
构建进程采用Python本地系统信息回退，避免WMI查询等待，不更改Windows或软件运行时系统检测行为。
厚度缺失、层序冲突等识别限制仍然存在；本版仅发布已认可的界面更新。
'''
    (out/'交付验证报告.md').write_text(body,encoding='utf-8')
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>v15.8.2交付验证</title><style>body{font:16px Microsoft YaHei,sans-serif;max-width:1200px;margin:32px auto;line-height:1.8}pre{white-space:pre-wrap}img{max-width:100%}</style><h1>v15.8.2交付验证</h1><pre>'+html.escape(body)+'</pre><p><a href="../../设计预览/20261108_工程测量工作台/index.html">真实UI截图</a> · <a href="317项回归.txt">317项完整测试</a></p><img src="../../稳健测量验证/v15.8.2/冻结程序主界面.png">',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False),flush=True)
