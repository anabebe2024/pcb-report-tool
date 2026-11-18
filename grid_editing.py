"""Grid editing and sizing in logical pixels; measurements and managed paths stay separate."""
import bisect,copy,math,uuid
import tkinter as tk
from tkinter import messagebox
from tkinter.font import Font
import measurement_ui as views
from measurement_units import scalar_um,normalize

TABLE_KEYS={'hole':'hole_copper_tables','mask':'solder_mask_tables','image_stack':'image_stack_tables','image_via':'image_via_tables'}


class GridEditingMixin:
    def __init__(self):
        self.grid_dimensions={};self._row_offsets=[0];self._resizing=None
        self.axis_selection=None;self.axis_anchor=None;self.axis_items=set()
        super().__init__()

    def _load_all(self):
        super()._load_all()
        self.grid_dimensions=copy.deepcopy(self.store.get_state('view',{}).get('grid_dimensions',{}))
        for row in self.rows:
            for kind in ('image_stack','image_via'):
                for saved in self.overrides['manual_rows'].get(f"{row['row_id']}|{kind}",[]):
                    tables=row.setdefault(TABLE_KEYS[kind],[])
                    table=next((t for t in tables if t['table_id']==saved['table_id']),None)
                    if table is None:
                        table=copy.deepcopy(saved['table']);table['rows']=[];tables.append(table)
                    item=copy.deepcopy(saved['item'])
                    if item['item_id'] in self.overrides['deleted_rows'].get(f"{row['row_id']}|{kind}",[]):continue
                    for field,entry in self.overrides['cells'].items():
                        if field.split('|')[:3]==[row['row_id'],kind,item['item_id']]:self._put_value(item,kind,field.split('|')[-1],entry['value'])
                    if not any(i['item_id']==item['item_id'] for i in table['rows']):table['rows'].append(item)

        self._build_columns()

    def _grid_state(self):return self.grid_dimensions.setdefault(self.active_view,{'columns':{},'rows':{}})

    def _switch_view(self,kind):
        self.axis_selection=None;self.axis_items=set();self.axis_anchor=None
        return super()._switch_view(kind)

    def _save_grid(self):
        state=self.store.get_state('view',{});self.store.set_state('view',{**state,'grid_dimensions':self.grid_dimensions})

    def _visible_columns(self):
        saved=self._grid_state()['columns']
        return [(key,label,saved.get(key,saved.get(self._canonical_column(key),width))) for key,label,width in super()._visible_columns()]

    def _row_tokens(self,idx):
        visual=self.visual_rows[idx];rid=visual['row']['row_id']
        if visual.get('layer_key'):
            current=f"{rid}|layer|{visual['layer_key']}|{visual.get('layer_sub',0)}"
            legacy=[f"{rid}|{kind.split('@')[0]}|{item['item_id']}" for kind,item in visual['children'].items() if item]
            return [current]+legacy
        keys=[f"{rid}|{kind}|{item['item_id']}" for kind,item in visual['children'].items() if item and (self.active_view=='all' or self.active_view==kind.split('@')[0])]
        return keys or [rid+'|empty']

    def _flatten_rows(self):
        super()._flatten_rows()
        hidden=set() if getattr(self,'_export_full_columns',False) else set(self._grid_state().get('hidden_rows',[]))
        signature=(id(self.visual_rows),tuple(sorted(hidden)),self.zoom,tuple(sorted(self._grid_state()['rows'].items())))
        if getattr(self,'_row_layout_signature',None)==signature:
            self.visual_rows=self._row_layout_visual;return
        if hidden:
            self.visual_rows=[dict(v) for idx,v in enumerate(self.visual_rows) if not hidden.intersection(self._row_tokens(idx))]
            start=0
            while start<len(self.visual_rows):
                end=start+1
                while end<len(self.visual_rows) and self.visual_rows[end]['row']['row_id']==self.visual_rows[start]['row']['row_id']:end+=1
                for idx in range(start,end):self.visual_rows[idx].update(group_start=start,group_size=end-start,first=idx==start)
                start=end
        saved=self._grid_state()['rows'];offsets=[0]
        for idx in range(len(self.visual_rows)):
            logical=max([saved.get(key,views.G.ROW_H) for key in self._row_tokens(idx)])
            offsets.append(offsets[-1]+max(18,int(logical*self.zoom)))
        self._row_offsets=offsets
        if hasattr(self,'_index_display_cells'):self._index_display_cells()
        self._row_layout_signature=signature;self._row_layout_visual=self.visual_rows

    def _row_top(self,idx):return self._row_offsets[max(0,min(idx,len(self._row_offsets)-1))]

    def _row_at(self,y):return bisect.bisect_right(self._row_offsets,y)-1

    def _draw_header(self):
        super()._draw_header()
        if self.axis_selection=='column':
            for key,_,x,width in self._column_positions():
                if key in self.axis_items:self.header.create_rectangle(x+1,self._header_h()/2+1,x+width-1,self._header_h()-1,outline=views.G.SELECT_OUTLINE,width=2)

    def _cell_value(self,idx,key):
        if key=='source_pdf':
            entry=self.overrides.get('cells',{}).get(self._cell_key(idx,key))
            if entry:return str(entry.get('value',''))
        return super()._cell_value(idx,key)

    def _clip_text(self,value,width):
        text=str(value or '').replace('\n',' ');font_key=self._font()
        if getattr(self,'_clip_font_key',None)!=font_key:
            self._clip_font_key=font_key;self._clip_font=Font(self,font=font_key);self._clip_cache={}
            self._clip_linespace=self._clip_font.metrics('linespace')
        key=(text,width)
        if key not in self._clip_cache:
            limit=max(0,width-12);font=self._clip_font
            if font.measure(text)<=limit:shown=text
            else:
                lo,hi=0,len(text)
                while lo<hi:
                    mid=(lo+hi+1)//2
                    if font.measure(text[:mid]+'…')<=limit:lo=mid
                    else:hi=mid-1
                shown=text[:lo]+'…'
            if len(self._clip_cache)>4096:self._clip_cache.clear()
            self._clip_cache[key]=shown
        return self._clip_cache[key]

    def _build_ui(self):
        super()._build_ui()
        self.header.bind('<Button-1>',self._grid_header_press)
        self.header.bind('<B1-Motion>',self._grid_motion)
        self.header.bind('<ButtonRelease-1>',self._grid_release)
        self.header.bind('<Double-1>',self._grid_header_auto)
        self.header.bind('<Motion>',lambda e:self.header.configure(cursor='sb_h_double_arrow' if self._column_edge(e) else ''))
        self.canvas.bind('<ButtonRelease-1>',self._grid_release)
        self.canvas.bind('<Button-3>',self._grid_context)
        self.canvas.bind('<Motion>',lambda e:self.canvas.configure(cursor='sb_v_double_arrow' if self._row_edge(e) is not None else ''))

    def _grid_cell_text(self,value,width,height):
        lines=str(value or '').splitlines() or ['']
        self._clip_text('',width)
        count=max(1,int((height-6)/self._clip_linespace))
        shown=[self._clip_text(line,width) for line in lines[:count]]
        if len(lines)>count:shown[-1]=self._clip_text(lines[count-1]+' …',width)
        return '\n'.join(shown)

    def _column_edge(self,event):
        x=self.header.canvasx(event.x)
        return next((key for key,_,left,width in self._column_positions() if abs(x-left-width)<=5),None)

    def _row_edge(self,event):
        if event.x>views.G.INDEX_W:return None
        y=self.canvas.canvasy(event.y);idx=self._row_at(y+5)
        return idx-1 if 0<idx<=len(self.visual_rows) and abs(y-self._row_top(idx))<=5 else None

    def _grid_header_press(self,event):
        key=self._column_edge(event)
        if key:
            self._finish_edit();width=next(w for k,_,_,w in self._column_positions() if k==key)
            self._resizing=('column',key,event.x,width/self.zoom);return 'break'
        key=self._hit_header(event)
        if key:self._select_axis('column',key,event)
        return 'break'

    def _select_axis(self,axis,target,event):
        self._finish_edit()
        choices=[c[0] for c in self._visible_columns()] if axis=='column' else [tuple(self._row_tokens(i)) for i in range(len(self.visual_rows))]
        ctrl=bool(event.state&4);shift=bool(event.state&1)
        if shift and self.axis_selection==axis and self.axis_anchor in choices:
            a,b=choices.index(self.axis_anchor),choices.index(target);selected=set(choices[min(a,b):max(a,b)+1])
            if ctrl:selected|=self.axis_items
        elif ctrl and self.axis_selection==axis:
            selected=self.axis_items^{target};self.axis_anchor=target
        else:selected={target};self.axis_anchor=target
        self.axis_selection=axis;self.axis_items=selected
        keys=[c[0] for c in self._visible_columns()]
        self.selection={self._cell_key(i,k) for i in range(len(self.visual_rows)) for k in keys
                        if (k in selected if axis=='column' else tuple(self._row_tokens(i)) in selected)}
        self._draw()

    def _hide_selected_columns(self):
        if self.axis_selection=='row':
            hidden=set(self._grid_state().get('hidden_rows',[]))
            hidden.update(token for tokens in self.axis_items for token in tokens)
            self._grid_state()['hidden_rows']=sorted(hidden);self._save_grid()
        elif self.axis_selection=='column':self.hidden_columns.update(self.axis_items)
        else:return super()._hide_selected_columns()
        self.axis_selection=None;self.axis_items=set();self.selection.clear();self._column_cache_key=None;self._draw()
        self._save_manual_hidden()

    def _hide_column(self,key):
        if self.axis_selection=='column' and key in self.axis_items:return self._hide_selected_columns()
        return super()._hide_column(key)

    def _restore_hidden_columns(self):
        self._grid_state()['hidden_rows']=[];self._save_grid()
        return super()._restore_hidden_columns()

    def _reset_view(self):
        self._grid_state()['hidden_rows']=[];self._save_grid()
        self.axis_selection=None;self.axis_items=set()
        return super()._reset_view()

    def _cell_click(self,event):
        idx=self._row_edge(event)
        if idx is not None:
            self._finish_edit();self._resizing=('row',idx,event.y,(self._row_top(idx+1)-self._row_top(idx))/self.zoom);return 'break'
        idx=self._row_at(self.canvas.canvasy(event.y))
        if self.canvas.canvasx(event.x)<views.G.INDEX_W and 0<=idx<len(self.visual_rows):
            self._select_axis('row',tuple(self._row_tokens(idx)),event);return 'break'
        self.axis_selection=None;self.axis_items=set()
        return super()._cell_click(event)

    def _cell_drag(self,event):
        if self._resizing:return self._grid_motion(event)
        if self.axis_selection:return 'break'
        return super()._cell_drag(event)

    def _grid_motion(self,event):
        if not self._resizing:return
        kind,key,start,size=self._resizing
        value=size+((event.x if kind=='column' else event.y)-start)/self.zoom
        if kind=='column':self._grid_state()['columns'][key]=max(48,min(1600,value));self._column_cache_key=None
        else:
            for token in self._row_tokens(key):self._grid_state()['rows'][token]=max(20,min(400,value))
        self._schedule_draw();return 'break'

    def _grid_release(self,event):
        if self._resizing:
            self._grid_motion(event);self._resizing=None;self._draw();self._save_grid();return 'break'

    def _grid_header_auto(self,event):
        key=self._column_edge(event)
        if not key:return
        font=Font(self,font=self._font());label=next(label for k,label,_ in self._visible_columns() if k==key)
        values=[label]+[self._cell_value(i,key) for i in range(len(self.visual_rows))]
        self._grid_state()['columns'][key]=max(48,min(1600,(max(font.measure(str(v).split('\n')[0]) for v in values)+20)/self.zoom))
        self._column_cache_key=None;self._resizing=None;self._draw();self._save_grid();return 'break'

    def _cell_double_click(self,event):
        idx=self._row_edge(event)
        if idx is not None:
            font=Font(self,font=self._font());lines=max([len(str(self._cell_value(idx,key)).splitlines()) for key,_,_ in self._visible_columns()]+[1])
            height=max(20,min(400,(font.metrics('linespace')*lines+10)/self.zoom))
            for token in self._row_tokens(idx):self._grid_state()['rows'][token]=height
            self._resizing=None;self._draw();self._save_grid();return 'break'
        hit=self._hit_cell(event)
        if hit:self._start_edit(*hit)

    def _restore_grid_size(self,idx,key):
        self._grid_state()['columns'].pop(key,None)
        for token in self._row_tokens(idx):self._grid_state()['rows'].pop(token,None)
        self._column_cache_key=None;self._draw();self._save_grid()

    def _grid_context(self,event):
        if self.canvas.canvasx(event.x)<views.G.INDEX_W:
            idx=self._row_at(self.canvas.canvasy(event.y))
            if not 0<=idx<len(self.visual_rows):return
            token=tuple(self._row_tokens(idx))
            if self.axis_selection!='row' or token not in self.axis_items:self._select_axis('row',token,event)
            menu=tk.Menu(self,tearoff=False)
            menu.add_command(label='隐藏所选行',command=self._hide_selected_columns)
            menu.add_command(label='锁定所选单元格',command=self._lock_selected_cells)
            menu.add_command(label='解锁所选单元格',command=self._unlock_selected_cells)
            menu.add_command(label='还原隐藏项',command=self._restore_hidden_columns)
            self.theme_manager.decorate(menu);menu.tk_popup(event.x_root,event.y_root);return
        hit=self._hit_cell(event)
        if not hit:return
        idx,key=hit;cell=self._cell_key(idx,key)
        if cell not in self.selection:
            self.axis_selection=None;self.axis_items=set();self.selection={cell};self.anchor_cell=hit;self.keyboard_cell=hit
        self._draw();menu=tk.Menu(self,tearoff=False)
        menu.add_command(label='编辑',state='disabled' if self._is_locked(cell) else 'normal',command=lambda:self._start_edit(idx,key))
        menu.add_command(label='解锁所选单元格' if self._is_locked(cell) else '锁定所选单元格',command=self._unlock_selected_cells if self._is_locked(cell) else self._lock_selected_cells)
        menu.add_command(label='隐藏所选行／列',command=self._hide_selected_columns)
        menu.add_command(label='配置简洁模式',command=self._open_compact_settings)
        if self._kind(key) in ('image_stack','image_via') and self._child(idx,key):
            menu.add_command(label='审查图片组',command=lambda:self._review_slice(self.visual_rows[idx]['row']['row_id'],self._kind(key),self._child(idx,key)))
        menu.add_separator();menu.add_command(label='恢复默认列宽与本行高度',command=lambda:self._restore_grid_size(idx,key))
        self.theme_manager.decorate(menu)
        menu.tk_popup(event.x_root,event.y_root)

    def _start_edit(self,idx,key):
        if key=='alignment.layer':return
        if self._is_locked(self._cell_key(idx,key)):
            messagebox.showinfo('单元格已锁定','请先解锁，再编辑。',parent=self);return
        left,width=next((left,width) for k,_,left,width in self._column_positions() if k==key)
        if left<self.canvas.canvasx(0) or left+width>self.canvas.canvasx(self.canvas.winfo_width()):self._xview('moveto',left/max(1,self._total_width()))
        if self._row_top(idx)<self.canvas.canvasy(0) or self._row_top(idx+1)>self.canvas.canvasy(self.canvas.winfo_height()):self._yview('moveto',self._row_top(idx)/max(1,self._row_top(len(self.visual_rows))))
        if key not in views.G.PARENT_KEYS and self._child(idx,key) is None:
            return views.G.LegacyPcbReportApp._start_edit(self,idx,key)
        return super()._start_edit(idx,key)

    def _create_grid_child(self,idx,key):
        self._layout_version=getattr(self,'_layout_version',0)+1
        row=self.visual_rows[idx]['row'];kind=self._kind(key);iid=uuid.uuid4().hex
        slot=self.visual_rows[idx].get('layer_key')
        if kind=='stack':
            item=self._new_stack_row(len(row.get('stackup_table',[]))+1);item.update(item_id=iid,manual=True)
            if slot and slot!='未定位记录':
                item['row_label']=slot;item['layer_type']='solder_mask' if slot.startswith('SolderMask') else 'dielectric' if slot.startswith('Dielectric') else 'metal'
                item['display_layer_key']=slot
            row.setdefault('stackup_table',[]).append(item);saved=copy.deepcopy(item)
        else:
            tables=row.setdefault(TABLE_KEYS[kind],[])
            channel=key.rsplit('.',1)[0].split('@',1)[1] if '@' in key else None
            table=self._channel_tables.get(row['row_id'],{}).get(channel) if channel else tables[-1] if tables else None
            if table is None:
                table=dict(table_id=uuid.uuid4().hex,kind=kind,title='人工补录',source_file='',sheet='人工补录',columns=[],rows=[])
                if channel:table.update(title=channel.rsplit(':',1)[0],display_channel=channel)
                if kind.startswith('image_'):table.update(files={},result={'kind':kind,'images':[],'manual_only':True,'layer_matching':{'state':'manual','statistics_allowed':True}})
                tables.append(table)
            item=dict(item_id=iid,manual=True,point='',unit='um',requirement='',status='',remark='',source_file='',sheet='人工补录',source_row='',values={},is_summary=False)
            if kind.startswith('image_'):item.update(group=table['title'],layer='',category='metal' if kind=='image_stack' else 'wall_unlocated',method='人工补录',acquisition_eligible=True,observations=[],geometry_um=None,image_id='',image_item_id='')
            if kind=='image_stack' and slot and slot!='未定位记录':
                from measurement_structure import layer_fields
                item.update(layer_fields(slot))
            table['rows'].append(item);saved={'table_id':table['table_id'],'table':{k:copy.deepcopy(v) for k,v in table.items() if k!='rows'},'item':copy.deepcopy(item)}
        self.overrides['manual_rows'].setdefault(f"{row['row_id']}|{kind}",[]).append(saved)
        if kind=='image_stack':self._build_columns()
        self._flatten_rows();cell=f"{row['row_id']}|{kind}|{iid}|{self._canonical_column(key)}"
        new_idx,_=self._resolve_cell_key(cell);self.selection={cell};self.keyboard_cell=self.anchor_cell=(new_idx,key)
        return new_idx

    def _set_cell_value(self,idx,key,value):
        self._layout_version=getattr(self,'_layout_version',0)+1
        candidate=self._candidate_cell(idx,key)
        if candidate:
            rid,table,cid=candidate
            from review_candidates import CandidateDraft
            draft=CandidateDraft(table,rid,self.overrides.get('cells',{}))
            try:draft.edit(cid,key.split('.')[-1],value,self.length_unit);self._save_candidate_table(draft)
            except ValueError as exc:messagebox.showwarning('候选编辑',str(exc),parent=self)
            return
        if key.split('.')[-1]=='unit':
            unit=normalize(value)
            if not unit:messagebox.showwarning('源单位无效','请输入明确的长度单位，如um、mm或mil。',parent=self);return
            value=unit
        if key=='source_pdf':
            self.visual_rows[idx]['row'][key]=value;self._store_cell_override(idx,key,value,self._is_locked(self._cell_key(idx,key)));return
        canonical=self._canonical_column(key)
        if canonical=='image_stack.layer':
            from measurement_structure import layer_fields
            try:layer_fields(value)
            except ValueError as exc:messagebox.showwarning('层序校验',str(exc),parent=self);return
        if canonical=='image_stack.category' and value not in ('metal','dielectric','solder_mask'):
            messagebox.showwarning('材料类别','请选择metal、dielectric或solder_mask。',parent=self);return
        if key not in views.G.PARENT_KEYS and self._child(idx,key) is None:
            if not str(value).strip():return
            if key.split('.')[-1] in ('measured','geometry_um','minimum','maximum','pixels') or key=='measured' or key.split('.')[-1].startswith('c') and key.split('.')[-1][1:].isdigit():
                number=scalar_um(value,self.length_unit)
                if number is None or number<0:
                    messagebox.showwarning('数值无效','请填写有效的非负数值。',parent=self);return
            idx=self._create_grid_child(idx,key)
        if canonical in ('image_stack.layer','image_stack.category'):
            from measurement_structure import layer_fields,conflicts
            item=self._child(idx,key);rid=self.visual_rows[idx]['row']['row_id'];table=self._image_table(rid,item['_table']['table_id'])
            try:
                fields=({'category':value} if key.endswith('.category') and item.get('manual') and not item.get('layer') else layer_fields(value if key.endswith('.layer') else item.get('layer','')))
                if key.endswith('.category') and value!=fields['category']:raise ValueError('材料类别必须与层名称对应；请先通过层名称同时修订类别和层号。')
                issues=conflicts([{**i,**fields} if i['item_id']==item['item_id'] else i for i in table['rows']],table.get('result',{}).get('expected_layers'))
                if issues:raise ValueError('；'.join(issues))
                prefix=key.rsplit('.',1)[0]
                if any(self._is_locked(self._cell_key(idx,prefix+'.'+field)) and item.get(field)!=setting for field,setting in fields.items()):raise ValueError('关联的层号或材料字段已锁定，请先解锁。')
            except ValueError as exc:
                messagebox.showwarning('层序校验',str(exc),parent=self);return
            for field,setting in fields.items():
                item[field]=setting;self._store_cell_override(idx,prefix+'.'+field,setting,self._is_locked(self._cell_key(idx,key)))
            return
        return super()._set_cell_value(idx,key,value)

    def _lock_selected_cells(self):
        selected=set();created={}
        for cell in list(self.selection):
            rid,kind,iid,field=cell.split('|')
            if kind=='alignment' or kind=='stack' and iid.startswith('blank:SolderMask-'):continue
            if iid.startswith('blank'):
                identity=(rid,kind,iid)
                if identity not in created:
                    idx,key=self._resolve_cell_key(cell)
                    if idx is None:continue
                    new_idx=self._create_grid_child(idx,key);created[identity]=self._child(new_idx,key)['item_id']
                cell='|'.join((rid,kind,created[identity],field))
            selected.add(cell)
        self.selection=selected
        self._candidate_locks(True)

    def _unlock_selected_cells(self):
        self._candidate_locks(False)

    def _candidate_cell(self,idx,key):
        if self._canonical_column(key) not in {f'{kind}.{field}' for kind in ('image_stack','image_via') for field in ('layer','layer_number','category','measured','geometry_um','unit','remark')}:return
        item=self._child(idx,key)
        if not item or not item.get('source_candidate_id'):return
        rid=self.visual_rows[idx]['row']['row_id'];table=self._image_table(rid,item['_table']['table_id'])
        if table.get('review_editor'):return rid,table,item['source_candidate_id']

    def _save_candidate_table(self,draft):
        from review_candidates import commit
        table=commit(self.store,draft)
        parent=next(r for r in self.rows if r['row_id']==draft.rid)
        field=TABLE_KEYS[draft.kind]
        parent[field]=[table if t['table_id']==table['table_id'] else t for t in parent[field]]
        self.overrides=self.store.get_state('overrides',{});self._apply_filters()

    def _candidate_locks(self,locked):
        from review_candidates import CandidateDraft
        remaining=set();drafts={}
        for cell in self.selection:
            idx,key=self._resolve_cell_key(cell)
            candidate=self._candidate_cell(idx,key) if idx is not None else None
            if not candidate:remaining.add(cell);continue
            rid,table,cid=candidate;identity=(rid,table['table_id'])
            if identity not in drafts:drafts[identity]=CandidateDraft(table,rid,self.overrides.get('cells',{}))
            drafts[identity].lock(cid,locked,[key.split('.')[-1]])
        original=set(self.selection)
        try:
            for draft in drafts.values():self._save_candidate_table(draft)
            self.selection=remaining
            if locked:super()._lock_selected_cells()
            else:super()._unlock_selected_cells()
        finally:self.selection=original
        self._draw()

    def _is_locked(self,cell_key):
        if super()._is_locked(cell_key):return True
        parts=cell_key.split('|')
        if len(parts)!=4 or parts[1] not in ('image_stack','image_via'):return False
        idx,key=self._resolve_cell_key(cell_key)
        item=self._child(idx,key) if idx is not None else None
        return bool(item and item.get('candidate_locks',{}).get(parts[-1].split('.')[-1]))

    def _update_preview(self,force=False):
        selected=self._selected_slice()
        if selected and not self._image_table(selected[0],selected[2]['_table']['table_id']).get('result',{}).get('images'):
            if getattr(self,'preview_visible',False):
                for tab in self.preview_tabs.tabs():
                    child=self.preview_tabs.nametowidget(tab);self.preview_tabs.forget(tab);child.destroy()
            return
        return super()._update_preview(force)

    def _review_slice(self,rid,kind,item):
        table=self._image_table(rid,item['_table']['table_id'])
        if table.get('result',{}).get('manual_only'):
            messagebox.showinfo('人工补录','此组没有原图，可直接在表格中编辑。',parent=self);return
        return super()._review_slice(rid,kind,item)
