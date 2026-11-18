"""Typed child-table views, stable edits and analysis for the offline PCB grid."""
from __future__ import annotations

import copy
import colorsys
import csv
import json
import math
import re
import tkinter as tk
import uuid
import zipfile
import shutil
from datetime import datetime
from pathlib import Path
from tkinter import ttk, colorchooser, filedialog, messagebox

import excel_dataset_builder as builder
from statistics_filters import MultiSelectDropdown, matches_selection, OPTION_LABELS
from image_statistics import row_sn_code
from measurement_units import scalar_um,display_um,SYMBOLS
from ui_design_system import DATA_LIGHT, foreground_for, contrast, command_button, icon_button
from measurement_data import KINDS, SCHEMA_VERSION, stable_id, extract_measurements

G = None
VIEW_NAMES = {"all":"总汇总表", "stack":"PCB叠层", "hole":"孔铜厚", "mask":"阻焊厚度", "image_stack":"图片叠层", "image_via":"图片过孔"}
DEFAULT_COLORS = dict(DATA_LIGHT)
SETTINGS_NAME = "pcb_view_settings.json"


def configure(module):
    global G
    G = module


def indexed_cells(cells):
    result={}
    for key,entry in cells.items():
        parts=key.split('|')
        if len(parts)==4:result.setdefault(tuple(parts[:3]),[]).append((parts[3],entry))
    return result


def resembles_lock_color(color):
    rgb=tuple(int(color[i:i+2],16) for i in (1,3,5))
    locked=tuple(int(G.LOCK_BG[i:i+2],16) for i in (1,3,5))
    hue,saturation,_=colorsys.rgb_to_hsv(*(v/255 for v in rgb))
    lock_hue=colorsys.rgb_to_hsv(*(v/255 for v in locked))[0]
    hue_difference=min(abs(hue-lock_hue),1-abs(hue-lock_hue))
    distance=math.dist(rgb,locked)
    return distance<20 or (hue_difference<0.08 and saturation>0.06 and distance<65)


class MeasurementViewsMixin:
    def __init__(self):
        self.active_view = "all"
        self.view_states = {}
        self.show_empty = None
        self._refreshing = False
        self.colors = dict(DEFAULT_COLORS)
        self._all_columns = []
        super().__init__()

    def _load_all(self):
        prepared=getattr(self,'_prepared_library_dataset',None)
        data = prepared if isinstance(prepared,dict) else self.store.dataset(include_history=False) if getattr(self,'store',None) else G.read_json(G.dataset_path())
        self.rows = data.get("rows", [])
        self.overrides = self.store.get_state('overrides',{}) if getattr(self,'store',None) else G.read_json(G.overrides_path()) if G.overrides_path().exists() else {}
        for name in ("cells", "rows", "stack_rows", "manual_rows", "deleted_rows"):
            self.overrides.setdefault(name, {})
        path = G.dataset_path().parent / SETTINGS_NAME
        if getattr(self,'store',None):
            self.colors.update(self.store.get_state('view',{}).get('colors',{}))
        elif path.exists():
            self.colors.update(G.read_json(path).get("colors", {}))
        self._remap_source_paths()
        self._remap_measurement_sources(data.get("portable_sources", {}))
        migration_errors=[]
        if data.get("schema_version",1)<SCHEMA_VERSION:
            source_root=Path(data.get("source_root") or G.packaged_source_root())
            for row in self.rows:
                missing=[name for name in KINDS.values() if name not in row]
                if not missing:continue
                seen=set()
                for value in row.get("source_files",[]) or [row.get("source_pdf","")]:
                    path=Path(value)
                    if not path.is_file():continue
                    try:
                        fingerprint=builder.file_fingerprint(path)
                        if fingerprint in seen:continue
                        seen.add(fingerprint)
                        try:relative=path.relative_to(G.packaged_source_root()).as_posix()
                        except ValueError:
                            try:relative=path.relative_to(source_root).as_posix()
                            except ValueError:relative=path.name
                        extracted=extract_measurements(path,relative)
                        for name in missing:row.setdefault(name,[]).extend(extracted[name])
                    except Exception as exc:migration_errors.append(f"{path.name}: {exc}")
                for name in missing:row.setdefault(name,[])
            # Persist migration before applying user overlays, keeping the original database available.
            backup=G.dataset_path().with_name(f"pcb_report_dataset_before_v2_{datetime.now():%Y%m%d_%H%M%S_%f}.json")
            shutil.copy2(G.dataset_path(),backup)
            data.update(schema_version=SCHEMA_VERSION,rows=copy.deepcopy(self.rows),migration_errors=migration_errors)
            G.write_json(G.dataset_path(),data)
        self._apply_derived_fields()
        self._migrate_old_overrides()
        cells = self.overrides["cells"]
        for row in self.rows:
            rid = row["row_id"]
            if rid in self.overrides["stack_rows"]:
                row["stackup_table"] = copy.deepcopy(self.overrides["stack_rows"][rid])
            occurrences={}
            for idx,item in enumerate(row.get("stackup_table", [])):
                label=(item.get("row_label", ""),item.get("layer_type", ""))
                occurrence=occurrences.get(label,0);occurrences[label]=occurrence+1
                item.setdefault("item_id", "")
                item["item_id"] = item["item_id"] or stable_id(rid, "stack", *label, occurrence)
                for field,_,_ in G.STACKUP_COLUMNS:
                    old = f"{rid}|stack|{idx}|{field}"
                    new = f"{rid}|stack|{item['item_id']}|{field}"
                    if old in cells:
                        cells.setdefault(new, cells.pop(old))
            for kind in KINDS:
                row.setdefault(KINDS[kind], [])
            # Old structure snapshots become explicit user rows to preserve prior work.
            if rid in self.overrides["stack_rows"]:
                self.overrides["manual_rows"].setdefault(f"{rid}|stack", copy.deepcopy(row["stackup_table"]))
                row["stackup_table"] = []
                del self.overrides["stack_rows"][rid]
            for kind in ("stack", "hole", "mask"):
                key = f"{rid}|{kind}"
                if kind == "stack":
                    row["stackup_table"] = [v for v in row.get("stackup_table",[]) if v["item_id"] not in self.overrides["deleted_rows"].get(key,[])]
                    known = {v["item_id"] for v in row["stackup_table"]}
                    row["stackup_table"].extend(copy.deepcopy(v) for v in self.overrides["manual_rows"].get(key,[]) if v["item_id"] not in known)
                else:
                    for table in row[KINDS[kind]]:
                        table["rows"] = [v for v in table["rows"] if v["item_id"] not in self.overrides["deleted_rows"].get(key,[])]
                    for saved in self.overrides["manual_rows"].get(key,[]):
                        table = next((t for t in row[KINDS[kind]] if t["table_id"] == saved["table_id"]), None)
                        if table is None:
                            table = copy.deepcopy(saved["table"])
                            table["rows"] = []
                            row[KINDS[kind]].append(table)
                        if not any(v["item_id"]==saved["item"]["item_id"] for v in table["rows"]):
                            table["rows"].append(copy.deepcopy(saved["item"]))
        if self._refreshing:
            cells = {k:v for k,v in cells.items() if v.get("locked") or self._is_manual_cell(k)}
            self.overrides["cells"] = cells
        indexed=indexed_cells(cells)
        for row in self.rows:
            for field,_,_ in G.PARENT_COLUMNS:
                key = f"{row['row_id']}|parent|0|{field}"
                if key in cells:
                    row[field] = cells[key].get("value", "")
            if not str(row.get("pcb_type") or "").strip():
                row["pcb_type"]="应用板"
                key=f"{row['row_id']}|parent|0|pcb_type"
                if key in cells:cells[key]["value"]="应用板"
            for kind in ("stack","hole","mask"):
                for item in self._items(row,kind):
                    for field,entry in indexed.get((row['row_id'],kind,item['item_id']),[]):
                        self._put_value(item,kind,field,entry.get('value',''))
            self._refresh_derived_stack_fields(row)
        self._build_columns()
        self.overrides["schema_version"] = SCHEMA_VERSION
        self._save_overrides()

    def _is_manual_cell(self,key):
        parts=key.split("|")
        if len(parts)!=4: return False
        for entry in self.overrides["manual_rows"].get("|".join(parts[:2]),[]):
            if (entry.get("item") or entry).get("item_id")==parts[2]: return True
        return False

    def _items(self,row,kind):
        if kind=="stack": return row.get("stackup_table",[])
        result=[]
        for table in row.get(KINDS[kind],[]):
            for item in table.get("rows",[]):
                item["_table"] = {k:v for k,v in table.items() if k!="rows"}
                result.append(item)
        return result

    def _remap_measurement_sources(self,mapping):
        if getattr(self,'store',None):return
        root=G.packaged_source_root()
        for row in self.rows:
            for key in ("source_pdf","review_md"):
                original=str(row.get(key) or "")
                rel=mapping.get(original)
                if rel and (root/rel).is_file():row[key]=str(root/rel)
            row["source_files"]=[str(root/mapping[p]) if p in mapping and (root/mapping[p]).is_file() else p for p in row.get("source_files",[])]
            for kind in KINDS:
                for table in row.get(KINDS[kind],[]):
                    source=str(table.get("source_file") or "")
                    rel=mapping.get(source) or table.get("source_relative")
                    path=root/rel if rel else None
                    if path and path.is_file():
                        table["source_file"]=str(path)
                        for item in table.get("rows",[]):item["source_file"]=str(path)

    def _remap_source_paths(self):
        if getattr(self,'store',None):return
        data=G.read_json(G.dataset_path())
        root=G.packaged_source_root()
        old_root=Path(data.get("source_root") or root)
        mapping=data.get("portable_sources",{})
        for row in self.rows:
            def resolve(value,primary=False):
                if not value:return value
                rel=mapping.get(value)
                if rel and (root/rel).is_file():return str(root/rel)
                try:relative=Path(value).relative_to(old_root)
                except ValueError:relative=Path(row.get("relative_path") or Path(value).name) if primary else Path(value).name
                if (root/relative).is_file():return str(root/relative)
                return value
            for key in ("source_pdf","review_md"):row[key]=resolve(str(row.get(key) or ""),True)
            row["source_files"]=[resolve(str(p)) for p in row.get("source_files",[])]
            if row.get("source_pdf"):row["document_dir"]=str(Path(row["source_pdf"]).parent)

    def _build_columns(self):
        hole={}
        for row in self.rows:
            for table in row.get("hole_copper_tables",[]):
                for col in table["columns"]: hole.setdefault(col["key"], col["label"])
        if not hole: hole={"c3":"PTH 测量1", "c5":"PTH 测量2", "c6":"PTH 测量3", "c7":"盲孔 测量1"}
        self._all_columns = list(G.PARENT_COLUMNS) + list(G.STACKUP_COLUMNS)
        self._all_columns += [("hole.point","测试点",85)] + [(f"hole.{k}",v,105) for k,v in sorted(hole.items(),key=lambda x:int(x[0][1:]))]
        self._all_columns += [("hole.unit","单位",65),("hole.source","来源",280),("hole.remark","备注",150)]
        self._all_columns += [("mask.point","测试点",85),("mask.requirement","要求",120),("mask.measured","实测结果",100),
                              ("mask.unit","单位",65),("mask.status","原始判定",95),("mask.source","来源",280),("mask.remark","备注",150)]
        self._column_cache_key = None

    def _build_ui(self):
        super()._build_ui()
        icon=G.dataset_path().parent/"pcb_report_logo.ico"
        if icon.is_file():
            try:self.iconbitmap(str(icon))
            except tk.TclError:pass
        # Place settings first while retaining the existing compact grouped toolbar.
        toolbar=self.winfo_children()[0]
        file_bar=toolbar.winfo_children()[0]
        for child in file_bar.winfo_children():
            info=child.grid_info()
            child.grid_configure(column=int(info["column"])+1)
            if child.cget("text")=="金属层厚度统计": child.configure(text="厚度统计")
        ttk.Button(file_bar,text="设置",command=self._open_color_settings).grid(row=0,column=0,padx=(0,6))
        search_bar=toolbar.winfo_children()[3]
        for child in search_bar.winfo_children():
            if isinstance(child,ttk.Label) and str(child.cget("textvariable"))==str(self.status_var):child.grid_remove()
        for child in self.winfo_children():
            if isinstance(child,ttk.Label) and child.cget("text")==G.COPYRIGHT_NOTICE:
                child.grid_configure(row=3)
        status=ttk.Label(self,textvariable=self.status_var,anchor="w",foreground=G.MUTED_TEXT)
        status.grid(row=4,column=0,sticky="ew",padx=10,pady=(0,4))
        bar=ttk.Frame(self,padding=(8,4))
        bar.grid(row=2,column=0,sticky="ew")
        icon_button(bar,'previous',lambda:self._page_step(-1),'上一个专项页面').pack(side="left")
        self.page_var=tk.StringVar(value=VIEW_NAMES[self.active_view])
        ttk.Label(bar,textvariable=self.page_var,width=14,anchor="center").pack(side="left")
        icon_button(bar,'next',lambda:self._page_step(1),'下一个专项页面').pack(side="left",padx=(0,12))
        for key,title in VIEW_NAMES.items():
            ttk.Radiobutton(bar,text=title,value=title,variable=self.page_var,style='Page.TRadiobutton',command=lambda k=key:self._switch_view(k)).pack(side="left",padx=4)
        self.sampling_button=ttk.Button(bar,text="数据采样示意图",command=self._open_sampling_diagram,state="disabled")
        self.sampling_button.pack(side="left",padx=(12,0))
        self.sampling_window=None
        self.show_empty=tk.BooleanVar(value=False)
        ttk.Checkbutton(bar,text="显示无此类数据项目",variable=self.show_empty,command=self._apply_filters).pack(side="right")

    def _page_step(self,delta):
        keys=list(VIEW_NAMES)
        self._switch_view(keys[(keys.index(self.active_view)+delta)%len(keys)])

    def _switch_view(self,kind):
        self._finish_edit()
        self.view_states[self.active_view]={"filters":copy.deepcopy(self.filters),"sort":self.sort_key,"reverse":self.sort_reverse,
            "hidden":set(self.hidden_columns),"query":self.search_var.get(),"x":self.canvas.xview()[0],"y":self.canvas.yview()[0],"empty":self.show_empty.get()}
        self.active_view=kind
        state=self.view_states.get(kind,{})
        self.filters=copy.deepcopy(state.get("filters",{}))
        self.sort_key=state.get("sort")
        self.sort_reverse=state.get("reverse",False)
        self.hidden_columns=set(state.get("hidden",set()))
        self.search_var.set(state.get("query",""))
        self.show_empty.set(state.get("empty",False))
        self.selection.clear()
        self.keyboard_cell=None
        self.anchor_cell=self.drag_start=None
        self._column_cache_key=None
        self.page_var.set(VIEW_NAMES[kind])
        self.sampling_button.configure(state="normal" if kind in KINDS else "disabled")
        if hasattr(self,'workspace_sampling_button'):self.workspace_sampling_button.configure(state="normal" if kind in KINDS else "disabled")
        self._apply_filters()
        self._xview("moveto",state.get("x",0))
        self._yview("moveto",state.get("y",0))

    def _open_sampling_diagram(self):
        filenames={"hole":"hole_copper.png","mask":"solder_mask.png"}
        filename=filenames.get(self.active_view)
        if filename is None:return
        path=G.app_dir()/"assets"/"sampling"/filename
        try:
            original=tk.PhotoImage(master=self,file=str(path))
        except tk.TclError as exc:
            messagebox.showerror("数据采样示意图",f"无法载入示意图:\n{path}\n{exc}",parent=self)
            return
        existing=self.sampling_window
        if existing is not None and existing.winfo_exists():
            existing.destroy()
        win=tk.Toplevel(self)
        self.sampling_window=win
        win.title(f"{VIEW_NAMES[self.active_view]} · 数据采样示意图")
        win.transient(self)
        win.configure(bg="white")
        win.theme_exempt=True
        win.resizable(False,False)
        scale=max(1,min(2,int((self.winfo_screenwidth()-80)/original.width()),int((self.winfo_screenheight()-120)/original.height())))
        photo=original.zoom(scale,scale) if scale>1 else original
        # Preserve transparency in the original PNG; a white widget makes its black linework visible.
        win.sampling_image=photo
        win.sampling_kind=self.active_view
        tk.Label(win,image=photo,bg="white",borderwidth=0).pack(padx=24,pady=24)
        def close(_event=None):
            self.sampling_window=None
            win.destroy()
            self.focus_set()
            return "break"
        win.bind("<Escape>",close)
        win.protocol("WM_DELETE_WINDOW",close)
        win.update_idletasks()
        width,height=win.winfo_reqwidth(),win.winfo_reqheight()
        x=max(0,min(self.winfo_rootx()+(self.winfo_width()-width)//2,self.winfo_screenwidth()-width-20))
        y=max(0,min(self.winfo_rooty()+(self.winfo_height()-height)//2,self.winfo_screenheight()-height-60))
        win.geometry(f"{width}x{height}+{x}+{y}")
        win.lift()
        win.focus_set()

    def _kind(self,key):
        return key.split(".",1)[0] if "." in key else "parent" if key in G.PARENT_KEYS else "stack"

    def _visible_columns(self):
        detail=getattr(self,'project_details',None)
        compact=detail is not None and not detail.get()
        identity={'pcb_code','sn_code','project_name','layer_count_category'}
        return [c for c in self._all_columns if c[0] not in self.hidden_columns and (hasattr(self,'presentation') or not compact or self._kind(c[0])!='parent' or c[0] in identity) and (self.active_view=="all" or self._kind(c[0]) in ("parent",self.active_view) or self._kind(c[0])=='alignment' and self.active_view in ('stack','image_stack'))]

    def _column_positions(self):
        detail=getattr(self,'project_details',None)
        cache=(self.active_view,self.zoom,tuple(sorted(self.hidden_columns)),detail.get() if detail is not None else True)
        if self._column_cache_key==cache: return self._column_cache
        x=G.INDEX_W
        positions=[]
        for key,label,width in self._visible_columns():
            w=max(42,int(width*self.zoom))
            positions.append((key,label,x,w)); x+=w
        self._column_cache_key=cache
        self._column_cache=positions
        return positions

    def _header_h(self):
        return 2*max(24,int(G.HEADER_H*self.zoom))

    def _draw_header(self):
        height=self._header_h(); half=height/2
        self.header.create_rectangle(0,0,G.INDEX_W,height,fill=G.HEADER_BG,outline=G.GRID)
        self.header.create_text(G.INDEX_W/2,height/2,text="#",font=self._header_font(),fill=G.TEXT)
        groups={}
        for key,label,x,width in self._column_positions():
            kind=self._kind(key)
            fill=G.PARENT_BG if kind=="parent" else self._data_color(kind)
            bounds=groups.setdefault(kind,[x,x+width,fill]); bounds[1]=x+width
            header_fill=G.FILTER_BG if key in self.filters else fill
            self.header.create_rectangle(x,half,x+width,height,fill=header_fill,outline=G.GRID)
            marker=(" *" if key in self.filters else "")+(" ▲" if self.sort_key==key and not self.sort_reverse else " ▼" if self.sort_key==key else "")
            self.header.create_text(x+6,half*1.5,text=self._clip_text(label+marker,width),anchor="w",font=self._header_font(),fill=foreground_for(header_fill,G.TEXT))
        for kind,(x,right,fill) in groups.items():
            self.header.create_rectangle(x,0,right,half,fill=fill,outline=G.GRID)
            left_visible=max(x,self.header.canvasx(0))
            right_visible=min(right,self.header.canvasx(self.header.winfo_width()))
            if right_visible-left_visible>60:
                self.header.create_text((left_visible+right_visible)/2,half/2,text="PCB基本信息" if kind=="parent" else VIEW_NAMES[kind],font=self._header_font(),fill=foreground_for(G.PARENT_BG if kind=='parent' else self._data_color(kind),G.TEXT))

    def _draw(self):
        super()._draw()
        self.status_var.set(f"{VIEW_NAMES[self.active_view]} · {len(self.filtered_rows)}/{len(self.rows)} 个PCB · {len(self.visual_rows)} 行")

    def _flatten_rows(self):
        visual=[]
        for number,row in enumerate(self.filtered_rows,1):
            data={k:self._items(row,k) for k in ("stack","hole","mask")}
            active=list(data) if self.active_view=="all" else [self.active_view]
            size=max([len(data[k]) for k in active]+[1]); start=len(visual)
            for i in range(size):
                visual.append({"row":row,"stack":data["stack"][i] if i<len(data["stack"]) else {},"stack_index":i,
                    "children":{k:items[i] if i<len(items) else None for k,items in data.items()},
                    "group_start":start,"group_size":size,"group_number":number,"first":i==0})
        self.visual_rows=visual

    def _child(self,visual_idx,key):
        kind=self._kind(key)
        return self.visual_rows[visual_idx]["children"].get(kind)

    def _get_value(self,item,kind,field):
        if item is None: return ""
        if kind=="stack": return str(item.get(field,"") if item.get(field) is not None else "")
        field=field.split(".",1)[-1]
        if field=="source":
            if 'source_label_override' in item:return item['source_label_override']
            coords=",".join(info.get("cell","") for info in item.get("values",{}).values() if info.get("cell"))
            return f"{Path(item.get('source_file','')).name} | {item.get('sheet','')} {coords or 'R'+str(item.get('source_row',''))}"
        if field=="measured" or field.startswith("c") and field[1:].isdigit():
            value=item.get("values",{}).get(field,{}).get("value","")
            return str(value if value is not None else "")
        return str(item.get(field,"") or "")

    def _put_value(self,item,kind,field,value):
        if kind=="stack": item[field]=value; return
        field=field.split(".",1)[-1]
        if field=="source": item['source_label_override']=value;return
        if field=="measured" or field.startswith("c") and field[1:].isdigit():
            item.setdefault("values",{}).setdefault(field,{})["value"]=value
        else: item[field]=value

    def _cell_value(self,idx,key):
        if key in G.PARENT_KEYS: return super()._cell_value(idx,key)
        return self._get_value(self._child(idx,key),self._kind(key),key)

    def _cell_key(self,idx,key):
        if key in G.PARENT_KEYS: return super()._cell_key(idx,key)
        item=self._child(idx,key)
        return f"{self.visual_rows[idx]['row']['row_id']}|{self._kind(key)}|{item['item_id'] if item else 'blank:'+str(self.visual_rows[idx]['stack_index'])}|{key}"

    def _cell_key_parts(self,row_id,kind,index,field):
        if kind=="stack" and isinstance(index,int):
            row=next((r for r in self.rows if r["row_id"]==row_id),{})
            table=row.get("stackup_table",[])
            if index<len(table) and table[index].get("item_id"): index=table[index]["item_id"]
        return f"{row_id}|{kind}|{index}|{field}"

    def _resolve_cell_key(self,key):
        parts=key.split("|")
        if len(parts)!=4:return None,""
        rid,kind,item_id,field=parts
        for idx,visual in enumerate(self.visual_rows):
            if visual["row"]["row_id"]!=rid:continue
            if kind=="parent":return visual["group_start"],field
            item=visual["children"].get(kind)
            if item is None and item_id=='blank:'+str(visual['stack_index']):return idx,field
            if item and item["item_id"]==item_id:return idx,field
        return None,field

    def _set_cell_value(self,idx,key,value):
        if key=="pcb_type" and not str(value or "").strip():value="应用板"
        if key in G.PARENT_KEYS:
            self.visual_rows[idx]["row"][key]=value
        else:
            item=self._child(idx,key)
            if item is None:return
            self._put_value(item,self._kind(key),key,value)
            if self._kind(key)=="stack" and key in ("measured","layer_type","metal_position","unit"):
                self._refresh_derived_stack_fields(self.visual_rows[idx]["row"])
        self._store_cell_override(idx,key,value,self._is_locked(self._cell_key(idx,key)))

    def _start_edit(self,idx,key):
        if key not in G.PARENT_KEYS and self._child(idx,key) is None:
            return
        super()._start_edit(idx,key)

    def _selected_source(self):
        if self.selection:
            idx,key=self._resolve_cell_key(next(iter(self.selection)))
            if idx is not None and key not in G.PARENT_KEYS:
                item=self._child(idx,key)
                if item and item.get("source_file"):return item["source_file"]
        row=self._selected_parent_row()
        return row.get("source_pdf","") if row else ""

    def _open_source_file(self):
        import os
        path=self._selected_source()
        if not path or not Path(path).is_file():
            messagebox.showwarning(G.APP_TITLE,f"未找到源文件: {path}");return
        try:os.startfile(path)
        except OSError as exc:
            messagebox.showerror(G.APP_TITLE,f"无法通过系统打开源文件，可使用内置预览。\n{path}\n{exc}")

    def _update_preview(self,force=False):
        row=self._selected_parent_row()
        if not row:return
        saved=row.get("source_pdf","")
        row["source_pdf"]=self._selected_source()
        try:super()._update_preview(force)
        finally:row["source_pdf"]=saved

    def _cell_fill(self,key,cell_key,idx):
        if self._is_locked(cell_key):return G.LOCK_BG
        if key=="anomaly_status":
            status=self._cell_value(idx,key)
            if status in ("异常","正常"):return G.ANOMALY_BG if status=="异常" else G.NORMAL_BG
        kind=self._kind(key)
        return G.PARENT_BG if kind=="parent" else self._data_color(kind)

    def _data_color(self,kind):
        manager=getattr(self,'theme_manager',None)
        return manager.data_color(kind) if manager else self.colors[kind]

    def _column_label(self,key):
        return next((label for k,label,w in self._all_columns if k==key),key)

    def _column_value_for_row(self,row,key):
        if key in G.PARENT_KEYS:return str(row.get(key,"") or "")
        return " / ".join(self._get_value(item,self._kind(key),key) for item in self._items(row,self._kind(key)))

    def _filter_values(self,key):
        if key in G.PARENT_KEYS:return sorted({str(r.get(key,"") or "") for r in self.rows})
        return sorted({self._get_value(item,self._kind(key),key) for row in self.rows for item in self._items(row,self._kind(key))})

    def _apply_filters(self):
        query=self.search_var.get().strip().lower()
        result=[]
        for row in self.rows:
            if self.active_view!="all" and self.show_empty is not None and not self.show_empty.get():
                present=bool(self._items(row,self.active_view))
                if not present:continue
            if query and query not in json.dumps(row,ensure_ascii=False).lower():continue
            matched=True
            for key,allowed in self.filters.items():
                items=(self._column_items(row,key) if hasattr(self,'_column_items') else self._items(row,self._kind(key))) if key not in G.PARENT_KEYS else []
                vals={str(row.get(key,"") or "")} if key in G.PARENT_KEYS else {self._get_value(i,self._kind(key),key) for i in items}
                if key not in G.PARENT_KEYS and hasattr(self,'_filter_token'):
                    vals.update(self._filter_token(i,key) for i in items)
                if not (vals or {""}) & allowed:matched=False;break
            if matched:result.append(row)
        if self.sort_key:result.sort(key=lambda r:self._column_value_for_row(r,self.sort_key),reverse=self.sort_reverse)
        self.filtered_rows=result
        self._draw()
        self.status_var.set(f"{VIEW_NAMES[self.active_view]} · {len(result)}/{len(self.rows)} 个PCB · {len(self.visual_rows)} 行")

    def _open_color_settings(self):
        from ui_design_system import ThemeManager
        if getattr(self,'appearance_window',None) and self.appearance_window.winfo_exists():
            self.appearance_window.lift();return
        manager=getattr(self,'theme_manager',None)
        if manager is None:manager=self.theme_manager=ThemeManager(self,G)
        win=self.appearance_window=tk.Toplevel(self);win.title("外观与可访问性");win.transient(self)
        win.geometry('620x460');win.minsize(580,420)
        notebook=ttk.Notebook(win);notebook.pack(fill='both',expand=True,padx=16,pady=16)
        appearance=ttk.Frame(notebook,padding=16);colors=ttk.Frame(notebook,padding=16)
        notebook.add(appearance,text='外观与可访问性');notebook.add(colors,text='数据分类颜色')
        performance=ttk.Frame(notebook,padding=16);notebook.add(performance,text='运行性能')
        saved_performance=self.store.get_state('view',{}).get('performance',{})
        mode=tk.StringVar(win,value=saved_performance.get('mode','auto'))
        ttk.Label(performance,text='后台识别与预览',style='Section.TLabel').pack(anchor='w',pady=(0,12))
        ttk.Radiobutton(performance,text='自动：单个计算进程，按资源限制计算线程',variable=mode,value='auto').pack(anchor='w',pady=8)
        ttk.Radiobutton(performance,text='低资源：单个计算进程，单计算线程',variable=mode,value='low').pack(anchor='w',pady=8)
        ttk.Label(performance,text='图片预览在后台解码；界面和数据库仍有序更新。\n设置从下一次识别任务生效，不改变测量规则。',wraplength=480,style='Muted.TLabel').pack(anchor='w',pady=16)
        original=dict(self.colors);original_ui=dict(manager.settings);preview={}
        theme=tk.StringVar(win,value=manager.settings['theme'])
        motion=tk.BooleanVar(win,value=manager.settings['reduce_motion'])
        high=tk.BooleanVar(win,value=manager.settings['high_contrast'])
        ttk.Label(appearance,text='外观',style='Section.TLabel').grid(row=0,column=0,sticky='w',pady=(0,12))
        for index,(value,label) in enumerate([('system','跟随系统'),('light','浅色'),('dark','深色')],1):
            ttk.Radiobutton(appearance,text=label,variable=theme,value=value).grid(row=index,column=0,sticky='w',pady=6)
        ttk.Checkbutton(appearance,text='减少动态效果',variable=motion).grid(row=4,column=0,sticky='w',pady=(18,6))
        ttk.Checkbutton(appearance,text='增强对比度',variable=high).grid(row=5,column=0,sticky='w',pady=6)
        status=tk.StringVar(win)
        ttk.Label(colors,textvariable=status,wraplength=520,style='Muted.TLabel').grid(row=4,column=0,columnspan=3,sticky='w',pady=12)
        def paint(*_):
            manager.settings.update(theme=theme.get(),reduce_motion=motion.get(),high_contrast=high.get())
            manager.apply()
            for kind,label in preview.items():
                bg=self._data_color(kind);fg=foreground_for(bg,G.TEXT)
                label.configure(bg=bg,fg=fg,text=VIEW_NAMES[kind])
            status.set('文字对比度：'+ ' / '.join(f'{VIEW_NAMES[k]} {contrast(self._data_color(k),foreground_for(self._data_color(k),G.TEXT)):.1f}:1' for k in preview))
        def pick(kind):
            color=colorchooser.askcolor(self.colors[kind],parent=win)[1]
            if not color:return
            if resembles_lock_color(color):
                messagebox.showwarning("分类颜色","该颜色过于接近锁定淡橘色，请选择其他颜色。",parent=win);return
            self.colors[kind]=color;paint()
        for r,kind in enumerate(DEFAULT_COLORS):
            ttk.Label(colors,text=VIEW_NAMES[kind]).grid(row=r,column=0,padx=(0,12),pady=8)
            preview[kind]=tk.Label(colors,width=16,pady=8);preview[kind].theme_swatch=True
            preview[kind].grid(row=r,column=1,padx=8)
            command_button(colors,'选择颜色',lambda k=kind:pick(k)).grid(row=r,column=2,padx=12)
        def save():
            manager.save(ui=manager.settings,colors=self.colors,performance={**saved_performance,'mode':mode.get()});win.destroy()
        def cancel():self.colors=original;manager.settings=original_ui;manager.apply();win.destroy()
        def reset():self.colors=dict(DEFAULT_COLORS);paint()
        actions=ttk.Frame(win,padding=(16,0,16,16));actions.pack(fill='x')
        command_button(actions,'恢复分类默认色',reset).pack(side='left')
        command_button(actions,'保存',save,primary=True).pack(side='right')
        command_button(actions,'取消',cancel).pack(side='right',padx=8)
        win.protocol('WM_DELETE_WINDOW',cancel);win.bind('<Escape>',lambda e:cancel())
        for variable in (theme,motion,high):variable.trace_add('write',paint)
        win.ui_variables={'theme':theme,'reduce_motion':motion,'high_contrast':high,'performance':mode}
        paint()

    def _selected_kind(self):
        if self.active_view!="all":return self.active_view
        kinds={self._kind(k.split("|")[-1]) for k in self.selection if self._kind(k.split("|")[-1]) not in ("parent","alignment")}
        if len(kinds)==1:return next(iter(kinds))
        messagebox.showinfo(G.APP_TITLE,"请先选择要操作的数据区，或切换到对应专项页面。")
        return None

    def _add_stack_row(self):
        row=self._selected_parent_row();kind=self._selected_kind()
        if not row or not kind:return
        item_id=uuid.uuid4().hex
        if kind=="stack":
            item=self._new_stack_row(len(row.get("stackup_table",[]))+1);item["item_id"]=item_id
            row.setdefault("stackup_table",[]).append(item)
            saved=copy.deepcopy(item)
        else:
            tables=row.setdefault(KINDS[kind],[])
            table=tables[-1] if tables else None
            if table is None:
                columns=[{"key":k.split(".")[1],"label":label} for k,label,w in self._all_columns if k.startswith(kind+".") and (k.endswith(".measured") or k.split(".")[1][0]=="c")]
                table={"table_id":uuid.uuid4().hex,"kind":kind,"title":"用户补录","source_file":"","sheet":"用户补录","columns":columns,"rows":[]}
                tables.append(table)
            item={"item_id":item_id,"point":"","unit":"um","requirement":"","status":"","remark":"","is_summary":False,
                  "source_file":"","sheet":"用户补录","source_row":"","values":{d["key"]:{"value":""} for d in table["columns"]}}
            table["rows"].append(item)
            saved={"table_id":table["table_id"],"table":{k:copy.deepcopy(v) for k,v in table.items() if k!="rows"},"item":copy.deepcopy(item)}
        self.overrides["manual_rows"].setdefault(f"{row['row_id']}|{kind}",[]).append(saved)
        self._save_overrides();self._apply_filters()

    def _delete_stack_rows(self):
        targets={}
        for key in self.selection:
            rid,kind,item_id,field=key.split("|")
            if kind in ("stack","hole","mask") and not item_id.startswith('blank'):targets.setdefault((rid,kind),set()).add(item_id)
        count=sum(map(len,targets.values()))
        if not count:return
        if not messagebox.askyesno(G.APP_TITLE,f"确认删除 {count} 个子级行？"):return
        for (rid,kind),ids in targets.items():
            row=next(r for r in self.rows if r["row_id"]==rid)
            if kind=="stack":row["stackup_table"]=[i for i in row.get("stackup_table",[]) if i["item_id"] not in ids]
            else:
                for table in row.get(KINDS[kind],[]):table["rows"]=[i for i in table["rows"] if i["item_id"] not in ids]
            store=f"{rid}|{kind}"
            self.overrides["deleted_rows"][store]=sorted(set(self.overrides["deleted_rows"].get(store,[]))|ids)
            self.overrides["manual_rows"][store]=[s for s in self.overrides["manual_rows"].get(store,[]) if (s.get("item") or s)["item_id"] not in ids]
        self.selection.clear();self._save_overrides();self._apply_filters()

    def _refresh_extract(self,source_override=None):
        self._refreshing=True
        try:super()._refresh_extract(source_override)
        finally:self._refreshing=False

    def _export_rows_for_table(self):
        cols=self._visible_columns();headers=[]
        for k,label,w in cols:headers.append(("PCB基本信息" if self._kind(k)=="parent" else VIEW_NAMES[self._kind(k)])+" / "+label)
        self._flatten_rows()
        return headers,[[self._cell_value(idx,k) if k not in G.PARENT_KEYS or visual["first"] else "" for k,l,w in cols] for idx,visual in enumerate(self.visual_rows)]

    def _export_visible_csv(self):
        path=filedialog.asksaveasfilename(title="导出当前页面",defaultextension=".csv",initialfile=VIEW_NAMES[self.active_view]+".csv",filetypes=[("CSV","*.csv")])
        if not path:return
        headers,rows=self._export_rows_for_table()
        with open(path,"w",encoding="utf-8-sig",newline="") as stream:
            writer=csv.writer(stream);writer.writerow(headers);writer.writerows(rows)
        messagebox.showinfo(G.APP_TITLE,f"已导出: {path}")

    def _write_pdf_table(self,path,headers,rows):
        from table_export import write_pdf_table
        write_pdf_table(path,headers,rows)

    def _statistics_ounce_config(self):
        config=getattr(self,'ounce_thresholds',None)
        if config is None and G is not None:
            path=G.dataset_path().parent/G.OUNCE_CONFIG_NAME
            if path.is_file():config=G.read_json(path)
        return config

    def _statistics_samples(self,filters):
        kind=filters.get("kind","stack")
        if kind in ('image_stack','image_via'):
            from image_statistics import image_samples
            return image_samples(self.rows,filters,getattr(self,'overrides',{}),self._statistics_ounce_config())
        samples=[]; skipped=0
        for row in self.rows:
            date=str(row.get("date_yyyymm", ""))
            if not matches_selection(date,filters.get('date')):continue
            if not matches_selection(row_sn_code(row),filters.get('sn_code')):continue
            if filters.get("date_from") and date<filters["date_from"].replace("-",""):continue
            if filters.get("date_to") and date>filters["date_to"].replace("-",""):continue
            if any(not matches_selection(row.get(key,""),filters.get(f)) for f,key in
                   (("pcb_type","pcb_type"),("layer_category","layer_count_category"),("resin","resin_plug_category"),("manufacturer","manufacturer"),("project","project_name"))):continue
            for item in self._items(row,kind):
                if kind=="stack":
                    if item.get("layer_type")!="metal":continue
                    if not matches_selection(item.get("ounce_category",""),filters.get("ounce")):continue
                    if not matches_selection(item.get("metal_position",""),filters.get("position")):continue
                    candidates=[("measured",item.get("measured",""),{})]
                else:
                    if item.get("is_summary") or re.match(r"^(?:max\.?|min\.?|avg\.?|最大值?|最小值?|平均值?)$",str(item.get("point","")),re.I):continue
                    if not matches_selection(item.get("point",""),filters.get("point")):continue
                    candidates=[]
                    for col in item["_table"]["columns"]:
                        if kind=="hole" and not matches_selection(col.get("hole_type",""),filters.get("hole_type")):continue
                        if kind=="hole" and not matches_selection(col.get("measurement_column",""),filters.get("measurement_column")):continue
                        info=item.get("values",{}).get(col["key"],{})
                        candidates.append((col["key"],info.get("value",""),{**col,**info}))
                for col_key,raw,info in candidates:
                    # Only scalar measured values enter a distribution; ranges and Excel errors remain reviewable.
                    value=scalar_um(raw,item.get('unit','um'))
                    if value is None or not math.isfinite(value):skipped+=1;continue
                    sample={key:str(row.get(key, "")) for key in ("pcb_code","sn_code","pcb_type","project_name","manufacturer","date_yyyymm","layer_count_category","resin_plug_category")}
                    sample['sn_code']=row_sn_code(row)
                    sample.update({"kind":VIEW_NAMES[kind],"item_id":item["item_id"],"point":item.get("point",item.get("row_label","")),
                        "row_label":item.get("row_label",item.get("point","")),"hole_type":info.get("hole_type",""),
                        "measurement_column":info.get("measurement_column","实测结果"),"metal_position":item.get("metal_position","") if kind=="stack" else "",
                        "ounce_category":item.get("ounce_category","") if kind=="stack" else "","value":value,
                        "source_pdf":item.get("source_file") or row.get("source_pdf",""),"sheet":item.get("sheet",""),
                        "cell":info.get("cell",item.get("source_line","")),"raw_value":str(raw)})
                    samples.append(sample)
        return samples,skipped

    def _open_statistics_window(self):
        win=tk.Toplevel(self);win.title("厚度统计");win.geometry("1480x850");win.minsize(1000,650)
        import ui_design_system as shared_ui
        from image_statistics import group_options, default_group_ids
        store=getattr(self,'store',None)
        view=store.get_state('view',{}) if store else {}
        layout=view.get('statistics_layout',{}) if isinstance(view,dict) else {}
        if not isinstance(layout,dict):layout={}
        expanded=[layout.get('filters_expanded',True) is not False]
        try:split_fraction=float(layout.get('split_fraction',0.55))
        except (TypeError,ValueError):split_fraction=0.55
        if not math.isfinite(split_fraction):split_fraction=0.55
        if not .3<=split_fraction<=.75:split_fraction=.55
        if hasattr(shared_ui,'clamp_window'):shared_ui.clamp_window(win,width=1480,height=850,minimum=(640,420))
        win.columnconfigure(0,weight=0);win.columnconfigure(1,weight=1);win.rowconfigure(2,weight=1)
        filter_host=shared_ui.ScrollableFrame(win,fit_width=True,height=210) if hasattr(shared_ui,'ScrollableFrame') else ttk.Frame(win)
        filter_host.grid(row=0,column=0,sticky='ew')
        if not expanded[0]:filter_host.grid_remove()
        form=ttk.Frame(getattr(filter_host,'body',filter_host),padding=8);form.pack(fill='x')
        ttk.Label(getattr(filter_host,'body',filter_host),text='统计条件',style='Section.TLabel',padding=(8,12)).pack(fill='x',before=form)
        variables={k:tk.StringVar() for k in ("kind","date_from","date_to","date","sn_code","pcb_type","layer_category","resin","manufacturer","project","ounce","position","hole_type","point","measurement_column","group_labels","basis","via_metric","wall_side","materials","replacement_policy")}
        link=getattr(self,'image_link',None)
        selection=((link['rid'],link['kind'],{'_table':{'table_id':link['table_id']}})
                   if link else getattr(self,'_selected_slice',lambda:None)())
        initial_kind=self.active_view
        if initial_kind=='all' and link:initial_kind=link['kind']
        variables["kind"].set(VIEW_NAMES[initial_kind if initial_kind in ("stack","hole","mask","image_stack","image_via") else "stack"])
        variables['basis'].set(OPTION_LABELS['primary']);variables['via_metric'].set(OPTION_LABELS['wall_thickness'])
        default_groups=default_group_ids(selection)
        group_map={}
        def parent_values(key):return [""]+sorted({str(r.get(key,"")) for r in self.rows if r.get(key)})
        specs=[("对象","kind",[VIEW_NAMES[k] for k in ("stack","hole","mask","image_stack","image_via")]),("起始年月","date_from",None),("结束年月","date_to",None),
               ('日期','date',parent_values('date_yyyymm')),('SN','sn_code',sorted({row_sn_code(r) if row_sn_code(r)!='' else '未识别' for r in self.rows})),
               ("PCB板类型","pcb_type",parent_values("pcb_type")),("板层类型","layer_category",parent_values("layer_count_category")),("树脂塞孔","resin",parent_values("resin_plug_category")),
               ("厂家","manufacturer",parent_values("manufacturer")),("项目","project",parent_values("project_name")),
               ("盎司","ounce",[]),("内外层","position",["","内层","外层"]),("孔类别","hole_type",[]),("测点","point",[]),("测量子列","measurement_column",[]),
               ('图片组','group_labels',[]),('材料','materials',['metal','dielectric','solder_mask']),('替代值','replacement_policy',['排除替代值','纳入替代值（非实测）']),('取值依据','basis',[OPTION_LABELS[k] for k in ('primary','geometry')]),('过孔指标','via_metric',[OPTION_LABELS[k] for k in ('wall_thickness','visible_diameter')]),('孔壁','wall_side',['left_wall','right_wall'])]
        widgets={};multi_keys={key for label,key,values in specs if values is not None and key not in ('kind','basis','via_metric','replacement_policy')}
        form_pairs={};clear_buttons={}
        for i,(label,key,values) in enumerate(specs):
            pair=ttk.Frame(form,padding=(4,2));pair.columnconfigure(0,weight=1)
            caption=ttk.Label(pair,text=label);caption.grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,3))
            if key in multi_keys:
                widget=MultiSelectDropdown(pair,values=values,display_labels=OPTION_LABELS if key in ('wall_side','materials') else None,width=32 if key=='group_labels' else 12)
            else:
                widget=ttk.Entry(pair,textvariable=variables[key],width=12) if values is None else ttk.Combobox(pair,textvariable=variables[key],values=values,state="readonly",width=12)
            widget.grid(row=1,column=0,sticky='ew',pady=(0,3));widgets[key]=widget
            if key!='kind':
                clear_buttons[key]=command_button(pair,'×',lambda k=key:clear_condition(k),tooltip='清除此条件',width=3)
                clear_buttons[key].grid(row=1,column=1,padx=(4,0),pady=(0,3))
            form_pairs[key]=pair
        def layout_form(_event=None):
            order=['kind','group_labels','basis','via_metric','wall_side']
            order += [key for _,key,_ in specs if key not in order]
            visible=[key for key in order if not widgets[key].instate(['disabled'])]
            for key,pair in form_pairs.items():
                if key not in visible:
                    pair.place_forget();pair.grid_remove()
            form.columnconfigure(0,weight=1)
            for row,key in enumerate(visible):
                form_pairs[key].place_forget()
                form_pairs[key].grid(row=row,column=0,sticky='ew',pady=4)
        form.bind('<Configure>',layout_form)
        actions=ttk.Frame(win,padding=(8,0));actions.grid(row=1,column=0,sticky="ew")
        def toggle_filters():
            expanded[0]=not expanded[0]
            if not expanded[0]:filter_host.grid_remove()
            else:filter_host.grid()
        action_widgets=[ttk.Button(actions,text='筛选条件',command=toggle_filters)]
        result=tk.StringVar();interval=tk.StringVar(value="全部样本")
        panes=ttk.PanedWindow(win,orient=tk.HORIZONTAL);panes.grid(row=2,column=0,sticky="nsew",padx=8,pady=8)
        plot=ttk.Frame(panes);side=ttk.Frame(panes)
        plot.columnconfigure(0,weight=1);plot.rowconfigure(0,weight=1)
        side.columnconfigure(0,weight=1);side.rowconfigure(1,weight=1)
        panes.add(plot,weight=5);panes.add(side,weight=3)
        def initial_split():
            nonlocal split_job
            if not panes.winfo_exists():return
            if not panes.winfo_ismapped() or panes.winfo_width()<300:
                split_job=win.after(50,initial_split);return
            panes.sashpos(0,int(panes.winfo_width()*split_fraction))
        split_job=win.after(80,initial_split)
        canvas=tk.Canvas(plot,bg=G.GLASS_BG,highlightthickness=0);canvas.grid(row=0,column=0,sticky="nsew")
        chart_scroll=ttk.Scrollbar(plot,orient="vertical",command=canvas.yview);chart_scroll.grid(row=0,column=1,sticky="ns")
        chart_xscroll=ttk.Scrollbar(plot,orient='horizontal',command=canvas.xview);chart_xscroll.grid(row=1,column=0,sticky='ew')
        canvas.configure(yscrollcommand=chart_scroll.set,xscrollcommand=chart_xscroll.set)
        ttk.Label(side,textvariable=interval).grid(row=0,column=0,sticky="w")
        fields=[("pcb_code","PCB编码",200),('sn_code','SN',90),('group_label','图片组',160),('basis','取值依据',80),('provenance','数值来源',100),("pcb_type","PCB板类型",100),("project_name","项目",100),("manufacturer","厂家",120),("date_yyyymm","日期",70),
                ("kind","类别",90),("point","测点/层",100),("hole_type","材料/孔类别",100),("measurement_column","测量子列",90),
                ("metal_position","内外层",65),("ounce_category","盎司",65),("value","实测um",80),("source_pdf","来源文件",220),("sheet","Sheet",130),("cell","单元格",100)]
        fields.extend([('sampling_round','采样轮次',80),('retained_fraction','首次扫描保留比例',130)])
        tree=ttk.Treeview(side,columns=[k for k,l,w in fields],show="headings",selectmode="extended")
        tree.grid(row=1,column=0,sticky="nsew")
        for key,label,width in fields:tree.heading(key,text=label);tree.column(key,width=width,stretch=False)
        tree.tag_configure("bin",background=G.SELECT_BG,foreground=foreground_for(G.SELECT_BG,G.TEXT))
        y=ttk.Scrollbar(side,orient="vertical",command=tree.yview);y.grid(row=1,column=1,sticky="ns")
        x=ttk.Scrollbar(side,orient="horizontal",command=tree.xview);x.grid(row=2,column=0,sticky="ew")
        tree.configure(xscrollcommand=x.set,yscrollcommand=y.set)
        holder={"samples":[],"skipped":0,"filters":{},"description":""};chart_job=[None]
        def refresh_units():
            unit=getattr(self,'length_unit','um');tree.heading('value',text='实测 '+SYMBOLS[unit])
            value_index=[k for k,l,w in fields].index('value')
            for iid in tree.get_children():
                values=list(tree.item(iid,'values'));values[value_index]=display_um(holder['samples'][int(iid)]['value'],unit)
                tree.item(iid,values=values)
            if holder.get('interval_range'):
                low,high,count=holder['interval_range'];interval.set(f'{display_um(low,unit)}–{display_um(high,unit)} {SYMBOLS[unit]} · {count} 个样本')
            draw()
        def draw():
            chart_job[0]=None
            self._draw_statistics_chart(canvas,holder["samples"],holder["skipped"],result,highlight,filter_description=holder["description"])
            bounds=canvas.bbox('all')
            if bounds:canvas.configure(scrollregion=(min(0,bounds[0]),min(0,bounds[1]),max(canvas.winfo_width(),bounds[2]),max(canvas.winfo_height(),bounds[3])))
        def schedule(_event=None):
            if chart_job[0]:canvas.after_cancel(chart_job[0])
            chart_job[0]=canvas.after(60,draw)
        def highlight(_idx,bucket,low,high):
            ids={str(s["sample_index"]) for s in bucket}
            for iid in tree.get_children():tree.item(iid,tags=("bin",) if iid in ids else ())
            if ids:tree.selection_set(list(ids));tree.see(min(ids,key=int))
            holder['interval_range']=(low,high,len(ids))
            unit=getattr(self,'length_unit','um')
            interval.set(f"{display_um(low,unit)}–{display_um(high,unit)} {SYMBOLS[unit]} · {len(ids)} 个样本")
        def run():
            filters={k:v.get().strip() for k,v in variables.items()}
            for key in ('basis','via_metric'):
                filters[key]=next((k for k,label in OPTION_LABELS.items() if label==filters[key]),filters[key])
            filters.update({key:widgets[key].selection_values() for key in multi_keys if not widgets[key].instate(["disabled"])})
            if filters.get('sn_code') is not None:
                filters['sn_code']=['' if value=='未识别' else value for value in filters['sn_code']]
            filters["kind"]=next(k for k,v in VIEW_NAMES.items() if v==filters["kind"])
            filters['include_replacements']=filters.pop('replacement_policy','')=='纳入替代值（非实测）'
            if filters['kind'] in ('image_stack','image_via'):
                ids=sorted(widgets['group_labels'].selected)
                filters['group_labels']=[group_map[gid] for gid in ids]
                filters['group_ids']=ids
            for key in ("date_from","date_to"):
                if filters[key] and not re.fullmatch(r"\d{4}-?(?:0[1-9]|1[0-2])",filters[key]):
                    messagebox.showerror("日期无效","日期应为 YYYY-MM 或 YYYYMM。",parent=win);return
            if filters["date_from"] and filters["date_to"] and filters["date_from"].replace("-","")>filters["date_to"].replace("-",""):
                messagebox.showerror("日期无效","起始日期不能晚于结束日期。",parent=win);return
            samples,skipped=self._statistics_samples(filters)
            from statistics_filters import describe_filters
            holder.update(samples=samples,skipped=skipped,filters=copy.deepcopy(filters),description=describe_filters(filters))
            if filters['kind']=='image_stack':
                from layer_sequence import admission
                selected={tuple(gid) for gid in filters.get('group_ids',[])}
                blocked=[(str(table.get('title','')),admission(table.get('result',{}))) for parent in self.rows
                    for table in parent.get('image_stack_tables',[])
                    if (str(parent['row_id']),str(table['table_id'])) in selected
                    and not admission(table.get('result',{}))['statistics_allowed']]
                if blocked:holder['description']+='；暂停统计的组：'+'；'.join(name+'：'+state['message'] for name,state in blocked)
            holder.pop('interval_range',None)
            tree.delete(*tree.get_children());interval.set(f"全部样本 {len(samples)} 个 · 跳过空白/非数值 {skipped} 个")
            for i,sample in enumerate(samples):
                sample["sample_index"]=i
                def display_value(key):
                    value=sample.get(key,'')
                    if key=='source_pdf':return Path(value).name
                    if key=='kind':return VIEW_NAMES.get(value,value)
                    if key=='measurement_column':return {'measured':'主测量值','geometry_um':'几何代表厚度'}.get(value,value)
                    if key in ('basis','provenance','hole_type'):return OPTION_LABELS.get(value,value)
                    return value
                tree.insert("","end",iid=str(i),values=[display_value(k) for k,l,w in fields])
            refresh_units()
        def change_kind(_event=None):
            kind=next(k for k,v in VIEW_NAMES.items() if v==variables["kind"].get())
            image=kind in ('image_stack','image_via')
            for key in ("ounce","position","hole_type","point","measurement_column","group_labels","basis","via_metric","wall_side","materials","replacement_policy"):
                variables[key].set("")
                enabled=key in (("ounce","position") if kind=="stack" else ("hole_type","point","measurement_column") if kind=="hole" else ('group_labels','basis','ounce','position','point','materials','replacement_policy') if kind=='image_stack' else ('group_labels','basis','via_metric','wall_side') if image else ("point",))
                widgets[key].configure(state=('readonly' if key in ('basis','via_metric','replacement_policy') else 'normal') if enabled else "disabled")
                clear_buttons[key].configure(state='normal' if enabled else 'disabled')
            variables['basis'].set(OPTION_LABELS['primary']);variables['via_metric'].set(OPTION_LABELS['wall_thickness'])
            variables['replacement_policy'].set('排除替代值')
            widgets['materials'].selected={'metal'};widgets['materials'].update_caption()
            items=[i for r in self.rows for i in self._items(r,kind)]
            widgets["ounce"].set_values(sorted({str(i.get("ounce_category","")) for i in items if i.get("ounce_category")}))
            widgets["position"].set_values(["内层","外层"]+(['未定位'] if image else []))
            if image:
                group_map.clear();group_map.update(group_options(self.rows,kind))
                widgets['group_labels'].set_values(group_map)
                widgets['group_labels'].selected=set(group_map).intersection(default_groups)
                widgets['group_labels'].update_caption()
                widgets['ounce'].set_values(['未判定']+sorted({str(t.get('label','')) for pos in ('内层','外层') for t in builder.thresholds_for_position(self._statistics_ounce_config(),pos)}))
            point_field='layer' if kind=='image_stack' else 'point'
            widgets["point"].set_values(sorted({str(i.get(point_field,"")) for i in items if i.get(point_field) and not i.get("is_summary")}))
            cols=[c for i in items for c in i.get("_table",{}).get("columns",[])]
            for key in ("hole_type","measurement_column"):widgets[key].set_values(sorted({str(c[key]) for c in cols if c.get(key)}))
            layout_form()
            run()
        def save_chart():
            path=filedialog.asksaveasfilename(parent=win,initialfile=f"厚度统计_{datetime.now():%Y%m%d_%H%M%S}.png",defaultextension=".png",filetypes=[("PNG","*.png"),("JPEG","*.jpg *.jpeg"),("TIFF","*.tif *.tiff"),("BMP","*.bmp"),("PostScript","*.ps")])
            if not path:return
            try:
                if not Path(path).suffix:path+='.png'
                from chart_images import save_chart as write_chart
                write_chart(self,path,holder["samples"],holder["skipped"],holder["description"])
            except Exception as exc:messagebox.showerror("图片导出失败",str(exc),parent=win)
        def export():
            path=filedialog.asksaveasfilename(parent=win,defaultextension=".csv",filetypes=[("CSV","*.csv")])
            if path:
                names=[k for k,l,w in fields]+['value_um','unit','material_category','replacement_applied','original_geometry_um','confirmation_type','confirmed_at',"raw_value","row_id","table_id","group_id","image_id","image_item_id","item_id"]
                with open(path,"w",encoding="utf-8-sig",newline="") as stream:
                    writer=csv.DictWriter(stream,fieldnames=names,extrasaction="ignore");writer.writeheader()
                    unit=getattr(self,'length_unit','um')
                    writer.writerows({**s,'value_um':s['value'],'value':display_um(s['value'],unit),'unit':SYMBOLS[unit]} for s in holder['samples'])
        def clear_condition(key,apply=True):
            if key in multi_keys:
                widget=widgets[key]
                widget.selected=(set(group_map).intersection(default_groups)
                                 if key=='group_labels' else set(widget.values))
                widget.update_caption()
            else:variables[key].set(OPTION_LABELS['primary'] if key=='basis' else OPTION_LABELS['wall_thickness'] if key=='via_metric' else '')
            if apply:run()
        def reset_conditions():
            for key in variables:
                if key!='kind':clear_condition(key,apply=False)
            widgets['materials'].selected={'metal'};widgets['materials'].update_caption()
            variables['replacement_policy'].set('排除替代值')
            run()
        action_widgets.extend([command_button(actions,"生成统计图",run,primary=True),
            ttk.Button(actions,text="重置筛选",command=reset_conditions),
            command_button(actions,'还原布局',lambda:panes.sashpos(0,int(panes.winfo_width()*.55))),
            ttk.Button(actions,text="另存统计图",command=save_chart),
            ttk.Button(actions,text="导出样本CSV",command=export)])
        for i,widget in enumerate(action_widgets):widget.grid(row=0,column=i,padx=3,pady=3,sticky='w')
        result_label=ttk.Label(win,textvariable=result,wraplength=600)
        result_label.grid(row=3,column=0,sticky='ew',padx=8)
        heading=ttk.Label(win,text='厚度分布与来源样本',style='Title.TLabel',padding=(8,12))
        heading.grid(row=1,column=1,sticky='w')
        def layout_statistics(event=None):
            if event is not None and event.widget is not win:return
            narrow=win.winfo_width()<1100
            if narrow:
                win.columnconfigure(0,weight=1);win.columnconfigure(1,weight=0)
                filter_host.configure(height=220)
                filter_host.grid_configure(row=0,column=0,columnspan=2,rowspan=1,sticky='ew')
                actions.grid_configure(row=1,column=0,columnspan=2)
                panes.grid_configure(row=2,column=0,columnspan=2)
                result_label.grid_configure(row=3,column=0,columnspan=2)
                heading.grid_remove()
            else:
                win.columnconfigure(0,weight=0);win.columnconfigure(1,weight=1)
                filter_host.configure(width=288);filter_host.grid_propagate(False)
                filter_host.grid_configure(row=0,column=0,columnspan=1,rowspan=4,sticky='nsw')
                actions.grid_configure(row=0,column=1,columnspan=1)
                panes.grid_configure(row=2,column=1,columnspan=1)
                result_label.grid_configure(row=3,column=1,columnspan=1)
                heading.grid()
            if not expanded[0]:filter_host.grid_remove()
        win.bind('<Configure>',layout_statistics,add='+');win.after_idle(layout_statistics)
        def layout_actions(event):
            if hasattr(shared_ui,'flow_layout'):shared_ui.flow_layout(actions,action_widgets,gap=6)
            result_label.configure(wraplength=max(200,event.width-20))
        actions.bind('<Configure>',layout_actions)
        widgets["kind"].bind("<<ComboboxSelected>>",change_kind)
        def trace_sample(event):
            iid=tree.identify_row(event.y)
            if iid:
                sample=holder['samples'][int(iid)]
                if sample.get('image_id') and hasattr(self,'_open_image_sample'):self._open_image_sample(sample)
        tree.bind('<Double-1>',trace_sample)
        canvas.bind("<Configure>",schedule)
        def close():
            if store:
                current=store.get_state('view',{})
                current=copy.deepcopy(current) if isinstance(current,dict) else {}
                saved=current.get('statistics_layout',{})
                saved=copy.deepcopy(saved) if isinstance(saved,dict) else {}
                fraction=panes.sashpos(0)/panes.winfo_width() if panes.winfo_width()>1 else split_fraction
                saved.update(filters_expanded=expanded[0],split_fraction=max(0.1,min(0.9,fraction)))
                current['statistics_layout']=saved
                store.set_state('view',current)
            if chart_job[0]:canvas.after_cancel(chart_job[0]);chart_job[0]=None
            win.destroy()
        def dispose(event):
            if event.widget!=win:return
            for job in (split_job,chart_job[0]):
                if job:
                    try:win.after_cancel(job)
                    except tk.TclError:pass
            chart_job[0]=None
        win.bind('<Destroy>',dispose,add='+')
        win.protocol('WM_DELETE_WINDOW',close)
        win.statistics_controls=widgets;win.statistics_variables=variables;win.statistics_snapshot=holder
        win.redraw_statistics=refresh_units
        win.run_statistics=run;win.chart_canvas=canvas;win.save_statistics_chart=save_chart
        win.reset_statistics_filters=reset_conditions;win.clear_statistics_condition=clear_condition
        win.statistics_actions=action_widgets
        win.close_statistics=close;win.statistics_panes=panes;win.statistics_filter_host=filter_host
        change_kind()

    def _export_database(self):
        stamp=datetime.now().strftime("%Y%m%d_%H%M%S")
        path=filedialog.asksaveasfilename(title="导出数据库与源文件",initialfile=f"PCB数据库备份_{stamp}.zip",defaultextension=".zip",filetypes=[("ZIP","*.zip")])
        if not path:return
        try:
            self._save_overrides()
            root=G.dataset_path().parent
            data=G.read_json(G.dataset_path());mapping={};sources={}
            source_root=Path(data.get("source_root") or root/"source_files")
            paths={str(p) for r in self.rows for p in [r.get("source_pdf","")]+r.get("source_files",[]) if p}
            paths.update(t.get("source_file","") for r in self.rows for kind in KINDS for t in r.get(KINDS[kind],[]) if t.get("source_file"))
            for value in sorted(paths):
                src=Path(value)
                if not src.is_file():continue
                rel=None
                for base in (G.packaged_source_root(),source_root):
                    try:rel=src.resolve().relative_to(base.resolve()).as_posix();break
                    except ValueError:pass
                rel=rel or f"external/{stable_id(str(src))}/{src.name}"
                mapping[value]=rel;sources[rel]=src
            current_rows={r["row_id"]:r for r in self.rows}
            for raw in data["rows"]:
                effective=current_rows.get(raw.get("row_id"),{})
                for key in ("source_pdf","review_md"):
                    if effective.get(key) in mapping:mapping[str(raw.get(key,""))]=mapping[effective[key]]
                for old,new in zip(raw.get("source_files",[]),effective.get("source_files",[])):
                    if new in mapping:mapping[old]=mapping[new]
                current_tables={t["table_id"]:t for kind in KINDS for t in effective.get(KINDS[kind],[])}
                for kind in KINDS:
                    for table in raw.get(KINDS[kind],[]):
                        current=current_tables.get(table["table_id"],{})
                        if current.get("source_file") in mapping:mapping[table["source_file"]]=mapping[current["source_file"]]
            data["schema_version"]=SCHEMA_VERSION;data["portable_sources"]=mapping
            with zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(G.DATASET_NAME,json.dumps(data,ensure_ascii=False,indent=2))
                for name in (G.OVERRIDES_NAME,G.OUNCE_CONFIG_NAME,SETTINGS_NAME,"pcb_report_dataset.csv","pcb_report_stackup_tables.csv","pcb_hole_copper_tables.csv","pcb_solder_mask_tables.csv","pcb_report_tree.json","excel_extract_summary.json"):
                    if (root/name).is_file():archive.write(root/name,name)
                for rel,src in sources.items():archive.write(src,"source_files/"+rel)
                archive.writestr("backup_manifest.json",json.dumps({"schema_version":SCHEMA_VERSION,"exported_at":datetime.now().isoformat(),"source_count":len(sources)},ensure_ascii=False))
            messagebox.showinfo(G.APP_TITLE,f"数据库已导出，含 {len(sources)} 份源文件:\n{path}")
        except Exception as exc:messagebox.showerror(G.APP_TITLE,f"数据库导出失败: {exc}")

    def _import_database(self):
        path=filedialog.askopenfilename(title="导入数据库",filetypes=[("ZIP","*.zip")])
        if not path:return
        root=G.dataset_path().parent
        allowed={G.DATASET_NAME,G.OVERRIDES_NAME,G.OUNCE_CONFIG_NAME,SETTINGS_NAME,"pcb_report_dataset.csv","pcb_report_stackup_tables.csv","pcb_hole_copper_tables.csv","pcb_solder_mask_tables.csv","pcb_report_tree.json","excel_extract_summary.json"}
        try:
            with zipfile.ZipFile(path) as archive:
                data=json.loads(archive.read(G.DATASET_NAME))
                if not isinstance(data.get("rows"),list):raise ValueError("数据库缺少 rows 数组")
                if data.get("schema_version",1)>SCHEMA_VERSION:raise ValueError("数据库来自更高版本，请先升级软件")
                entries=[]
                for info in archive.infolist():
                    name=info.filename.replace("\\","/")
                    target=(root/name).resolve()
                    if not target.is_relative_to(root.resolve()):raise ValueError("备份包包含非法路径")
                    if info.is_dir():continue
                    if name in allowed or name.startswith("source_files/"):entries.append((info,target))
                # Read/CRC-check the complete backup before replacing current data.
                if archive.testzip():raise ValueError("备份包校验失败")
                backup=root/"backups"/f"before_import_{datetime.now():%Y%m%d_%H%M%S_%f}.zip"
                backup.parent.mkdir(exist_ok=True)
                with zipfile.ZipFile(backup,"w",zipfile.ZIP_DEFLATED) as saved:
                    for name in allowed:
                        if (root/name).is_file():saved.write(root/name,name)
                    for src in G.packaged_source_root().rglob("*"):
                        if src.is_file():saved.write(src,src.relative_to(root).as_posix())
                try:
                    for info,target in entries:
                        target.parent.mkdir(parents=True,exist_ok=True)
                        with archive.open(info) as src,target.open("wb") as dst:shutil.copyfileobj(src,dst)
                    if G.OVERRIDES_NAME not in archive.namelist():G.write_json(G.overrides_path(),{})
                    if G.OUNCE_CONFIG_NAME not in archive.namelist():G.write_json(root/G.OUNCE_CONFIG_NAME,builder.DEFAULT_OUNCE_CONFIG)
                    if SETTINGS_NAME not in archive.namelist():G.write_json(root/SETTINGS_NAME,{"colors":DEFAULT_COLORS})
                    self._reload_data()
                except Exception:
                    with zipfile.ZipFile(backup) as saved:saved.extractall(root)
                    self._reload_data()
                    raise
            self.preview_cache.clear()
            messagebox.showinfo(G.APP_TITLE,"数据库与源文件已恢复，导入前数据已自动备份。")
        except Exception as exc:messagebox.showerror(G.APP_TITLE,f"数据库导入失败: {exc}")
