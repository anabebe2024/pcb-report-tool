"""Image metrology views and non-destructive review using the shared desktop theme."""
from __future__ import annotations
import copy
from slice_text import measurement_value
import json
import math
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
import uuid
from image_preview_cache import ImagePreviewCache
from image_materials import layer_name,effective_mask,mask_rule,mask_display
from measurement_units import length_text,normalize,SYMBOLS,convert,display_um

import measurement_ui as views
from slice_library import IMAGE_KEYS, import_images, image_path, get_table, reprocess, associate_pending
from ui_design_system import command_button, BODY_FONT, TABLE_FONT, ScrollableFrame,clamp_window,flow_layout,wheel_units,foreground_for


class SliceViewsMixin:
    def _review_import_image_group(self,detail):
        if not detail.get('group_id') or not detail.get('report_id'):
            messagebox.showinfo('图片审查','请先选择一条图片组导入明细。',parent=self);return
        table=self._image_table(detail['report_id'],detail['group_id'])
        return SliceReview(self,detail['report_id'],table['kind'],table)

    def _draw(self):
        super()._draw()
        self._draw_image_link()

    def _draw_image_link(self):
        self.canvas.delete('image_link')
        context=getattr(self,'image_link',None)
        if not context:return
        positions=[p for p in self._column_positions() if self._kind(p[0])==context['kind'] and (not p[0].startswith('image_stack@') or self._channel_tables.get(context['rid'],{}).get(p[0].rsplit('.',1)[0].split('@',1)[1],{}).get('table_id')==context['table_id'])]
        if not positions:return
        left=min(p[2] for p in positions);right=max(p[2]+p[3] for p in positions)
        top=self.canvas.canvasy(0);bottom=top+self.canvas.winfo_height()
        for idx in self._linked_visual_indices():
            if self._row_top(idx)>bottom or self._row_top(idx+1)<top:continue
            self.canvas.create_rectangle(left+1,self._row_top(idx)+1,right-1,self._row_top(idx+1)-1,
                outline=views.G.SELECT_OUTLINE,width=2,dash=(5,2),tags='image_link')

    def _linked_visual_indices(self):
        link=getattr(self,'image_link',None)
        if not link:return []
        return [idx for idx,v in enumerate(self.visual_rows) if v['row']['row_id']==link['rid']
            and any(item and item.get('item_id') in link['rows'] for k,item in v.get('children',{}).items() if k.split('@')[0]==link['kind'])]

    def _link_image(self,rid,kind,table,image_id,item_id=None,scroll=True):
        targets=[]
        for row in table.get('rows',[]):
            observations=row.get('observations',[])
            match=any(o.get('image_id')==image_id and (not item_id or o.get('item_id')==item_id) for o in observations)
            if match or row.get('image_id')==image_id and (not item_id or row.get('item_id')==item_id):targets.append(row['item_id'])
        deleted=self.overrides.get('deleted_rows',{}).get(f'{rid}|{kind}',[])
        targets=[iid for iid in targets if iid not in deleted]
        self.image_link={'rid':rid,'kind':kind,'table_id':table['table_id'],'image_id':image_id,'item_id':item_id,'rows':set(targets)}
        indices=self._linked_visual_indices()
        if scroll and indices:
            self.canvas.yview_moveto(self._row_top(min(indices))/max(1,self._row_top(len(self.visual_rows))))
            columns=[p for p in self._column_positions() if self._kind(p[0])==kind]
            if columns:self._xview('moveto',min(p[2] for p in columns)/max(1,self._total_width()))
            self._schedule_draw()
        self._draw_image_link()
        hidden=max(0,len(targets)-len(indices))
        self.image_link_summary=f'图片关联 {len(targets)} 条 · 当前可见 {len(indices)} 条 · 筛选隐藏 {hidden} 条'
        return hidden

    def _clear_image_link(self):
        self.image_link=None
        if self.winfo_exists():self._schedule_draw()

    def _show_linked_image_all(self):
        link=getattr(self,'image_link',None)
        if not link:return
        self.filters.clear();self.search_var.set('')
        if self.active_view not in ('all',link['kind']):self._switch_view(link['kind']);self.filters.clear()
        self._apply_filters()
        table=self._image_table(link['rid'],link['table_id'])
        self._link_image(link['rid'],link['kind'],table,link['image_id'],link.get('item_id'))

    def _open_image_sample(self,sample):
        rid=sample.get('row_id');gid=sample.get('table_id')
        if not rid or not gid:return
        table=self._image_table(rid,gid);kind=table['kind']
        review=SliceReview(self,rid,kind,table,sample.get('image_id'))
        chosen=sample.get('image_item_id') or sample.get('observation_id')
        if chosen:
            index=next((i for i,o in enumerate(review.image['items']) if o['item_id']==chosen),None)
            if index is not None:review.tree.selection_set(str(index));review.win.after_idle(review.select_measurement)
        elif 'm:'+str(sample.get('item_id','')) in review.tree.get_children():
            review.tree.selection_set('m:'+sample['item_id']);review.win.after_idle(review.select_measurement)
        return review

    def _build_columns(self):
        super()._build_columns()
        for kind in IMAGE_KEYS:
            self._all_columns += [(kind+'.'+key,label,width) for key,label,width in (
                ('group','图片组',75),('layer','层号/位置',125),('category','测量类别',125),
                ('measured','主测量值',100),('unit','单位',60),('geometry_um','几何代表尺寸(um)' if kind=='image_via' else '几何代表厚度(um)',130),('minimum','原始轴向最小',115),
                ('maximum','原始轴向最大',115),('pixels','轮廓均值(px)',110),('method','取值依据',110),
                ('source','图片来源',320),('remark','备注/疑点',300))]

    def _items(self,row,kind):
        if kind not in IMAGE_KEYS:return super()._items(row,kind)
        result=[]
        for table in row.get(IMAGE_KEYS[kind],[]):
            for item in table.get('rows',[]):
                item['_table']={'table_id':table['table_id'],'title':table['title']}
                result.append(item)
        return result

    def _load_all(self):
        super()._load_all()
        indexed=views.indexed_cells(self.overrides['cells'])
        for row in self.rows:
            rid=row['row_id']
            for kind,key in IMAGE_KEYS.items():
                deleted=self.overrides['deleted_rows'].get(f'{rid}|{kind}',[])
                for table in row.get(key,[]):
                    from layer_sequence import admission
                    status=admission(table.get('result',{}))
                    table['rows']=[i for i in table['rows'] if i['item_id'] not in deleted]
                    for item in table['rows']:
                        if not table.get('review_editor'):
                            item['group_matching_state']=status['state'];item['statistics_allowed']=status['statistics_allowed']
                        if item.get('category') in ('metal','dielectric','solder_mask') and not item.get('manual'):
                            name_item={**item}
                            if not name_item.get('layer_number'):
                                import re
                                match=re.fullmatch(r'(?:L|Metal-)(\d+)',item.get('layer',''))
                                if match:name_item['layer_number']=int(match[1])
                            item['layer']=layer_name(name_item)
                        if item.get('category')=='solder_mask':
                            manual=self.overrides['cells'].get(f"{rid}|{kind}|{item['item_id']}|{kind}.measured")
                            if manual:item['replacement_applied']=False;item['method']='人工修订'
                            elif not table.get('review_editor'):
                                value,replaced=mask_display(item,self._mask_rule(),table.get('result'))
                                item['values']['measured']['value']=value
                                item['replacement_applied']=replaced
                                item['method']='异常替代，非实测' if replaced else item['method']
                                if replaced:item['remark']='异常替代25μm，非实测；'+item.get('remark','')
                        file=next((f for f in table.get('files',{}).values() if f['attachment_id']==item.get('attachment_id')),None)
                        if file and not (isinstance(getattr(self,'_prepared_library_dataset',None),dict) and item.get('source_file')):
                            item['source_file']=str(image_path(self.store,file))
                        for field,entry in indexed.get((rid,kind,item['item_id']),[]):
                            self._put_value(item,kind,field,entry.get('value',''))
                            if field.split('.')[-1]=='measured':item['replacement_applied']=False
                            if field.endswith('.measured') and entry.get('confirmation_type'):
                                item['method']='用户确认' if entry['confirmation_type']=='candidate_accept' else '人工修订'
                                item['confirmation_source_filename']=entry.get('source_image_filename',item.get('sheet',''))
                        value=item.get('values',{}).get('measured',{}).get('value')
                        item['measurement_missing']=value is None or value==''

    def _mask_rule(self):
        return mask_rule(self.store.get_state('view',{}).get('image_mask_rule'))

    def _cell_foreground(self,idx,key,fill):
        item=self._child(idx,key) if self._kind(key)=='image_stack' else None
        if item and item.get('group_matching_state') in ('incomplete','excess','conflict','ambiguous','legacy'):
            from ui_design_system import foreground_for
            return foreground_for(fill,views.G.DANGER)
        if item and item.get('replacement_applied') and self._canonical_column(key)=='image_stack.measured':
            from ui_design_system import foreground_for,LIGHT,DARK
            return foreground_for(fill,views.G.DANGER) if not self._is_locked(self._cell_key(idx,key)) else LIGHT['DANGER']
        return super()._cell_foreground(idx,key,fill)

    def _cell_fill(self,key,cell_key,idx):
        if self._kind(key) in IMAGE_KEYS and not self._is_locked(cell_key):
            item=self._child(idx,key)
            if item and item.get('measurement_missing') and key.rsplit('.',1)[-1] in ('measured','geometry_um'):
                return views.G.ANOMALY_BG
        return super()._cell_fill(key,cell_key,idx)

    def _open_color_settings(self):
        super()._open_color_settings()
        windows=[w for w in self.winfo_children() if isinstance(w,tk.Toplevel)]
        if windows:command_button(windows[-1],'图片阻焊判定范围',self._open_mask_rule).pack(fill='x',padx=16,pady=8)

    def _open_mask_rule(self):
        from material_review_ui import edit_mask_rule
        return edit_mask_rule(self)

    def _statistics_samples(self,filters):
        if filters.get('kind')=='image_stack':filters={**filters,'mask_rule':self._mask_rule()}
        return super()._statistics_samples(filters)

    def _is_manual_cell(self,key):
        parts=key.split('|')
        return len(parts)==4 and parts[1] in IMAGE_KEYS or super()._is_manual_cell(key)

    def _get_value(self,item,kind,field):
        if kind in IMAGE_KEYS and item:
            key=field.split('.')[-1]
            if key=='measured' and item.get('decision',{}).get('status')=='candidate' and item.get('values',{}).get('measured',{}).get('value') is None:
                from measurement_decision import recommendation
                value,_=recommendation(item)
                return str(value)+'（仅候选）' if value is not None else ''
            if key=='source':return item.get('source_label_override',item.get('confirmation_source_filename',item.get('sheet','')))
            if key in ('minimum','maximum','pixels','geometry_um'):
                value=item.get(key)
                if key=='geometry_um':
                    from image_statistics import resolve_geometry_um
                    value=resolve_geometry_um(item)
                return f'{value:.3f}' if isinstance(value,(int,float)) else str(value or '')
        return super()._get_value(item,kind,field)

    def _flatten_rows(self):
        visual=[]
        for number,row in enumerate(self.filtered_rows,1):
            data={k:self._items(row,k) for k in ('stack','hole','mask',*IMAGE_KEYS)}
            active=list(data) if self.active_view=='all' else [self.active_view]
            size=max([len(data[k]) for k in active]+[1]);start=len(visual)
            for i in range(size):
                visual.append({'row':row,'stack':data['stack'][i] if i<len(data['stack']) else {},'stack_index':i,
                    'children':{k:items[i] if i<len(items) else None for k,items in data.items()},
                    'group_start':start,'group_size':size,'group_number':number,'first':i==0})
        self.visual_rows=visual

    def _import_slice_images(self,directory=False):
        paths=[filedialog.askdirectory(parent=self,title='选择切片图片目录')] if directory else filedialog.askopenfilenames(
            parent=self,title='选择 LS / Via 图片',filetypes=[('切片图片','*.jpg *.jpeg *.png *.tif *.tiff *.bmp')])
        paths=[p for p in paths if p]
        if paths:self._run_library_task('图片校准、识别与入库',lambda store:import_images(store,paths),
            self._show_import_result)

    def _associate_slice_images(self):
        pending=self.store.get_state('image_pending',{})
        win=tk.Toplevel(self);win.title('未关联图片组');win.geometry('950x560');win.transient(self)
        box=ttk.Combobox(win,state='readonly',width=110,values=[f"{gid} | {t['result']['pcb_code']} | {t['kind']} {t['title']}" for gid,t in pending.items()])
        box.pack(fill='x',padx=12,pady=12)
        if pending:box.current(0)
        tree=ttk.Treeview(win,columns=('pcb','project'),show='headings',selectmode='browse')
        tree.heading('pcb',text='PCB编码');tree.heading('project',text='项目');tree.column('pcb',width=650)
        tree.pack(fill='both',expand=True,padx=12)
        for row in self.rows:tree.insert('','end',iid=row['row_id'],values=(row.get('pcb_code',''),row.get('project_name','')))
        def link():
            if not pending or not tree.selection():return
            gid=list(pending)[box.current()];rid=tree.selection()[0];win.destroy()
            self._run_library_task('关联图片组',lambda store:associate_pending(store,gid,rid))
        command_button(win,'关联所选报告',link,primary=True).pack(pady=12)
        win.bind('<Escape>',lambda e:win.destroy())

    def _selected_slice(self):
        for cell in self.selection:
            idx,key=self._resolve_cell_key(cell)
            if idx is None or self._kind(key) not in IMAGE_KEYS:continue
            item=self._child(idx,key)
            if item:return self.visual_rows[idx]['row']['row_id'],self._kind(key),item
        return None

    def _image_table(self,rid,gid):
        row=next((r for r in self.rows if r['row_id']==rid),{})
        table=next((t for key in IMAGE_KEYS.values() for t in row.get(key,[]) if t['table_id']==gid),None)
        return table if table is not None else get_table(self.store,rid,gid)

    def destroy(self):
        cache=getattr(self,'_preview_image_cache',None)
        if cache:cache.close()
        super().destroy()

    def _selected_source(self):
        selection=self._selected_slice()
        if selection:
            rid,kind,item=selection;table=item.get('_table',{})
            source_id=self._slice_source_image(rid,kind,item)
            image=next((im for im in table.get('result',{}).get('images',[]) if im['image_id']==source_id),{})
            file=table.get('files',{}).get(image.get('file_name'))
            return str(image_path(self.store,file)) if file else item.get('source_file','')
        return super()._selected_source()

    def _slice_source_image(self,rid,kind,item):
        from measurement_decision import manual_entry
        entry=self.overrides.get('cells',{}).get(f"{rid}|{kind}|{item['item_id']}|{kind}.measured")
        return entry.get('source_image_id',item.get('image_id')) if manual_entry(entry) else item.get('image_id')

    def _open_source_file(self):
        selection=self._selected_slice()
        if selection:return self._review_slice(*selection)
        return super()._open_source_file()

    def _update_preview(self,force=False):
        if self._selected_slice():
            if not self.preview_visible:return
            rid,kind,item=self._selected_slice();gid=item['_table']['table_id']
            source_id=self._slice_source_image(rid,kind,item)
            context=(rid,kind,gid,item['item_id'],source_id)
            if context==getattr(self,'_preview_selection',None) and not force:return
            self._preview_selection=context
            table=self._image_table(rid,gid)
            if not getattr(self,'_preview_image_cache',None):self._preview_image_cache=ImagePreviewCache(self)
            images=table['result']['images'];initial=next((i for i,im in enumerate(images) if im['image_id']==source_id),0)
            for tab in self.preview_tabs.tabs():
                child=self.preview_tabs.nametowidget(tab);self.preview_tabs.forget(tab);child.destroy()
            frame=ttk.Frame(self.preview_tabs);self.preview_tabs.add(frame,text='原始切片图片')
            frame.columnconfigure(0,weight=1);frame.rowconfigure(1,weight=1)
            bar=ttk.Frame(frame,padding=4);bar.grid(row=0,column=0,sticky='ew');bar.columnconfigure(2,weight=1)
            choice=ttk.Combobox(bar,values=[im['file_name'] for im in images],state='readonly',width=16)
            page=ttk.Label(bar,width=6);page.grid(row=1,column=0,columnspan=2)
            viewer=ScrollableFrame(frame);viewer.grid(row=1,column=0,sticky='nsew')
            label=ttk.Label(viewer.body);label.pack()
            footer=ttk.Frame(frame,padding=4);footer.grid(row=2,column=0,sticky='ew')
            hint=ttk.Label(footer,wraplength=280);hint.pack(fill='x')
            def show(step=0):
                index=choice.current()+step
                if not 0<=index<len(images):return
                choice.current(index);im=images[index];path=image_path(self.store,table['files'][im['file_name']])
                self.preview_loaded_path=str(path);page.configure(text=f'{index+1}/{len(images)}')
                previous.configure(state='disabled' if index==0 else 'normal');following.configure(state='disabled' if index==len(images)-1 else 'normal')
                if path.is_file():
                    label.configure(image='',text='正在加载图片…');label.image=None
                    def ready(photo,original):
                        if label.winfo_exists() and choice.current()==index:
                            label.configure(image=photo,text='');label.image=photo
                    def failed(exc):
                        if label.winfo_exists() and choice.current()==index:label.configure(image='',text='图片加载失败：'+str(exc))
                    self._preview_image_cache.request(path,ready,error=failed)
                else:label.configure(image='',text='原图未随包提供或缺失；结构化测量仍可查看。');label.image=None
                hidden=self._link_image(rid,kind,table,im['image_id']);hint.configure(text=self.image_link_summary)
                clear.configure(state='normal' if hidden else 'disabled')
            previous=command_button(bar,'←',lambda:show(-1),tooltip='上一张');previous.grid(row=0,column=0)
            following=command_button(bar,'→',lambda:show(1),tooltip='下一张');following.grid(row=0,column=1)
            choice.grid(row=0,column=2,sticky='ew');choice.current(initial);choice.bind('<<ComboboxSelected>>',lambda e:show())
            command_button(footer,'审查图片组',lambda:SliceReview(self,rid,kind,table,images[choice.current()]['image_id'])).pack(side='left',pady=4)
            clear=command_button(footer,'清除筛选并定位',self._show_linked_image_all);clear.pack(side='left',padx=4)
            self.image_preview_controls={'choice':choice,'previous':previous,'next':following,'show':show,'table_id':gid}
            show()
            return
        self._preview_selection=None
        if getattr(self,'image_link',None):self._clear_image_link()
        return super()._update_preview(force)

    def _cell_double_click(self,event):
        hit=self._hit_cell(event)
        if hit and self._kind(hit[1]) in IMAGE_KEYS:
            idx,key=hit;item=self._child(idx,key)
            if item:return self._review_slice(self.visual_rows[idx]['row']['row_id'],self._kind(key),item)
        return super()._cell_double_click(event)

    def _review_slice(self,rid,kind,item):
        table=self._image_table(rid,item['_table']['table_id'])
        SliceReview(self,rid,kind,table,self._slice_source_image(rid,kind,item))

    def _add_stack_row(self):
        kind=self._selected_kind()
        if kind not in IMAGE_KEYS:return super()._add_stack_row()
        selection=self._selected_slice()
        if selection:return self._review_slice(*selection)
        messagebox.showinfo('图片测量','请先导入图片组，再在审查窗口使用手动两点测量。',parent=self)

    def _delete_stack_rows(self):
        image_cells=[k for k in self.selection if k.split('|')[1] in IMAGE_KEYS and not k.split('|')[2].startswith('blank')]
        if not image_cells:return super()._delete_stack_rows()
        targets={(k.split('|')[0],k.split('|')[1],k.split('|')[2]) for k in image_cells}
        if not messagebox.askyesno('删除图片测量',f'删除所选 {len(targets)} 条图片测量？原图及识别历史保留。',parent=self):return
        for rid,kind,iid in targets:
            key=f'{rid}|{kind}'
            self.overrides['deleted_rows'].setdefault(key,[])
            if iid not in self.overrides['deleted_rows'][key]:self.overrides['deleted_rows'][key].append(iid)
        self._save_overrides();self.selection.clear();self._reload_data()


class SliceReview:
    def __init__(self,app,rid,kind,table,image_id=None):
        if table.get('_ui_summary'):table=get_table(app.store,rid,table['table_id'],include_history=False)
        self.app=app;self.rid=rid;self.kind=kind;self.table=table
        self.candidate_draft=None
        if kind in IMAGE_KEYS:
            from review_candidates import CandidateDraft
            self.candidate_draft=CandidateDraft(table,rid,app.overrides.get('cells',{}))
        self.guides=copy.deepcopy(app.store.get_state('image_guide_drafts',{}).get(table['table_id'],table['result'].get('guides',{})));self.zoom=.6;self.start=None
        self.saved_layout=app.store.get_state('view',{}).get('image_review',{})
        if not isinstance(self.saved_layout,dict):self.saved_layout={}
        self.tools_visible=False;self._closed=False;self._layout_job=None;self._fit_job=None;self._load_job=None
        self._layout_ready=False;self._split_fraction=self.layout_fraction(self.saved_layout.get('split_fraction'))
        self.win=tk.Toplevel(app);self.win.title('切片图片组审查 · '+table['title']);self.win.transient(app)
        self.win.image_review=self
        self.image_cache=ImagePreviewCache(self.win)
        clamp_window(self.win)
        self.win.bind('<Escape>',self.cancel_custom);self.win.protocol('WM_DELETE_WINDOW',self.close)
        self.header_scroll=ScrollableFrame(self.win,height=52);self.header_scroll.pack(fill='x',padx=8,pady=(4,0))
        toolbar=ttk.Frame(self.header_scroll.body,padding=4);toolbar.pack(fill='x')
        self.names=[r['file_name'] for r in table['result']['images']]
        self.previous_button=command_button(toolbar,'←',lambda:self.navigate(-1),tooltip='上一张（Alt+左方向键）',width=3);self.previous_button.pack(side='left')
        self.next_button=command_button(toolbar,'→',lambda:self.navigate(1),tooltip='下一张（Alt+右方向键）',width=3);self.next_button.pack(side='left')
        self.page_label=ttk.Label(toolbar,width=7);self.page_label.pack(side='left')
        self.choice=ttk.Combobox(toolbar,values=self.names,state='readonly',width=30);self.choice.pack(side='left')
        first=next((i for i,r in enumerate(table['result']['images']) if r['image_id']==image_id),0)
        self.choice.current(first);self.choice.bind('<<ComboboxSelected>>',lambda e:self.load())
        command_button(toolbar,'−',lambda:self.resize(.8),width=3,tooltip='缩小').pack(side='left',padx=4)
        command_button(toolbar,'+',lambda:self.resize(1.25),width=3,tooltip='放大').pack(side='left')
        command_button(toolbar,'适应窗口',self.fit).pack(side='left',padx=4)
        self.reset_button=command_button(toolbar,'还原默认界面',self.reset_layout,tooltip='恢复左右布局、折叠工具和图片视角；不修改数据（Ctrl+0）')
        self.reset_button.pack(side='left',padx=4)
        if kind=='image_stack':
            command_button(toolbar,'全组位置审查',self.open_overview).pack(side='left',padx=4)
        command_button(toolbar,'重新识别本组',self.reprocess,primary=True).pack(side='left',padx=8)
        command_button(toolbar,'清除筛选并定位',self.app._show_linked_image_all).pack(side='left')
        self.overlay=tk.BooleanVar(value=True);ttk.Checkbutton(toolbar,text='显示边界/测线',variable=self.overlay,command=self.paint).pack(side='left')
        modes=ttk.Frame(self.header_scroll.body,padding=4);modes.pack(fill='x')
        self.mode=tk.StringVar(value='inspect')
        for key,label in [('inspect','查看/拖动'),('scale','两点比例尺')]:
            ttk.Radiobutton(modes,text=label,value=key,variable=self.mode,command=lambda:setattr(self,'start',None)).pack(side='left',padx=6)
        self.custom_button=ttk.Checkbutton(modes,text='自定义测量',variable=self.mode,onvalue='custom',offvalue='inspect',style='Toolbutton');self.custom_button.pack(side='left')
        command_button(modes,'确认选区',self.confirm_custom).pack(side='left')
        overlays=ttk.Frame(self.header_scroll.body,padding=4);overlays.pack(fill='x')
        self.overlay_flags={key:tk.BooleanVar(value=value) for key,value in [('raw',True),('processed',False),('fit',True),('lines',False),('excluded',True)]}
        self.normal_curve=tk.BooleanVar(value=False)
        ttk.Checkbutton(overlays,text='正态曲线（仅描述）',variable=self.normal_curve).pack(side='left',padx=8)
        from contour_review import edit_parameters,ContourPlots
        command_button(overlays,'测量参数',lambda:edit_parameters(self)).pack(side='right')
        def toggle_tools():
            shown=bool(modes.winfo_manager())
            if shown:modes.pack_forget();overlays.pack_forget()
            else:modes.pack(fill='x');overlays.pack(fill='x')
            self.header_scroll.canvas.configure(height=52 if shown else 155)
            self.tools_visible=not shown
        self.toggle_tools=toggle_tools
        command_button(toolbar,'用户自测工具栏',toggle_tools).pack(side='left')
        self.sampling_round=tk.StringVar(value='最终结果')
        self._header_bars=(toolbar,modes,overlays)
        for bar in (toolbar,modes,overlays):
            widgets=bar.winfo_children()
            for widget in widgets:widget.pack_forget()
            flow_layout(bar,widgets)
            bar.bind('<Configure>',lambda e,b=bar,ws=widgets:(flow_layout(b,ws),self._schedule_layout()))
        modes.pack_forget();overlays.pack_forget()
        if self.saved_layout.get('tools_expanded'):toggle_tools()
        self.win.bind('<Alt-Left>',lambda e:self.navigate(-1));self.win.bind('<Alt-Right>',lambda e:self.navigate(1))
        self.win.bind('<Control-Key-0>',self.reset_layout)
        panes=ttk.Panedwindow(self.win,orient='horizontal');panes.pack(fill='both',expand=True,padx=8);self.panes=panes
        left=ttk.Frame(panes);right_scroll=ScrollableFrame(panes);right=right_scroll.body;self.details_scroll=right_scroll
        panes.add(left,weight=3);panes.add(right_scroll,weight=2)
        panes.bind('<Configure>',self._schedule_layout,add='+')
        panes.bind('<ButtonRelease-1>',self._remember_split,add='+')
        left.rowconfigure(0,weight=1);left.columnconfigure(0,weight=1)
        self.canvas=tk.Canvas(left,bg=views.G.SOURCE_BG,highlightthickness=0)
        self.canvas.grid(row=0,column=0,sticky='nsew')
        sx=ttk.Scrollbar(left,orient='horizontal',command=self.canvas.xview);sx.grid(row=1,column=0,sticky='ew')
        sy=ttk.Scrollbar(left,orient='vertical',command=self.canvas.yview);sy.grid(row=0,column=1,sticky='ns')
        self.canvas.configure(xscrollcommand=sx.set,yscrollcommand=sy.set)
        marks=ttk.Frame(left);marks.grid(row=2,column=0,columnspan=2,sticky='ew')
        self.mark_flags={key:tk.BooleanVar(value=True) for key in ('labels','lines','contours')}
        ttk.Checkbutton(marks,text='显示标识',variable=self.overlay,command=self.paint).pack(side='left')
        for key,label in [('labels','标签'),('lines','测量线'),('contours','轮廓')]:ttk.Checkbutton(marks,text=label,variable=self.mark_flags[key],command=self.paint).pack(side='left')
        command_button(marks,'原图/恢复标识',lambda:(self.overlay.set(not self.overlay.get()),self.paint())).pack(side='left')
        self.canvas.bind('<ButtonPress-1>',self.press);self.canvas.bind('<B1-Motion>',self.drag);self.canvas.bind('<ButtonRelease-1>',self.release)
        self.canvas.bind('<MouseWheel>',self.wheel)
        tree_frame=ttk.Frame(right,height=160);tree_frame.pack(fill='x');tree_frame.pack_propagate(False)
        tree_frame.columnconfigure(0,weight=1);tree_frame.rowconfigure(0,weight=1)
        self.tree=ttk.Treeview(tree_frame,columns=('local','global','main','geometry','unit'),show='headings',selectmode='browse',height=6)
        for key,label,width in [('local','局部/位置',140),('global','全局层号',70),('main','主测量',170),('geometry','几何代表厚度',130),('unit','单位',55)]:
            self.tree.heading(key,text=label);self.tree.column(key,width=width,stretch=False)
        self.tree.grid(row=0,column=0,sticky='nsew')
        tx=ttk.Scrollbar(tree_frame,orient='horizontal',command=self.tree.xview);tx.grid(row=1,column=0,sticky='ew')
        ty=ttk.Scrollbar(tree_frame,orient='vertical',command=self.tree.yview);ty.grid(row=0,column=1,sticky='ns')
        self.tree.configure(xscrollcommand=tx.set,yscrollcommand=ty.set)
        self.tree.bind('<<TreeviewSelect>>',lambda e:self.select_measurement())
        self.tree.bind('<Button-3>',self.material_context)
        self.tree.bind('<Double-1>',self.edit_review_cell)
        actions=ttk.Frame(right,padding=8);actions.pack(fill='x')
        self.confirm_candidate_button=command_button(actions,'确认推荐值并锁定',lambda:self.force_value(confirm=True))
        self.confirm_candidate_button.pack(side='left',padx=(0,8))
        command_button(actions,'修改数值并锁定',self.force_value).pack(side='left')
        command_button(actions,'解锁数值',lambda:self.force_value(True)).pack(side='left',padx=8)
        ttk.Label(actions,text='采样轮次',style='Muted.TLabel').pack(side='left',padx=(16,8))
        self.sampling_choice=ttk.Combobox(actions,textvariable=self.sampling_round,
            values=['最终结果','第1轮','第2轮','第3轮'],state='readonly',width=10)
        self.sampling_choice.pack(side='left')
        self.sampling_choice.bind('<<ComboboxSelected>>',lambda e:self._sampling_changed())
        action_widgets=actions.winfo_children()
        for widget in action_widgets:widget.pack_forget()
        actions.bind('<Configure>',lambda e:flow_layout(actions,action_widgets));flow_layout(actions,action_widgets)
        tabs=ttk.Notebook(right,height=500);tabs.pack(fill='both',expand=True)
        self.plots=ContourPlots(tabs,self.normal_curve,lambda:getattr(self.app,'length_unit','um'));tabs.add(self.plots,text='尺寸曲线与分布')
        self.win.redraw_statistics=lambda:(self.plots.draw(),self.paint())
        details=ttk.Frame(tabs);tabs.add(details,text='测量诊断')
        details.rowconfigure(0,weight=1);details.columnconfigure(0,weight=1)
        self.info=tk.Text(details,wrap='none',height=12,width=20,font=BODY_FONT);self.info.grid(row=0,column=0,sticky='nsew')
        info_scroll=ttk.Scrollbar(details,orient='vertical',command=self.info.yview);info_scroll.grid(row=0,column=1,sticky='ns')
        info_x=ttk.Scrollbar(details,orient='horizontal',command=self.info.xview);info_x.grid(row=1,column=0,sticky='ew')
        self.info.configure(yscrollcommand=info_scroll.set,xscrollcommand=info_x.set)
        self.status=tk.StringVar();ttk.Label(self.win,textvariable=self.status,wraplength=1300,padding=8).pack(fill='x')
        if self.candidate_draft:
            from review_table_ui import CandidatePanel
            # Keep the observation tree as the contour-navigation controller, not an editor.
            tree_frame.pack_forget();actions.pack_forget()
            self.candidate_panel=CandidatePanel(self,right)
            self.candidate_panel.frame.pack(fill='both',expand=False,before=tabs)
            self.win.refresh_design_theme=lambda:(self.candidate_draft.changed(),self.paint())
        self.load()
        self._schedule_layout()

    @staticmethod
    def layout_fraction(value):
        try:value=float(value)
        except (TypeError,ValueError):return .57
        return max(.2,min(.8,value)) if math.isfinite(value) else .57

    def _cancel_job(self,name):
        job=getattr(self,name,None)
        if job is not None:
            self.win.after_cancel(job);setattr(self,name,None)

    def _schedule_layout(self,event=None):
        if self._closed:return
        self._cancel_job('_layout_job')
        self._layout_job=self.win.after_idle(self._ensure_layout)

    def _split_limits(self,width):
        minimum=min(220,max(32,int(width*.25)))
        return minimum,max(minimum,width-minimum-6)

    def _ensure_layout(self):
        self._layout_job=None
        if self._closed or not self.panes.winfo_ismapped():return
        content_height=sum(bar.winfo_height() for bar in self._header_bars if bar.winfo_manager())
        header_height=max(52,min(content_height,int(self.win.winfo_height()*.32)))
        if int(self.header_scroll.viewport.cget('height'))!=header_height:
            self.header_scroll.viewport.configure(height=header_height)
        width=self.panes.winfo_width()
        if width<80:return
        low,high=self._split_limits(width)
        current=self.panes.sashpos(0)
        initial=not self._layout_ready
        target=int(width*self._split_fraction) if initial else max(low,min(high,current))
        target=max(low,min(high,target))
        if target!=current:self.panes.sashpos(0,target)
        self._layout_ready=True
        if initial:self._schedule_fit()

    def _remember_split(self,event=None):
        if self._closed:return
        self._cancel_job('_layout_job')
        self._ensure_layout()
        if self._layout_ready:
            self._split_fraction=self.layout_fraction(self.panes.sashpos(0)/self.panes.winfo_width())

    def _schedule_fit(self):
        self._cancel_job('_fit_job')
        if not self._closed:self._fit_job=self.win.after_idle(self.fit)

    def reset_layout(self,event=None):
        if self._closed:return 'break'
        self.start=None;self.mode.set('inspect');self._split_fraction=.57;self._layout_ready=False
        if self.tools_visible:self.toggle_tools()
        for scroller in (self.header_scroll.viewport,self.details_scroll.viewport,self.tree,self.info):
            scroller.xview_moveto(0);scroller.yview_moveto(0)
        self._schedule_layout()
        return 'break'

    def navigate(self,step):
        index=self.choice.current()+step
        if 0<=index<len(self.names):self.choice.current(index);self.load();self.fit()
        return 'break'

    def open_overview(self):
        from material_review_ui import GroupOverview
        return GroupOverview(self)

    def material_context(self,event):
        iid=self.tree.identify_row(event.y)
        if not iid or not iid.isdigit():return
        self.tree.selection_set(iid)
        menu=tk.Menu(self.win,tearoff=False)
        menu.add_command(label='编辑此单元格',command=lambda:self.edit_review_cell(event))
        menu.add_command(label='解锁主测量值',command=lambda:self.force_value(unlock=True))
        if self.image['items'][int(iid)]['category']=='solder_mask':
            menu.add_command(label='设置阻焊判定范围...',command=self.app._open_mask_rule)
        self.app.theme_manager.decorate(menu)
        try:menu.tk_popup(event.x_root,event.y_root)
        finally:menu.grab_release()

    def edit_review_cell(self,event):
        iid=self.tree.identify_row(event.y)
        if not iid:return
        self.tree.selection_set(iid);row=self.row_for_item()
        if not row:return
        column=self.tree.identify_column(event.x)
        if column=='#3':return self.force_value()
        field={'#1':'layer','#2':'layer','#4':'geometry_um','#5':'unit'}.get(column)
        if not field:return
        cell=f"{self.rid}|{self.kind}|{row['item_id']}|{self.kind}.{field}"
        idx,key=self.app._resolve_cell_key(cell)
        if idx is None:
            messagebox.showinfo('编辑','此行被主表筛选或隐藏，请先还原显示并定位。',parent=self.win);return
        if self.app._is_locked(cell):
            messagebox.showinfo('编辑','此单元格已锁定，请在主表解锁后编辑。',parent=self.win);return
        value=simpledialog.askstring('编辑并锁定','请输入层名称（Metal-数字／Dielectric-数字／SolderMask-Top或Bottom）' if field=='layer' else '请输入源单位' if field=='unit' else '请输入几何尺寸（当前显示单位）',initialvalue=self.app._cell_value(idx,key),parent=self.win)
        if value is None:return
        before=copy.deepcopy(self.app.overrides['cells'])
        self.app._set_cell_value(idx,key,value)
        for changed,entry in self.app.overrides['cells'].items():
            if before.get(changed)!=entry:entry['locked']=True
        self.app._save_overrides();self.app._draw();self.load(unit_only=True)

    def close(self):
        if self._closed:return
        if self.candidate_draft and self.candidate_draft.dirty:
            answer=messagebox.askyesnocancel('未应用的表格草稿','应用当前组表格修改后关闭？\n是：预览并应用；否：放弃；取消：返回编辑。',parent=self.win)
            if answer is None:return
            if answer:
                from review_table_ui import apply_preview
                apply_preview(self,on_saved=self.close);return
            self.candidate_draft.discard()
        self._remember_split();self._closed=True
        self._cancel_job('_layout_job');self._cancel_job('_fit_job');self._cancel_job('_load_job')
        self.image_cache.close()
        if self.app.store:
            view=self.app.store.get_state('view',{})
            layout={**view.get('image_review',{}),'tools_expanded':self.tools_visible,
                    'split_fraction':self._split_fraction}
            self.app.store.set_state('view',{**view,'image_review':layout})
        self.app._clear_image_link()
        for child in list(self.win.winfo_children()):
            overview=getattr(child,'group_overview',None)
            if overview:overview.close()
        self.win.destroy()

    def load(self,unit_only=False):
        self._loading_image=True
        old_selection=self.tree.selection() if unit_only else ()
        self.image=self.table['result']['images'][self.choice.current()];self.name=self.image['file_name']
        self.page_label.configure(text=f'{self.choice.current()+1}/{len(self.names)}')
        self.previous_button.configure(state='disabled' if self.choice.current()==0 else 'normal')
        self.next_button.configure(state='disabled' if self.choice.current()==len(self.names)-1 else 'normal')
        if not unit_only:
            self.app._link_image(self.rid,self.kind,self.table,self.image['image_id'])
            path=image_path(self.app.store,self.table['files'][self.name]);self.original=None;self.start=None
            self.original_path=path
            self.original=self.image_cache.cached_source(path) if path.is_file() else None
            self._image_pending=path.is_file() and self.original is None;self._image_error='';self._pending_remeasure=None
            if self._image_pending:
                def ready(photo,original):
                    if self._closed or self.original_path!=path:return
                    self.original=original;self._image_pending=False;self.fit()
                    if self._pending_remeasure:
                        cid,row=self._pending_remeasure;self._pending_remeasure=None;self._open_remeasurement(cid,row)
                def failed(exc):
                    if self._closed or self.original_path!=path:return
                    self._image_pending=False;self._image_error='图片加载失败：'+str(exc);self.paint()
                self.image_cache.request(path,ready,bounds=(max(32,self.canvas.winfo_width()),max(32,self.canvas.winfo_height())),error=failed,channel='source')
        self.tree.delete(*self.tree.get_children())
        display_unit=getattr(self.app,'length_unit','um')
        self.tree.heading('geometry',text='几何代表尺寸' if self.kind=='image_via' else '几何代表厚度')
        self.tree.tag_configure('replacement',foreground=views.G.DANGER)
        self.tree.tag_configure('missing',foreground=views.G.DANGER)
        self.tree.tag_configure('locked',background=views.G.LOCK_BG,foreground=foreground_for(views.G.LOCK_BG,views.G.TEXT))
        for i,item in enumerate(self.image['items']):
            from measurement_decision import for_item,recommendation,manual_entry
            decision=for_item(item,self.image['calibration'])
            value,unit=measurement_value(item,self.image['calibration'])
            geometry=item.get('geometry_um')
            row=self.find_row(item)
            override=None
            if row:
                key=f"{self.rid}|{self.kind}|{row['item_id']}|{self.kind}.measured"
                override=self.app.overrides['cells'].get(key)
                if override:value=override.get('value');unit=override.get('source_unit',row['unit'])
                geometric_override=self.app.overrides['cells'].get(f"{self.rid}|{self.kind}|{row['item_id']}|{self.kind}.geometry_um")
                if geometric_override:geometry=geometric_override.get('value')
            replaced=False
            if item['category']=='solder_mask' and not (row and self.app.overrides['cells'].get(f"{self.rid}|{self.kind}|{row['item_id']}|{self.kind}.measured")):
                value,replaced=mask_display(item,self.app._mask_rule(),self.table.get('result'))
                if replaced:unit='um'
            main=length_text(value,unit,display_unit) if normalize(unit) else self.fmt(value)
            geom=length_text(geometry,'um',display_unit) if geometry is not None else ''
            if manual_entry(override):
                shown=main+('（人工保留，自动采样排除）' if decision['status']=='excluded' else '（用户确认）' if override.get('confirmation_type')=='candidate_accept' else '')
            elif replaced:shown=main+'（异常替代，非实测）'
            elif decision['status']=='candidate' and decision.get('recommended_value') is not None:
                recommended=decision['recommended_value'];unit=decision['unit']
                shown=(length_text(recommended,unit,display_unit) if normalize(unit) else self.fmt(recommended))+'（仅候选）'
            elif value is not None:shown=main
            else:shown=item.get('acquisition_status') or '无可用推荐值'
            tags=('locked',) if override and override.get('locked') else ('replacement',) if replaced else ('missing',) if value is None else ()
            display_item=item
            if row:
                from measurement_structure import effective_item
                display_item=effective_item(row,self.rid,self.kind,self.app.overrides['cells'])
            self.tree.insert('','end',iid=str(i),tags=tags,values=(layer_name(display_item),display_item.get('layer_number') or '局部',shown,geom,SYMBOLS[display_unit] if normalize(unit) else unit))
        for row in self.table['rows']:
            if row.get('manual_line') and row.get('image_id')==self.image['image_id']:
                self.tree.insert('','end',iid='m:'+row['item_id'],values=('人工两点',row['layer'],length_text(row['values']['measured']['value'],row['unit'],display_unit),'',SYMBOLS[display_unit] if normalize(row['unit']) else row['unit']))
        scale=self.image['calibration'];factor=scale.get('um_per_pixel')
        text=f"{self.name}\n\n原图：{'可用' if self.original else '未提供或缺失'}\n比例尺：{length_text(factor,'um',display_unit)} {SYMBOLS[display_unit]}/px ({scale.get('source','')})\n"
        if not factor:text+='校准未建立：px为像素尺寸，不是微米。请使用“两点比例尺”后重新识别；全局单位切换不能代替校准。\n'
        if scale.get('raw_text'):text+='标尺OCR原文：'+scale['raw_text']+'\n'
        text+='\n'.join(self.table['result']['warnings']+self.image['warnings'])+'\n'
        for label in self.image.get('annotations',[]):
            reason=label.get('validation_reason')
            if not reason and label.get('annotated_um') is not None and label.get('numeric_confidence',100)<45:
                reason='OCR数值置信度不足，原文字保留，未作为自动主值'
            if reason:text+='\n标注候选：'+label.get('text','')+'\n未采用原因：'+reason+'\n'
        for item in self.image['items']:
            if item.get('annotation_only'):
                text+=f"\n局部 {item['local_index']} / {item['category']}：{item.get('annotation_status',item.get('acquisition_status','尺寸标注尚未读取或归属'))}。\n"
                if item.get('annotation'):text+='原标注：'+item['annotation']['text']+'\n'
                continue
            if not item.get('acquisition_eligible',True):
                text+=f"\n局部 {item['local_index']} / {item['category']}：拍摄不全，已排除自动采集。未进行厚度采样或拟合。\n"
                text+='；'.join(item['warnings'])+'\n'
                continue
            geometry_text=length_text(item.get('geometry_um'),'um',display_unit)
            text+=f"\n局部 {item['local_index']} / {item['category']}：几何代表 {geometry_text} {SYMBOLS[display_unit]}，轮廓均值 {self.fmt(item['mean_px'])} px\n"
            if item.get('annotation'):text+='原标注：'+item['annotation']['text']+'\n'
            text+='；'.join(item['warnings'])+'\n'
        self.info.configure(state='normal');self.info.delete('1.0','end');self.info.insert('1.0',text);self.info.configure(state='disabled')
        if old_selection and all(i in self.tree.get_children() for i in old_selection):self.tree.selection_set(old_selection)
        elif self.image['items']:self.tree.selection_set('0')
        else:self.plots.select(None,self.image['calibration'].get('um_per_pixel'))
        self.paint()
        if self.candidate_draft:self.candidate_draft.changed()
        if unit_only:
            for window in self.win.winfo_children():
                bench=getattr(window,'measurement_workbench',None)
                if bench:bench.paint()
        self._cancel_job('_load_job')
        self._load_job=self.win.after_idle(lambda:self._finish_image_load(unit_only))

    def _finish_image_load(self,unit_only=False):
        self._load_job=None
        if not self.win.winfo_exists():return
        self._loading_image=False
        if unit_only:return
        self.app._link_image(self.rid,self.kind,self.table,self.image['image_id'],scroll=False)
        from layer_sequence import admission
        state=admission(self.table['result'])
        self.status.set(self.app.image_link_summary+'；'+state['message'])

    def select_measurement(self):
        selection=self.tree.selection()
        item=self.image['items'][int(selection[0])] if selection and selection[0].isdigit() else None
        from measurement_decision import for_item,positive
        d=for_item(item,self.image['calibration']) if item else {}
        row=self.find_row(item) if item else None
        entry=self.app.overrides['cells'].get(f"{self.rid}|{self.kind}|{row['item_id']}|{self.kind}.measured",{}) if row else {}
        self.confirm_candidate_button.configure(state='normal' if not entry.get('locked') and d.get('status')=='candidate' and d.get('unit')=='um' and positive(d.get('recommended_value')) else 'disabled')
        if item and not getattr(self,'_loading_image',False):self.app._link_image(self.rid,self.kind,self.table,self.image['image_id'],item['item_id'],scroll=False)
        elif selection and selection[0].startswith('m:') and not getattr(self,'_loading_image',False):
            self.app._link_image(self.rid,self.kind,self.table,self.image['image_id'],selection[0][2:],scroll=False)
        self.sampling_round.set('最终结果')
        attempts=(item or {}).get('contour_measurement',{}).get('resampling',{}).get('attempts',[])
        self.sampling_choice.configure(values=['最终结果']+[f"第{a['round']}轮" for a in attempts],state='readonly' if attempts else 'disabled')
        plot_item={**item,'user_confirmation':entry} if item and entry else item
        self.plots.select(plot_item,self.image['calibration'].get('um_per_pixel'));self.paint()

    def _sampling_item(self,item):
        selected=self.sampling_round.get()
        if selected=='最终结果':return item
        from contour_resampling import review_item
        return review_item(item,int(selected[1]))

    def _sampling_changed(self):
        selected=self.tree.selection()
        if selected and selected[0].isdigit():
            item=self._sampling_item(self.image['items'][int(selected[0])])
            self.plots.select(item,self.image['calibration'].get('um_per_pixel'));self.paint()

    @staticmethod
    def fmt(value):return f'{value:.3f}' if isinstance(value,(int,float)) else str(value or '')

    def resize(self,factor,event=None):
        x=getattr(event,'x',self.canvas.winfo_width()/2);y=getattr(event,'y',self.canvas.winfo_height()/2)
        old=self.zoom;px=self.canvas.canvasx(x)/old;py=self.canvas.canvasy(y)/old
        self.zoom=max(.01,min(3,self.zoom*factor));self.paint()
        if self.original:
            self.canvas.xview_moveto(max(0,(px*self.zoom-x)/(self.original.width*self.zoom)))
            self.canvas.yview_moveto(max(0,(py*self.zoom-y)/(self.original.height*self.zoom)))

    def fit(self):
        self._cancel_job('_fit_job')
        if self._closed or not self.original:return
        self.win.update_idletasks()
        if self.canvas.winfo_width()<32 or self.canvas.winfo_height()<32:
            self._schedule_layout()
            return
        self.zoom=max(.01,min(2,(self.canvas.winfo_width()-20)/self.original.width,(self.canvas.winfo_height()-20)/self.original.height));self.paint()
        self.canvas.xview_moveto(0);self.canvas.yview_moveto(0)

    def wheel(self,event):
        steps=wheel_units(event)
        if event.state&4:self.resize(1.15**steps,event)
        elif event.state&1:self.canvas.xview_scroll(-steps*3,'units')
        else:self.canvas.yview_scroll(-steps*3,'units')
        return 'break'

    def paint(self):
        self._custom_paint_base=True
        try:self._paint_original()
        finally:self._custom_paint_base=False
        if not self.overlay.get() or not self.candidate_draft:return
        from self_measurement import draw_evidence
        ids=self.candidate_draft.ids(self.image['image_id'])
        selected=getattr(self,'active_candidate',None)
        if selected not in ids:
            raw=self.tree.selection();item=self.image['items'][int(raw[0])]['item_id'] if raw and raw[0].isdigit() else None
            selected=next((cid for cid in ids if self.candidate_draft.state['records'][cid].get('image_item_id')==item),None)
        for cid in ([selected] if selected else ids):
            draw_evidence(self.canvas,self.candidate_draft.row(cid),self.zoom,{k:v.get() for k,v in self.mark_flags.items()})

    def _paint_original(self):
        self.canvas.delete('all');g=views.G
        if self.original:
            size=(max(1,int(self.original.width*self.zoom)),max(1,int(self.original.height*self.zoom)))
            self.photo=self.image_cache.cached_photo(self.original_path,size)
            self.canvas.configure(scrollregion=(0,0,*size))
            if self.photo:self.canvas.create_image(0,0,image=self.photo,anchor='nw')
            else:
                self.canvas.create_text(20,30,anchor='nw',fill=g.TEXT,text='正在准备图片…')
                path=self.original_path
                def ready(photo,original):
                    if not self._closed and self.original_path==path:self.paint()
                def failed(exc):
                    if not self._closed and self.original_path==path:
                        self.canvas.delete('all');self.canvas.create_text(20,30,anchor='nw',fill=g.TEXT,text='图片加载失败：'+str(exc))
                self.image_cache.request(path,ready,size=size,error=failed,channel='render')
        else:
            text='正在加载图片…' if getattr(self,'_image_pending',False) else getattr(self,'_image_error','') or '原图未随包提供或已缺失；可继续查看测量及诊断。'
            self.canvas.create_text(20,30,anchor='nw',fill=g.TEXT,text=text);return
        if not self.overlay.get() or getattr(self,'_custom_paint_base',False):return
        selected=self.tree.selection();selected=int(selected[0]) if selected and selected[0].isdigit() else None
        for i,item in enumerate(self.image['items']):
            if i==selected:item=self._sampling_item(item)
            if item['category']=='solder_mask' and not item.get('acquisition_eligible',True):continue
            color=g.SELECT_OUTLINE if i==selected else g.NORMAL_BG
            contour=item.get('contour_measurement')
            if contour:
                from contour_review import draw_polyline
                for key,name,paint in [('raw','raw_boundaries',g.SELECT_OUTLINE),('processed','processed_boundaries',g.BAR_BG)]:
                    if self.overlay_flags[key].get():
                        for edge in contour[name]:
                            points=[point if state=='valid' or key=='raw' and state=='interior_edge_noise' else None for point,state in zip(edge,contour['validity'])]
                            category=item['category'];material_color=g.CURVE if category=='dielectric' else g.MUTED_TEXT if category=='solder_mask' else paint
                            draw_polyline(self.canvas,points,self.zoom,material_color,2 if i==selected else 1,(4,2) if category=='dielectric' else (1,3) if category=='solder_mask' else None)
                if self.overlay_flags['excluded'].get() and i==selected:
                    for edge in contour['raw_boundaries']:
                        for point,state in zip(edge,contour['validity']):
                            if point and all(v is not None for v in point) and state!='valid':
                                x,y=(v*self.zoom for v in point)
                                self.canvas.create_oval(x-1,y-1,x+1,y+1,outline=g.DANGER)
                    from contour_metrology import stretches
                    states=contour['validity'];raw=contour['raw_axis_profile']
                    if raw:
                        midpoint=item['center'][1 if contour['axis']=='x' else 0]
                        coordinates=contour['raw_boundaries'][0]
                        for lo,hi in stretches([s=='no_metal' for s in states]):
                            begin=coordinates[lo][0 if contour['axis']=='x' else 1]
                            end=coordinates[hi-1][0 if contour['axis']=='x' else 1]
                            line=[begin,midpoint,end,midpoint] if contour['axis']=='x' else [midpoint,begin,midpoint,end]
                            self.canvas.create_line(*(v*self.zoom for v in line),fill=g.MUTED_TEXT,dash=(2,4))
                            if (end-begin)*self.zoom>80:
                                label=self.canvas.create_text((line[0]+line[2])/2*self.zoom,(line[1]+line[3])/2*self.zoom,
                                    text='缺口：不采点',fill=g.TEXT,font=TABLE_FONT,anchor='s')
                                box=self.canvas.create_rectangle(*self.canvas.bbox(label),fill=g.GLASS_BG,outline='')
                                self.canvas.tag_lower(box,label)
                if self.overlay_flags['fit'].get():
                    fits=[contour['joint_fit']] if 'joint_fit' in contour else contour['segments']
                    for segment in fits:
                        if segment.get('accepted',segment.get('status')=='parallel'):
                            for line in segment['fit_lines']:self.canvas.create_line(*(v*self.zoom for v in line),fill=g.CURVE,width=2,dash=(6,3))
            if self.overlay_flags['lines'].get() or not contour:
                lines=item['lines'];step=max(1,len(lines)//25)
                for line in lines[::step]:self.canvas.create_line(*(v*self.zoom for v in line),fill=color,width=2 if i==selected else 1)
            x,y=item['center'];label=layer_name(item)
            if self.candidate_draft:
                cid=next((cid for cid,r in self.candidate_draft.state['records'].items() if r.get('image_id')==self.image['image_id'] and r.get('image_item_id')==item['item_id']),None)
                if cid:label=self.candidate_draft.row(cid).get('layer',label)
            clipped=item.get('frame_clipping',{}).get('excluded',False)
            if clipped:label+='（拍摄不全）'
            self.canvas.create_text(x*self.zoom,y*self.zoom,text=label,fill=g.SELECT_OUTLINE,anchor='nw' if clipped else 'sw',font=TABLE_FONT)
        guide=self.guides.get(self.name,{})
        roi=guide.get('roi',self.image['roi']);self.canvas.create_rectangle(*(v*self.zoom for v in roi),outline=g.SELECT_OUTLINE,dash=(5,4),width=2)
        for anchor in guide.get('anchors',[]):
            x,y=anchor['x']*self.zoom,anchor['y']*self.zoom
            self.canvas.create_oval(x-5,y-5,x+5,y+5,outline=g.SELECT_OUTLINE,width=2)
            self.canvas.create_text(x+8,y,text=f"L{anchor['layer']}",fill=g.SELECT_OUTLINE,anchor='w')
        for box in guide.get('exclusions',[]):
            self.canvas.create_rectangle(*(v*self.zoom for v in box),outline=g.DANGER,dash=(3,3),width=2)
        for row in self.table['rows']:
            if row.get('manual_line') and row.get('image_id')==self.image['image_id']:
                self.canvas.create_line(*(v*self.zoom for v in row['manual_line']),fill=g.SELECT_OUTLINE,width=3)

    def point(self,event):return [self.canvas.canvasx(event.x)/self.zoom,self.canvas.canvasy(event.y)/self.zoom]

    def press(self,event):
        if not self.original:return
        if self.mode.get()=='inspect':self._inspect_press=(event.x,event.y);self.canvas.scan_mark(event.x,event.y)
        else:self.start=self.point(event)

    def drag(self,event):
        if self.mode.get()=='inspect':self.canvas.scan_dragto(event.x,event.y,gain=1);return
        if not self.start:return
        self.canvas.delete('guide_drag');end=self.point(event)
        rectangle=self.mode.get() in ('roi','exclude','custom')
        draw=self.canvas.create_rectangle if rectangle else self.canvas.create_line
        draw(*(v*self.zoom for v in self.start+end),fill='' if rectangle else views.G.SELECT_OUTLINE,
             **({'outline':views.G.SELECT_OUTLINE} if rectangle else {}),width=2,tags='guide_drag')

    def release(self,event):
        mode=self.mode.get()
        if mode=='inspect':
            pressed=getattr(self,'_inspect_press',None)
            if pressed and math.dist(pressed,(event.x,event.y))<4 and self.image['items']:
                point=self.point(event)
                candidates=[i for i,item in enumerate(self.image['items']) if item['category']!='solder_mask' or item.get('acquisition_eligible',True)]
                if not candidates:return
                index=min(candidates,key=lambda i:abs(self.image['items'][i]['center'][1]-point[1]) if self.kind=='image_stack' else math.dist(self.image['items'][i]['center'],point))
                self.tree.selection_set(str(index));self.select_measurement()
            return
        if not self.start:return
        start=self.start;end=self.point(event);self.start=None
        if mode=='custom':
            self.custom_roi=[min(start[0],end[0]),min(start[1],end[1]),max(start[0],end[0]),max(start[1],end[1])];return
        guide=self.guides.setdefault(self.name,{})
        if mode=='layer':
            if self.kind!='image_stack':return
            layer=simpledialog.askinteger('指定金属层号','此位置对应全局 L 几？',parent=self.win,minvalue=1,maxvalue=self.table['result']['expected_layers'])
            if layer:
                anchors=guide.setdefault('anchors',[])
                anchors[:]=[a for a in anchors if abs(a['y']-end[1])>20]
                anchors.append({'x':end[0],'y':end[1],'layer':layer})
        elif mode in ('roi','exclude'):
            x0,x1=sorted((start[0],end[0]));y0,y1=sorted((start[1],end[1]))
            if x1-x0<5 or y1-y0<5:return
            if mode=='roi':guide['roi']=[x0,y0,x1,y1]
            else:guide.setdefault('exclusions',[]).append([x0,y0,x1,y1])
        elif mode=='scale':
            unit=getattr(self.app,'length_unit','um')
            value=simpledialog.askfloat('两点校准','所选线段实际长度 ('+SYMBOLS[unit]+')：',parent=self.win,minvalue=.000000001)
            if value:guide['calibration']=start+end+[float(convert(value,unit,'um'))]
        elif mode=='measure':return self.manual_measure(start,end)
        self.status.set('引导已修改，点击“重新识别本组”应用；未重新识别不会改变测量数据。');self.paint()

    def clear_guides(self):
        if messagebox.askyesno('清除引导','清除此图尚未应用的人工层号、ROI及比例尺引导？',parent=self.win):
            self.guides[self.name]={};self.paint()

    def clear_exclusions(self):
        self.guides.setdefault(self.name,{}).pop('exclusions',None)
        self.status.set('排除区域已清除，重新识别本组后应用；当前测量尚未改变。');self.paint()

    def reprocess(self):
        if self.candidate_draft and self.candidate_draft.dirty:
            answer=messagebox.askyesnocancel('尚有表格草稿','先应用表格修改，再重新识别？\n是：预览应用；否：放弃草稿；取消：返回编辑。',parent=self.win)
            if answer is None:return
            if answer:
                from review_table_ui import apply_preview
                apply_preview(self,on_saved=self.reprocess);return
            self.candidate_draft.discard()
        guides=copy.deepcopy(self.guides);rid=self.rid;gid=self.table['table_id']
        with self.app.store.transaction():
            drafts=self.app.store.get_state('image_guide_drafts',{});drafts[gid]=guides;self.app.store._state('image_guide_drafts',drafts)
        self.close()
        self.app._run_library_task('重新识别图片组（保留锁定值）',lambda store:reprocess(store,rid,gid,guides))

    def cancel_custom(self,event=None):
        if self.mode.get()=='custom':
            self.mode.set('inspect');self.custom_roi=None;self.canvas.delete('guide_drag');return 'break'
        self.close();return 'break'

    def confirm_custom(self):
        if self.original is None:messagebox.showwarning('原图缺失','请先补齐原始图片，不能在缺失原图时测量。',parent=self.win);return
        roi=getattr(self,'custom_roi',None)
        if roi and self.original:roi=[max(0,roi[0]),max(0,roi[1]),min(self.original.width,roi[2]),min(self.original.height,roi[3])]
        if not roi or roi[2]-roi[0]<2 or roi[3]-roi[1]<2:
            messagebox.showinfo('选择区域','先启用自定义测量，在原图中拖出有效矩形区域。',parent=self.win);return
        from self_measurement_ui import MeasurementWorkbench
        self.mode.set('inspect');self.custom_roi=None;self.canvas.delete('guide_drag')
        self.workbench=MeasurementWorkbench(self,roi,getattr(self,'remeasure_candidate',None));self.remeasure_candidate=None

    def remeasure_candidate_row(self,cid):
        record=self.candidate_draft.state['records'][cid]
        if any(record.get('locks',{}).values()):
            if not messagebox.askyesno('解锁后重测','此候选含锁定字段。明确解锁后重新测量？',parent=self.win):return
            self.candidate_draft.lock(cid,False)
        row=self.candidate_draft.row(cid);iid=record.get('image_id') or row.get('image_id')
        index=next((i for i,im in enumerate(self.table['result']['images']) if im['image_id']==iid),None)
        if index is None:messagebox.showinfo('缺少原图','此组级候选没有关联照片，请先选择照片并新建测量。',parent=self.win);return
        self.choice.current(index);self.load()
        if getattr(self,'_image_pending',False):
            self._pending_remeasure=(cid,row);self.status.set('正在加载原图，完成后打开测量工作台。');return
        if self.original is None:messagebox.showwarning('原图缺失','请先补齐原始图片再重新测量。',parent=self.win);return
        self._open_remeasurement(cid,row)

    def _open_remeasurement(self,cid,row):
        roi=row.get('custom_measurement',{}).get('roi')
        if not roi:
            observation=next(iter(row.get('observations',[])),{});points=observation.get('localization_lines') or observation.get('lines',[])
            if not points and row.get('manual_line'):points=[row['manual_line']]
            if points:
                xs=[v for line in points for v in (line[0],line[2])];ys=[v for line in points for v in (line[1],line[3])]
                roi=[max(0,min(xs)-10),max(0,min(ys)-10),min(self.image['width'],max(xs)+10),min(self.image['height'],max(ys)+10)]
        if roi:
            from self_measurement_ui import MeasurementWorkbench
            self.workbench=MeasurementWorkbench(self,roi,cid)
        else:self.remeasure_candidate=cid;self.mode.set('custom');self.status.set('请为此候选重新框选区域，再确认选区。')

    def row_for_item(self):
        selected=self.tree.selection()
        if not selected:return None
        if selected[0].startswith('m:'):return next((r for r in self.table['rows'] if r['item_id']==selected[0][2:]),None)
        engine_item=self.image['items'][int(selected[0])]
        return self.find_row(engine_item)

    def find_row(self,engine_item):
        return next((r for r in self.table['rows'] if any(o['image_id']==self.image['image_id'] and o['item_id']==engine_item['item_id'] for o in r.get('observations',[]))),None)

    def force_value(self,unlock=False,confirm=False):
        row=self.row_for_item()
        if not row:return
        key=f"{self.rid}|{self.kind}|{row['item_id']}|{self.kind}.measured"
        entry=self.app.overrides['cells'].get(key,{})
        if unlock:
            if entry:entry['locked']=False
        else:
            from measurement_decision import for_item,positive
            selected=self.tree.selection();item=self.image['items'][int(selected[0])] if selected and selected[0].isdigit() else row
            decision=for_item(item,self.image['calibration'])
            unit=getattr(self.app,'length_unit','um');storage_unit=row['unit'] if normalize(row['unit']) else 'um'
            recommended=decision.get('recommended_value')
            if confirm:
                if entry.get('locked'):
                    self.status.set('当前值已锁定；如需采用新的推荐值，请先解锁。');return
                if decision.get('status')!='candidate' or decision.get('unit')!='um' or not positive(recommended):
                    self.status.set('当前没有可确认的物理尺寸推荐值；像素候选需先校准，或自行填写已知尺寸。');return
                value=recommended;unit='um'
            else:
                initial=length_text(recommended,decision['unit'],unit) if positive(recommended) and normalize(decision.get('unit')) else None
                value=simpledialog.askfloat('修改并锁定','主测量数值（'+SYMBOLS.get(unit,unit)+'）：',parent=self.win,minvalue=0,initialvalue=initial)
                if value is None:return
            from measurement_decision import confirmation_entry
            self.app.overrides['cells'][key]=confirmation_entry(entry,length_text(value,unit,storage_unit,storage=True),storage_unit,decision,
                dict(source_image_id=self.image['image_id'],source_image_item_id=item.get('item_id'),source_image_filename=self.name),confirm)
        self.app._save_overrides()
        for parent in self.app.rows:
            if parent['row_id']!=self.rid:continue
            for table in parent.get(IMAGE_KEYS[self.kind],[]):
                for current in table['rows']:
                    if current['item_id']==row['item_id'] and key in self.app.overrides['cells']:
                        current['values']['measured']['value']=self.app.overrides['cells'][key]['value']
                        current['unit']=self.app.overrides['cells'][key].get('source_unit',current['unit'])
                        if not unlock:current['method']='用户确认' if confirm else '人工修订'
                        if not unlock:current['confirmation_source_filename']=self.name
                        current['replacement_applied']=False
        self.app._apply_filters()
        self.load(unit_only=True)
        self.status.set('数值已解锁；下次主动重新识别时刷新。' if unlock else '确认已保存并锁定；重新识别不覆盖此数值。' if confirm else '修改已保存并锁定；重新识别不覆盖此数值。')

    def manual_measure(self,start,end):
        length=math.dist(start,end)
        if length<1:return
        guide=self.guides.get(self.name,{})
        if 'calibration' in guide:
            a,b,c,d,value=guide['calibration'];scale=value/math.hypot(c-a,d-b)
        else:scale=self.image['calibration'].get('um_per_pixel')
        label=simpledialog.askstring('手动测量','层号或位置名称：',parent=self.win)
        if not label:return
        category='metal' if self.kind=='image_stack' else simpledialog.askstring('测量类别','left_wall / right_wall / visible_diameter：',parent=self.win,initialvalue='left_wall')
        if category not in ('metal','left_wall','right_wall','visible_diameter'):return
        if self.candidate_draft:
            from measurement_structure import layer_fields
            try:fields=layer_fields(label)
            except ValueError as exc:messagebox.showwarning('层名无效',str(exc),parent=self.win);return
            cid=self.candidate_draft.add(self.image['image_id'])
            base=self.candidate_draft.base[cid]
            base.update(fields,unit='um' if scale else 'px',values={'measured':{'value':length*scale if scale else length}},
                        manual_line=start+end,manual_scale=scale,method='人工两点',remark='人工测量，原图未修改')
            self.candidate_draft.state['records'][cid]['base']=copy.deepcopy(base)
            self.candidate_draft.lock(cid,True)
            self.status.set('两点测量已加入当前组草稿；点击“应用表格修改”后写入汇总表。');return
        row={'item_id':uuid.uuid4().hex,'manual':True,'group':self.table['title'],'layer':label,'category':category,
             'unit':'um' if scale else 'px','values':{'measured':{'value':length*scale if scale else length}},'pixels':length,
             'method':'人工两点','remark':'人工测量，原图未修改','sheet':self.name,'image_id':self.image['image_id'],
             'attachment_id':self.table['files'][self.name]['attachment_id'],'observations':[],
             'manual_line':start+end,'manual_scale':scale}
        with self.app.store.transaction():
            record=json.loads(self.app.store.conn.execute('SELECT data FROM reports WHERE id=?',(self.rid,)).fetchone()[0])
            table=next(t for t in record[IMAGE_KEYS[self.kind]] if t['table_id']==self.table['table_id']);table['rows'].append(row)
            self.app.store.conn.execute('UPDATE reports SET data=? WHERE id=?',(json.dumps(record,ensure_ascii=False),self.rid))
        key=f"{self.rid}|{self.kind}|{row['item_id']}|{self.kind}.measured"
        self.app.overrides['cells'][key]={'value':str(row['values']['measured']['value']),'locked':True}
        self.app._save_overrides();self.app._reload_data();self.table['rows'].append(row)
        self.load()
        self.status.set(f"手动测量已保存并锁定：{row['values']['measured']['value']:.3f} {row['unit']}")
