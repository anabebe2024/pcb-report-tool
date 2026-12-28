"""Shared desktop design tokens, accessible themes and reusable controls.

Windows adaptation of content-first Apple design principles; no live glass effects.
"""
import copy
from functools import lru_cache
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw, ImageTk


SPACE_XS=4
SPACE_SM=8
SPACE_MD=12
SPACE_LG=16
SPACE_XL=24
SPACING=(SPACE_XS,SPACE_SM,SPACE_MD,SPACE_LG,SPACE_XL)
# Preserve historical off-grid distances without changing layout.
SPACE_LEGACY_2=2
SPACE_LEGACY_3=3
SPACE_LEGACY_5=5
SPACE_LEGACY_6=6
SPACE_LEGACY_10=10
SPACE_LEGACY_14=14
SPACE_LEGACY_18=18
SPACE_LEGACY_20=20
RADIUS=8
BODY_FONT=('Microsoft YaHei UI',-13)
TABLE_FONT=('Microsoft YaHei UI',-12)
SECTION_FONT=('Microsoft YaHei UI',-14,'bold')
TITLE_FONT=('Microsoft YaHei UI',-18,'bold')
DEFAULT_UI={'version':1,'theme':'system','reduce_motion':False,'high_contrast':False}
ICON_GLYPHS={'previous':'\u2190','next':'\u2192','zoom_in':'+','zoom_out':'\u2212'}
DATA_LIGHT={'stack':'#E8F5F2','hole':'#E8F1FE','mask':'#F1EBFA','image_stack':'#EAF4EA','image_via':'#F4EDF2'}
DATA_DARK={'stack':'#213B35','hole':'#233447','mask':'#352C46','image_stack':'#2C3B2C','image_via':'#402E3B'}
LIGHT={'APP_BG':'#F4F5F7','GLASS_BG':'#FFFFFF','ELEVATED_BG':'#FBFCFD',
       'TEXT':'#202124','MUTED_TEXT':'#59616C','GRID':'#D9DDE3','GRID_LIGHT':'#E8EBEF',
       'SELECT_OUTLINE':'#1769D2','SELECT_BG':'#D8E9FF','FILTER_BG':'#E2EEFD',
       'LOCK_BG':'#FDE7C6','NORMAL_BG':'#DFF5E7','ANOMALY_BG':'#FFD8D8',
       'PARENT_BG':'#F3F5F7','SOURCE_BG':'#F8F9FB','HEADER_BG':'#EAEFF4','STACK_BG':DATA_LIGHT['stack'],
       'BAR_BG':'#A8CEF9','BAR_SELECTED':'#5A9DDC','CURVE':'#B64819',
       'CONTROL_BORDER':'#78828F','HOVER_BG':'#EAF0F7','PRESSED_BG':'#D9E6F5','DANGER':'#B42318'}
DARK={'APP_BG':'#18191B','GLASS_BG':'#222326','ELEVATED_BG':'#2C2D30',
      'TEXT':'#F2F3F5','MUTED_TEXT':'#B8BEC7','GRID':'#484B52','GRID_LIGHT':'#36383D',
      'SELECT_OUTLINE':'#8AB8FF','SELECT_BG':'#344A68','FILTER_BG':'#304864',
      'LOCK_BG':'#FDE7C6','NORMAL_BG':'#234335','ANOMALY_BG':'#573036',
      'PARENT_BG':'#292E30','SOURCE_BG':'#252629','HEADER_BG':'#303236','STACK_BG':DATA_DARK['stack'],
      'BAR_BG':'#6294C5','BAR_SELECTED':'#B0D3F6','CURVE':'#FFAD76',
      'CONTROL_BORDER':'#929AA6','HOVER_BG':'#373B42','PRESSED_BG':'#424C5C','DANGER':'#FFB4AB'}


def wheel_units(event):
    delta=getattr(event,'delta',0)
    if not delta:return 1 if getattr(event,'num',None)==4 else -1 if getattr(event,'num',None)==5 else 0
    return (1 if delta>0 else -1)*max(1,int(abs(delta)/120))


def clamp_window(window,width=1400,height=860,minimum=(640,420)):
    left=top=0;right=window.winfo_screenwidth();bottom=window.winfo_screenheight()
    try:
        import ctypes
        from ctypes import wintypes
        class MonitorInfo(ctypes.Structure):
            _fields_=[('size',wintypes.DWORD),('monitor',wintypes.RECT),('work',wintypes.RECT),('flags',wintypes.DWORD)]
        user=ctypes.windll.user32
        user.MonitorFromWindow.argtypes=[wintypes.HWND,wintypes.DWORD];user.MonitorFromWindow.restype=wintypes.HANDLE
        user.GetMonitorInfoW.argtypes=[wintypes.HANDLE,ctypes.c_void_p];user.GetMonitorInfoW.restype=wintypes.BOOL
        info=MonitorInfo();info.size=ctypes.sizeof(info)
        if user.GetMonitorInfoW(user.MonitorFromWindow(window.winfo_id(),2),ctypes.byref(info)):
            left,top,right,bottom=info.work.left,info.work.top,info.work.right,info.work.bottom
    except (AttributeError,OSError):pass
    available_w=max(240,right-left-32);available_h=max(200,bottom-top-64)
    w=min(width,available_w);h=min(height,available_h)
    window.minsize(min(minimum[0],w),min(minimum[1],h))
    window.geometry(f'{w}x{h}+{left+16}+{top+16}')
    return w,h


def flow_layout(container,widgets,gap=8):
    available=max(200,container.winfo_width());x=y=row_height=0;layout=[]
    for widget in widgets:
        width=widget.winfo_reqwidth();height=widget.winfo_reqheight()
        if x and x+width>available:y+=row_height+gap;x=row_height=0
        layout.append((widget,x,y,width,height));x+=width+gap;row_height=max(row_height,height)
    signature=tuple((str(w),x,y,width,height) for w,x,y,width,height in layout)
    if getattr(container,'_flow_signature',None)==signature:return
    container._flow_signature=signature
    # Grid columns share widths between wrapped rows; absolute flow avoids that coupling.
    for widget,x,y,width,height in layout:
        if widget.winfo_manager()=='grid':widget.grid_forget()
        elif widget.winfo_manager()=='pack':widget.pack_forget()
        widget.place(x=x,y=y+4,width=width,height=height)
    container.configure(height=y+row_height+8)


class ScrollableFrame(ttk.Frame):
    """Scrollable controls without stealing input from native child scrollers."""
    def __init__(self,parent,fit_width=True,height=None,**kwargs):
        super().__init__(parent,**kwargs);self.fit_width=fit_width
        self.columnconfigure(0,weight=1);self.rowconfigure(0,weight=1)
        self.canvas=tk.Canvas(self,highlightthickness=0,**({'height':height} if height else {}))
        self.viewport=self.canvas
        self.canvas.grid(row=0,column=0,sticky='nsew')
        self.xbar=ttk.Scrollbar(self,orient='horizontal',command=self.canvas.xview)
        self.ybar=ttk.Scrollbar(self,orient='vertical',command=self.canvas.yview)
        self.xbar.grid(row=1,column=0,sticky='ew');self.ybar.grid(row=0,column=1,sticky='ns')
        self.canvas.configure(xscrollcommand=self.xbar.set,yscrollcommand=self.ybar.set)
        self.body=ttk.Frame(self.canvas);self.content=self.canvas.create_window(0,0,anchor='nw',window=self.body)
        self.body.bind('<Configure>',self._sync_geometry);self.canvas.bind('<Configure>',self._sync_geometry)
        self._top=self.winfo_toplevel();self._wheel_id=self._top.bind('<MouseWheel>',self._wheel,add='+')
        self.bind('<Destroy>',self._dispose,add='+')
    def _sync_geometry(self,_event=None):
        if self.fit_width:self.viewport.itemconfigure(self.content,width=self.viewport.winfo_width())
        self.viewport.configure(scrollregion=(0,0,max(self.body.winfo_reqwidth(),self.viewport.winfo_width()),self.body.winfo_reqheight()))
    def _wheel(self,event):
        current=event.widget
        if isinstance(current,(tk.Text,tk.Listbox,ttk.Treeview)):return
        while current and not isinstance(current,ScrollableFrame):current=getattr(current,'master',None)
        if current!=self or event.state&4:return
        steps=wheel_units(event)
        if event.state&1:self.viewport.xview_scroll(-steps*3,'units')
        else:self.viewport.yview_scroll(-steps*3,'units')
        return 'break'
    def _dispose(self,event):
        if event.widget==self and self._wheel_id:
            try:self._top.unbind('<MouseWheel>',self._wheel_id)
            except tk.TclError:pass
            self._wheel_id=None


@lru_cache(maxsize=512)
def luminance(color):
    values=[int(color[i:i+2],16)/255 for i in (1,3,5)]
    values=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in values]
    return sum(a*b for a,b in zip(values,(.2126,.7152,.0722)))


@lru_cache(maxsize=1024)
def contrast(a,b):
    x,y=sorted((luminance(a),luminance(b)))
    return (y+.05)/(x+.05)


@lru_cache(maxsize=512)
def foreground_for(background, preferred=None):
    if preferred and contrast(background,preferred)>=4.5:return preferred
    return max(('#000000','#FFFFFF'),key=lambda c:contrast(background,c))


def palette(mode='light',high_contrast=False):
    result=dict(DARK if mode=='dark' else LIGHT)
    if high_contrast:
        result.update(GRID=result['CONTROL_BORDER'],GRID_LIGHT=result['CONTROL_BORDER'],MUTED_TEXT=result['TEXT'])
    return result


def system_theme():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
            return 'light' if winreg.QueryValueEx(key,'AppsUseLightTheme')[0] else 'dark'
    except (ImportError,OSError):return 'light'


def normalize_ui(settings):
    value={**DEFAULT_UI,**settings} if isinstance(settings,dict) else dict(DEFAULT_UI)
    if value['theme'] not in ('light','dark','system'):value['theme']='system'
    for key in ('reduce_motion','high_contrast'):value[key]=bool(value[key])
    return value


def merge_view_settings(existing,**changes):
    value=copy.deepcopy(existing) if isinstance(existing,dict) else {}
    value.update(copy.deepcopy(changes))
    return value


class Tooltip:
    def __init__(self,widget,text):
        self.widget=widget;self.text=text;self.job=None;self.popup=None
        widget.bind('<Enter>',self.schedule,add='+')
        for event in ('<Leave>','<ButtonPress>','<Destroy>'):widget.bind(event,self.close,add='+')
    def schedule(self,_event=None):self.job=self.widget.after(500,self.show)
    def show(self):
        self.job=None
        if not self.widget.winfo_exists():return
        self.popup=tk.Toplevel(self.widget);self.popup.overrideredirect(True)
        self.popup.geometry(f'+{self.widget.winfo_rootx()}+{self.widget.winfo_rooty()+self.widget.winfo_height()+4}')
        ttk.Label(self.popup,text=self.text,padding=SPACE_SM,wraplength=320,style='Surface.TLabel').pack()
    def close(self,_event=None):
        if self.job:
            try:self.widget.after_cancel(self.job)
            except tk.TclError:pass
            self.job=None
        if self.popup:
            try:self.popup.destroy()
            except tk.TclError:pass
            self.popup=None


def command_button(parent,text,command,*,primary=False,danger=False,tooltip=None,**kwargs):
    style='Primary.TButton' if primary else 'Danger.TButton' if danger else 'TButton'
    kwargs.setdefault('width',0)
    widget=ttk.Button(parent,text=text,command=command,style=style,**kwargs)
    if tooltip:widget.tooltip=Tooltip(widget,tooltip)
    return widget


def icon_button(parent,icon,command,tooltip):
    return command_button(parent,ICON_GLYPHS[icon],command,tooltip=tooltip,width=3)


class ThemeManager:
    def __init__(self,app,module):
        self.app=app;self.module=module;self.images=[];self.resolved=None;self._sprite_sets={}
        self.settings=normalize_ui(self.read_view().get('ui',{}))
        self.apply()
        app.bind_all('<FocusIn>',self.focus_changed,add='+')
        app.bind_all('<Map>',self.mapped,add='+')

    def read_view(self):
        if getattr(self.app,'store',None):return self.app.store.get_state('view',{})
        path=self.module.dataset_path().parent/'pcb_view_settings.json'
        return self.module.read_json(path) if path.exists() else {}

    def save(self,**changes):
        value=merge_view_settings(self.read_view(),**changes)
        self.module.write_json(self.module.dataset_path().parent/'pcb_view_settings.json',value)

    def set_preferences(self,**changes):
        self.settings=normalize_ui({**self.settings,**changes})
        self.save(ui=self.settings);self.apply()

    def focus_changed(self,event=None):
        if self.settings['theme']=='system' and system_theme()!=self.resolved:self.apply()

    def mapped(self,event):
        if isinstance(event.widget,tk.Toplevel):
            self.app.after_idle(lambda w=event.widget:self.decorate(w) if w.winfo_exists() else None)
            if not event.widget.bind('<Escape>'):
                def dismiss(_event,w=event.widget):
                    command=w.protocol('WM_DELETE_WINDOW')
                    if command:w.tk.eval(command)
                    else:w.destroy()
                    return 'break'
                event.widget.bind('<Escape>',dismiss)

    def data_color(self,kind):
        custom=self.app.colors.get(kind,DATA_LIGHT[kind])
        return DATA_DARK[kind] if self.resolved=='dark' and custom.upper()==DATA_LIGHT[kind].upper() else custom

    def apply(self):
        mode=system_theme() if self.settings['theme']=='system' else self.settings['theme']
        self.resolved=mode;self.tokens=palette(mode,self.settings['high_contrast'])
        for name,value in self.tokens.items():setattr(self.module,name,value)
        self.configure_styles()
        self.decorate(self.app)
        if hasattr(self.app,'visual_rows'):self.app._draw()
        for win in self.app.winfo_children():
            if getattr(win,'redraw_statistics',None):win.redraw_statistics()

    def configure_styles(self):
        p=self.tokens;style=ttk.Style(self.app)
        style.configure('.',font=BODY_FONT,background=p['APP_BG'],foreground=p['TEXT'])
        for key,bg in [('TFrame','APP_BG'),('Glass.TFrame','ELEVATED_BG'),('Surface.TFrame','GLASS_BG')]:
            style.configure(key,background=p[bg])
        style.configure('TLabel',background=p['APP_BG'],foreground=p['TEXT'])
        style.configure('Surface.TLabel',background=p['ELEVATED_BG'],foreground=p['TEXT'])
        style.configure('Muted.TLabel',foreground=p['MUTED_TEXT'])
        style.configure('ToolbarDivider.TFrame',background=p['GRID'])
        style.configure('Title.TLabel',font=TITLE_FONT)
        style.configure('Section.TLabel',font=SECTION_FONT)
        style.configure('TLabelframe',background=p['APP_BG'],bordercolor=p['GRID'])
        style.configure('TLabelframe.Label',background=p['APP_BG'],foreground=p['TEXT'],font=SECTION_FONT)
        # Nine-slice image borders provide rounded controls without a repaint loop.
        for variant,fill,fg in [('','ELEVATED_BG',p['TEXT']),('Primary.','SELECT_OUTLINE',foreground_for(p['SELECT_OUTLINE'])),('Danger.','ELEVATED_BG',p['DANGER'])]:
            sprites=[]
            for state,bg,border in [('normal',p[fill],p['GRID']),('active',p['HOVER_BG'],p['CONTROL_BORDER']),('pressed',p['PRESSED_BG'],p['SELECT_OUTLINE']),('focus',p[fill],p['SELECT_OUTLINE']),('disabled',p['APP_BG'],p['GRID'])]:
                sprite=Image.new('RGBA',(32,32));draw=ImageDraw.Draw(sprite)
                draw.rounded_rectangle((0,0,31,31),radius=RADIUS,fill=bg,outline=border,width=2 if state=='focus' else 1)
                if variant in self._sprite_sets:
                    photo=self._sprite_sets[variant][len(sprites)];photo.paste(sprite)
                else:
                    photo=ImageTk.PhotoImage(sprite,master=self.app);self.images.append(photo)
                sprites.append(photo)
            element=f'{variant}DesignRounded.border'
            if variant not in self._sprite_sets:
                style.element_create(element,'image',sprites[0],('disabled',sprites[4]),('pressed',sprites[2]),('active',sprites[1]),('focus',sprites[3]),border=8,sticky='nsew')
                self._sprite_sets[variant]=sprites
            name=variant+'TButton'
            style.layout(name,[(element,{'sticky':'nsew','children':[('Button.padding',{'sticky':'nsew','children':[('Button.label',{'sticky':'nsew'})]})]})])
            style.configure(name,padding=(SPACE_MD,0),foreground=fg,background=p['APP_BG'],anchor='center')
            style.map(name,foreground=[('disabled',p['MUTED_TEXT']),('pressed',p['TEXT']),('active',p['TEXT']),('!disabled',fg)])
        style.layout('TMenubutton',[('DesignRounded.border',{'sticky':'nsew','children':[('Menubutton.padding',{'sticky':'nsew','children':[('Menubutton.indicator',{'side':'right','sticky':'ns'}),('Menubutton.label',{'side':'left','sticky':'nsew'})]})]})])
        style.configure('TMenubutton',padding=(SPACE_SM,0),width=0,background=p['APP_BG'],foreground=p['TEXT'],arrowcolor=p['TEXT'],bordercolor=p['GRID'])
        style.map('TMenubutton',background=[('active',p['HOVER_BG'])],foreground=[('disabled',p['MUTED_TEXT']),('!disabled',p['TEXT'])])
        for name in ('TEntry','TCombobox','TSpinbox'):
            style.configure(name,fieldbackground=p['GLASS_BG'],background=p['ELEVATED_BG'],foreground=p['TEXT'],insertcolor=p['TEXT'],bordercolor=p['CONTROL_BORDER'],lightcolor=p['CONTROL_BORDER'],darkcolor=p['CONTROL_BORDER'],padding=SPACE_LEGACY_5)
            style.map(name,fieldbackground=[('disabled',p['APP_BG']),('readonly',p['GLASS_BG'])],foreground=[('disabled',p['MUTED_TEXT']),('!disabled',p['TEXT'])],bordercolor=[('invalid',p['DANGER']),('focus',p['SELECT_OUTLINE'])])
        for name in ('TCheckbutton','TRadiobutton'):
            style.configure(name,background=p['APP_BG'],foreground=p['TEXT'],focuscolor=p['SELECT_OUTLINE'])
            style.map(name,background=[('active',p['HOVER_BG'])],foreground=[('disabled',p['MUTED_TEXT']),('!disabled',p['TEXT'])],indicatorcolor=[('selected',p['SELECT_OUTLINE']),('!selected',p['GLASS_BG'])])
        style.layout('Page.TRadiobutton',[('Radiobutton.padding',{'sticky':'nsew','children':[('Radiobutton.label',{'sticky':'nsew'})]})])
        style.configure('Page.TRadiobutton',padding=(SPACE_MD,SPACE_SM),background=p['APP_BG'],foreground=p['MUTED_TEXT'])
        style.map('Page.TRadiobutton',background=[('selected',p['SELECT_BG']),('active',p['HOVER_BG'])],foreground=[('selected',p['TEXT']),('!selected',p['MUTED_TEXT'])])
        style.configure('Treeview',font=TABLE_FONT,rowheight=28,background=p['GLASS_BG'],fieldbackground=p['GLASS_BG'],foreground=p['TEXT'],bordercolor=p['GRID'])
        style.configure('Treeview.Heading',font=TABLE_FONT,background=p['HEADER_BG'],foreground=p['TEXT'])
        style.map('Treeview',background=[('selected',p['SELECT_BG'])],foreground=[('selected',foreground_for(p['SELECT_BG'],p['TEXT']))])
        style.configure('TNotebook',background=p['APP_BG'],borderwidth=0)
        style.configure('TPanedwindow',background=p['APP_BG'])
        style.configure('Sash',background=p['GRID'])
        style.configure('TNotebook.Tab',padding=(SPACE_MD,7),background=p['APP_BG'],foreground=p['MUTED_TEXT'])
        style.map('TNotebook.Tab',background=[('selected',p['GLASS_BG'])],foreground=[('selected',p['TEXT'])])
        for name in ('Vertical.TScrollbar','Horizontal.TScrollbar'):
            style.configure(name,background=p['ELEVATED_BG'],troughcolor=p['APP_BG'],arrowcolor=p['TEXT'],bordercolor=p['GRID'])
        self.app.option_add('*TCombobox*Listbox.background',p['GLASS_BG'])
        self.app.option_add('*TCombobox*Listbox.foreground',p['TEXT'])
        self.app.option_add('*TCombobox*Listbox.selectBackground',p['SELECT_BG'])

    def decorate(self,widget):
        if getattr(widget,'theme_exempt',False):return
        p=self.tokens
        try:
            if isinstance(widget,(tk.Tk,tk.Toplevel,tk.Frame)) and not isinstance(widget,ttk.Frame):widget.configure(background=p['APP_BG'])
            elif isinstance(widget,tk.Canvas):widget.configure(background=p['HEADER_BG'] if widget is getattr(self.app,'header',None) else p['GLASS_BG'])
            elif isinstance(widget,tk.Text):widget.configure(background=p['GLASS_BG'],foreground=p['TEXT'],insertbackground=p['TEXT'],selectbackground=p['SELECT_BG'])
            elif isinstance(widget,tk.Label) and not getattr(widget,'theme_swatch',False):widget.configure(background=p['APP_BG'],foreground=p['TEXT'])
            elif isinstance(widget,tk.Menu):widget.configure(background=p['ELEVATED_BG'],foreground=p['TEXT'],activebackground=p['SELECT_BG'],activeforeground=foreground_for(p['SELECT_BG'],p['TEXT']))
            elif isinstance(widget,ttk.Label):
                muted=str(widget.cget('textvariable'))==str(getattr(self.app,'status_var','_missing')) or widget.cget('text')==getattr(self.module,'COPYRIGHT_NOTICE','_missing')
                if muted or widget.cget('foreground'):widget.configure(foreground=p['MUTED_TEXT'] if muted else p['TEXT'])
            elif isinstance(widget,ttk.Treeview):
                widget.tag_configure('bin',background=p['SELECT_BG'],foreground=foreground_for(p['SELECT_BG'],p['TEXT']))
                widget.tag_configure('replacement',foreground=p['DANGER'])
            elif isinstance(widget,ttk.Button) and any(word in str(widget.cget('text')) for word in ('永久清理','删除')):
                widget.configure(style='Danger.TButton')
        except tk.TclError:pass
        for child in widget.winfo_children():self.decorate(child)
        refresh=getattr(widget,'refresh_design_theme',None)
        if callable(refresh):refresh()

    def destroy(self):
        self.images.clear();self._sprite_sets.clear()
