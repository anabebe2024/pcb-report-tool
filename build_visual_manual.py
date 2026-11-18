"""Capture the running application and publish an offline illustrated manual."""
import ctypes
import argparse
from datetime import datetime
import html
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageStat
import pcb_report_app as gui
from chart_images import font_for, wrap_lines
from library_store import APP_VERSION, LibraryStore
import zipfile


def capture_window(window):
    """Capture actual GDI window content without other applications covering the desktop."""
    from ctypes import wintypes
    user=ctypes.windll.user32;gdi=ctypes.windll.gdi32
    user.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT];user.GetAncestor.restype=wintypes.HWND
    user.GetClientRect.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.RECT)];user.GetClientRect.restype=wintypes.BOOL
    user.GetDC.argtypes=[wintypes.HWND];user.GetDC.restype=wintypes.HDC
    user.ReleaseDC.argtypes=[wintypes.HWND,wintypes.HDC]
    user.PrintWindow.argtypes=[wintypes.HWND,wintypes.HDC,wintypes.UINT]
    gdi.CreateCompatibleDC.argtypes=[wintypes.HDC];gdi.CreateCompatibleDC.restype=wintypes.HDC
    gdi.SelectObject.argtypes=[wintypes.HDC,wintypes.HANDLE];gdi.SelectObject.restype=wintypes.HANDLE
    gdi.DeleteObject.argtypes=[wintypes.HANDLE];gdi.DeleteDC.argtypes=[wintypes.HDC]
    class Header(ctypes.Structure):
        _fields_=[('size',wintypes.DWORD),('width',wintypes.LONG),('height',wintypes.LONG),
                  ('planes',wintypes.WORD),('bits',wintypes.WORD),('compression',wintypes.DWORD),
                  ('image_size',wintypes.DWORD),('xppm',wintypes.LONG),('yppm',wintypes.LONG),
                  ('used',wintypes.DWORD),('important',wintypes.DWORD)]
    gdi.CreateDIBSection.argtypes=[wintypes.HDC,ctypes.POINTER(Header),wintypes.UINT,
                                 ctypes.POINTER(ctypes.c_void_p),wintypes.HANDLE,wintypes.DWORD]
    gdi.CreateDIBSection.restype=wintypes.HANDLE
    hwnd=user.GetAncestor(window.winfo_id(),2)
    rect=wintypes.RECT()
    if not user.GetClientRect(hwnd,ctypes.byref(rect)):raise OSError('无法取得待截图窗口的实际尺寸')
    width,height=rect.right,rect.bottom
    if width<=0 or height<=0:raise OSError(f'待截图窗口尚未显示：{width}x{height}')
    header=Header(ctypes.sizeof(Header),width,-height,1,32,0,width*height*4,0,0,0,0)
    dc=user.GetDC(hwnd);memory=gdi.CreateCompatibleDC(dc);bits=ctypes.c_void_p()
    bitmap=gdi.CreateDIBSection(dc,ctypes.byref(header),0,ctypes.byref(bits),None,0)
    if not bitmap or not bits.value:
        gdi.DeleteDC(memory);user.ReleaseDC(hwnd,dc);raise OSError('窗口截图内存创建失败')
    old=gdi.SelectObject(memory,bitmap)
    try:
        if not user.PrintWindow(hwnd,memory,3):raise OSError('原生窗口截图失败')
        return Image.frombytes('RGB',(width,height),ctypes.string_at(bits,width*height*4),'raw','BGRX')
    finally:
        gdi.SelectObject(memory,old);gdi.DeleteObject(bitmap);gdi.DeleteDC(memory);user.ReleaseDC(hwnd,dc)


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--store',type=Path,required=True);args=parser.parse_args()
    validated=args.store.resolve()
    if not validated.is_relative_to(Path(r'E:\AI_TempFile').resolve()):parser.error('--store must be an isolated library under E:\\AI_TempFile')
    if not (validated/'data'/'pcb_library.sqlite').is_file():parser.error('validated library does not exist')
    # Use physical coordinates consistently for Tk geometry and desktop capture.
    try:ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError,OSError):pass
    root=Path(__file__).resolve().parent;output=root/'数据处理工具'/'用户手册'
    pictures=output/'images';pictures.mkdir(parents=True,exist_ok=True)
    scratch=Path(r'E:\AI_TempFile\pcb_visual_manual');scratch.mkdir(parents=True,exist_ok=True)
    entries=[];audit=[]
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        isolated=Path(folder)
        store=LibraryStore(validated,register=False)
        try:store.export_bundle(isolated/'snapshot.zip','full',True)
        finally:store.close()
        with zipfile.ZipFile(isolated/'snapshot.zip') as archive:
            manifest=json.loads(archive.read('backup_manifest.json'))
            for name in manifest['files']:
                target=isolated/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(archive.read(name))
        with patch.object(gui,'dataset_path',return_value=isolated/gui.DATASET_NAME):
            app=gui.PcbReportApp();app.geometry('1440x900+10+10');app.update()
            app.theme_manager.set_preferences(theme='light');app.update()
            def capture(title,text,window=None,targets=(),evidence=None):
                title=f'{len(entries)+1:02d} '+title.split(' ',1)[-1]
                window=window or app
                window.deiconify();window.lift();window.focus_force()
                window.update_idletasks();window.update();time.sleep(.2);window.update()
                if hasattr(window,'statistics_panes'):
                    window.statistics_panes.sashpos(0,int(window.statistics_panes.winfo_width()*.55))
                    window.update();time.sleep(.1);window.update()
                    if window.chart_canvas.winfo_width()<100:raise RuntimeError('Statistics chart pane collapsed')
                if hasattr(window,'image_review'):
                    current=window.image_review
                    window.update();current.fit();window.update()
                    if current.canvas.winfo_width()<100:raise RuntimeError('Review image pane collapsed')
                box=(window.winfo_rootx(),window.winfo_rooty(),window.winfo_rootx()+window.winfo_width(),window.winfo_rooty()+window.winfo_height())
                image=capture_window(window)
                # Check native pixels before adding documentation callouts.
                if min(image.size)<100 or max(ImageStat.Stat(image.resize((160,100))).stddev)<4:
                    raise RuntimeError(f'Blank or incomplete native window capture: {title}')
                draw=ImageDraw.Draw(image)
                for index,widget in enumerate(targets,1):
                    x=widget.winfo_rootx()-box[0];y=widget.winfo_rooty()-box[1]
                    draw.rounded_rectangle((x,y,x+widget.winfo_width()-1,y+widget.winfo_height()-1),radius=4,outline='#d93025',width=3)
                    draw.rectangle((x,y,x+22,y+22),fill='#d93025');draw.text((x+5,y+1),str(index),font=font_for(16,True),fill='white')
                name=f'{len(entries)+1:02d}.png';image.save(pictures/name)
                entries.append((title,text,name))
                audit.append({'title':title,'source':'running Tkinter application, native PrintWindow capture','app_version':APP_VERSION,
                              'store':str(validated),'image':name,'size':image.size,'at':datetime.now().isoformat(),
                              'physical_device_verification':False,'evidence':evidence or {}})

            def button(text):return next(w for w in descendants(app) if isinstance(w,(ttk.Button,ttk.Menubutton)) and w.cget('text')==text)
            def menu(text):
                control=button(text);popup=control.nametowidget(control.cget('menu'))
                popup.post(control.winfo_rootx(),control.winfo_rooty()+control.winfo_height());app.update();return popup
            try:
                capture('01 主界面与升级方式','解压后双击 PCB_Report_Tool.exe，无需安装 Python。已有用户升级前先导出完整备份；只覆盖程序、_internal、assets、用户手册等程序资料，保留 data、library、backups。完整资料包仅用于新目录，不要覆盖自己的数据库。',targets=(button('操作手册'),button('数据管理')))
                capture('02 导入报告与重复文件','点击“导入报告”，选择多个 Excel 或整个报告文件夹。软件复制原件到文件库并校验哈希；完全相同文件跳过，同名不同内容分别保存。导入完成查看收录、重复、缺失及失败数量。不要移动或手工修改文件库原件。',targets=(button('导入报告'),))
                for kind,title,description in [('stack','03 PCB叠层专项页','底部页签切换总汇总表与专项表。父级字段纵向合并，右侧逐行列出金属层、介质层及实测值。Ctrl 多选、Shift 范围选择；滚轮上下、Shift+滚轮左右、Ctrl+滚轮缩放。'),('hole','04 孔铜厚专项页','选择“孔铜厚”查看 PTH/盲孔及测量子列；Max/Min/Avg 保留为原报告汇总，不计入统计样本。无实测值可通过“编辑表格→新增子行”补录。左下角“数据采样示意图”可查看取点，Esc 关闭。'),('mask','05 阻焊厚度专项页','选择“阻焊厚度”，查看 A/B/C 测点、原始要求、实测值和原判定。文字要求原样保留；空白与缺少缓存值的公式不作为零参与统计。数据采样示意图可用 Esc 关闭。')]:
                    app._switch_view(kind);app.update();capture(title,description)
                app._switch_view('stack');app.update()
                app.selection={app._cell_key(0,'measured')};app._lock_selected_cells();app.update()
                capture('06 编辑、锁定与删除','双击单元格编辑。使用 Ctrl/Shift 选择多个单元格后，在“编辑表格”中锁定或解锁。淡橘色表示锁定，刷新提取不会覆盖锁定值。图片组解锁后，重新识别成功会刷新未锁定的自动字段；失败保留原值，人工备注和人工新增行保留。新增/删除子行作用于当前类别；删除 PCB 报告或整个项目会进入回收站，可恢复，永久清理不可撤销。',targets=(button('编辑表格'),))
                app._open_project_resources();app.update()
                resources=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title().startswith('项目资料 ·'))
                resources.geometry('1100x650+30+30')
                capture('07 项目资料与源文件','选择 PCB 或测量单元格后，“打开源文件”按文件 ID 定位实际 Excel；系统直接打开需安装 Excel/WPS 等关联程序。项目资料可查看原件、MD、备注与附件。原件缺失请使用“补齐缺失原件”，不要按同名猜测替代；轻量包不含原 Excel。',resources)
                resources.destroy()
                app._open_ounce_threshold_dialog();app.update()
                ounce=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='设置盎司判定区间')
                ounce.geometry('+30+30')
                capture('08 盎司判定与参考区间','右击盎司分类列进入区间设置。内外层分别配置，可新增和删除区间；最小值包含、最大值不包含，最大值空白为无上限。固定参考区间不会被编辑覆盖。“恢复参考区间”或“恢复默认”只修改编辑内容，点击保存后生效。参考不是统一工艺验收标准。',ounce)
                ounce.grab_release();ounce.destroy()
                app._open_statistics_window();app.update()
                stats=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='厚度统计')
                stats.geometry('1480x860+10+10');stats.update()
                stats.statistics_controls['pcb_type'].open_popup();stats.update()
                capture('09 多选筛选与统计快照','展开任一分类下拉框，在选项左侧勾选；第一项可全选/取消全选，搜索只缩小可见选项。全部取消代表没有匹配。同一条件内取并集，不同条件间取交集。完成勾选后点击“生成统计图”；图内条件只随生成更新，不随尚未应用的控件改动变化。',stats.statistics_controls['pcb_type'].popup)
                stats.statistics_controls['pcb_type'].close_popup()
                capture('10 金属层统计与图片导出','选择 PCB叠层，可按板型、板层、年月、厂家、项目、树脂塞孔、内外层及盎司筛选。图中保留本次完整筛选条件、N/均值/标准差与极值。点击柱状条高亮右侧对应样本。“另存统计图”默认 PNG，也支持 JPEG/TIFF/BMP/PS；图片含完整图表与条件，不含右侧样本表。',stats)
                for kind,title,text in [('hole','11 孔铜厚统计','对象切换为孔铜厚后，可多选测点、孔类别和测量子列，并叠加公共条件。每个有效数值单元格为一个样本；Max/Min/Avg 不重复计数。所选测点合并统计，可导出样本 CSV 后逐单元格核对来源。'),('mask','12 阻焊厚度统计','对象切换为阻焊厚度，多选 A/B/C 测点并设置公共条件。选中测点合并为一组分布；不套用金属层盎司规则或铜厚异常阈值。正态曲线仅为描述性拟合，不代表数据已经通过正态性检验；少量样本或零方差不绘制有效正态曲线。')]:
                    stats.statistics_variables['kind'].set(gui.measurement_ui.VIEW_NAMES[kind]);stats.statistics_controls['kind'].event_generate('<<ComboboxSelected>>');stats.update()
                    capture(title,text,stats)
                stats.destroy()
                app._export_database();app.update()
                backup=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='导出数据库 / 提取数据')
                backup.geometry('+30+30')
                capture('13 完整备份、轻量包与恢复','数据管理→导出数据库/提取数据：完整备份包含 SQLite、Excel、MD、附件、修改和设置；轻量包不含 Excel 与附件二进制。保存位置自行选择，文件名含时间。导入默认合并并保留本机修改，也可明确整库恢复；整库恢复前软件自动备份。迁移电脑要完整复制软件目录或使用完整备份。',backup)
                backup.destroy()
                app._open_recycle_bin();app.update()
                recycle=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='软件回收站')
                recycle.geometry('+30+30')
                capture('14 回收站与排错','在回收站选择报告后恢复或永久清理。刷新不会自动重新生成已删除记录。无统计样本时检查日期和多选条件，尤其“未选择”；原件不可打开时检查是否使用了轻量包以及文件库是否完整。备份文件按时间标签选择，不要覆盖唯一的已知可用备份。',recycle)
                recycle.destroy()
                app._open_color_settings();app.update()
                appearance=app.appearance_window;appearance.geometry('+30+30')
                capture('15 外观与可访问性','设置→外观与可访问性：可选择跟随系统、浅色或深色，修改即时预览，保存才落盘；取消或Esc恢复原值。减少动态效果关闭非必要动画，增强对比度加强边界。数据分类颜色页保留自定义颜色并显示文字对比度，不能使用接近锁定淡橘色的颜色。',appearance)
                appearance.tk.eval(appearance.protocol('WM_DELETE_WINDOW'));app.update()
                app.theme_manager.set_preferences(theme='dark')
                capture('16 深色主题与键盘操作','深色模式保持数据区实色，锁定仍使用淡橘色并配深色文字，异常继续显示红绿文字提示。表格方向键移动，Shift+方向键范围选择，Enter/F2编辑。多选筛选用Tab进入、空格勾选，Esc关闭并返回触发按钮。原生系统对话框外观由Windows控制。')
                app._open_statistics_window();app.update()
                dark_stats=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='厚度统计')
                dark_stats.geometry('1480x860+10+10')
                capture('17 深色统计与打印导出','深色统计窗口保持坐标、图例、选中样本可辨识。另存PNG/JPEG/TIFF/BMP时仍使用适合打印的浅色图表，不会把深色背景带入报告。主题、分类色和辅助设置随完整或轻量数据包迁移。当前不提供Apple原生Liquid Glass，也不宣称Canvas具备完整屏幕阅读器语义。',dark_stats)
                dark_stats.destroy()
                app.theme_manager.set_preferences(theme='light')
                app._switch_view('image_stack');app.filters={'pcb_code':{'GC202508-2690-GS3303EPB_BIB_V1-ZJY'}};app._apply_filters();app.update()
                capture('18 切片图片导入与独立数据区','导入报告→导入切片/Via图片或图片文件夹。文件名以-LS-L10-A1或-Via-A1等形式结尾；按数字排序。LS的ABCDE分别收录，不合成五块板。完全重复图片跳过，缺失原图可重新导入按SHA-256补齐。未唯一匹配的图片在“未关联图片组”中选择归属。图片叠层与图片过孔有独立页签，总汇总表也展示，不覆盖Excel测量。v15.0在统计窗口选择图片对象，显式选择图片组后独立统计。',targets=(button('导入报告'),))
                from slice_ui import SliceReview
                from slice_library import get_table
                parent=app.filtered_rows[0]
                for kind,letter,title,text in [('image_stack','E','19 图片层序校对与人工引导','双击图片数据打开审查。左侧为未修改原图，右侧列出局部/全局层号、主测量与独立几何代表厚度。原始轮廓、处理后轮廓、参考拟合线和有效测线可分别开关。Ctrl+滚轮缩放，拖动查看；层号引导、ROI拖框、比例尺两点校准后点击重新识别本组。原标注优先，几何对照不与其平均。'),('image_via','B','20 Via测量、锁定与原图迁移','Via分别保留左孔壁、右孔壁和可见截面孔径；孔径不是铜厚。选择一项后，下方显示厚度曲线与分布、分位数、原始极值和覆盖率。弯曲孔壁按局部法向测量，不强制整壁平行。可手动两点测量或修改数值并锁定，重新识别保留锁定与人工行；完整备份含原图，轻量包仅保留结果。Esc关闭审查。')]:
                    key='image_stack_tables' if kind=='image_stack' else 'image_via_tables'
                    table=next(t for t in parent.get(key,[]) if t['title']==letter)
                    review=SliceReview(app,parent['row_id'],kind,get_table(app.store,parent['row_id'],table['table_id']))
                    review.win.geometry('1440x850+10+10');review.win.update()
                    review.win.after(60,review.fit);capture(title,text,review.win)
                    if kind=='image_stack':
                        from contour_review import edit_parameters
                        edit_parameters(review);app.update()
                        params=next(w for w in review.win.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='轮廓测量参数')
                        capture('21 轮廓参数与质量检查','窗口、MAD倍数及最低点数为工程初值，不是IPC验收标准。最低点数作用于整层联合数据，不要求每个铜段单独达标。断口端点默认排除9像素，附近轮廓不稳定时按层厚比例扩展排除，参数可恢复默认。修改须重新识别本组才生效；旧值、锁定及失败引导仍保留。',params);params.destroy()
                        app.theme_manager.set_preferences(theme='dark');app.update()
                        capture('22 深色轮廓与原始数据保留','尖峰只降低拟合权重，原始轮廓及轴向极值保留。法向曲线与原始轴向范围方向不同，不能混为一谈。正态曲线默认关闭，开启也只是描述性叠加；P5/P95不是置信区间，密集测点不等同独立试样。旧库不会在打开时自动重算，须主动重新识别；升级保留既有锁定、人工记录和历史。',review.win)
                        app.theme_manager.set_preferences(theme='light')
                    review.close()
                table=next(t for t in parent['image_stack_tables'] if t['title']=='B')
                review=SliceReview(app,parent['row_id'],'image_stack',get_table(app.store,parent['row_id'],table['table_id']))
                review.win.geometry('1440x850+10+10');review.win.update();review.fit()
                capture('23 断口跳过与同层联合拟合','图中L1中央缺铜。程序仅使用两侧有效铜面，在原图坐标中联合拟合一个层代表厚度，不把铜段分别列行、不填补断口、不补零或平移拼接。跨断口虚线是参考模型，不是实际铜边界；缺口标识不代表制造缺陷。右侧查看联合配对覆盖率、有效点、排除点和识别不足数量。若有真实台阶或明显不同厚度，模型会拒绝，候选与曲线仍保留。',review.win)
                review.mode.set('exclude');review.guides.setdefault(review.name,{}).setdefault('exclusions',[]).append([440,20,490,190]);review.paint()
                app.theme_manager.set_preferences(theme='dark');app.update()
                capture('24 排除轮廓区域与重新识别','选择“排除轮廓区域”，在原图上拖框排除断口端面或错误边界，可添加多个框；红色虚框为人工排除范围。“清除排除区域”撤销这些框，不清除层号、ROI或比例尺。需要点击“重新识别本组”才应用，关闭窗口不会替换原测量；原图不被涂改，锁定值不会覆盖。不要用排除功能掩盖真实缺陷或厚度变化。',review.win)
                review.close();app.theme_manager.set_preferences(theme='light')
                table=next(t for t in parent['image_stack_tables'] if t['title']=='A')
                review=SliceReview(app,parent['row_id'],'image_stack',get_table(app.store,parent['row_id'],table['table_id']))
                review.choice.current(next(i for i,im in enumerate(review.table['result']['images']) if im['file_name'].endswith('-A4.jpg')))
                review.load();review.win.geometry('1440x850+10+10');review.win.update();review.fit()
                review.tree.selection_set('3');review.select_measurement();app.update()
                capture('25 断口端面趋势与自动恢复采样','断口端面可能延伸超过9像素，不能直接作为真实厚度台阶。程序在确认无铜区域附近，平滑轮廓作趋势检测，检查向断口单调收拢的边界，并向外寻找具有连续支持的稳定铜面；端面与过渡轮廓不进入测厚，之后在原坐标系联合拟合。不按文件名特判。平滑只用于检测，原始轮廓与极值保留；没有无铜证据或存在稳定薄铜台阶时，不将其随意删除。A4第四层作为实样演示，并非通用精度真值。',review.win)
                review.tree.selection_set('0');review.select_measurement();app.update()
                capture('26 拍摄不全的金属层不采集','必须能识别到完整的上下铜面边界。任一法向铜面在原图边缘被截断时，整条局部观测在采样前排除：不输出候选厚度、不拟合、不生成分布，不进入自动采集行，也不因OCR有数值就恢复。图中A4第一层仅保留排除诊断与层序定位，同组其他图片的完整观测仍可采集。用户ROI边缘、横向延伸到图边不等于拍摄截断。历史人工/锁定输入不删除，但明确标注自动采集已排除。',review.win)
                review.close()
                table=next(t for t in parent['image_stack_tables'] if t['title']=='B')
                review=SliceReview(app,parent['row_id'],'image_stack',get_table(app.store,parent['row_id'],table['table_id']))
                review.choice.current(next(i for i,im in enumerate(review.table['result']['images']) if im['file_name'].endswith('-B4.jpg')))
                review.load();review.win.geometry('1440x850+10+10');review.win.update();review.fit()
                review.tree.selection_set('1');review.select_measurement();app.update()
                capture('27 粗糙铜面与方向检查','第二层原先因局部粗糙边界的方向波动被拒绝，并非没有完整铜面。现在仅让具有持续单调趋势的局部偏移参与方向否决；整层残差、上下边界非平行检查及真实台阶保护仍执行。图中B4第二层展示实际重新识别结果，不是人工填写数值，也不是降低最低覆盖率。',review.win)
                review.tree.selection_set('3');review.select_measurement();app.update()
                capture('28 暗铜与真实材料外边界','较暗铜面可能使旧亮度阈值只识别内部亮纹。程序先结合颜色比例与材料外包络，在相邻层限定范围内寻找上下真实铜面；孔隙、缺口、文字和比例尺不作为铜厚。多段真实铜面仍在原坐标联合拟合，不跨树脂补点。参考线不是原始边界；原始毛刺、暗斑和极值保留。实样数值仍需独立参考校验，不能以输出了数字就认定精度合格。',review.win)
                review.close()
                table=next(t for t in parent['image_stack_tables'] if t['title']=='E')
                review=SliceReview(app,parent['row_id'],'image_stack',get_table(app.store,parent['row_id'],table['table_id']))
                review.choice.current(next(i for i,im in enumerate(review.table['result']['images']) if im['file_name'].endswith('-E3.jpg')))
                review.load();review.win.geometry('1440x850+10+10');review.win.update();review.fit()
                review.tree.selection_set('3');review.select_measurement();app.update()
                capture('29 靠近图边但轮廓完整的铜层','靠近图边不等于拍摄截断。程序在原图中检查上下铜面外侧是否仍有不同颜色的背景，并要求多个位置共同支持；不使用补边像素或图片外推。E3第四层有完整边界，跳过不必要的暗铜扩张后保留轮廓测量，约10.93微米。单一平行线检查仍未通过，按通过检查的局部法向轮廓计算变厚度均值，不强行改成平行层。A4第一层等真正被图边截断的样本仍排除；颜色证据是工程判据，不是材料成分鉴定或认证精度。',review.win)
                review.close()
                review=SliceReview(app,parent['row_id'],'image_stack',get_table(app.store,parent['row_id'],table['table_id']))
                review.choice.current(next(i for i,im in enumerate(review.table['result']['images']) if im['file_name'].endswith('-E4.jpg')))
                review.load();review.win.geometry('1440x850+10+10');review.win.update();review.fit()
                review.tree.selection_set('2');review.select_measurement();app.update()
                capture('30 带标注断口的背景证据','E4所选为局部metal3、全局L10。主测量优先保留原图标注69.951微米，几何代表厚度独立显示，不能混为一项。程序排除蓝色标签中的白字伪铜面，用可见背景占比、材料响应和连续前景判断断口，不因少量亮点将缺铜误标为边界识别失败。完全遮挡、可疑暗铜仍记为识别不足；不降低覆盖率门槛、不跨断口补点。厚度约67.62微米是当前算法结果，不是标注值校准或计量认证。',review.win)
                review.close()

                app._switch_view('all');app.filters={'sn_code':{'GC202508-2690'}};app._apply_filters();app.update()
                if not app.filtered_rows:raise RuntimeError('validated library lacks GC202508-2690')
                capture('31 SN编码与主表筛选','SN示例为GC202508-2690，不是以SN为字面前缀的编号。优先从PCB编码识别，再从报告内容和原文件名唯一识别；歧义保留空白，不从目录名推断。SN是可编辑、可锁定的父级字段，修改不会改变报告身份或移动原件。点击SN列筛选可多选；图中已按该SN缩小主表。',evidence={'filters':{'sn_code':['GC202508-2690']},'pcb_count':len(app.filtered_rows)})
                app._open_filter_dialog('sn_code');app.update()
                sn_filter=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='筛选 - SN编码')
                capture('32 SN多选与空白编码','SN列筛选支持搜索、全选和清空，空编码显示为“(空)”。不同列筛选同时生效。未识别不等于从父目录补猜一个编码；人工SN覆盖值在刷新后保留，锁定状态仍可单独调整。统计窗口也有独立SN多选条件。',sn_filter)
                sn_filter.grab_release();sn_filter.destroy()
                parent=app.filtered_rows[0]
                app._switch_view('image_stack');app.update()
                index=next(i for i,v in enumerate(app.visual_rows) if v['row']['row_id']==parent['row_id'] and v.get('children',{}).get('image_stack'))
                app.selection={app._cell_key(index,'image_stack.measured')}
                if not app.preview_visible:app._toggle_preview()
                else:app._update_preview(force=True)
                app.update()
                app.main_pane.sashpos(0,int(app.main_pane.winfo_width()*.62));app.update()
                controls=app.image_preview_controls
                capture('33 图片快速预览与关联轮廓框','选择图片测量单元格后点击“预览源文件”，右侧直接显示原始切片。上一张/下一张箭头与文件名下拉框切换本组图片，首尾按钮自动禁用；无需启动外部查看器。主表使用虚线外框标出当前图片关联的测量行，保留原有数据底色。预览关联不是修改测量值。',targets=(controls['choice'],controls['previous'],controls['next']),evidence={'link':app.image_link_summary})
                if len(controls['choice'].cget('values'))>1:controls['show'](1 if controls['choice'].current()==0 else -1)
                app.update()
                capture('34 预览导航与筛选隐藏提示','切换原图后，关联框跟随图片更新。页码和关联数量用于核对来源；若当前筛选隐藏了关联行，可点击“清除筛选并定位”。这会清空主表筛选和搜索条件。点击“审查图片组”进入轮廓、曲线与人工引导；原图缺失时保留结构化测量并提示缺失。',evidence={'link':app.image_link_summary,'file':controls['choice'].get()})
                app._toggle_preview()
                app._open_statistics_window();app.update()
                image_stats=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='厚度统计')
                image_stats.geometry('1480x860+10+10')
                def image_statistics(kind,basis,metric='wall_thickness'):
                    from statistics_filters import OPTION_LABELS
                    variables=image_stats.statistics_variables;widgets=image_stats.statistics_controls
                    variables['kind'].set(gui.measurement_ui.VIEW_NAMES[kind]);widgets['kind'].event_generate('<<ComboboxSelected>>');image_stats.update()
                    table_key='image_stack_tables' if kind=='image_stack' else 'image_via_tables'
                    chosen=next(t for t in parent[table_key] if t.get('rows'))
                    widgets['group_labels'].selected={(str(parent['row_id']),str(chosen['table_id']))};widgets['group_labels'].update_caption()
                    widgets['sn_code'].selected={'GC202508-2690'};widgets['sn_code'].update_caption()
                    variables['basis'].set(OPTION_LABELS[basis]);variables['via_metric'].set(OPTION_LABELS[metric])
                    image_stats.run_statistics();image_stats.update()
                    snapshot=image_stats.statistics_snapshot
                    return {'description':snapshot['description'],'samples':len(snapshot['samples']),'skipped':snapshot['skipped']}
                evidence=image_statistics('image_stack','primary')
                capture('35 LS图片统计：主测量值','对象选择“图片叠层”，勾选SN和具体图片组；组标签包含SN、组号和批次/时间及身份片段，同字母不同批次不能当成同一组。取值依据选择主测量值时保留图中标注及人工覆盖的来源，不与几何值平均。每个有效汇总行一个样本，不把密集轮廓像素当作独立试样。可按层、内外层和盎司筛选。',image_stats,evidence=evidence)
                evidence=image_statistics('image_stack','geometry')
                capture('36 LS图片统计：独立几何值','取值依据改为“几何代表厚度”后点击生成统计图。只使用可用的独立几何代表值，未通过的候选、像素值、拍摄截断及空值不伪装成微米样本。图表条件、N及右侧样本表对应本次生成快照；与主测量统计的N可能不同。双击图片样本可追溯到对应图片与观测。',image_stats,evidence=evidence)
                evidence=image_statistics('image_via','geometry','wall_thickness')
                capture('37 Via统计：左孔壁与右孔壁','对象选择“图片过孔”，指标选择“孔壁厚度”；可独立勾选左孔壁、右孔壁。几何值和主测量值分开统计，候选不计入有效样本。部分Via观测仍可能被拒绝，出现图片或轮廓不代表已经获得可信几何厚度。图中N以所选组和筛选快照为准，不代表全部Via成功。',image_stats,evidence=evidence)
                evidence=image_statistics('image_via','geometry','visible_diameter')
                capture('38 Via统计：可见截面孔径','指标切换为“截面可见孔径”并重新生成。孔径与孔壁厚度独立，不合并分布，也不套用金属层盎司规则。它是当前切片中可见的截面尺寸，不是孔铜厚或三维真实孔径认证。候选及拒绝原因保留供审查，无可信样本时保留空结果。',image_stats,evidence=evidence)
                image_stats.close_statistics();app.update()
                table=next(t for t in parent['image_via_tables'] if t.get('rows'))
                review=SliceReview(app,parent['row_id'],'image_via',get_table(app.store,parent['row_id'],table['table_id']))
                review.win.geometry('860x620+10+10');review.win.update();review.fit()
                tools=next(w for w in descendants(review.win) if isinstance(w,ttk.Button) and w.cget('text')=='测量与叠层工具')
                if not review.tools_visible:tools.invoke()
                review.win.update();review.header_scroll.canvas.yview_moveto(0)
                capture('39 窄窗口：工具换行与导航','本节为同一Windows桌面上缩小真实窗口的截图，不是另一台物理设备或高DPI认证。顶部“测量与叠层工具”展开引导及轮廓开关，工具区可滚动；箭头或Alt+左右切换图片。拖动中间分隔条调整原图和详情比例，原图滚轮平移、Shift横移、Ctrl缩放。',review.win,evidence={'requested_geometry':'860x620','physical_device_test':False})
                review.details_scroll.canvas.yview_moveto(1);review.header_scroll.canvas.yview_moveto(1);review.win.update()
                capture('40 窄窗口：详情滚动与数值保护','右侧详情独立滚动，表格和诊断文本另有横纵滚动条；向下查看厚度曲线、分布或测量诊断。修改数值并锁定、解锁数值为独立操作，重新识别不能覆盖锁定和人工行。只滚动、预览和导航不会触发重算；需要明确点击“重新识别本组”才重新分析。',review.win,evidence={'details_yview':review.details_scroll.canvas.yview(),'header_yview':review.header_scroll.canvas.yview()})
                review.close()
                app._switch_view('image_via');app.filters={'sn_code':{'GC202508-2690'}};app._apply_filters();app.update()
                table=next(t for t in parent['image_via_tables'] if t['title']=='C')
                review=SliceReview(app,parent['row_id'],'image_via',app._image_table(parent['row_id'],table['table_id']))
                review.win.geometry('1440x850+10+10');review.win.update();review.fit()
                review.tree.selection_set('2');review.select_measurement();app.update()
                capture('41 孔径独立内壁测量','孔径独立采集左壁朝孔腔的边界与右壁朝孔腔的边界，不要求孔壁外侧也能完成测厚。C1本次重新识别约135.55微米，联合成对覆盖率约87.6%，原图坐标和未知位置保留；原图37.229/39.091为孔壁标注，不是孔径依据。平行模型通过才显示两条参考线；真实弯曲或锥形保留局部孔径变化。输出成功不代表制造计量认证。',review.win)
                app._set_length_unit('mil');app.update()
                capture('42 全局长度单位','右下角“长度单位”可选择微米、毫米、厘米、mil、英寸。切换联动全部表格、图片审查及统计，不修改原图标注、存储值或锁定状态。1mil等于25.4微米，mil与英寸为英制。像素和未知单位不强行换算；SN、日期、层号、盎司分类保持原样。',targets=(app.length_unit_control,))
                capture('43 mil模式审查与编辑','本窗口与主表联动显示mil，原图上的标注保持原样。手工编辑按当前显示单位输入，保存时转回内部/源单位值；切换回来不会反复舍入。双击单位列进入“修订源单位”只用于纠正原始单位解释，不是切换显示单位。锁定仍为淡橘色；单位切换不解锁。',review.win)
                review.resize(2);review.panes.sashpos(0,0);review.reset_layout();app.update()
                capture('45 还原默认审查界面','顶部“还原默认界面”（Ctrl+0）恢复左侧原图约57%、右侧数据约43%，折叠测量工具，回到查看/拖动模式并适应图片大小。图片区和详情均保留滚动条，分隔条不会允许任一侧消失。仅“适应窗口”只恢复图片缩放。还原不改变当前照片、选中测量、单位、人工引导、排除区域或锁定数据。',review.win,targets=(review.reset_button,))
                app._open_statistics_window();app.update()
                unit_stats=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='厚度统计')
                unit_stats.statistics_variables['via_metric'].set('截面可见孔径');unit_stats.run_statistics();app.update()
                capture('44 单位化统计与导出','统计内部仍按未格式化微米值计算，坐标、均值、标准差、极值和样本列表按当前单位显示，频数与样本归属不变。单位切换不重新应用尚未生成的筛选条件。Excel、Word、PDF、统计图片及样本CSV跟随当前单位；CSV另保留value_um列供回溯，备份仍保存原始数据。',unit_stats)
                unit_stats.close_statistics();review.close();app._set_length_unit('um')
                app._switch_view('image_stack');app.update()
                parent=next(r for r in app.rows if r.get('sn_code')=='GC202508-2690')
                table=next(t for t in parent['image_stack_tables'] if t['title']=='B')
                review=SliceReview(app,parent['row_id'],'image_stack',app._image_table(parent['row_id'],table['table_id']))
                review.win.geometry('1440x850+10+10');app.update();review.reset_layout();app.update()
                dielectric=next(i for i,it in enumerate(review.image['items']) if it['category']=='dielectric')
                review.tree.selection_set(str(dielectric));review.tree.see(str(dielectric));review.select_measurement();app.update()
                capture('46 图片介质层测量','Metal-k为金属，Dielectric-k是Metal-k与Metal-(k+1)之间的介质。复用两侧真实相向铜面边界，在完整单图中重新拟合。断口与遮挡不生成虚拟测点；几何原值与图中标注分别保留。层序未定位时不编造全局编号。',review.win)
                overview=review.open_overview();app.update()
                target=next(r['item_id'] for r in overview.rows.values() if r.get('category')=='dielectric' and r.get('observations'))
                overview.tree.selection_set(target);overview.select_row();app.update()
                capture('47 全组位置审查','每张照片单独一列，共享板厚方向的位置参考。重叠层大致水平对齐，向右或向下滚动查看后续照片；不是等高缩略图拼贴。右侧选层联动相关照片，配准失败明确区分。缩放、显示偏移不修改原图或测量；可点击照片后直接编辑层号与重复关系。',overview.win)
                overview.close()
                rule=app._open_mask_rule();app.update()
                capture('48 阻焊范围与替代值','每组固定SolderMask-Top/Bottom两行，严格位于完整层序首尾。正常参考0＜厚度≤50μm，可按当前单位修改。层序通过后，无可靠阻焊测量或数值超限均以25μm红字替代主值，明确为异常替代、非实测，不能冒充几何值。层序未闭合时不生成新替代值。人工与锁定值保留。',rule)
                rule.destroy();review.close()
                app._open_statistics_window();app.update()
                material_stats=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='厚度统计')
                material_stats.statistics_controls['materials'].selected={'dielectric'};material_stats.statistics_controls['materials'].update_caption()
                material_stats.run_statistics();app.update()
                capture('49 材料统计与重拍提示','材料支持金属、介质、阻焊多选，默认金属；盎司只针对金属。替代值默认排除，可明确纳入，图内条件和样本来源注明非实测。全组均无完整介质观测且确认照片截断时，表格备注输出“图片样品不合格，需重新拍摄”，数值留空，不跨照片补测。',material_stats)
                material_stats.close_statistics()
                table=next(t for t in parent['image_stack_tables'] if t['title']=='A')
                review=SliceReview(app,parent['row_id'],'image_stack',app._image_table(parent['row_id'],table['table_id']))
                app.update();overview=review.open_overview();app.update()
                chosen=next(r for r in overview.rows.values() if r.get('layer')=='Metal-4')
                overview.tree.selection_set(chosen['item_id']);overview.select_row();app.update()
                capture('50 重叠层匹配与后拍优选','首张照片的首个真实铜层为Metal-1，黑色背景不算金属。A组原12个候选归并为10层；A1的Metal-4与A2重复，优先采用后拍合格观测，不平均。A4顶部被截断的Metal-7仍可用于定位，但不能作为厚度来源。非重叠区可靠数据直接输出；层数不足或冲突时局部值保留、整组标红并暂停统计。',overview.win,evidence={'matching':table['result'].get('layer_matching'),'preferred_source':chosen.get('sheet')})
                o=chosen['observations'][0];overview.clicked_observation=(o['image_id'],o['item_id'])
                with patch('material_review_ui.simpledialog.askinteger',return_value=4):overview.assign_layer()
                app.update()
                capture('51 直接修订层号与重复关系','点击照片中的金属区域后，可指定全局层号、排除或恢复误检候选。关联/解除重复层均先选择第一处，再选择另一张照片对应处并再次点击相同命令。当前修改只在草稿中预览；点击“应用并重处理本组”才校验并重算。关闭窗口放弃未应用草稿；冲突不会静默覆盖锁定值。',overview.win,evidence={'draft_only':True})
                overview.close();review.close()
                app.theme_manager.set_preferences(theme='dark',reduce_motion=True,high_contrast=True);app.update()
                review=SliceReview(app,parent['row_id'],'image_stack',app._image_table(parent['row_id'],table['table_id']))
                overview=review.open_overview();overview.win.geometry('920x620+10+10');app.update()
                capture('52 深色与窄窗口位置审查','本图来自实际运行的深色、增强对比度、减少动态设置；是同一电脑的窗口尺寸测试，不代表另一台显示器DPI验证。上方命令自动换行并可滚动，照片和层序列表分别支持双向滚动。Ctrl+滚轮缩放，Shift+滚轮横移，“还原视图”恢复默认缩放与滚动，不修改层号或厚度。',overview.win)
                overview.close();review.close();app.theme_manager.set_preferences(theme='light',reduce_motion=False,high_contrast=False)
                app._open_sn_management();app.update()
                manager=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='SN 管理')
                capture('53 SN归组与升级管理','这里展示真实旧库的SN归组预览。同SN不同报告可以长期独立保留，不必合并。可整理文件库而不合并父组，缺SN记录保留并可补填。导入问题在此选择正确SN或已有工程后重试，整组图片不会拆散。',manager)
                manager.destroy()
                duplicates=app.store.sn_migration_preview()['duplicates']
                if duplicates:
                    app._sn_merge_dialog(duplicates[0]);app.update()
                    merge=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title().startswith('合并 SN：'))
                    capture('54 同SN归并确认','选择保留的目标记录，再逐项选择有差异字段的来源。未选择完整不会执行归并；操作前再次确认并完整备份。所有来源、锁定和人工历史保留；复杂人工子行规则冲突时停止，不静默替换。本截图未执行归并。',merge)
                    merge.destroy()
            finally:app.destroy()
    sn_shots=root/'数据处理工具/SN归组验证/v15.7'
    for filename,title,text in (
        ('LS_独立首建父组.png','SN与图片独立首建','报告、LS图片、Via图片均可独立建立父组。同SN不同报告先独立录入，可在数据比较中决定是否合并；图片遇到多个同SN父组时询问归属。源文件复制进SN_工程名目录，目录按reports、images/LS、images/Via、notes、attachments分类，移动软件后仍通过库内相对路径定位。'),
        ('后台导入阶段进度.png','后台导入、进度与取消','本图来自真实图片导入任务。窗口显示阶段、当前文件或组、已完成数量和耗时。无法量化的当前识别步骤使用忙碌进度，不伪造百分比。取消会等待安全边界，保留已完成项，不强制中断数据库提交。'),
        ('LS_导入结果.png','导入结果与问题处理','中文结果列出新建、更新、导入、重复、待处理及失败数量，可查看工程、打开资料目录、导出明细或处理问题。缺少唯一SN时填写SN或选择已有工程；相同SN的多份报告可独立保留，合并须用户明确确认且事前完整备份。')):
        source=sn_shots/filename
        if source.is_file():
            name=f'{len(entries)+1:02d}_sn.png';shutil.copy2(source,pictures/name)
            entries.append((f'{len(entries)+1:02d} '+title,text,name));audit.append({'title':title,'source':str(source),'real_import_validation':True})
    comparisons=root/'数据处理工具/报告比较验证/v15.8'
    for filename,title,text in (
        ('比较_2.png','先录入，再比较五类数据','工具栏“数据比较”按同SN选择记录，六个页签包含父级信息与五类测量。支持仅显示差异、刷新比较和导出CSV。比较采用当前有效值，不修改数据库，也不自动合并。本图的999是隔离测试库的人工锁定演示值，不是原报告实测。'),
        ('旧合组按报告来源展开.png','旧合组按来源查看','旧合组保留原状，可勾选按来源报告展开。报告测量按来源分列，图片和未归属人工数据另列共享项；父级属性是工程当前值，不代表各原报告抬头。只有明确选择多个真实父组并确认，才执行备份与合并。'),
        ('按报告日期选择归属.png','导入时按报告出具时间选择父组','同SN存在多个父组时，按组询问归属，不逐张询问。不默认选择最新报告；同日或同名报告可用文件名和父组标识区分。未明确识别出具时间时标注未知；批准日期只是参考，不代替出具时间。稍后选择会保留原图等待关联。'),
        ('导入后更换父组.png','导入后更换图片组归属','选中图片子项，在编辑表格中点击更换图片组归属，选择同SN目标父组。移动整组原图和数据，保留稳定ID、引导、修改、锁定及历史；无需重新识别。转移失败回滚原状态。')):
        source=comparisons/filename
        if source.is_file():
            name=f'{len(entries)+1:02d}_compare.png';shutil.copy2(source,pictures/name)
            entries.append((f'{len(entries)+1:02d} '+title,text,name));audit.append({'title':title,'source':str(source),'real_import_validation':True})
    style='body{font:16px/1.7 "Microsoft YaHei",sans-serif;color:#243241;max-width:1200px;margin:auto;padding:28px}img{max-width:100%;border:1px solid #dbe3eb}section{margin:40px 0}a{color:#155ab6}h1,h2{line-height:1.4}p{white-space:pre-wrap}nav{border-bottom:1px solid #dbe3eb;padding-bottom:20px}'
    toc=''.join(f'<li><a href="#s{i}">{html.escape(title)}</a></li>' for i,(title,text,image) in enumerate(entries))
    sections=''.join(f'<section id="s{i}"><h2>{html.escape(title)}</h2><p>{html.escape(text)}</p><a href="images/{image}"><img src="images/{image}" alt="{html.escape(title)}实际操作截图"></a></section>' for i,(title,text,image) in enumerate(entries))
    (output/'index.html').write_text(f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PCB工具 {APP_VERSION} 图文手册</title><style>{style}</style><h1>PCB报告数据处理工具 {APP_VERSION} 图文手册</h1><p>此软件仅供仿真与PCB设计团队使用。截图来自实际运行版本；点击图片可放大。</p><nav><ol>{toc}</ol></nav>{sections}</html>',encoding='utf-8')
    pages=[]
    for index,(title,text,image) in enumerate(entries,1):
        page=Image.new('RGB',(1654,2339),'white');draw=ImageDraw.Draw(page)
        draw.text((90,65),'PCB报告数据处理工具 '+APP_VERSION,font=font_for(29),fill='#667085')
        draw.text((90,140),title,font=font_for(42,True),fill='#243241')
        y=225
        for line in wrap_lines(text,font_for(28),1474):
            draw.text((90,y),line,font=font_for(28),fill='#243241');y+=48
        shot=Image.open(pictures/image).convert('RGB');shot.thumbnail((1474,2150-y))
        page.paste(shot,(90,y+28));draw.rectangle((90,y+28,90+shot.width,y+28+shot.height),outline='#dbe3eb',width=2)
        draw.text((90,2250),f'此软件仅供仿真与PCB设计团队使用。  {index}/{len(entries)}',font=font_for(24),fill='#667085')
        pages.append(page)
    pages[0].save(output/'用户操作手册.pdf',save_all=True,append_images=pages[1:],resolution=200)
    (output/'截图来源记录.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'manual':str(output),'screenshots':len(entries),'pdf_pages':len(pages)},ensure_ascii=False))


if __name__=='__main__':main()
