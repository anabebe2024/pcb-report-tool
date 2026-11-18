"""Prepare a separate review library and capture actual self-measurement windows."""
import copy,hashlib,html,json,os,time,zipfile,ast
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'数据处理工具/样本评估/20261117_用户自测工作台'


def digest(path):
    with path.open('rb') as file:return hashlib.file_digest(file,'sha256').hexdigest()


def main():
    os.environ['TEMP']=os.environ['TMP']=r'E:\AI_TempFile'
    from library_store import LibraryStore
    from slice_library import get_table,import_images
    from slice_ui import SliceReview
    from self_measurement_ui import MeasurementWorkbench
    from launch_grid_review import application
    from build_visual_manual import capture_window
    OUT.mkdir(parents=True,exist_ok=True)
    daily=ROOT/'数据处理工具/data/pcb_library.sqlite';before=digest(daily)
    files=['self_measurement.py','self_measurement_ui.py','review_candidates.py','review_table_ui.py','slice_ui.py']
    with zipfile.ZipFile(OUT/'代码评估前快照.zip','w',zipfile.ZIP_DEFLATED) as archive:
        for name in files:archive.write(ROOT/name,name)
    for name in ('self_measurement.py','self_measurement_ui.py'):
        tree=ast.parse((ROOT/name).read_text(encoding='utf8'))
        for node in ast.walk(tree):
            if isinstance(node,ast.ClassDef):
                methods=[n.name for n in node.body if isinstance(n,ast.FunctionDef)]
                assert len(methods)==len(set(methods)),(name,'duplicate methods')
    store=LibraryStore(OUT/'审核库',register=False)
    if not store.conn.execute('SELECT 1 FROM reports LIMIT 1').fetchone():store.import_bundle(ROOT/'数据处理工具/样本评估/20261112_候选编辑与中间汇总/隔离审核资料.zip')
    via=ROOT/'PCB切片样本图/PCB切片数据_20261019/PCB切片数据_20261019/GC202508-2690-GS3303EPB_BIB_V1-ZJY-Via-A1.jpg'
    if not store.conn.execute("SELECT 1 FROM reports WHERE json_array_length(data,'$.image_via_tables')>0").fetchone():
        imported=import_images(store,[via]);(OUT/'Via隔离导入.json').write_text(json.dumps(imported,ensure_ascii=False,indent=2),encoding='utf8')
    groups={kind:store.conn.execute(f"SELECT r.id,json_extract(j.value,'$.table_id') FROM reports r,json_each(r.data,'$.{key}') j WHERE r.deleted IS NULL LIMIT 1").fetchone() for kind,key in [('image_stack','image_stack_tables'),('image_via','image_via_tables')]}
    store.close()
    with patch('platform._wmi_query',side_effect=OSError('offline fallback')):app=application(OUT/'审核库')
    errors=[];app.report_callback_exception=lambda *error:errors.append(str(error))
    def settle():
        for _ in range(5):app.update();time.sleep(.04)
    def capture(win,name):settle();capture_window(win).save(OUT/name)
    checks=[]
    try:
        for kind,identity in groups.items():
            app._switch_view(kind);app.filters={};app._apply_filters()
            rid,gid=identity;review=SliceReview(app,rid,kind,get_table(app.store,rid,gid,False));review.win.geometry('1520x900+10+10');settle()
            review.toggle_tools();capture(review.win,kind+'_用户自测工具栏.png')
            w,h=review.original.size;roi=[int(w*.15),int(h*.12),int(w*.85),int(h*.85)]
            bench=MeasurementWorkbench(review,roi);bench.win.geometry('1140x800+10+10');settle()
            bench.fit();settle()
            bench.target.set('Metal-1' if kind=='image_stack' else 'left_wall');bench.run()
            start=time.perf_counter()
            while bench.busy and time.perf_counter()-start<90:app.update();time.sleep(.03)
            assert not bench.busy,'automatic worker timeout'
            if len(bench.items)>1:bench.choice.current(0);bench.choose()
            capture(bench.win,kind+'_区域自动测量.png')
            checks.append(dict(kind=kind,automatic_regions=len(bench.items),automatic_result=bool(bench.result),message=bench.status.get()))
            bench.mode.set('parallel');bench.reset()
            a=[roi[0]+30,roi[1]+60];b=[roi[2]-30,roi[1]+90];p=[roi[0]+30,roi[1]+140]
            from self_measurement import parallel
            pixels,l1,l2=parallel([a,b,p]);bench.points=[a,b];bench.finish(pixels,[l1,l2]);bench.paint()
            capture(bench.win,kind+'_手动画平行线_演示.png');bench.save();settle()
            capture(review.win,kind+'_自测候选与图像关联_未应用.png')
            cid=review.active_candidate;count=len(review.candidate_draft.ids())
            with patch('slice_ui.messagebox.askyesno',return_value=True):review.remeasure_candidate_row(cid)
            assert review.workbench.cid==cid;assert len(review.candidate_draft.ids())==count
            review.workbench.close();review.candidate_draft.discard()
            app.theme_manager.set_preferences(theme='dark',reduce_motion=True,high_contrast=True);review.win.geometry('900x650+10+10');capture(review.win,kind+'_深色窄窗口.png')
            review.close();app.theme_manager.set_preferences(theme='light',reduce_motion=False,high_contrast=False)
        assert not errors,errors
        app.store.export_bundle(OUT/'隔离审核资料.zip','full')
    finally:app.destroy()
    assert digest(daily)==before
    audit=dict(daily_unchanged=True,daily_sha256=before,checks=checks,callback_errors=errors,
               logs=[dict(path=str(p),exists=p.exists()) for p in [Path.home()/'.codex/logs',Path(r'D:\AI_Application\codex-home\logs')]])
    release=json.loads((ROOT/'PCB_Report_Tool_v15.8.4_交付校验.json').read_text(encoding='utf8'))
    audit['release_unchanged']=all(digest(Path(p['path']))==p['sha256'] for p in release['packages']);assert audit['release_unchanged']
    (OUT/'隔离验证.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf8')
    launch=f'@echo off\nchcp 65001 >nul\nset TEMP=E:\\AI_TempFile\nset TMP=E:\\AI_TempFile\ncd /d "{ROOT}"\n"D:\\AI_Application\\venvs\\thermal_report_manager\\Scripts\\python.exe" -B -c "from launch_grid_review import application; application(r\'{OUT / "审核库"}\').mainloop()"\n'
    (OUT/'启动隔离审核.cmd').write_text(launch,encoding='utf8')
    flow='''flowchart TD
 A[用户自测工具栏：自定义测量] --> B[框选并确认原图区域]
 B --> C[工作台：目标名称与校准]
 C --> D{测量方式}
 D --> E[自动：复用轮廓与拟合，多个区域明确选择]
 D --> F[两点：计算距离]
 D --> G[平行线：计算垂直距离]
 E --> H[结果、质量及来源预览]
 F --> H
 G --> H
 H --> I{保存或取消}
 I -- 取消 --> J[不修改候选]
 I -- 保存 --> K[新建候选或原位重测，锁定保护及历史]
 K --> L[审查子表与中间表共享草稿]
 L --> M[点击数据：标签、测量线、轮廓分层高亮]
 L --> N[明确应用表格修改]
 N --> O[主汇总表、统计、导出]
'''
    (OUT/'程序流程图.md').write_text('```mermaid\n'+flow+'```',encoding='utf8')
    report='''# 用户自测工作台开发审核

工具栏已改名；旧主图指定层号、ROI及两点测量入口被自定义测量工作台取代。照片与过孔共用工作台和候选草稿。新增结果先进入草稿，明确应用后更新主汇总；重测保留候选身份和排序。右侧候选可右击“编辑→重新测量”。

自动测量明确启用几何补测，不改变原有导入分流规则；候选质量不足时需用户确认推荐值或改用手动方式。介质自动测量的选区需包含两侧铜面边界，阻焊需有材料界面证据；不能凭选框大小推定厚度。校准不足仅显示像素，不参与物理尺寸统计。

手动两点与平行线保存原图坐标、校准、选区及来源。标签、测量线、轮廓分别使用主题强调色、曲线色和次文字色，标签位于最上层；原图开关不改原图像素。自带标注照片只在用户主动操作时额外进行几何测量。

截图均来自实际Tk程序。平行线截图是交互演示，不是人工计量参考真值，演示草稿已放弃。审核库包含真实LS与Via原图，没有将演示测量写进已保存实测。自动结果及失败原因见隔离验证.json。

本机检查浅/深主题、增强对比度、减少动态和窄窗口；未进行另一台实体电脑或物理多屏DPI验证。源码与原发布包分开，日常库及v15.8.4包哈希保持一致。日志目录不存在则无需WAL修复。

代码评估：复用测量引擎、候选事务、单位模块和组件工厂；移除了本轮重复回调，缓存裁剪缩放图像，避免鼠标移动重复缩放大图。预评估源码快照仅用于恢复本轮文件，不重置既有工作区。
'''
    (OUT/'验证报告.md').write_text(report,encoding='utf8')
    images=sorted(p.name for p in OUT.glob('*.png'))
    page='<html lang="zh-CN"><meta charset="utf-8"><title>用户自测工作台审核</title><style>body{font:16px/1.7 "Microsoft YaHei";max-width:1450px;margin:30px auto;padding:20px}img{width:100%}pre{white-space:pre-wrap}</style><h1>用户自测工作台 · 开发审核</h1><p><a href="启动隔离审核.cmd">启动隔离审核</a> · <a href="程序流程图.md">逻辑流程图</a> · <a href="最终回归.txt">回归明细</a></p><pre>'+html.escape(report)+'</pre>'+''.join(f'<h2>{html.escape(name)}</h2><img src="{name}">' for name in images)+'</html>'
    (OUT/'index.html').write_text(page,encoding='utf8');print(json.dumps(audit,ensure_ascii=False))


if __name__=='__main__':main()
