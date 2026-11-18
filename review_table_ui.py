"""Editable projections of a shared candidate draft, with explicit apply."""
import tkinter as tk
import sqlite3
from tkinter import ttk,messagebox
from measurement_units import length_text,SYMBOLS
from ui_design_system import command_button,flow_layout,foreground_for
from review_candidates import CandidateDraft,commit


class CandidatePanel:
    def __init__(self,review,parent,group=False):
        self.review=review;self.app=review.app;self.group=group
        self.frame=ttk.Frame(parent);self.frame.columnconfigure(0,weight=1);self.frame.rowconfigure(1,weight=1)
        bar=ttk.Frame(self.frame);bar.grid(row=0,column=0,columnspan=2,sticky='ew')
        actions=[('新增',self.add),('删除',self.delete),('上移',lambda:self.move(-1)),('下移',lambda:self.move(1)),('重新测量',self.remeasure),
                 ('编辑',self.edit),('锁定',lambda:self.lock(True)),('解锁',lambda:self.lock(False)),('确认推荐值',self.confirm),
                 ('按层序排列',self.sort),('恢复已删除候选',self.restore_deleted),('恢复本轮草稿',self.discard),
                 ('应用表格修改',lambda:apply_preview(review))]
        if group:actions.insert(9,('恢复照片顺序',self.reset_order))
        buttons=[command_button(bar,label,action,primary=label=='应用表格修改') for label,action in actions]
        def layout(_event=None):flow_layout(bar,buttons)
        bar.bind('<Configure>',layout);layout()
        columns=('name','status','value','geometry','unit','category','source','method','lock','remark')
        self.tree=ttk.Treeview(self.frame,columns=columns,show='headings',height=7,selectmode='browse')
        for key,label,width in zip(columns,('层名','采用状态','主测量','几何值','源单位','材料','来源','取值依据','锁定','备注'),(140,110,110,110,70,90,240,110,80,260)):
            self.tree.heading(key,text=label);self.tree.column(key,width=width,stretch=False)
        self.tree.grid(row=1,column=0,sticky='nsew')
        self.selection_style=f'Candidate{id(self)}.Treeview'
        self.tree.configure(style=self.selection_style)
        self.outline=[tk.Frame(self.tree,borderwidth=0,takefocus=False) for _ in range(4)]
        self.tree.bind('<Configure>',self.draw_selection,add='+')
        sy=ttk.Scrollbar(self.frame,command=self.tree.yview);sy.grid(row=1,column=1,sticky='ns')
        sx=ttk.Scrollbar(self.frame,orient='horizontal',command=self.tree.xview);sx.grid(row=2,column=0,sticky='ew')
        def scrolled(bar,*args):bar.set(*args);self.draw_selection()
        self.tree.configure(yscrollcommand=lambda *a:scrolled(sy,*a),xscrollcommand=lambda *a:scrolled(sx,*a))
        self.note=tk.StringVar();ttk.Label(self.frame,textvariable=self.note,wraplength=650).grid(row=3,column=0,columnspan=2,sticky='ew')
        self.tree.bind('<<TreeviewSelect>>',self.select);self.tree.bind('<Double-1>',lambda e:self.edit())
        self.tree.bind('<F2>',lambda e:self.edit())
        self.tree.bind('<Alt-Up>',lambda e:self.move(-1));self.tree.bind('<Alt-Down>',lambda e:self.move(1))
        self.tree.bind('<Control-Return>',lambda e:apply_preview(review))
        self.tree.bind('<Button-3>',self.context)
        self.frame.bind('<Destroy>',lambda e:self.detach() if e.widget==self.frame else None)
        review.candidate_draft.listeners.append(self.refresh);self.refresh()

    @property
    def model(self):return self.review.candidate_draft
    def image_id(self):return None if self.group else self.review.image['image_id'] if hasattr(self.review,'image') else self.review.table['result']['images'][0]['image_id']
    def selected(self):return next(iter(self.tree.selection()),None)

    def detach(self):
        if self.refresh in self.model.listeners:self.model.listeners.remove(self.refresh)

    def refresh(self):
        if not self.frame.winfo_exists():return
        selected=self.selected();self.tree.delete(*self.tree.get_children());chosen,_=self.model.winners()
        from review_candidates import layer_key
        import measurement_ui as views
        self.tree.tag_configure('locked',background=views.G.LOCK_BG,foreground=foreground_for(views.G.LOCK_BG,views.G.TEXT))
        self.tree.tag_configure('missing',foreground=views.G.DANGER)
        unit=getattr(self.app,'length_unit','um')
        for cid in self.model.ids(self.image_id()):
            row=self.model.row(cid);used=chosen.get(layer_key(row));locked=any(self.model.state['records'][cid].get('locks',{}).values())
            valid=self.model.valid(cid)
            status='采用' if used==cid else '备用' if valid else '无有效值'
            if row.get('association_issue'):status='关联待确认'
            shown=length_text(row.get('values',{}).get('measured',{}).get('value'),row.get('unit'),unit)
            decision=row.get('decision',{})
            if not shown and decision.get('recommended_value') is not None:
                shown=length_text(decision['recommended_value'],decision.get('unit'),unit)+'（仅候选）'
            if row.get('replacement_applied'):status+='（异常替代）';shown+='（非实测）'
            self.tree.insert('','end',iid=cid,tags=('locked',) if locked else ('missing',) if not valid or row.get('replacement_applied') else (),values=(
                row.get('layer',''),status,shown,
                length_text(row.get('geometry_um'),'um',unit),row.get('unit',''),row.get('category',''),row.get('sheet') or '组级人工补录',
                row.get('method',''),'已锁定' if locked else '',row.get('association_issue') or row.get('remark','')))
        if selected in self.tree.get_children():self.tree.selection_set(selected)
        self.draw_selection()
        self.note.set(('草稿未应用；' if self.model.dirty else '已保存；')+f'长度显示：{SYMBOLS[unit]}。'+('采用全组手工顺序，照片内移动不覆盖它。' if self.model.state.get('group_manual') else '采用照片序号及照片内顺序。'))
        overview=getattr(self,'overview',None)
        if overview:overview.schedule()

    def draw_selection(self,_event=None):
        import measurement_ui as views
        if not self.tree.winfo_exists():return
        g=views.G;cid=self.selected();tags=self.tree.item(cid,'tags') if cid else ()
        bg=g.LOCK_BG if 'locked' in tags else g.GLASS_BG
        fg=foreground_for(bg,g.TEXT) if 'locked' in tags else g.DANGER if 'missing' in tags else g.TEXT
        colors=(g.GLASS_BG,g.TEXT,bg,fg)
        if colors!=getattr(self,'_selection_colors',None):
            style=ttk.Style(self.tree)
            style.configure(self.selection_style,background=g.GLASS_BG,fieldbackground=g.GLASS_BG,foreground=g.TEXT)
            style.map(self.selection_style,background=[('selected',bg)],foreground=[('selected',fg)])
            self._selection_colors=colors
        box=self.tree.bbox(cid) if cid else ()
        if not box:
            for edge in self.outline:edge.place_forget()
            return
        x,y,w,h=box;x=max(0,x);w=max(1,min(w,self.tree.winfo_width()-x))
        bounds=((x,y,w,2),(x,y+h-2,w,2),(x,y,2,h),(x+w-2,y,2,h))
        for edge,(left,top,width,height) in zip(self.outline,bounds):
            edge.configure(background=g.SELECT_OUTLINE);edge.place(x=left,y=top,width=width,height=height);edge.lift()

    def act(self,action):
        cid=self.selected()
        if not cid:return
        try:action(cid)
        except ValueError as exc:messagebox.showwarning('候选编辑',str(exc),parent=self.review.win)

    def add(self):
        cid=self.model.add(self.image_id());self.tree.selection_set(cid);self.tree.see(cid);self.edit()
    def delete(self):self.act(self.model.delete)
    def move(self,step):self.act(lambda cid:self.model.move(cid,step,self.image_id()))
    def lock(self,value):self.act(lambda cid:self.model.lock(cid,value))
    def sort(self):self.model.sort(self.image_id())
    def reset_order(self):self.model.reset_order()
    def restore_deleted(self):self.model.restore_deleted()
    def discard(self):
        if messagebox.askyesno('恢复草稿','放弃当前组全部未应用的表格修改？',parent=self.review.win):self.model.discard()

    def edit(self):
        cid=self.selected()
        if not cid:return
        row=self.model.row(cid);win=tk.Toplevel(self.review.win);win.title('编辑候选（保存为草稿）');win.transient(self.review.win)
        fields=('layer','category','measured','geometry_um','unit','remark')
        labels=('层名／全局层号','材料类别','主测量（当前显示单位）','几何尺寸（当前显示单位）','源单位','备注')
        vars={};unit=getattr(self.app,'length_unit','um')
        for n,(field,label) in enumerate(zip(fields,labels)):
            value=row.get(field,'')
            if field=='measured':value=length_text(row.get('values',{}).get('measured',{}).get('value'),row.get('unit'),unit)
            if field=='geometry_um':value=length_text(value,'um',unit)
            vars[field]=tk.StringVar(value='' if value is None else str(value));ttk.Label(win,text=label).grid(row=n,column=0,sticky='w',padx=10,pady=5)
            ttk.Entry(win,textvariable=vars[field],width=44).grid(row=n,column=1,padx=10,pady=5)
        initial={field:v.get() for field,v in vars.items()}
        def save():
            snapshot=copy_state(self.model)
            try:
                for field,var in vars.items():
                    if var.get()!=initial[field]:self.model.edit(cid,field,var.get(),unit)
            except ValueError as exc:
                self.model.state=snapshot;self.model.changed();messagebox.showwarning('编辑无效',str(exc),parent=win);return
            win.destroy()
        command_button(win,'保存草稿',save,primary=True).grid(row=len(fields),column=1,pady=10,sticky='e')
        win.bind('<Escape>',lambda e:win.destroy());self.app.theme_manager.decorate(win)
        next(child for child in win.winfo_children() if isinstance(child,ttk.Entry)).focus_set()

    def confirm(self):
        def accept(cid):
            row=self.model.row(cid);decision=row.get('decision',{})
            if decision.get('status')!='candidate' or decision.get('unit')!='um' or decision.get('recommended_value') is None:raise ValueError('没有可确认的物理尺寸推荐值')
            self.model.edit(cid,'measured',decision['recommended_value'],'um')
        self.act(accept)

    def select(self,_event=None):
        self.draw_selection()
        cid=self.selected()
        if not cid:return
        row=self.model.row(cid);im=self.model.state['records'][cid].get('image_id');item=self.model.state['records'][cid].get('image_item_id')
        if self.group:
            view=getattr(self,'overview',None)
            if view:
                view.candidate_target=row
                view.open_button.configure(state='normal' if row.get('observations') else 'disabled')
                view.clicked_observation=(im,item) if item else None;view.schedule()
        else:
            self.review.active_candidate=cid
            for index,raw in enumerate(self.review.image['items']):
                if raw['item_id']==item:self.review.tree.selection_set(str(index));self.review.select_measurement();break
            self.review.paint()
            custom=row.get('custom_measurement')
            if custom:
                self.review.plots.select(custom.get('evidence'),custom.get('scale'))
                if not custom.get('evidence'):self.review.plots.summary.set(row.get('method','用户自测')+'；'+str(row['values']['measured'].get('value'))+' '+str(row.get('unit','')))

    def remeasure(self):
        cid=self.selected()
        if cid:self.review.remeasure_candidate_row(cid)

    def context(self,event):
        cid=self.tree.identify_row(event.y)
        if cid:self.tree.selection_set(cid)
        menu=tk.Menu(self.tree,tearoff=False)
        actions=[('编辑',self.edit),('新增',self.add),('删除',self.delete),('上移',lambda:self.move(-1)),('下移',lambda:self.move(1)),('锁定',lambda:self.lock(True)),('解锁',lambda:self.lock(False))] if cid else [('新增候选',self.add)]
        edit=tk.Menu(menu,tearoff=False);edit.add_command(label='编辑表格内容',command=self.edit);edit.add_command(label='重新测量',command=self.remeasure)
        for label,action in actions:
            if label=='编辑':menu.add_cascade(label='编辑',menu=edit)
            else:menu.add_command(label=label,command=action)
        self.app.theme_manager.decorate(menu)
        try:menu.tk_popup(event.x_root,event.y_root)
        finally:menu.grab_release()


def copy_state(model):
    import copy
    return copy.deepcopy(model.state)


def apply_preview(review,on_saved=None):
    model=review.candidate_draft
    if not model.dirty and model.state==model.table.get('review_editor'):
        if on_saved:on_saved()
        return
    win=tk.Toplevel(review.win);win.title('预览并应用表格修改');win.transient(review.win);win.geometry('760x420')
    text=tk.Text(win,wrap='word');text.pack(fill='both',expand=True);text.insert('1.0','\n'.join(model.preview()));text.configure(state='disabled')
    def save():
        try:table=commit(review.app.store,model)
        except (ValueError,OSError,sqlite3.Error) as exc:messagebox.showerror('未应用',str(exc),parent=win);return
        review.table=table;review.app.overrides=review.app.store.get_state('overrides',{})
        for parent in review.app.rows:
            if parent['row_id']==review.rid:
                key='image_stack_tables' if review.kind=='image_stack' else 'image_via_tables'
                parent[key]=[table if t['table_id']==table['table_id'] else t for t in parent.get(key,[])]
        review.app._apply_filters();review.load(unit_only=True);win.destroy()
        if on_saved:on_saved()
    command_button(win,'确认应用',save,primary=True).pack(side='right',padx=10,pady=10)
    command_button(win,'返回编辑',win.destroy).pack(side='right',padx=10,pady=10)
    win.bind('<Escape>',lambda e:win.destroy());review.app.theme_manager.decorate(win)
