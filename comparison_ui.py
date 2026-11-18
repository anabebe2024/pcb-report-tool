"""Display projection for compact columns and side-by-side, source-bound layer groups."""
import copy
import tkinter as tk
from tkinter import ttk,messagebox
import measurement_ui as views
from stack_projection import group_channels,aligned_rows
from ui_design_system import command_button,clamp_window,foreground_for,flow_layout


class ComparisonViewsMixin:
    def __init__(self):
        self.presentation={};self._channel_tables={};self._channel_labels={}
        super().__init__()

    def _canonical_column(self,key):
        if '@' in key and '.' in key:
            prefix,field=key.rsplit('.',1)
            return prefix.split('@')[0]+'.'+field
        return key

    def _load_all(self):
        super()._load_all()
        self.presentation=copy.deepcopy(self.store.get_state('view',{}).get('presentation',{}))
        self.hidden_columns=set(self.presentation.get('manual_hidden',{}).get(self.active_view,[]))
        self._column_cache_key=None

    def _build_columns(self):
        super()._build_columns()
        channels,self._channel_labels,self._channel_tables=group_channels(self.rows)
        self._comparison_columns=list(self._all_columns)
        image=[c for c in self._all_columns if c[0].startswith('image_stack.')]
        result=[]
        for col in self._all_columns:
            if col[0].startswith('image_stack.'):
                if not channels:result.append(col);continue
                if col!=image[0]:continue
                for channel in channels:
                    result.extend((f'image_stack@{channel}.'+k.split('.',1)[1],label,w) for k,label,w in image if not k.endswith('.group'))
            else:result.append(col)
        if channels or any(r.get('stackup_table') for r in self.rows):result.insert(len(views.G.PARENT_COLUMNS),('alignment.layer','对照层序',160))
        self._all_columns=result;self._column_cache_key=None

    def _kind(self,key):
        if key=='alignment.layer':return 'alignment'
        return super()._kind(self._canonical_column(key))

    def _compact_hidden(self):
        if 'hidden' in self.presentation:return set(self.presentation['hidden'])
        auxiliaries={'source','source_pdf','review_md','method','minimum','maximum','pixels','remark','source_row','source_line','raw_ocr_line'}
        return {k for k,_,_ in getattr(self,'_comparison_columns',[]) if k.rsplit('.',1)[-1] in auxiliaries}

    def _visible_columns(self):
        # The former parent-only collapse is now part of the single compact template.
        cols=[c for c in super()._visible_columns() if self._canonical_column(c[0]) not in self.hidden_columns]
        if self.presentation.get('mode')!='compact':return cols
        hidden=self._compact_hidden()
        return [c for c in cols if self._canonical_column(c[0]) not in hidden and self._kind(c[0])+'::*' not in hidden]

    def _build_ui(self):
        super()._build_ui()
        self.project_details.set(True)
        for widget in self.winfo_children():
            self._remove_old_collapse(widget)
        # Find the existing toolbar by its command-bar container, avoiding root row changes.
        toolbar=next(w for w in self.winfo_children() if isinstance(w,ttk.Frame) and int(w.grid_info().get('row',-1))==0 and w is not getattr(self,'workspace_sidebar',None))
        title=next(w for w in toolbar.winfo_children() if isinstance(w,ttk.Frame) and int(w.grid_info().get('row',-1))==0)
        self.mode_var=tk.StringVar(self,value=self.presentation.get('mode','detailed'))
        for value,label in [('detailed','详细'),('compact','简洁')]:
            control=ttk.Radiobutton(title,text=label,variable=self.mode_var,value=value,command=self._change_presentation)
            control.pack(side='left',padx=(12,0));control.bind('<Button-3>',lambda e:self._open_compact_settings())
        command_button(title,'配置简洁模式',self._open_compact_settings).pack(side='left',padx=8)
        self.hidden_filter_var=tk.StringVar(self)
        ttk.Label(title,textvariable=self.hidden_filter_var,style='Muted.TLabel').pack(side='left')
        command_button(title,'清除隐藏字段筛选',self._clear_hidden_filters).pack(side='left',padx=4)
        controls=list(title.winfo_children())
        title.bind('<Configure>',lambda e:flow_layout(title,controls),add='+')
        title.after_idle(lambda:flow_layout(title,controls))

    def _remove_old_collapse(self,widget):
        for child in widget.winfo_children():
            if isinstance(child,ttk.Checkbutton) and child.cget('text')=='展开项目属性':child.grid_remove()
            else:self._remove_old_collapse(child)

    def _save_presentation(self):
        state=self.store.get_state('view',{})
        self.store.set_state('view',{**state,'presentation':{**state.get('presentation',{}),**self.presentation}})

    def _change_presentation(self):
        self._finish_edit();self.presentation['mode']=self.mode_var.get()
        self._save_presentation();self._column_cache_key=None;self._draw()

    def _reset_view(self):
        self.presentation['mode']='detailed'
        if hasattr(self,'mode_var'):self.mode_var.set('detailed')
        result=super()._reset_view();self._save_manual_hidden();return result

    def _open_compact_settings(self):
        win=tk.Toplevel(self);win.title('配置简洁模式 · 勾选表示隐藏');win.transient(self);clamp_window(win,650,610)
        ttk.Label(win,text='搜索类别或栏目 · 勾选表示简洁模式中隐藏').pack(anchor='w',padx=12,pady=(8,0))
        original=copy.deepcopy(self.presentation)
        query=tk.StringVar(win);ttk.Entry(win,textvariable=query).pack(fill='x',padx=12,pady=8)
        body=ttk.Frame(win);body.pack(fill='both',expand=True,padx=12)
        tree=ttk.Treeview(body,show='tree',selectmode='browse');tree.pack(side='left',fill='both',expand=True)
        win.compact_tree=tree
        scroll=ttk.Scrollbar(body,command=tree.yview);scroll.pack(side='right',fill='y');tree.configure(yscrollcommand=scroll.set)
        selected=self._compact_hidden();columns={k:l for k,l,_ in self._comparison_columns};columns['alignment.layer']='对照层序'
        groups={self._kind(k) for k in columns}
        def render(*_):
            tree.delete(*tree.get_children());word=query.get().casefold()
            for kind in sorted(groups):
                name=self._region_name(kind);children=[(k,l) for k,l in columns.items() if self._kind(k)==kind and (not word or word in (name+l).casefold())]
                if not children:continue
                parent=kind+'::*';tree.insert('','end',iid=parent,text=('☑ ' if parent in selected else '☐ ')+name,open=True)
                for key,label in children:tree.insert(parent,'end',iid=key,text=('☑ ' if key in selected or parent in selected else '☐ ')+label)
        def toggle(event=None):
            mouse=event is not None and event.type==tk.EventType.ButtonPress
            if mouse and 'indicator' in tree.identify_element(event.x,event.y):return
            iid=tree.identify_row(event.y) if mouse else next(iter(tree.selection()),'')
            if not iid:return
            if iid.endswith('::*'):
                kind=iid[:-3];children={k for k in columns if self._kind(k)==kind}
                if iid in selected:selected.discard(iid);selected.difference_update(children)
                else:selected.add(iid);selected.update(children)
            else:
                parent=self._kind(iid)+'::*'
                if parent in selected:selected.discard(parent);selected.update(k for k in columns if self._kind(k)==self._kind(iid))
                if iid in selected:selected.remove(iid)
                else:selected.add(iid)
            render();tree.selection_set(iid);tree.focus(iid);tree.focus_set();return 'break'
        tree.bind('<Button-1>',toggle);tree.bind('<space>',toggle);query.trace_add('write',render)
        preview=tk.StringVar(win)
        def show_preview():
            preview.set('简洁模式将保留 '+str(sum(k not in selected and self._kind(k)+'::*' not in selected for k in columns))+' 类栏目')
            self.presentation.update(mode='compact',hidden=sorted(selected));self.mode_var.set('compact');self._column_cache_key=None;self._draw()
        ttk.Label(win,textvariable=preview,style='Muted.TLabel').pack(fill='x',padx=12)
        actions=ttk.Frame(win,padding=12);actions.pack(fill='x')
        def all_items(hide):
            selected.clear()
            if hide:selected.update(columns);selected.update(k+'::*' for k in groups)
            render();show_preview()
        def reset():
            saved=self.presentation.pop('hidden',None);selected.clear();selected.update(self._compact_hidden())
            if saved is not None:self.presentation['hidden']=saved
            render();show_preview()
        def save():
            self.presentation['hidden']=sorted(selected);self._save_presentation();self._column_cache_key=None;self._draw();win.destroy()
        for label,callback in [('全部隐藏',lambda:all_items(True)),('取消全选',lambda:all_items(False)),('恢复默认',reset),('预览',show_preview),('保存',save)]:command_button(actions,label,callback).pack(side='left',padx=3)
        def cancel():
            self.presentation=original;self.mode_var.set(original.get('mode','detailed'));self._column_cache_key=None;self._draw();win.destroy()
        win.protocol('WM_DELETE_WINDOW',cancel);win.bind('<Escape>',lambda e:cancel());render();self.theme_manager.decorate(win)
        return win

    def _region_name(self,kind):return '叠层对照层序' if kind=='alignment' else 'PCB基本信息' if kind=='parent' else views.VIEW_NAMES[kind]

    def _flatten_rows(self):
        if self.active_view not in ('all','stack','image_stack'):return super()._flatten_rows()
        signature=(id(self.filtered_rows),self.active_view,id(self._all_columns),getattr(self,'_layout_version',0))
        if getattr(self,'_projection_signature',None)==signature:
            self.visual_rows=self._projection_rows;return
        visual=[]
        for number,row in enumerate(self.filtered_rows,1):
            available={t['table_id']:t for t in row.get('image_stack_tables',[])}
            mapping={c:available[t['table_id']] for c,t in self._channel_tables.get(row['row_id'],{}).items() if t['table_id'] in available}
            self._channel_tables[row['row_id']]=mapping
            data={kind:self._items(row,kind) for kind in ('stack','hole','mask','image_stack','image_via')}
            slots,conflict=aligned_rows(row,data['stack'],mapping)
            if self.active_view!='all':slots=[slot for slot in slots if slot[0]!='未定位记录' or any(item and key.split('@')[0]==self.active_view for key,item in slot[2].items())]
            active=list(data) if self.active_view=='all' else [self.active_view]
            size=max([len(slots)]+[len(data[k]) for k in active if k not in ('stack','image_stack')]+[1]);start=len(visual)
            for i in range(size):
                layer,sub,children=slots[i] if i<len(slots) else ('',i,{})
                children={**{k:values[i] if i<len(values) else None for k,values in data.items() if k not in ('stack','image_stack')},**children}
                visual.append(dict(row=row,stack=children.get('stack') or {},stack_index=i,children=children,layer_key=layer,layer_sub=sub,
                    layer_conflict=conflict,group_start=start,group_size=size,group_number=number,first=i==0))
        self.visual_rows=visual
        self._projection_rows=visual;self._projection_source=self.filtered_rows;self._projection_signature=signature

    def _child(self,idx,key):
        if key.startswith('image_stack@'):return self.visual_rows[idx]['children'].get(key.rsplit('.',1)[0])
        if key.startswith('image_stack.'):
            return next((v for k,v in self.visual_rows[idx]['children'].items() if k.startswith('image_stack@') and v),None)
        return super()._child(idx,key)

    def _cell_value(self,idx,key):
        if key=='alignment.layer':
            v=self.visual_rows[idx];return v.get('layer_key','')+(' · 层数不一致' if v.get('layer_conflict') else '')
        return super()._cell_value(idx,key)

    def _cell_key(self,idx,key):
        if key=='alignment.layer':return f"{self.visual_rows[idx]['row']['row_id']}|alignment|{idx}|alignment.layer"
        if self._kind(key)=='parent':return super()._cell_key(idx,key)
        item=self._child(idx,key);v=self.visual_rows[idx]
        blank=f"blank:{v.get('layer_key',v['stack_index'])}:{v.get('layer_sub',0)}:{key.rsplit('.',1)[0] if '@' in key else self._kind(key)}"
        return f"{v['row']['row_id']}|{self._kind(key)}|{item['item_id'] if item else blank}|{self._canonical_column(key)}"

    def _resolve_cell_key(self,cell):
        rid,kind,iid,field=cell.split('|')
        if kind in ('parent','alignment'):return super()._resolve_cell_key(cell)
        if iid.startswith('blank:'):
            _,layer,sub,prefix=iid.split(':',3)
            idx=getattr(self,'_display_slot_index',{}).get((rid,layer,sub))
            return idx,prefix+'.'+field.rsplit('.',1)[-1] if '@' in prefix else field
        return getattr(self,'_display_cell_index',{}).get(cell,(None,field))

    def _index_display_cells(self):
        groups={}
        for key,_,_ in self._all_columns:
            if self._kind(key) in ('parent','alignment'):continue
            prefix=key.rsplit('.',1)[0] if '@' in key else self._kind(key)
            groups.setdefault(prefix,[]).append(key)
        self._display_cell_index={};self._display_slot_index={}
        for i,v in enumerate(self.visual_rows):
            self._display_slot_index[(v['row']['row_id'],str(v.get('layer_key',v['stack_index'])),str(v.get('layer_sub',0)))]=i
            for prefix,item in v['children'].items():
                if item:
                    for key in groups.get(prefix,[]):self._display_cell_index[self._cell_key(i,key)]=(i,key)

    def _linked_visual_indices(self):
        link=getattr(self,'image_link',None)
        if not link:return []
        return [i for i,v in enumerate(self.visual_rows) if v['row']['row_id']==link['rid'] and
                any(item and item.get('item_id') in link['rows'] for k,item in v['children'].items() if k.split('@')[0]==link['kind'])]

    def _draw_image_link(self):
        self.canvas.delete('image_link');link=getattr(self,'image_link',None)
        if not link:return
        prefixes={kind for row in self.visual_rows if row['row']['row_id']==link['rid'] for kind,item in row['children'].items()
                  if item and item.get('_table',{}).get('table_id')==link['table_id'] and kind.split('@')[0]==link['kind']}
        positions=[p for p in self._column_positions() if p[0].rsplit('.',1)[0] in prefixes]
        if not positions:return
        left=min(p[2] for p in positions);right=max(p[2]+p[3] for p in positions)
        top=self.canvas.canvasy(0);bottom=top+self.canvas.winfo_height()
        for idx in self._linked_visual_indices():
            if self._row_top(idx)>bottom or self._row_top(idx+1)<top:continue
            self.canvas.create_rectangle(left+1,self._row_top(idx)+1,right-1,self._row_top(idx+1)-1,outline=views.G.SELECT_OUTLINE,width=2,dash=(5,2),tags='image_link')

    def _hide_selected_columns(self):
        for cell in self.selection:
            idx,key=self._resolve_cell_key(cell)
            if idx is not None:self.hidden_columns.add(key)
        self._column_cache_key=None;self._save_manual_hidden();self._draw()

    def _save_manual_hidden(self):
        self.presentation.setdefault('manual_hidden',{})[self.active_view]=sorted(self.hidden_columns)
        self._save_presentation()

    def _hide_column(self,key):
        super()._hide_column(key);self._save_manual_hidden()

    def _restore_hidden_columns(self):
        super()._restore_hidden_columns();self._save_manual_hidden()

    def _switch_view(self,kind):
        self._save_manual_hidden();super()._switch_view(kind)
        self.hidden_columns=set(self.presentation.get('manual_hidden',{}).get(kind,[]))
        self._column_cache_key=None;self._draw()

    def _get_value(self,item,kind,field):
        if kind=='alignment':return item.get('layer','') if item else ''
        return super()._get_value(item,kind,self._canonical_column(field))
    def _put_value(self,item,kind,field,value):return super()._put_value(item,kind,self._canonical_column(field),value)

    def _start_edit(self,idx,key):
        if key=='alignment.layer':return
        return super()._start_edit(idx,key)

    def _column_items(self,row,key):
        if key=='alignment.layer':return [{'layer':k} for k in {s[0] for s in aligned_rows(row,self._items(row,'stack'),self._channel_tables.get(row['row_id'],{}))[0]}]
        if key.startswith('image_stack@'):
            channel=key.rsplit('.',1)[0].split('@',1)[1]
            return self._channel_tables.get(row['row_id'],{}).get(channel,{}).get('rows',[])
        return self._items(row,self._kind(key))

    def _column_value_for_row(self,row,key):
        if self._kind(key)=='parent':return super()._column_value_for_row(row,key)
        return ' / '.join(self._get_value(i,self._kind(key),key) for i in self._column_items(row,key))

    def _filter_values(self,key):
        if self._kind(key)=='parent':return super()._filter_values(key)
        return sorted({self._filter_token(i,key) for row in self.rows for i in self._column_items(row,key)})

    def _data_color(self,kind):return views.G.SOURCE_BG if kind=='alignment' else super()._data_color(kind)

    def _header_h(self):return 3*max(24,int(views.G.HEADER_H*self.zoom))

    def _column_positions(self):
        # Cache keys in the legacy grid do not include channel count or compact settings.
        signature=(self.presentation.get('mode'),tuple(self.presentation.get('hidden',[])),tuple(self._channel_labels))
        if getattr(self,'_presentation_signature',None)!=signature:self._column_cache_key=None;self._presentation_signature=signature
        return super()._column_positions()

    def _draw_header(self):
        height=self._header_h();tier=height/3;groups={};regions={}
        self.header.create_rectangle(0,0,views.G.INDEX_W,height,fill=views.G.HEADER_BG,outline=views.G.GRID)
        self.header.create_text(views.G.INDEX_W/2,height/2,text='#',fill=views.G.TEXT,font=self._header_font())
        for key,label,x,w in self._column_positions():
            kind=self._kind(key);fill=views.G.PARENT_BG if kind=='parent' else self._data_color(kind)
            channel=key.rsplit('.',1)[0] if '@' in key else kind
            for target,name in ((groups,channel),(regions,kind)):
                target.setdefault(name,[x,x+w,fill])[1]=x+w
            color=views.G.FILTER_BG if key in self.filters else fill
            self.header.create_rectangle(x,2*tier,x+w,height,fill=color,outline=views.G.GRID)
            marker=(' *' if key in self.filters else '')+(' ▼' if self.sort_reverse else ' ▲') if key==self.sort_key else (' *' if key in self.filters else '')
            self.header.create_text(x+6,2.5*tier,text=self._clip_text(label+marker,w),anchor='w',font=self._header_font(),fill=foreground_for(color,views.G.TEXT))
        for bounds,y,title in [(v,0,self._region_name(k)) for k,v in regions.items()]+[(v,tier,self._channel_labels[k.split('@',1)[1]] if '@' in k else self._region_name(k)) for k,v in groups.items()]:
            left,right,color=bounds;self.header.create_rectangle(left,y,right,y+tier,fill=color,outline=views.G.GRID)
            a=max(left,self.header.canvasx(0));b=min(right,self.header.canvasx(self.header.winfo_width()))
            if b>a:self.header.create_text((a+b)/2,y+tier/2,text=self._clip_text(title,b-a),font=self._header_font(),fill=foreground_for(color,views.G.TEXT))

    def _hidden_filters(self):
        shown={c[0] for c in self._visible_columns()};return set(self.filters)-shown

    def _draw(self):
        super()._draw()
        if hasattr(self,'hidden_filter_var'):self.hidden_filter_var.set('隐藏字段筛选 '+str(len(self._hidden_filters())) if self._hidden_filters() else '')

    def _clear_hidden_filters(self):
        for key in self._hidden_filters():self.filters.pop(key,None)
        self._apply_filters()

    def _export_rows_for_table(self):
        hidden=self.hidden_columns;mode=self.presentation.get('mode','detailed')
        try:
            if getattr(self,'_export_full_columns',False):self.hidden_columns=set();self.presentation['mode']='detailed'
            cols=self._visible_columns();self._flatten_rows()
        finally:self.hidden_columns=hidden;self.presentation['mode']=mode
        headers=[self._region_name(self._kind(k))+' / '+(self._channel_labels[k.rsplit('.',1)[0].split('@',1)[1]]+' / ' if '@' in k else '')+label for k,label,w in cols]
        return headers,[[self._cell_value(i,k) if k not in views.G.PARENT_KEYS or v['first'] else '' for k,l,w in cols] for i,v in enumerate(self.visual_rows)]

    def _export_office_table(self):
        visible=messagebox.askyesnocancel('导出表格','是：导出当前可见表格\n否：导出当前页面完整字段（包括隐藏行列）\n取消：返回',parent=self)
        if visible is None:return
        self._export_full_columns=not visible
        try:return super()._export_office_table()
        finally:self._export_full_columns=False;self._draw()

    def _write_xlsx(self,path,headers,rows):
        super()._write_xlsx(path,headers,rows)
        from table_export import merged_xlsx_headers
        merged_xlsx_headers(path,headers)

    def _write_word_doc(self,path,headers,rows):
        from table_export import write_word_bands
        write_word_bands(path,headers,rows)
