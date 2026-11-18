"""Workspace structure; existing mixins retain commands and data ownership."""
import tkinter as tk
from tkinter import ttk
from ui_design_system import command_button


def build_workspace(app,toolbar,file_bar,view_bar,search_bar):
    from measurement_ui import VIEW_NAMES
    side=ttk.Frame(app,padding=(12,20),style='Surface.TFrame');app.workspace_sidebar=side
    side.grid(row=0,column=0,rowspan=5,sticky='nsew')
    ttk.Label(side,text='PCB\n测量工作台',style='Title.TLabel').pack(anchor='w',pady=(0,24))
    ttk.Label(side,text='数据视图',style='Muted.TLabel').pack(anchor='w',pady=(0,8))
    for key,label in VIEW_NAMES.items():
        ttk.Radiobutton(side,text=label,variable=app.page_var,value=label,style='Page.TRadiobutton',command=lambda k=key:app._switch_view(k)).pack(fill='x',pady=2)
    ttk.Separator(side).pack(fill='x',pady=16)
    command_button(side,'上一视图',lambda:app._page_step(-1)).pack(fill='x',pady=4)
    command_button(side,'下一视图',lambda:app._page_step(1)).pack(fill='x',pady=4)
    app.workspace_sampling_button=command_button(side,'采样示意图',app._open_sampling_diagram,state='disabled')
    app.workspace_sampling_button.pack(fill='x',pady=4)
    ttk.Label(side,text='来源可追溯\n修改与锁定保留',style='Muted.TLabel').pack(side='bottom',anchor='w',pady=16)
    app.columnconfigure(0,weight=0);app.columnconfigure(1,weight=1)
    toolbar.grid_configure(column=1);app.main_pane.grid_configure(column=1)
    app.workspace_legacy_navigation=None
    for widget in app.winfo_children():
        if isinstance(widget,ttk.Frame) and widget is not side and int(widget.grid_info().get('row',-1))==2:
            app.workspace_legacy_navigation=widget;widget.grid_remove()
    app.project_details=tk.BooleanVar(value=False)
    def change_details():app._column_cache_key=None;app._schedule_draw()
    ttk.Checkbutton(search_bar,text='展开项目属性',variable=app.project_details,command=change_details).grid(row=0,column=4,padx=(12,0))
    app._column_cache_key=None
    title=ttk.Frame(toolbar,padding=(0,0,0,12));title.grid(row=0,column=0,columnspan=8,sticky='ew')
    ttk.Label(title,textvariable=app.page_var,style='Title.TLabel').pack(side='left')
    ttk.Label(title,text='项目资料  /  测量数据',style='Muted.TLabel').pack(side='right')
    file_bar.grid_configure(row=1)


def arrange_workspace(app,toolbar,view_bar,search_bar,narrow):
    if app.winfo_width()<1100:
        app.workspace_sidebar.grid_remove()
        if app.workspace_legacy_navigation:app.workspace_legacy_navigation.grid(column=1)
    else:
        app.workspace_sidebar.grid()
        if app.workspace_legacy_navigation:app.workspace_legacy_navigation.grid_remove()
    view_bar.grid_configure(row=2,column=0,columnspan=8 if narrow else 1)
    search_bar.grid_configure(row=3 if narrow else 2,column=0 if narrow else 1,columnspan=8 if narrow else 7)
    app.main_filter_panel.grid_configure(row=4 if narrow else 3)
    if not getattr(app,'main_filters_visible',False):app.main_filter_panel.grid_remove()
    app.main_filter_summary_label.grid_configure(row=5 if narrow else 4)
    if not app.main_filter_summary.get():app.main_filter_summary_label.grid_remove()
