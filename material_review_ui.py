"""Material policy editor and virtualized group contact sheet."""
import math
import copy
import tkinter as tk
from tkinter import ttk,messagebox,simpledialog
import measurement_ui as views
from ui_design_system import command_button,clamp_window,TABLE_FONT,ScrollableFrame,wheel_units,flow_layout
from image_materials import mask_rule,layer_name,MATERIALS
from measurement_units import convert,display_um,SYMBOLS
from image_preview_cache import ImagePreviewCache
from slice_library import image_path


def overview_positions(images,zoom=1.,guides=None):
    """Separate columns share a physical vertical reference; no elastic warping."""
    guides=guides or {};base=320/max((im['width'] for im in images),default=1)*zoom
    raw=[];component_ends={};x=8
    for image in images:
        transform=image.get('to_first_image') or image.get('to_component_image')
        component=image.get('registration_component',0)
        factor=math.hypot(transform[0][0],transform[1][0]) if transform else 1.
        scale=base*factor
        offset=(transform[1][2] if transform else 0)+guides.get(image['file_name'],{}).get('display_offset_y',0)
        if component:
            if component not in component_ends:component_ends[component]=max((y+size[1]+100 for _,y,size,_ in raw),default=0)
            y=component_ends[component]+offset*base
        else:y=offset*base
        size=(max(1,int(image['width']*scale)),max(1,int(image['height']*scale)))
        raw.append((x,y,size,scale));x+=size[0]+24
    shift=8-min((p[1] for p in raw),default=0)
    return [(x,y+shift,size,scale) for x,y,size,scale in raw]


def edit_mask_rule(app):
    win=tk.Toplevel(app);win.title('图片阻焊判定范围');clamp_window(win,620,380,minimum=(420,300))
    body=ScrollableFrame(win);body.pack(fill='both',expand=True)
    unit=getattr(app,'length_unit','um');rule=app._mask_rule()
    ttk.Label(body.body,text='正常范围：下限不包含，上限包含（'+SYMBOLS[unit]+'）',padding=12).pack(anchor='w')
    fields={};initial={}
    for key,title in (('minimum_um','下限'),('maximum_um','上限')):
        row=ttk.Frame(body.body,padding=8);row.pack(fill='x');ttk.Label(row,text=title,width=12).pack(side='left')
        fields[key]=tk.StringVar(value=display_um(rule[key],unit));ttk.Entry(row,textvariable=fields[key]).pack(side='left',fill='x',expand=True)
        initial[key]=(fields[key].get(),rule[key])
    ttk.Label(body.body,text='固定参考：0＜厚度≤50μm；异常替代25μm（非实测）。\n层序通过后，无可信测量或超限均替代；几何原值保留，人工及锁定值不覆盖。',padding=12,wraplength=420).pack(fill='x')
    def restore():
        fields['minimum_um'].set('0');fields['maximum_um'].set(display_um(50,unit))
        initial.update({key:(fields[key].get(),value) for key,value in (('minimum_um',0.),('maximum_um',50.))})
    def save():
        try:new=mask_rule({**rule,**{k:initial[k][1] if v.get().strip()==initial[k][0] else float(convert(v.get(),unit,'um')) for k,v in fields.items()}})
        except (ValueError,TypeError,ArithmeticError) as exc:messagebox.showerror('范围无效',str(exc),parent=win);return
        state=app.store.get_state('view',{});app.store.set_state('view',{**state,'image_mask_rule':new})
        app._reload_data()
        for child in app.winfo_children():
            review=getattr(child,'image_review',None)
            if review:review.load(unit_only=True)
        win.destroy()
    buttons=ttk.Frame(win,padding=12);buttons.pack(fill='x')
    win.mask_rule_fields=fields;win.save_mask_rule=save;win.restore_mask_reference=restore
    command_button(buttons,'恢复参考',restore).pack(side='left')
    command_button(buttons,'保存',save,primary=True).pack(side='right')
    command_button(buttons,'取消',win.destroy).pack(side='right',padx=8)
    win.bind('<Escape>',lambda e:win.destroy())
    return win


class GroupOverview:
    def __init__(self,review):
        self.review=review;self.app=review.app;self.table=review.table;self.images=self.table['result']['images']
        self.win=tk.Toplevel(review.win);self.win.title('全组位置审查 · '+self.table['title']);clamp_window(self.win,1400,850)
        self.win.group_overview=self;self.cache=ImagePreviewCache(self.win);self.job=None;self.selected=None;self.tiles=[];self.photos=[];self.closed=False
        self.zoom=1.;self.draft=copy.deepcopy(review.guides);self.link_start=None;self.clicked_observation=None
        header=ScrollableFrame(self.win,height=64);header.pack(fill='x');bar=header.body
        self.open_button=command_button(bar,'打开所选单图审查',self.open_selected,primary=True)
        self.open_button.pack(side='left');self.open_button.configure(state='disabled')
        buttons=[self.open_button,command_button(bar,'还原视图',self.reset),
            command_button(bar,'−',lambda:self.set_zoom(.8)),command_button(bar,'+',lambda:self.set_zoom(1.25)),
            command_button(bar,'指定金属层号',self.assign_layer),command_button(bar,'关联重复层',self.link_selected),
            command_button(bar,'解除重复关联',lambda:self.link_selected(True)),
            command_button(bar,'排除/恢复候选',self.exclude_selected),command_button(bar,'调整照片纵向位置',self.offset_selected),
            command_button(bar,'应用并重处理本组',self.apply,primary=True)]
        for child in bar.winfo_children():child.pack_forget()
        flow_layout(bar,buttons)
        def layout(_event=None):
            flow_layout(bar,buttons);header.canvas.configure(height=min(112,max(42,bar.winfo_reqheight())))
        bar.bind('<Configure>',layout,add='+')
        panes=ttk.Panedwindow(self.win,orient='horizontal');panes.pack(fill='both',expand=True)
        left=ttk.Frame(panes,width=480);right=ttk.Frame(panes,width=420)
        right.grid_propagate(False);panes.add(left,weight=3);panes.add(right,weight=1)
        left.rowconfigure(0,weight=1);left.columnconfigure(0,weight=1)
        self.canvas=tk.Canvas(left,highlightthickness=0,bg=views.G.SOURCE_BG);self.canvas.grid(row=0,column=0,sticky='nsew')
        sx=ttk.Scrollbar(left,orient='horizontal',command=lambda *a:self.scroll('x',*a));sx.grid(row=1,column=0,sticky='ew')
        sy=ttk.Scrollbar(left,orient='vertical',command=lambda *a:self.scroll('y',*a));sy.grid(row=0,column=1,sticky='ns')
        self.canvas.configure(xscrollcommand=sx.set,yscrollcommand=sy.set)
        self.tree=ttk.Treeview(right,columns=('name','status'),show='headings',selectmode='browse')
        self.tree.heading('name',text='层序 / 材料');self.tree.heading('status',text='观测 / 状态')
        right.columnconfigure(0,weight=1);right.rowconfigure(0,weight=1)
        self.tree.grid(row=0,column=0,sticky='nsew');self.tree.column('name',width=150);self.tree.column('status',width=230)
        ty=ttk.Scrollbar(right,orient='vertical',command=self.tree.yview);ty.grid(row=0,column=1,sticky='ns')
        tx=ttk.Scrollbar(right,orient='horizontal',command=self.tree.xview);tx.grid(row=1,column=0,sticky='ew')
        self.tree.configure(yscrollcommand=ty.set,xscrollcommand=tx.set)
        self.rows={row['item_id']:row for row in self.table['rows']}
        for image in self.images:
            for item in image['items']:
                if not item.get('sequence_excluded'):continue
                iid='excluded:'+image['image_id']+item['item_id']
                self.rows[iid]=dict(item_id=iid,layer='已排除候选 · '+image['file_name'],category='metal',
                    observations=[dict(item,image_id=image['image_id'])],remark='可点击照片后恢复候选')
        count=self.table['result'].get('expected_layers',0)
        names={r.get('layer') for r in self.rows.values()}
        for category,base,numbers in (('metal','Metal-',range(1,count+1)),('dielectric','Dielectric-',range(1,count))):
            for number in numbers:
                name=base+str(number)
                if name not in names:
                    self.rows['missing:'+name]={'item_id':'missing:'+name,'layer':name,'layer_number':number,'category':category,
                        'observations':[],'acquisition_status':'尚无已定位观测','remark':'没有已定位的完整观测，不生成虚构厚度。'}
        def order(row):
            name=row.get('layer','');n=row.get('layer_number')
            if name=='SolderMask-Top':return -1
            if name=='SolderMask-Bottom':return 99999
            return (n or 10000)*2+(row.get('category')=='dielectric')
        for row in sorted(self.rows.values(),key=order):
            from measurement_decision import positive
            decision=row.get('decision',{})
            accepted=decision.get('status')=='accepted' and positive(decision.get('value'))
            status=row.get('method','') if row.get('replacement_applied') or accepted else row.get('acquisition_status') or row.get('method','')
            if row.get('statistics_allowed') is False:status+='；整组层序未通过，暂停统计'
            self.tree.insert('','end',iid=row['item_id'],tags=('replacement',) if row.get('replacement_applied') or row.get('measurement_missing') else (),
                values=(row['layer'],f"{len(row.get('observations',[]))}处 · {status}"))
        self.tree.tag_configure('replacement',foreground=views.G.DANGER)
        self.tree.bind('<<TreeviewSelect>>',self.select_row)
        self.canvas.bind('<Configure>',self.schedule);self.canvas.bind('<MouseWheel>',self.wheel)
        self.canvas.bind('<Button-1>',self.click);self.canvas.bind('<Double-Button-1>',lambda e:self.open_selected())
        from layer_sequence import admission
        self.info=tk.StringVar(value=admission(self.table['result'])['message']);ttk.Label(self.win,textvariable=self.info,padding=8,wraplength=1100).pack(fill='x')
        self.win.protocol('WM_DELETE_WINDOW',self.close);self.win.bind('<Escape>',lambda e:self.close())
        self.win.refresh_design_theme=self.schedule
        if review.candidate_draft:
            from review_table_ui import CandidatePanel
            self.tree.grid_remove();ty.grid_remove();tx.grid_remove()
            self.candidate_panel=CandidatePanel(review,right,group=True);self.candidate_panel.overview=self
            self.candidate_panel.frame.grid(row=0,column=0,columnspan=2,sticky='nsew')
            self.win.refresh_design_theme=lambda:(self.candidate_panel.refresh(),self.schedule())
        self.schedule()

    def scroll(self,axis,*args):
        (self.canvas.xview if axis=='x' else self.canvas.yview)(*args);self.schedule()

    def wheel(self,event):
        if event.state&4:self.set_zoom(1.15 if event.delta>0 else 1/1.15);return 'break'
        self.scroll('x' if event.state&1 else 'y','scroll',-wheel_units(event)*3,'units');return 'break'

    def reset(self):
        self.zoom=1.
        self.canvas.xview_moveto(0);self.canvas.yview_moveto(0);self.schedule()

    def set_zoom(self,factor):
        self.zoom=max(.3,min(3.,self.zoom*factor));self.schedule()

    def observation(self):
        row=getattr(self,'candidate_target',None) or self.rows.get(self.selected,{})
        observations=row.get('observations',[])
        if self.clicked_observation and any((o['image_id'],o['item_id'])==self.clicked_observation for o in observations):
            return next(o for o in observations if (o['image_id'],o['item_id'])==self.clicked_observation)
        return next((o for o in observations if o['image_id']==row.get('image_id')),observations[0] if observations else None)

    def observation_key(self):
        o=self.observation()
        if not o or o.get('category')!='metal':
            messagebox.showinfo('请选择金属层','先点击照片中的实际金属区域，再编辑层号或重复关系。',parent=self.win);return None
        im=next(im for im in self.images if im['image_id']==o['image_id'])
        return im['file_name'],o['item_id']

    def assign_layer(self):
        key=self.observation_key()
        if not key:return
        number=simpledialog.askinteger('指定全局金属层','Metal-几？',parent=self.win,minvalue=1,maxvalue=self.table['result']['expected_layers'])
        if number is None:return
        self.draft.setdefault(key[0],{}).setdefault('layers',{})[key[1]]=number
        self.info.set('草稿：'+key[0]+' → Metal-'+str(number)+'；应用后重新验证顺序。');self.schedule()

    def link_selected(self,separate=False):
        key=self.observation_key()
        if not key:return
        if self.link_start is None:
            self.link_start=key;self.info.set('已记录第一处；点击另一照片的对应金属，再点击相同命令完成草稿。');return
        first=self.link_start;self.link_start=None
        if first==key:return
        if first[0]==key[0]:messagebox.showerror('关联无效','不能关联同张图中的不同金属层。',parent=self.win);return
        self.draft.setdefault('sequence_links',[]).append({'a':list(first),'b':list(key),'separate':separate})
        self.info.set('草稿：已'+('解除' if separate else '增加')+'重复层关联，应用后校验。')

    def exclude_selected(self):
        key=self.observation_key()
        if not key:return
        excluded=self.draft.setdefault(key[0],{}).setdefault('excluded_items',[])
        if key[1] in excluded:excluded.remove(key[1])
        else:excluded.append(key[1])
        self.info.set('候选排除草稿已更新，不删除原图或历史值。');self.schedule()

    def offset_selected(self):
        o=self.observation()
        if not o:return
        im=next(im for im in self.images if im['image_id']==o['image_id'])
        guide=self.draft.setdefault(im['file_name'],{})
        offset=simpledialog.askfloat('照片显示偏移','纵向偏移（原图像素；仅改变展示，不修改层号或厚度）',
            parent=self.win,initialvalue=guide.get('display_offset_y',0))
        if offset is not None and math.isfinite(offset):guide['display_offset_y']=offset;self.schedule()

    def apply(self):
        from layer_sequence import validate_guides
        try:validate_guides(self.images,self.draft,self.table['result']['expected_layers'])
        except ValueError as exc:messagebox.showerror('引导冲突',str(exc),parent=self.win);return
        if not messagebox.askyesno('应用层序修订','应用当前草稿并重新识别此组？人工及锁定数值保留。',parent=self.win):return
        self.review.guides=copy.deepcopy(self.draft);self.close();self.review.reprocess()

    def schedule(self,event=None):
        if self.closed:return
        if self.job:self.win.after_cancel(self.job)
        self.job=self.win.after_idle(self.draw)

    def draw(self):
        self.job=None
        if self.closed:return
        c=self.canvas;g=views.G;c.delete('all');self.photos=[];self.tiles=[]
        placements=overview_positions(self.images,self.zoom,self.draft)
        total_w=max((x+size[0]+16 for x,y,size,scale in placements),default=300)
        total_h=max((y+size[1]+64 for x,y,size,scale in placements),default=300)
        c.configure(scrollregion=(0,0,total_w,total_h))
        top=c.canvasy(0)-100;bottom=top+c.winfo_height()+200
        left=c.canvasx(0)-100;right=left+c.winfo_width()+200
        target=getattr(self,'candidate_target',None) or self.rows.get(self.selected,{});obs={(o['image_id'],o['item_id']) for o in target.get('observations',[])}
        visible={im['image_id'] for im,(x,y,size,scale) in zip(self.images,placements)
                 if not (y>bottom or y+size[1]+64<top or x>right or x+size[0]<left)}
        self.cache.retain_channels(visible)
        if not hasattr(self,'preview_errors'):self.preview_errors={}
        for index,im in enumerate(self.images):
            x,y,size,scale=placements[index];tile_w=size[0]+16
            if y>bottom or y+size[1]+64<top or x>right or x+size[0]<left:continue
            path=image_path(self.app.store,self.table['files'][im['file_name']])
            if path.is_file():
                photo=self.cache.cached_photo(path,size)
                if photo:self.photos.append(photo);c.create_image(x,y+34,image=photo,anchor='nw')
                elif im['image_id'] in self.preview_errors:c.create_text(x,y+60,anchor='nw',text=self.preview_errors[im['image_id']],fill=g.TEXT)
                else:
                    c.create_text(x,y+60,anchor='nw',text='正在加载图片…',fill=g.TEXT)
                    def failed(exc,iid=im['image_id']):self.preview_errors[iid]='图片加载失败：'+str(exc);self.schedule()
                    self.cache.request(path,lambda *args:self.schedule(),size=size,error=failed,channel=im['image_id'])
            else:c.create_text(x,y+60,anchor='nw',text='原图缺失，仍可查看结构化结果',fill=g.TEXT)
            c.create_text(x,y,text=im['file_name'],anchor='nw',width=tile_w-16,font=TABLE_FONT,fill=g.TEXT)
            for item in im['items']:
                if item['category']=='solder_mask' and not item.get('acquisition_eligible',True):continue
                chosen=(im['image_id'],item['item_id']) in obs
                color=g.SELECT_OUTLINE if chosen else g.CURVE if item['category']=='dielectric' else g.MUTED_TEXT if item['category']=='solder_mask' else g.TEXT
                contour=item.get('contour_measurement',{})
                from contour_review import draw_polyline
                # Offset image coordinates without modifying the saved contours.
                for edge in contour.get('raw_boundaries',[]):
                    pts=[[p[0]+x/scale,p[1]+(y+34)/scale] if state=='valid' and p and p[1] is not None and all(v is not None for v in p) else None
                         for p,state in zip(edge,contour.get('validity',[]))]
                    draw_polyline(c,pts,scale,color,2 if chosen else 1,(4,2) if item['category']=='dielectric' else (1,3) if item['category']=='solder_mask' else None)
                preview=dict(item);guide=self.draft.get(im['file_name'],{})
                if item['item_id'] in guide.get('layers',{}):preview['layer_number']=guide['layers'][item['item_id']]
                name=layer_name(preview)+('（已排除草稿）' if item['item_id'] in guide.get('excluded_items',[]) else '')
                model=self.review.candidate_draft
                if model:
                    cid=next((cid for cid,r in model.state['records'].items() if r.get('image_id')==im['image_id'] and r.get('image_item_id')==item['item_id']),None)
                    if cid:name=model.row(cid).get('layer',name)+('（已移出表格）' if model.state['records'][cid].get('deleted') else '')
                cx,cy=item['center'];label=c.create_text(x+cx*scale,y+34+cy*scale,text=name,fill=color,font=TABLE_FONT,anchor='sw')
                back=c.create_rectangle(*c.bbox(label),fill=g.GLASS_BG,outline='');c.tag_lower(back,label)
                if chosen:c.create_rectangle(x,y+34,x+size[0],y+34+size[1],outline=g.SELECT_OUTLINE,width=2)
            component=im.get('registration_component',0)
            if target.get('custom_measurement') and target.get('image_id')==im['image_id']:
                from self_measurement import draw_evidence
                before=set(c.find_all());draw_evidence(c,target,scale,dict(labels=True,lines=True,contours=True))
                for created in set(c.find_all())-before:c.move(created,x,y+34)
            c.create_text(x,y+size[1]+38,text=('配准分区 '+str(component)+'；不跨区关联' if component else '已配准 / 首图参考'),fill=g.MUTED_TEXT,font=TABLE_FONT,anchor='nw')
            self.tiles.append((x,y+34,size,scale,im))

    def select_row(self,event=None):
        sel=self.tree.selection()
        if not sel:return
        self.selected=sel[0];row=self.rows[self.selected]
        observations=row.get('observations',[])
        self.open_button.configure(state='normal' if observations else 'disabled')
        if observations:
            o=observations[0];self.review.app._link_image(self.review.rid,self.review.kind,self.table,o['image_id'],o['item_id'],scroll=False)
        source=row.get('sheet','')
        self.info.set(('首选观测：'+source+'；后拍合格优先，不合格回退；' if source else '')+row.get('remark',''));self.schedule()

    def click(self,event):
        x=self.canvas.canvasx(event.x);y=self.canvas.canvasy(event.y)
        for tx,ty,size,scale,im in self.tiles:
            if not(tx<=x<=tx+size[0] and ty<=y<=ty+size[1]) or not im['items']:continue
            py=(y-ty)/scale
            candidates=[i for i in im['items'] if i['category']!='solder_mask' or i.get('acquisition_eligible',True)]
            if not candidates:continue
            item=min(candidates,key=lambda i:abs(i['center'][1]-py))
            panel=getattr(self,'candidate_panel',None)
            if panel:
                cid=next((cid for cid,r in panel.model.state['records'].items() if r.get('image_id')==im['image_id'] and r.get('image_item_id')==item['item_id']),None)
                if cid in panel.tree.get_children():
                    panel.tree.selection_set(cid);panel.tree.see(cid);panel.select()
                self.clicked_image=im['image_id'];self.clicked_observation=(im['image_id'],item['item_id']);break
            row=next((r for r in self.rows.values() if any(o['image_id']==im['image_id'] and o['item_id']==item['item_id'] for o in r.get('observations',[]))),None)
            if row:self.tree.selection_set(row['item_id']);self.tree.see(row['item_id']);self.select_row()
            self.clicked_image=im['image_id'];self.clicked_observation=(im['image_id'],item['item_id']);break

    def open_selected(self):
        row=getattr(self,'candidate_target',None) or self.rows.get(self.selected)
        if not row:return
        observations=row.get('observations',[])
        if not observations:return
        o=next((o for o in observations if o['image_id']==getattr(self,'clicked_image',None)),observations[0])
        index=next(i for i,im in enumerate(self.images) if im['image_id']==o['image_id'])
        self.review.choice.current(index);self.review.load();self.review.fit()
        item=next((i for i,it in enumerate(self.review.image['items']) if it['item_id']==o['item_id']),None)
        if item is not None:self.review.tree.selection_set(str(item));self.review.select_measurement()
        self.review.win.lift()

    def close(self):
        if self.closed:return
        self.closed=True
        if self.job:self.win.after_cancel(self.job);self.job=None
        self.cache.close();self.win.destroy()
