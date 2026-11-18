"""Global length presentation, preserving source values and stable cell identities."""
import tkinter as tk
from tkinter import ttk,messagebox
from measurement_units import LABELS,SYMBOLS,normalize,length_text,dimension_field,display_um
from ui_design_system import command_button,clamp_window
import measurement_ui as views


class UnitDisplayMixin:
    length_unit='um'

    def _load_all(self):
        super()._load_all()
        indexed={}
        for key,entry in self.overrides.get('cells',{}).items():
            parts=key.split('|')
            if len(parts)==4 and entry.get('source_unit') and dimension_field(parts[3]):
                indexed.setdefault(tuple(parts[:3]),[]).append((parts[3],entry))
        for row in self.rows:
            for kind in ('stack','hole','mask','image_stack','image_via'):
                for item in self._items(row,kind):
                    for field,entry in indexed.get((row['row_id'],kind,item['item_id']),[]):
                        if kind in ('image_stack','image_via') and field.endswith('.measured') and not normalize(item.get('unit')) and normalize(entry['source_unit']):
                            item['unit']=entry['source_unit']
                        target='um' if field.split('.')[-1] in ('geometry_um','minimum','maximum') else item.get('unit','')
                        self._put_value(item,kind,field,length_text(entry['value'],entry['source_unit'],target,storage=True))
            self._refresh_derived_stack_fields(row)
        saved=self.store.get_state('view',{}).get('display_units',{})
        self.length_unit=normalize(saved.get('length','um')) or 'um'
        if hasattr(self,'length_unit_var'):self.length_unit_var.set(LABELS[self.length_unit])

    def _build_ui(self):
        super()._build_ui()
        for widget in self.winfo_children():
            if isinstance(widget,ttk.Label) and int(widget.grid_info().get('row',-1))==4:widget.grid_remove()
        footer=ttk.Frame(self,padding=(10,0,10,4));footer.grid(row=4,column=0,sticky='ew');footer.columnconfigure(0,weight=1)
        if hasattr(self,'workspace_sidebar'):footer.grid_configure(column=1)
        for widget in self.winfo_children():
            if isinstance(widget,ttk.Label) and str(widget.cget('text'))==views.G.COPYRIGHT_NOTICE:
                widget.grid_remove()
                copyright_label=ttk.Label(footer,text=views.G.COPYRIGHT_NOTICE,style='Muted.TLabel')
                copyright_label.grid(row=0,column=1,padx=16)
        status=ttk.Label(footer,textvariable=self.status_var);status.grid(row=0,column=0,sticky='w')
        ttk.Label(footer,text='长度单位').grid(row=0,column=2,padx=(8,4))
        self.length_unit_var=tk.StringVar(self,value=LABELS[self.length_unit])
        self.length_unit_control=ttk.Combobox(footer,textvariable=self.length_unit_var,values=list(LABELS.values()),state='readonly',width=12)
        self.length_unit_control.grid(row=0,column=3,sticky='e')
        self.length_unit_control.bind('<<ComboboxSelected>>',lambda e:self._set_length_unit(next(k for k,v in LABELS.items() if v==self.length_unit_var.get())))
        def layout_footer(event):
            narrow=event.width<900
            copyright_label.grid_configure(row=1 if narrow else 0,column=0 if narrow else 1,columnspan=4 if narrow else 1,
                                           padx=0 if narrow else 16,sticky='w' if narrow else '')
            status.configure(wraplength=max(120,event.width-(200 if narrow else 540)))
        footer.bind('<Configure>',layout_footer)

    def _set_length_unit(self,unit):
        chosen=normalize(unit)
        if not chosen:raise ValueError('未知长度单位')
        self._finish_edit();self.length_unit=chosen;self.length_unit_var.set(LABELS[chosen]);self._column_cache_key=None
        view=self.store.get_state('view',{});settings={**view.get('display_units',{}),'length':chosen}
        self.store.set_state('view',{**view,'display_units':settings})
        self._draw()
        for window in self.winfo_children():
            if getattr(window,'image_review',None):window.image_review.load(unit_only=True)
            elif getattr(window,'redraw_statistics',None):window.redraw_statistics()

    def _source_length_unit(self,idx,key):
        if key.split('.')[-1] in ('geometry_um','minimum','maximum'):return 'um'
        item=self._child(idx,key) or {}
        return normalize(item.get('unit',''))

    def _raw_cell_value(self,idx,key):
        if key.endswith('.geometry_um'):
            from image_statistics import resolve_geometry_um
            value=resolve_geometry_um(self._child(idx,key) or {})
            return '' if value is None else value
        if key.split('.')[-1] in ('minimum','maximum'):
            value=(self._child(idx,key) or {}).get(key.split('.')[-1])
            return '' if value is None else value
        return super()._cell_value(idx,key)

    def _cell_value(self,idx,key):
        if self._kind(key) in ('image_stack','image_via') and key.endswith('.measured'):
            from measurement_decision import pending,recommendation,positive
            item=self._child(idx,key) or {};entry=self.overrides.get('cells',{}).get(self._cell_key(idx,key))
            if pending(item,entry) and not item.get('replacement_applied'):
                value,unit=recommendation(item)
                if positive(value):
                    text=length_text(value,unit,self.length_unit) if normalize(unit) else str(round(value,3))+' '+unit
                    return text+'（仅候选）'
                return '无可用推荐值'
        raw=self._raw_cell_value(idx,key)
        if key.split('.')[-1]=='unit':
            return SYMBOLS[self.length_unit] if normalize(raw) else raw
        if dimension_field(key):
            source=self._source_length_unit(idx,key)
            if not source:
                from measurement_units import PATTERN
                match=PATTERN.fullmatch(str(raw))
                if match and normalize(match['unit']):source=normalize(match['unit'])
                elif match:
                    suffix='px' if (self._child(idx,key) or {}).get('unit')=='px' else '源单位未知'
                    return f'{raw} [{suffix}]'
            return length_text(raw,source,self.length_unit)
        return raw

    def _visible_columns(self):
        result=[]
        for key,label,width in super()._visible_columns():
            if dimension_field(key):
                symbol=SYMBOLS[self.length_unit]
                label=label.replace('(um)',f'({symbol})') if '(um)' in label else label+f' ({symbol})'
            result.append((key,label,width))
        return result

    def _set_cell_value(self,idx,key,value):
        item=self._child(idx,key) or {}
        candidate_cell=self._kind(key) in ('image_stack','image_via') and key.endswith('.measured') and item.get('decision',{}).get('status') in ('candidate','unavailable','excluded')
        source=None
        if dimension_field(key):
            if str(value)==str(self._cell_value(idx,key)):return
            source=self._source_length_unit(idx,key)
            if not source:
                if item.get('unit')=='px':source='px'
                else:messagebox.showwarning('源单位未知','请先双击单位列修订源单位，再录入长度。',parent=self);return
            if source!='px':value=length_text(value,self.length_unit,source,storage=True)
        if candidate_cell and str(value).strip():
            from measurement_decision import manual_entry
            if not manual_entry({'value':value}):
                messagebox.showwarning('尺寸无效','请填写有效的非负数值；候选标签不能作为数值保存。',parent=self);return
        super()._set_cell_value(idx,key,value)
        if source:self.overrides['cells'][self._cell_key(idx,key)]['source_unit']=source
        if candidate_cell and str(value).strip():
            from measurement_decision import confirmation_entry
            cell=self._cell_key(idx,key)
            self.overrides['cells'][cell]=confirmation_entry(self.overrides['cells'][cell],value,source,item['decision'],
                dict(source_image_id=item.get('image_id'),source_image_item_id=item.get('image_item_id'),source_image_filename=item.get('sheet','')))
            item['method']='人工修订';item['replacement_applied']=False
        if key.split('.')[-1]=='unit':
            prefix='|'.join(self._cell_key(idx,key).split('|')[:3])+'|'
            for cell,entry in self.overrides['cells'].items():
                if cell.startswith(prefix) and dimension_field(cell.split('|')[-1]) and cell.split('|')[-1].split('.')[-1] not in ('geometry_um','minimum','maximum'):
                    entry['source_unit']=normalize(value) or value

    def _lock_selected_cells(self):
        for key in self.selection:
            idx,field=self._resolve_cell_key(key)
            if idx is not None:
                entry={'value':self._raw_cell_value(idx,field),'locked':True}
                if self._kind(field) in ('image_stack','image_via') and field.endswith('.measured'):
                    from measurement_decision import pending
                    item=self._child(idx,field) or {}
                    if pending(item,self.overrides.get('cells',{}).get(key)):
                        entry['value']=item.get('values',{}).get('measured',{}).get('value') or ''
                if dimension_field(field) and self._source_length_unit(idx,field):entry['source_unit']=self._source_length_unit(idx,field)
                self.overrides['cells'][key]=entry
        self._save_overrides();self._draw()

    def _start_edit(self,idx,key):
        if key.split('.')[-1]!='unit':
            result=super()._start_edit(idx,key)
            if self._kind(key) in ('image_stack','image_via') and key.endswith('.measured') and getattr(self,'edit_widget',None):
                from measurement_decision import pending,recommendation
                item=self._child(idx,key) or {}
                if pending(item,self.overrides.get('cells',{}).get(self._cell_key(idx,key))):
                    value,unit=recommendation(item)
                    self.edit_widget.delete(0,'end')
                    self.edit_widget.insert(0,length_text(value,unit,self.length_unit) if value is not None and normalize(unit) else '' if value is None else str(value))
                    self.edit_widget.select_range(0,tk.END)
                    widget=self.edit_widget;initial=widget.get()
                    def finish_candidate(event):
                        if self.edit_widget is not widget or not widget.winfo_exists():return
                        if widget.get()!=initial:
                            self._set_cell_value(idx,key,widget.get());self._save_overrides()
                        self._finish_edit();self._draw()
                    widget.bind('<FocusOut>',finish_candidate)
            return result
        item=self._child(idx,key)
        if not item:return
        win=tk.Toplevel(self);win.title('修订源单位');win.transient(self);clamp_window(win,520,240,(400,220))
        ttk.Label(win,text='这里只修订原始数值的单位解释，不改变原始数字。\n全局显示单位由右下角选择；源单位修订会影响换算和统计。',padding=12).pack(fill='x')
        var=tk.StringVar(win,value=LABELS.get(normalize(item.get('unit')),str(item.get('unit',''))))
        ttk.Combobox(win,textvariable=var,values=list(LABELS.values()),state='readonly').pack(padx=12,pady=8,fill='x')
        def save():
            unit=next((k for k,v in LABELS.items() if v==var.get()),None)
            if not unit:return
            self._set_cell_value(idx,key,unit)
            self._save_overrides();self._draw();win.destroy()
        command_button(win,'保存源单位',save,primary=True).pack(pady=8)

    def _display_um(self,value):return display_um(value,self.length_unit)

    def _filter_token(self,item,key):
        raw=self._get_value(item,self._kind(key),key)
        source='um' if key.split('.')[-1] in ('geometry_um','minimum','maximum') else (item or {}).get('unit','')
        if not dimension_field(key) or not normalize(source) or not raw:return raw
        converted=length_text(raw,source,'um',storage=True)
        from measurement_units import PATTERN
        return converted+' μm' if PATTERN.fullmatch(converted) else raw

    def _filter_values(self,key):
        if not dimension_field(key):return super()._filter_values(key)
        return sorted({self._filter_token(item,key) for row in self.rows for item in self._items(row,self._kind(key))})

    def _filter_label(self,key,value):
        if dimension_field(key) and value.endswith(' μm'):
            return length_text(value,'um',self.length_unit)+' '+SYMBOLS[self.length_unit]
        return value or '(空)'
