"""Storage and compact command menus for the project library desktop UI."""
from __future__ import annotations

import json
import gc
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from datetime import datetime
import zipfile
import tempfile

from import_feedback_ui import TaskProgress, show_result
from sn_management_ui import SNManagementMixin
from report_comparison import ReportComparisonMixin
from parent_routing_ui import ParentRoutingMixin

import measurement_ui as views
from library_store import LibraryStore, safe_name
from ui_design_system import ThemeManager, command_button, Tooltip,ScrollableFrame,clamp_window,flow_layout


def display_snapshot(store):
    data=store.dataset(include_history=False)
    from slice_library import IMAGE_KEYS,image_path
    for row in data['rows']:
        for key in IMAGE_KEYS.values():
            for table in row.get(key,[]):
                paths={file['attachment_id']:str(image_path(store,file)) for file in table.get('files',{}).values()}
                for item in table['rows']:item['source_file']=paths.get(item.get('attachment_id'),item.get('source_file',''))
    return data


class ManagedLibraryMixin(ParentRoutingMixin,ReportComparisonMixin,SNManagementMixin):
    def _load_all(self):
        G=views.G
        if not getattr(self,'store',None):
            self.store=LibraryStore(G.dataset_path().parent)
            self.store.migrate_legacy(G.dataset_path())
        if (not getattr(self,'_sn_migration_scheduled',False)
                and not self.store.get_state('sn_migration_checked',False)
                and (self.store.conn.execute('SELECT 1 FROM reports LIMIT 1').fetchone()
                     or self.store.get_state('image_pending',{}))):
            self._sn_migration_scheduled=True
            self.after(400,self._upgrade_sn_library)
        self._loading_library=True
        try:super()._load_all()
        finally:self._loading_library=False
        for row in ([] if isinstance(getattr(self,'_prepared_library_dataset',None),dict) else self.rows):
            canonical=self.store.source_fields(row['row_id'])
            for field in ('source_pdf','source_files','review_md','document_dir','project_id','source_ids','source_status'):
                row[field]=canonical.get(field)
        if getattr(self,'theme_manager',None):
            from ui_design_system import normalize_ui
            self.theme_manager.settings=normalize_ui(self.theme_manager.read_view().get('ui',{}))
            self.after_idle(self.theme_manager.apply)

    def _upgrade_sn_library(self):
        if not getattr(self,'store',None) or self.store.get_state('sn_migration_checked',False):return
        if getattr(self,'_busy',False):
            self.after(400,self._upgrade_sn_library)
            return
        def done(summary):
            if any(summary.get(key) for key in ('duplicates','missing','pending')):
                self._open_sn_management()
            else:
                backup=summary.get('backup')
                text=('SN 工程文件库升级完成。\n完整备份：'+str(backup)
                      if backup else 'SN 工程文件库检查完成，无需迁移旧记录。')
                messagebox.showinfo('SN 工程文件库升级结果',text,parent=self)
        self._run_library_task('升级SN工程文件库（先完整备份）',lambda store:store.migrate_sn_library(),done)

    def _save_overrides(self):
        if getattr(self,'_restoring_overrides',False):return
        try:self.store.save_overrides(self.overrides)
        except ValueError as exc:
            self.overrides=self.store.get_state('overrides',{})
            self._restoring_overrides=True
            error=str(exc)
            def restore():
                try:self._reload_data()
                finally:self._restoring_overrides=False
                messagebox.showerror('修改未保存',error,parent=self)
            # Loading may itself save migrated overrides; recover after it finishes.
            if getattr(self,'_loading_library',False):self.after_idle(restore)
            else:restore()

    def _build_ui(self):
        super()._build_ui()
        G=views.G
        toolbar=self.winfo_children()[0]
        file_bar,edit_bar,view_bar,search_bar=toolbar.winfo_children()[:4]
        for frame in (file_bar,edit_bar):
            for child in frame.winfo_children():child.destroy()
        edit_bar.grid_remove()
        file_bar.columnconfigure(9,weight=1)
        def button(label,callback,col):
            control=command_button(file_bar,label,callback,tooltip=label)
            control.grid(row=0,column=col,padx=(0,8))
        def menu_button(label,col,entries):
            control=ttk.Menubutton(file_bar,text=label)
            menu=tk.Menu(control,tearoff=False)
            for title,callback in entries:
                if title is None:menu.add_separator()
                else:menu.add_command(label=title,command=callback)
            control.configure(menu=menu);control.grid(row=0,column=col,padx=(0,8))
            return menu
        button('设置',self._open_color_settings,0)
        menu_button('导入报告',1,[('选择多个 Excel 文件...',self._import_report_files),('选择报告文件夹...',self._open_source_root),
            ('导入切片 / Via 图片...',self._import_slice_images),('导入图片文件夹...',lambda:self._import_slice_images(True)),('未关联图片组...',self._associate_slice_images),('统一 SN 管理...',self._invoke_sn_management),
            ('补齐缺失原件（按哈希匹配）...',self._fill_missing_sources),('重新收录已删除报告（确认）...',self._reimport_deleted)])
        button('项目资料',self._open_project_resources,2)
        button('打开源文件',self._open_source_file,3)
        button('预览',self._toggle_preview,4)
        ttk.Frame(file_bar,width=1,height=28,style='ToolbarDivider.TFrame')
        self.edit_menu=menu_button('编辑表格',5,[('锁定单元格',self._lock_selected_cells),('解锁单元格',self._unlock_selected_cells),(None,None),
            ('新增子行',self._add_stack_row),('删除子行',self._delete_stack_rows),(None,None),('隐藏所选行／列',self._hide_selected_columns),
            ('更换图片组归属...',self._change_image_parent),
            ('还原隐藏项',self._restore_hidden_columns),('复原显示',self._reset_view),(None,None),
            ('删除所选 PCB 报告...',lambda:self._delete_library_rows(False)),('删除整个项目...',lambda:self._delete_library_rows(True))])
        button('数据比较',self._open_report_comparison,6)
        button('厚度统计',self._open_statistics_window,7)
        ttk.Frame(file_bar,width=1,height=28,style='ToolbarDivider.TFrame')
        menu_button('数据管理',8,[('从文件库刷新提取',self._refresh_extract),(None,None),('导出数据库 / 提取数据...',self._export_database),
            ('导入数据包...',self._import_database),('回收站...',self._open_recycle_bin),(None,None),
            ('导出当前表格 CSV...',self._export_visible_csv),('导出 Excel / Word / PDF...',self._export_office_table)])
        button('操作手册',self._open_user_manual,9)
        layout_job=[None]
        def arrange():
            layout_job[0]=None
            flow_layout(file_bar,file_bar.winfo_children(),gap=8)
            narrow=toolbar.winfo_width()<view_bar.winfo_reqwidth()+search_bar.winfo_reqwidth()+40
            view_bar.grid_configure(row=1,column=0,columnspan=8 if narrow else 1)
            search_bar.grid_configure(row=2 if narrow else 1,column=0 if narrow else 1,columnspan=8 if narrow else 7,padx=(0 if narrow else 18,0))
            if hasattr(self,'main_filter_panel'):
                self.main_filter_panel.grid_configure(row=3 if narrow else 2)
                if not getattr(self,'main_filters_visible',False):self.main_filter_panel.grid_remove()
                self.main_filter_summary_label.grid_configure(row=4 if narrow else 3)
                if not self.main_filter_summary.get():self.main_filter_summary_label.grid_remove()
            if hasattr(self,'workspace_sidebar'):
                from workspace_ui import arrange_workspace
                arrange_workspace(self,toolbar,view_bar,search_bar,narrow)
        def schedule_layout(_event=None):
            if layout_job[0]:file_bar.after_cancel(layout_job[0])
            layout_job[0]=file_bar.after(50,arrange)
        file_bar.bind('<Configure>',schedule_layout)
        toolbar.bind('<Configure>',schedule_layout)
        # Second row reserves a predictable width for zoom and a flexible search field.
        view_bar.grid_configure(row=1,column=0,padx=0,sticky='w')
        search_bar.grid_configure(row=1,column=1,columnspan=7,sticky='ew',padx=(18,0))
        toolbar.columnconfigure(0,weight=0);toolbar.columnconfigure(1,weight=1);toolbar.columnconfigure(7,weight=0)
        self.protocol('WM_DELETE_WINDOW',self.destroy)
        self.theme_manager=ThemeManager(self,G)
        clamp_window(self,1680,940,(640,420))
        for child in search_bar.winfo_children():
            if isinstance(child,ttk.Label) and child.cget('text')=='筛选':child.configure(text='搜索')
        self.main_filter_button=command_button(search_bar,'筛选',self._toggle_main_filters)
        self.main_filter_button.grid(row=0,column=2,padx=(8,0))
        command_button(search_bar,'×',self._clear_main_filters,width=3,tooltip='清除条件筛选（保留搜索和排序）').grid(row=0,column=3,padx=4)
        self.main_filter_panel=ScrollableFrame(toolbar,height=160)
        self.main_filter_panel.grid(row=2,column=0,columnspan=8,sticky='ew');self.main_filter_panel.grid_remove()
        self.main_filter_widgets={};self.main_filter_pairs=[]
        from statistics_filters import MultiSelectDropdown
        for key,label in [('sn_code','SN编码'),('project_name','项目'),('pcb_type','PCB板类型'),('layer_count_category','板层类型'),
                          ('manufacturer','厂家'),('date_yyyymm','日期'),('resin_plug_category','树脂塞孔')]:
            pair=ttk.Frame(self.main_filter_panel.body,padding=4);ttk.Label(pair,text=label).pack(side='left',padx=4)
            control=MultiSelectDropdown(pair,width=15);control.pack(side='left');self.main_filter_widgets[key]=control
            command_button(pair,'×',lambda k=key:self._clear_main_filter(k),width=3,tooltip='清除此条件').pack(side='left')
            self.main_filter_pairs.append(pair)
        apply=command_button(self.main_filter_panel.body,'应用筛选',self._apply_main_filter_controls,primary=True)
        self.main_filter_pairs.append(apply)
        self.main_filter_panel.body.bind('<Configure>',lambda e:flow_layout(self.main_filter_panel.body,self.main_filter_pairs))
        flow_layout(self.main_filter_panel.body,self.main_filter_pairs)
        self.main_filter_summary=tk.StringVar()
        self.main_filter_summary_label=ttk.Label(toolbar,textvariable=self.main_filter_summary,wraplength=1000,padding=4)
        self.main_filter_summary_label.grid(row=3,column=0,columnspan=8,sticky='ew');self.main_filter_summary_label.grid_remove()
        for bar in self.winfo_children():
            if isinstance(bar,ttk.Frame) and int(bar.grid_info().get('row',-1))==2:
                controls=bar.winfo_children()
                if controls and any(isinstance(c,ttk.Radiobutton) for c in controls):
                    for control in controls:control.pack_forget()
                    flow_layout(bar,controls)
                    bar.bind('<Configure>',lambda e,b=bar,ws=controls:flow_layout(b,ws))
        for widget in view_bar.winfo_children():
            if isinstance(widget,ttk.Button):
                widget.tooltip=Tooltip(widget,{'-':'缩小','+':'放大','100%':'恢复100%缩放'}.get(widget.cget('text'),'表格缩放'))
        from workspace_ui import build_workspace
        build_workspace(self,toolbar,file_bar,view_bar,search_bar)
        self.theme_manager.apply()
        schedule_layout()

    def _apply_filters(self):
        super()._apply_filters()
        if getattr(self,'main_filter_button',None):
            self.main_filter_button.configure(text=f'筛选 ({len(self.filters)})' if self.filters else '筛选')
            descriptions=[]
            for key,values in self.filters.items():
                value=('、'.join(sorted(values)) if len(values)<=2 else f'已选{len(values)}项') if values else '未选择'
                descriptions.append(f'{key}: {value}')
            description='；'.join(descriptions[:4])+('；…' if len(descriptions)>4 else '')
            labels={key:label for key,label,_ in views.G.PARENT_COLUMNS}
            for key,label in labels.items():description=description.replace(key+':',label+'：')
            self.main_filter_summary.set(description)
            self.main_filter_summary_label.configure(wraplength=max(200,self.winfo_width()-24))
            if description:self.main_filter_summary_label.grid()
            else:self.main_filter_summary_label.grid_remove()

    def _toggle_main_filters(self):
        if getattr(self,'main_filters_visible',False):
            self.main_filters_visible=False;self.main_filter_panel.grid_remove();return
        self.main_filters_visible=True
        for key,control in self.main_filter_widgets.items():
            values=self._filter_values(key)
            if key=='sn_code':values=[v or '未识别' for v in values]
            control.set_values(values)
            selected=self.filters.get(key,control.values)
            control.selected={v or '未识别' if key=='sn_code' else v for v in selected};control.update_caption()
        self.main_filter_panel.grid()

    def _apply_main_filter_controls(self):
        for key,control in self.main_filter_widgets.items():
            value=control.selection_values()
            if value is None:self.filters.pop(key,None)
            else:self.filters[key]={'' if key=='sn_code' and v=='未识别' else v for v in value}
        self._apply_filters()

    def _clear_main_filter(self,key):
        self.filters.pop(key,None)
        control=self.main_filter_widgets[key];control.selected=set(control.values);control.update_caption()
        self._apply_filters()

    def _clear_main_filters(self):
        self.filters.clear()
        for control in self.main_filter_widgets.values():control.selected=set(control.values);control.update_caption()
        self._apply_filters()

    def _open_user_manual(self):
        root=views.G.app_dir()
        path=root/'用户手册'/'index.html'
        if not path.is_file():path=root/'数据处理工具'/'用户手册'/'index.html'
        if not path.is_file():
            messagebox.showwarning('操作手册','未找到图文操作手册，请确认软件包已完整解压。',parent=self);return
        try:os.startfile(str(path))
        except OSError as exc:messagebox.showerror('操作手册',str(exc),parent=self)

    def destroy(self):
        if getattr(self,'_busy',False):return
        self._close_resource_windows()
        store=getattr(self,'store',None)
        if store:
            store.close();self.store=None
        super().destroy()
        if getattr(self,'theme_manager',None):self.theme_manager.destroy()

    def _run_library_task(self,title,operation,done=None):
        if getattr(self,'_busy',False):return
        self._close_resource_windows()
        # Tk variables from closed dialog cycles must be finalized on the UI thread.
        gc.collect()
        self._busy=True
        self._set_busy_controls(True)
        cancelled=threading.Event()
        progress=TaskProgress(self,title,cancelled)
        result=queue.Queue()
        questions=queue.Queue();routing_windows=[]
        root=self.store.root
        def request_parent(info,candidates):
            ready=threading.Event();answer={}
            questions.put((info,candidates,ready,answer))
            while not ready.wait(.1):
                if cancelled.is_set():return None
            return answer.get('value')
        def worker():
            store=None
            try:
                store=LibraryStore(root,register=False)
                from image_compute import compute
                profile=store.get_state('view',{}).get('performance',{}).get('mode','auto')
                store.image_compute=lambda kind,paths,guides=None:compute(kind,paths,guides,profile)
                store.progress=progress.publish
                store.cancelled=cancelled.is_set
                store.choose_import_parent=request_parent
                value=operation(store)
                store.notify_import('保存完成，准备表格显示',busy=True)
                snapshot=display_snapshot(store)
                result.put((True,value,snapshot))
            except Exception as exc:result.put((False,str(exc),None))
            finally:
                if store:store.close()
        threading.Thread(target=worker,daemon=True).start()
        def poll():
            progress.update()
            try:
                info,candidates,ready,answer=questions.get_nowait()
                def complete(value,ready=ready,answer=answer):answer['value']=value;ready.set()
                routing_windows.append(self._choose_import_parent_dialog(info,candidates,complete))
            except queue.Empty:pass
            try:ok,value,snapshot=result.get_nowait()
            except queue.Empty:self.after(100,poll);return
            progress.bar.stop();progress.window.destroy();self._busy=False;self._set_busy_controls(False)
            for window in routing_windows:
                if window.winfo_exists():window.destroy()
            if not ok:messagebox.showerror(title,value,parent=self);return
            self.preview_cache.clear();self.preview_loaded_path=''
            self._prepared_library_dataset=snapshot
            try:self._reload_data()
            finally:del self._prepared_library_dataset
            self._refresh_statistics_windows()
            if isinstance(value,dict) and cancelled.is_set():value={**value,'cancel_requested':True}
            # Legacy image callers still supply their JSON callback; route here centrally.
            if title=='图片校准、识别与入库' and isinstance(value,dict):
                self._show_import_result(value)
            elif done:done(value)
        self.after(100,poll)

    def _set_busy_controls(self,busy):
        if busy:
            self._busy_control_states=[]
            file_bar=self.winfo_children()[0].winfo_children()[0]
            for control in file_bar.winfo_children():
                if isinstance(control,(ttk.Button,ttk.Menubutton)) and control.cget('text') not in ('设置','预览','操作手册'):
                    self._busy_control_states.append((control,control.instate(['disabled'])))
                    control.state(['disabled'])
        else:
            for control,disabled in getattr(self,'_busy_control_states',[]):
                if control.winfo_exists():control.state(['disabled'] if disabled else ['!disabled'])
            self._busy_control_states=[]

    def _lock_selected_cells(self):
        if not getattr(self,'_busy',False):super()._lock_selected_cells()

    def _unlock_selected_cells(self):
        if not getattr(self,'_busy',False):super()._unlock_selected_cells()

    def _refresh_statistics_windows(self):
        # Statistical samples are a snapshot; never leave a deleted sample in an old window.
        for child in self.winfo_children():
            if isinstance(child,tk.Toplevel) and child.title()=='厚度统计':child.destroy()

    def _import_report_files(self):
        paths=filedialog.askopenfilenames(title='选择 Excel 源报告',filetypes=[('Excel 工作簿','*.xlsx')])
        if paths:self._start_report_import(list(paths))

    def _reimport_deleted(self):
        paths=filedialog.askopenfilenames(title='选择要明确重新收录的原报告',filetypes=[('Excel 工作簿','*.xlsx')])
        if paths and messagebox.askyesno('重新收录已删除报告',f'确认重新收录所选 {len(paths)} 个文件？\n匹配回收站记录时将恢复报告；匹配永久删除标记时将从原文件重新提取。',parent=self):
            self._start_report_import(list(paths),True)

    def _open_source_root(self):
        path=filedialog.askdirectory(title='选择 Excel 报告目录（复制收录，不移动原件）')
        if path:self._start_report_import([path])

    def _start_report_import(self,paths,allow_deleted=False):
        self._run_library_task('复制、校验并提取报告',lambda store:store.import_reports(paths,allow_deleted),self._show_import_result)

    def _show_import_result(self,result,title='导入结果'):
        details=result.get('details',[]);visible={v['row']['row_id'] for v in self.visual_rows}
        targets={d.get('report_id') for d in details if d.get('report_id')}
        shown=next((d for d in details if d.get('report_id') in visible),None)
        if shown:self._view_import_group(shown)
        return show_result(self,{**result,'hidden_groups':len(targets-visible)},title)

    def _invoke_sn_management(self):
        if getattr(self,'_busy',False):return
        method=getattr(self,'_open_sn_management',None)
        if callable(method):return method()
        messagebox.showinfo('统一 SN 管理','SN 管理功能尚未接入。',parent=self)

    def _handle_import_problem(self,detail):
        if getattr(self,'_busy',False):return
        if detail.get('problem_id') is not None:
            return self._process_import_problem(detail)
        return self._invoke_sn_management()

    def _view_import_group(self,detail):
        if getattr(self,'_busy',False):return
        rid=detail.get('report_id')
        if not rid:
            self._handle_import_problem(detail);return
        def locate():
            return next((i for i,v in enumerate(self.visual_rows) if v['row']['row_id']==rid),None)
        idx=locate()
        if idx is None and (self.active_view!='all' or self.filters or self.search_var.get().strip()):
            if not messagebox.askyesno('查看组','当前分类视图、筛选或搜索可能隐藏此报告。是否切换到“全部”并清除筛选和搜索后定位？',parent=self):return
            if self.active_view!='all':self._switch_view('all')
            # Switching views restores that view's saved filters; clear them afterwards.
            self.search_var.set('');self._clear_main_filters();idx=locate()
        if idx is None:
            messagebox.showinfo('查看组','此报告当前不可见或已删除。',parent=self);return
        columns=self._visible_columns()
        key=columns[0][0] if columns else None
        if key is None:return
        self.selection={self._cell_key(idx,key)}
        self.anchor_cell=self.keyboard_cell=(idx,key)
        self._yview('moveto',self._row_top(idx)/max(1,self._row_top(len(self.visual_rows))))
        self._draw();self._update_preview();self.canvas.focus_set()

    def _refresh_extract(self,source_override=None):
        if source_override:return self._start_report_import([source_override])
        self._run_library_task('从受管文件库刷新提取',lambda store:store.refresh(),lambda value:self._show_text('刷新结果',json.dumps(value,ensure_ascii=False,indent=2)))

    def _resolve_packaged_source_path(self,row,value):
        return value

    def _cell_value(self,idx,key):
        value=super()._cell_value(idx,key)
        if key=='source_pdf':
            row=self.visual_rows[idx]['row']
            if row.get('source_status')!='原件可用':
                value+= ' [部分原件缺失]' if row.get('source_files') else ' [原件未提供或缺失]'
        return value

    def _selected_file_id(self):
        if self.selection:
            idx,key=self._resolve_cell_key(next(iter(self.selection)))
            if idx is not None and key not in views.G.PARENT_KEYS:
                item=self._child(idx,key)
                if item and item.get('source_id'):return item['source_id']
        row=self._selected_parent_row()
        ids=row.get('source_ids',[]) if row else []
        return ids[0] if len(ids)==1 else None

    def _selected_source(self):
        sid=self._selected_file_id()
        if sid:
            source=self.store.source(sid)
            return source['absolute_path'] if source else ''
        row=self._selected_parent_row()
        sources=self.store.report_sources(row['row_id']) if row else []
        return sources[0]['absolute_path'] if sources else ''

    def _open_source_file(self):
        sid=self._selected_file_id()
        if sid:return self._open_stored_source(sid)
        row=self._selected_parent_row()
        if not row:messagebox.showinfo('打开源文件','请先选择 PCB 报告。',parent=self);return
        sources=self.store.report_sources(row['row_id'])
        if not sources:messagebox.showinfo('打开源文件','该记录未关联原件，可在项目资料中查看提取数据。',parent=self);return
        self._choose_source(sources,'选择该 PCB 的源报告',self._open_stored_source)

    def _choose_source(self,sources,title,action):
        win=tk.Toplevel(self);win.title(title);win.geometry('760x360');win.transient(self)
        tree=ttk.Treeview(win,columns=('name','state','id'),show='headings')
        for key,label,width in (('name','文件名',460),('state','状态',150),('id','文件ID',120)):
            tree.heading(key,text=label);tree.column(key,width=width)
        tree.pack(fill='both',expand=True,padx=10,pady=10)
        for source in sources:tree.insert('','end',iid=source['id'],values=(source['name'],'原件可用' if source['available'] else '原件未提供或缺失',source['id'][:12]))
        def choose(_event=None):
            ids=tree.selection()
            if ids:win.destroy();action(ids[0])
        ttk.Button(win,text='选择',command=choose).pack(pady=(0,10));tree.bind('<Double-1>',choose)

    def _open_stored_source(self,sid):
        source=self.store.source(sid)
        if not source:return
        if not source['available']:
            win=tk.Toplevel(self);win.title('原件未提供或缺失');win.transient(self)
            ttk.Label(win,text=f"{source['name']}\n原件未随数据包提供或已缺失。可查看提取 MD 或选择原件补齐。",padding=14).pack()
            ttk.Button(win,text='查看提取 MD',command=lambda:self._open_markdown(sid)).pack(pady=5)
            ttk.Button(win,text='选择原件补齐',command=lambda:self._relink_one(sid)).pack(pady=5)
            return
        try:os.startfile(source['absolute_path'])
        except OSError:
            win=tk.Toplevel(self);win.title('系统未能打开 Excel');win.transient(self)
            ttk.Label(win,text=source['name'],padding=12).pack()
            ttk.Button(win,text='内置文本预览',command=lambda:self._open_markdown(sid)).pack(padx=14,pady=5)
            ttk.Button(win,text='打开所在目录',command=lambda:os.startfile(str(Path(source['absolute_path']).parent))).pack(padx=14,pady=5)

    def _update_preview(self,force=False):
        if not self.preview_visible:return
        path=self._selected_source()
        if path and Path(path).is_file():return super()._update_preview(force)
        if not force and path==self.preview_loaded_path:return
        self.preview_loaded_path=path
        for tab in self.preview_tabs.tabs():self.preview_tabs.forget(tab)
        sid=self._selected_file_id()
        row=self._selected_parent_row()
        if not sid and row:
            sources=self.store.report_sources(row['row_id']);sid=sources[0]['id'] if sources else None
        source=self.store.source(sid) if sid else None
        text='原始 Excel 未随数据包提供或已缺失。\n'
        if source and source['markdown_available']:text+='\n'+self.store.checked(source['md_path']).read_text(encoding='utf-8')
        else:text+='可继续查看和分析表格中的提取数据。'
        frame=ttk.Frame(self.preview_tabs);frame.rowconfigure(0,weight=1);frame.columnconfigure(0,weight=1)
        field=tk.Text(frame,wrap='none',font=('Consolas',9));field.grid(row=0,column=0,sticky='nsew')
        scroll=ttk.Scrollbar(frame,orient='vertical',command=field.yview);scroll.grid(row=0,column=1,sticky='ns');field.configure(yscrollcommand=scroll.set)
        field.insert('1.0',text);field.configure(state='disabled');self.preview_tabs.add(frame,text='提取 MD')

    def _start_edit(self,idx,key):
        if getattr(self,'_busy',False):return
        if key=='source_pdf':return
        super()._start_edit(idx,key)

    def _set_cell_value(self,idx,key,value):
        super()._set_cell_value(idx,key,value)
        if key=='project_name':
            self._save_overrides()
            # Parent fields may now belong to another project; update hydrated paths without losing selection.
            row=self.visual_rows[idx]['row']
            fresh=self.store.source_fields(row['row_id'])
            for field in ('project_id','source_pdf','source_files','document_dir','review_md'):row[field]=fresh[field]

    def _show_text(self,title,text):
        win=tk.Toplevel(self);win.title(title);win.geometry('1000x700');win.transient(self)
        win.rowconfigure(0,weight=1);win.columnconfigure(0,weight=1)
        field=tk.Text(win,wrap='word',font=('Microsoft YaHei UI',10));field.grid(row=0,column=0,sticky='nsew')
        scroll=ttk.Scrollbar(win,orient='vertical',command=field.yview);scroll.grid(row=0,column=1,sticky='ns');field.configure(yscrollcommand=scroll.set)
        field.insert('1.0',text);field.configure(state='disabled');win.bind('<Escape>',lambda _e:win.destroy())
        return win

    def _open_markdown(self,sid):
        source=self.store.source(sid)
        if not source or not source['markdown_available']:
            messagebox.showinfo('提取 MD','没有可用的提取 MD；结构化数据仍可查看。',parent=self);return
        self._show_text(source['name']+' · 提取 MD',self.store.checked(source['md_path']).read_text(encoding='utf-8'))

    def _fill_missing_sources(self):
        paths=filedialog.askopenfilenames(title='选择原件，按 SHA-256 补齐缺失文件',filetypes=[('Excel','*.xlsx')])
        if paths:self._start_report_import(list(paths))

    def _relink_one(self,sid):
        path=filedialog.askopenfilename(title='选择原 Excel 文件',filetypes=[('Excel','*.xlsx')])
        if not path:return
        source=self.store.source(sid)
        allow=False
        if not source['sha256']:
            allow=messagebox.askyesno('旧记录缺少哈希',f"旧记录：{source['name']}\n所选文件：{Path(path).name}\n无法进行原哈希匹配。确认将所选文件认定为此记录原件？",parent=self)
            if not allow:return
        self._run_library_task('校验并补齐原件',lambda store:store.relink_source(sid,Path(path),allow),lambda _v:messagebox.showinfo('补齐原件','原件已收录到项目文件库。',parent=self))

    def _open_project_resources(self):
        row=self._selected_parent_row()
        if not row:messagebox.showinfo('项目资料','请先选择 PCB 报告。',parent=self);return
        rid=row['row_id'];pid=row['project_id']
        win=tk.Toplevel(self);win.title('项目资料 · '+row.get('project_name',''));win.geometry('1050x740');win.transient(self)
        win.columnconfigure(0,weight=1);win.rowconfigure(1,weight=1);win.rowconfigure(4,weight=1)
        top=ttk.Frame(win,padding=8);top.grid(row=0,column=0,sticky='ew')
        scope=tk.StringVar(value='当前PCB报告')
        ttk.Label(top,text=row.get('pcb_code','')).pack(side='left')
        choice=ttk.Combobox(top,textvariable=scope,values=['当前PCB报告','整个项目'],state='readonly',width=14);choice.pack(side='right')
        tree=ttk.Treeview(win,columns=('kind','name','state'),show='headings',selectmode='browse')
        tree.grid(row=1,column=0,sticky='nsew',padx=8)
        for key,label,width in (('kind','类型',100),('name','名称',650),('state','状态',180)):tree.heading(key,text=label);tree.column(key,width=width)
        bar=ttk.Frame(win,padding=8);bar.grid(row=2,column=0,sticky='ew')
        ttk.Label(win,text='备注 / 用户修订（单独保存，不覆盖原始提取 MD）').grid(row=3,column=0,sticky='w',padx=8)
        note=tk.Text(win,height=8,wrap='word');note.grid(row=4,column=0,sticky='nsew',padx=8,pady=(0,8))
        mapping={}
        note_scope=[None]
        note_job=[None]
        def owner():return ('project',pid) if scope.get()=='整个项目' else ('report',rid)
        def persist_note():
            if note_job[0]:note.after_cancel(note_job[0]);note_job[0]=None
            if note_scope[0]:
                kind,oid=note_scope[0]
                value=note.get('1.0','end-1c')
                if value!=self.store.get_note(kind,oid):self.store.save_note(kind,oid,value)
        def render(_event=None):
            persist_note()
            mapping.clear();tree.delete(*tree.get_children())
            kind,oid=owner()
            ids=[r[0] for r in self.store.conn.execute('SELECT id FROM reports WHERE project_id=? AND deleted IS NULL AND purged=0',(pid,))] if kind=='project' else [rid]
            seen=set()
            for report_id in ids:
                for source in self.store.report_sources(report_id):
                    if source['id'] in seen:continue
                    seen.add(source['id'])
                    for typ,field,available in (('Excel原件','path',source['available']),('提取MD','md_path',source['markdown_available'])):
                        iid=source['id']+'_'+field
                        tree.insert('','end',iid=iid,values=(typ,source['name'] if field=='path' else source['name']+' / document.md','可用' if available else '未提供或缺失'))
                        mapping[iid]=(field,source['id'],source[field])
            for attachment in self.store.conn.execute('SELECT * FROM attachments WHERE owner_kind=? AND owner_id=?',(kind,oid)):
                tree.insert('','end',iid=attachment['id'],values=('备注附件',attachment['name'],'可用' if self.store.checked(attachment['path']).is_file() else '未随包提供'))
                mapping[attachment['id']]=('attachment',attachment['id'],attachment['path'])
            note.delete('1.0','end');note.insert('1.0',self.store.get_note(kind,oid));note_scope[0]=(kind,oid)
        def save_note():
            kind,oid=owner();self.store.save_note(kind,oid,note.get('1.0','end-1c'));messagebox.showinfo('项目资料','备注已保存。',parent=win)
        def add():
            paths=filedialog.askopenfilenames(parent=win,title='收录备注附件')
            if paths:
                kind,oid=owner()
                try:
                    for path in paths:self.store.add_attachment(kind,oid,Path(path))
                    render()
                except Exception as exc:messagebox.showerror('附件收录失败',str(exc),parent=win)
        def opened(_event=None):
            ids=tree.selection()
            if not ids:return
            kind,sid,rel=mapping[ids[0]]
            if kind=='path':self._open_stored_source(sid)
            elif kind=='md_path':self._open_markdown(sid)
            else:
                path=self.store.checked(rel)
                if not path.is_file():messagebox.showinfo('附件未提供','此附件未随数据包提供。',parent=win);return
                try:os.startfile(str(path))
                except OSError:messagebox.showerror('打开附件失败',str(path),parent=win)
        def rename():
            name=simpledialog.askstring('项目改名','新的项目名称：',initialvalue=row['project_name'],parent=win)
            if name:
                try:persist_note();self.store.rename_project(pid,name);win.destroy();self._reload_data()
                except Exception as exc:messagebox.showerror('项目改名失败',str(exc),parent=win)
        ttk.Button(bar,text='打开所选资料',command=opened).pack(side='left')
        ttk.Button(bar,text='收录备注附件',command=add).pack(side='left',padx=8)
        def open_folder():
            folder=self.store.owner_folder(*owner());folder.mkdir(parents=True,exist_ok=True)
            try:os.startfile(str(folder))
            except OSError as exc:messagebox.showerror('打开目录失败',str(exc),parent=win)
        ttk.Button(bar,text='打开资料目录',command=open_folder).pack(side='left')
        ttk.Button(bar,text='项目改名',command=rename).pack(side='left',padx=8)
        ttk.Button(bar,text='保存备注',command=save_note).pack(side='right')
        def schedule_note(_event=None):
            if note_job[0]:note.after_cancel(note_job[0])
            def deferred():note_job[0]=None;persist_note()
            note_job[0]=note.after(400,deferred)
        def close():
            persist_note()
            if note_job[0]:note.after_cancel(note_job[0])
            win.destroy()
        note.bind('<KeyRelease>',schedule_note)
        note.bind('<FocusOut>',lambda _e:persist_note())
        win.protocol('WM_DELETE_WINDOW',close)
        win.save_pending_note=persist_note
        choice.bind('<<ComboboxSelected>>',render);tree.bind('<Double-1>',opened);render()

    def _close_resource_windows(self):
        for child in list(self.winfo_children()):
            if hasattr(child,'image_review'):
                child.image_review.close()
            elif hasattr(child,'save_pending_note'):
                child.save_pending_note();child.destroy()

    def _selected_report_ids(self):
        ids={key.split('|')[0] for key in self.selection}
        if not ids:
            row=self._selected_parent_row()
            if row:ids.add(row['row_id'])
        return ids

    def _delete_library_rows(self,whole_project=False):
        ids=self._selected_report_ids()
        if whole_project:
            pids={r['project_id'] for r in self.rows if r['row_id'] in ids}
            ids={r['row_id'] for r in self.rows if r['project_id'] in pids}
        selected=[r for r in self.rows if r['row_id'] in ids]
        if not selected:return
        projects={r['project_id'] for r in selected}
        measured=sum(len(r.get('stackup_table',[]))+sum(len(t['rows']) for k in ('hole_copper_tables','solder_mask_tables') for t in r.get(k,[])) for r in selected)
        sources={s['id'] for rid in ids for s in self.store.report_sources(rid)}
        attachments=sum(1 for a in self.store.conn.execute('SELECT * FROM attachments') if a['owner_id'] in ids or a['owner_kind']=='project' and a['owner_id'] in projects)
        text=f"将删除{'整个项目' if whole_project else '所选PCB报告'}：\n{len(projects)} 个项目；{len(ids)} 份PCB报告；{measured} 行子表；{len(sources)} 个关联原件；{attachments} 个附件。\n记录和无有效引用的资料将移入软件回收站。\n\n"+'\n'.join(r.get('pcb_code',r['row_id']) for r in selected[:8])
        if not messagebox.askyesno('确认删除',text,parent=self):return
        self._run_library_task('移入软件回收站',lambda store:store.delete_reports(ids))

    def _open_recycle_bin(self):
        win=tk.Toplevel(self);win.title('软件回收站');win.geometry('980x500');win.transient(self)
        tree=ttk.Treeview(win,columns=('project','code'),show='headings',selectmode='extended');tree.pack(fill='both',expand=True,padx=8,pady=8)
        tree.heading('project',text='项目');tree.heading('code',text='PCB报告');tree.column('project',width=200);tree.column('code',width=700)
        def render():
            tree.delete(*tree.get_children())
            for report in self.store.conn.execute('SELECT r.id,r.data,p.name FROM reports r JOIN projects p ON p.id=r.project_id WHERE r.deleted IS NOT NULL AND r.purged=0'):
                row=json.loads(report['data']);tree.insert('','end',iid=report['id'],values=(report['name'],row.get('pcb_code','')))
        def action(purge):
            ids=list(tree.selection())
            if not ids:return
            if purge and not messagebox.askyesno('永久清理',f'永久清理 {len(ids)} 份报告及无引用的资料，不能在软件内恢复。继续？',parent=win):return
            win.destroy()
            self._run_library_task('永久清理' if purge else '恢复报告',lambda store:store.purge_reports(ids) if purge else store.restore_reports(ids))
        actions=ttk.Frame(win,padding=8);actions.pack(fill='x')
        ttk.Button(actions,text='恢复所选报告',command=lambda:action(False)).pack(side='left')
        ttk.Button(actions,text='永久清理所选',command=lambda:action(True)).pack(side='left',padx=8)
        render()

    def _export_database(self):
        win=tk.Toplevel(self);win.title('导出数据库 / 提取数据');win.transient(self);win.resizable(False,False)
        mode=tk.StringVar(value='full');trash=tk.BooleanVar(value=True)
        ttk.Radiobutton(win,text='完整备份：数据、Excel、MD、附件及设置',variable=mode,value='full').pack(anchor='w',padx=16,pady=(16,8))
        ttk.Radiobutton(win,text='轻量提取数据包：数据、MD、文字备注及设置',variable=mode,value='light').pack(anchor='w',padx=16,pady=8)
        check=ttk.Checkbutton(win,text='包含回收站（完整备份）',variable=trash);check.pack(anchor='w',padx=16,pady=8)
        mode.trace_add('write',lambda *_:check.configure(state='normal' if mode.get()=='full' else 'disabled'))
        def save():
            kind=mode.get();include=trash.get();stamp=datetime.now().strftime('%Y%m%d_%H%M%S')
            path=filedialog.asksaveasfilename(parent=win,title='选择保存位置',initialfile=f"PCB_{'完整备份' if kind=='full' else '轻量提取数据'}_{stamp}.zip",defaultextension='.zip',filetypes=[('ZIP','*.zip')])
            if path:
                win.destroy();self._run_library_task('生成数据包',lambda store:store.export_bundle(path,kind,include),lambda value:messagebox.showinfo('导出完成',f"{path}\n原件/附件缺失项：{len(value['missing_payloads'])}",parent=self))
        ttk.Button(win,text='选择位置并导出',command=save).pack(padx=16,pady=16)

    def _import_database(self):
        path=filedialog.askopenfilename(title='选择完整备份或轻量数据包',filetypes=[('ZIP','*.zip')])
        if not path:return
        try:
            with zipfile.ZipFile(path) as archive:legacy='data/pcb_library.sqlite' not in archive.namelist()
            if legacy:return self._import_legacy_package(path)
            preview=self.store.bundle_preview(path)
        except Exception as exc:messagebox.showerror('数据包检查失败',str(exc),parent=self);return
        win=tk.Toplevel(self);win.title('导入预览');win.transient(self)
        ttk.Label(win,text=f"导出时间：{preview['exported_at']}\n包类型：{preview['package_type']}\n新增：{preview['new']}；重复：{preview['duplicate']}；记录冲突：{preview['conflicts']}；编辑冲突：{preview['edit_conflicts']}；缺失原件：{preview['missing']}",padding=16).pack(anchor='w')
        mode=tk.StringVar(value='merge')
        ttk.Radiobutton(win,text='合并：本机修改优先，仅补充缺失数据和资料',variable=mode,value='merge').pack(anchor='w',padx=16,pady=5)
        ttk.Radiobutton(win,text='整库恢复：先完整备份，再替换当前库',variable=mode,value='replace').pack(anchor='w',padx=16,pady=5)
        def apply():
            replace=mode.get()=='replace';win.destroy()
            self._run_library_task('导入数据包',lambda store:store.import_bundle(path,replace),self._show_import_result)
        ttk.Button(win,text='导入',command=apply).pack(padx=16,pady=16)

    def _import_legacy_package(self,path):
        def convert(store):
            work=store.root/'data'/'.work';work.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=work) as folder:
                root=Path(folder)
                with zipfile.ZipFile(path) as archive:
                    for name in archive.namelist():
                        target=(root/name).resolve()
                        if not target.is_relative_to(root):raise ValueError('旧包包含非法路径')
                        if name.endswith('.json') or name.startswith('source_files/'):
                            if not name.endswith('/'):
                                target.parent.mkdir(parents=True,exist_ok=True)
                                target.write_bytes(archive.read(name))
                legacy=LibraryStore(root,register=False)
                try:
                    if not (root/'pcb_report_dataset.json').is_file():raise ValueError('旧版备份缺少 pcb_report_dataset.json')
                    legacy.migrate_legacy(root/'pcb_report_dataset.json')
                    converted=root/'converted.zip';legacy.export_bundle(converted,'full',True)
                    return store.import_bundle(converted,False)
                finally:legacy.close()
        if messagebox.askyesno('旧版备份','将旧版 ZIP 转换并合并，保留本机已有修改。旧备份未包含的原件将登记为缺失。继续？',parent=self):self._run_library_task('转换并合并旧版备份',convert)
