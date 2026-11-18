"""Checkbox dropdowns and membership matching for statistical filters."""
import tkinter as tk
from tkinter import ttk

OPTION_LABELS = {'primary':'主测量值', 'geometry':'几何代表厚度',
                 'wall_thickness':'孔壁厚度', 'visible_diameter':'截面可见孔径',
                 'left_wall':'左孔壁', 'right_wall':'右孔壁',
                 'manual_override':'人工覆盖', 'manual':'人工测量',
                 'annotation':'图中标注', 'automatic':'自动测量','automatic_local_sampling':'局部采样代表厚度','user_confirmed':'用户确认',
                 'metal':'金属','dielectric':'介质','solder_mask':'阻焊','replacement':'异常替代，非实测'}


def popup_workarea(widget):
    """Monitor work area in Tk coordinates, including monitors left of the primary."""
    fallback=(0,0,widget.winfo_screenwidth(),widget.winfo_screenheight())
    try:
        import ctypes
        from ctypes import wintypes
        class MonitorInfo(ctypes.Structure):
            _fields_=[('size',wintypes.DWORD),('monitor',wintypes.RECT),
                      ('work',wintypes.RECT),('flags',wintypes.DWORD)]
        user=ctypes.windll.user32
        user.MonitorFromWindow.argtypes=[wintypes.HWND,wintypes.DWORD]
        user.MonitorFromWindow.restype=wintypes.HANDLE
        user.GetMonitorInfoW.argtypes=[wintypes.HANDLE,ctypes.c_void_p]
        info=MonitorInfo();info.size=ctypes.sizeof(info)
        if user.GetMonitorInfoW(user.MonitorFromWindow(widget.winfo_id(),2),ctypes.byref(info)):
            return info.work.left,info.work.top,info.work.right,info.work.bottom
    except (AttributeError,OSError):pass
    return fallback


def describe_filters(filters):
    names={'stack':'PCB叠层','hole':'孔铜厚','mask':'阻焊厚度','image_stack':'图片叠层','image_via':'图片过孔'}
    def describe(key):
        value=filters.get(key)
        if value is None or value=='':return '全部'
        labels=OPTION_LABELS if key in ('basis','via_metric','wall_side') else {}
        if isinstance(value,str):return labels.get(value,value)
        return '、'.join('未识别' if key=='sn_code' and v=='' else labels.get(str(v),str(v)) for v in value) if value else '未选择（无匹配）'
    parts=['对象：'+names.get(filters.get('kind'),str(filters.get('kind',''))),
           '日期：'+(filters.get('date_from') or '不限')+' 至 '+(filters.get('date_to') or '不限')]
    keys=[('date','日期多选'),('sn_code','SN'),('pcb_type','PCB板类型'),('layer_category','板层类型'),('resin','树脂塞孔'),('manufacturer','厂家'),('project','项目')]
    keys+=([('ounce','盎司'),('position','内外层')] if filters.get('kind')=='stack' else
           [('hole_type','孔类别'),('point','测点'),('measurement_column','测量子列')] if filters.get('kind')=='hole' else [('point','测点')])
    parts.extend(label+'：'+describe(key) for key,label in keys)
    if filters.get('kind') in ('image_stack','image_via'):
        parts.extend(['图片组：'+describe('group_labels'),'取值依据：'+describe('basis')])
        if filters.get('kind')=='image_stack':parts.extend(['材料：'+('全部' if 'materials' in filters and filters['materials'] is None else '、'.join(OPTION_LABELS.get(v,v) for v in filters.get('materials',['metal'])) if filters.get('materials', ['metal']) else '未选择'),
            '替代值：'+('明确纳入，非实测' if filters.get('include_replacements') else '排除'),'内外层（仅金属）：'+describe('position'),'盎司（仅金属）：'+describe('ounce')])
        else:parts.extend(['过孔指标：'+describe('via_metric'),'孔壁：'+describe('wall_side')])
        if len(filters.get('group_ids') or [])>1:parts.append('警告：已显式选择多个图片组，统计将跨组汇总')
    return '；'.join(parts)


def matches_selection(value, selected):
    if selected is None or selected == "":
        return True
    if isinstance(selected, str):
        return str(value) == selected
    return str(value) in selected


class MultiSelectDropdown(ttk.Button):
    def __init__(self, master, values=(), display_labels=None, **kwargs):
        self.display_labels = display_labels or {}
        self.caption = tk.StringVar(master)
        super().__init__(master, textvariable=self.caption, **kwargs)
        self.values = []
        self.selected = set()
        self.popup = None
        self.set_values(values)
        self.configure(command=self.open_popup)

    def set_values(self, values):
        """Accept keys or a key-to-label dict; selections always contain original keys."""
        self.close_popup()
        if isinstance(values,dict):
            self.display_labels={key:str(label) for key,label in values.items()}
        self.values = list(dict.fromkeys(v for v in values if str(v)))
        self.selected = set(self.values)
        self.update_caption()

    def selection_values(self):
        return None if self.selected == set(self.values) else sorted(self.selected)

    def update_caption(self):
        if not self.values:
            self.caption.set("无可选项")
        elif len(self.selected) == len(self.values) and not (len(self.selected)==1 and isinstance(next(iter(self.selected)),tuple)):
            self.caption.set("全部")
        elif not self.selected:
            self.caption.set("未选择")
        elif len(self.selected) == 1:
            value = next(iter(self.selected))
            label = str(self.display_labels.get(value,value))
            self.caption.set(label if value in self.display_labels or len(label)<=12 else label[:11]+"...")
        else:
            self.caption.set(f"已选 {len(self.selected)} 项")
        self.caption.set(self.caption.get() + " \u25be")

    def close_popup(self,restore_focus=False):
        if self.popup is not None:
            try:
                self.popup.grab_release()
                self.popup.destroy()
            except tk.TclError:
                pass
            self.popup = None
            try:
                if restore_focus and self.winfo_exists():self.focus_force()
            except tk.TclError:pass

    def open_popup(self):
        if self.instate(["disabled"]):
            return
        if self.popup is not None:
            self.close_popup()
            return
        popup = self.popup = tk.Toplevel(self)
        popup.withdraw()
        popup.overrideredirect(True)
        popup.transient(self.winfo_toplevel())
        body = ttk.Frame(popup, padding=8, relief="solid", borderwidth=1)
        body.pack(fill="both", expand=True)
        all_var = tk.BooleanVar(popup, value=len(self.selected) == len(self.values))
        search = tk.StringVar(popup)
        checks = {}

        def toggle_all():
            self.selected = set(self.values) if all_var.get() else set()
            for value, var in checks.items():
                var.set(value in self.selected)
            self.update_caption()

        ttk.Checkbutton(body, text="全选 / 取消全选", variable=all_var,
                        command=toggle_all).pack(anchor="w")
        entry = ttk.Entry(body, textvariable=search)
        entry.pack(fill="x", pady=6)
        area = ttk.Frame(body)
        area.pack(fill="both", expand=True)
        area.columnconfigure(0,weight=1);area.rowconfigure(0,weight=1)
        from ui_design_system import LIGHT
        owner=self.winfo_toplevel()
        manager=getattr(owner,'theme_manager',None) or getattr(owner.winfo_toplevel().master,'theme_manager',None)
        canvas = tk.Canvas(area, highlightthickness=0, width=300, height=240,bg=(manager.tokens if manager else LIGHT)['GLASS_BG'])
        scroll = ttk.Scrollbar(area, orient="vertical", command=canvas.yview)
        horizontal = ttk.Scrollbar(area,orient='horizontal',command=canvas.xview)
        canvas.configure(yscrollcommand=scroll.set,xscrollcommand=horizontal.set)
        scroll.grid(row=0,column=1,sticky='ns');horizontal.grid(row=1,column=0,sticky='ew')
        canvas.grid(row=0,column=0,sticky='nsew')
        options = ttk.Frame(canvas)
        window = canvas.create_window(0, 0, anchor="nw", window=options)
        def resize_options(_event=None):
            canvas.itemconfigure(window,width=max(canvas.winfo_width(),options.winfo_reqwidth()))
            canvas.configure(scrollregion=canvas.bbox('all'))
        options.bind('<Configure>',resize_options)
        canvas.bind('<Configure>',resize_options)
        popup.options_canvas=canvas;popup.options_frame=options;popup.xbar=horizontal

        def render(*_):
            for child in options.winfo_children():
                child.destroy()
            checks.clear()
            for value in self.values:
                label=str(self.display_labels.get(value,value))
                if search.get().casefold() not in (str(value)+' '+label).casefold():
                    continue
                var = tk.BooleanVar(popup, value=value in self.selected)
                checks[value] = var

                def toggle(v=value, variable=var):
                    if variable.get():
                        self.selected.add(v)
                    else:
                        self.selected.discard(v)
                    all_var.set(len(self.selected) == len(self.values))
                    self.update_caption()

                ttk.Checkbutton(options, text=label, variable=var, command=toggle).pack(anchor="w", fill="x")
            canvas.yview_moveto(0)

        search.trace_add("write", render)
        render()
        from ui_design_system import command_button
        command_button(body,"完成",lambda:self.close_popup(True),primary=True).pack(side='bottom',anchor="e", pady=(6, 0),before=area)
        popup.update_idletasks()
        left,top,right,bottom=popup_workarea(self)
        width = min(max(1,right-left),max(popup.winfo_reqwidth(),self.winfo_width()))
        height = min(max(1,bottom-top),popup.winfo_reqheight())
        x = max(left,min(self.winfo_rootx(),right-width))
        y = self.winfo_rooty() + self.winfo_height()
        if y + height > bottom:y=self.winfo_rooty()-height
        y=max(top,min(y,bottom-height))
        popup.geometry(f"{width}x{height}{x:+d}{y:+d}")
        popup.deiconify()
        popup.grab_set()
        entry.focus_set()
        popup.bind("<Escape>", lambda e: self.close_popup(True))
        popup.bind("<ButtonPress-1>", lambda e: self.close_popup()
                   if not (popup.winfo_rootx() <= e.x_root < popup.winfo_rootx()+popup.winfo_width()
                           and popup.winfo_rooty() <= e.y_root < popup.winfo_rooty()+popup.winfo_height()) else None)
        def wheel(event):
            from ui_design_system import wheel_units
            scroll_view=canvas.xview_scroll if event.state&1 else canvas.yview_scroll
            scroll_view(-wheel_units(event),'units')
            return 'break'
        popup.bind('<MouseWheel>',wheel)

    def destroy(self):
        self.close_popup()
        super().destroy()
