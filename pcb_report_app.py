#!/usr/bin/env python
"""Offline Excel-style desktop UI for PCB report dataset."""

from __future__ import annotations

import csv
import copy
import html
import json
import math
import os
import shutil
import statistics
import sys
if __name__=='__main__' and len(sys.argv)==4 and sys.argv[1]=='--vision-job':
    from image_compute import worker_main
    raise SystemExit(worker_main(sys.argv[2],sys.argv[3]))
import tkinter as tk
import tkinter.font as tkfont
import zipfile
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import excel_dataset_builder
from ui_design_system import LIGHT, foreground_for


APP_TITLE = "PCB报告数据处理工具"
COPYRIGHT_NOTICE = "此软件仅供仿真与PCB设计团队使用。"
DATASET_NAME = "pcb_report_dataset.json"
OVERRIDES_NAME = "pcb_report_user_overrides.json"
OUNCE_CONFIG_NAME = "pcb_ounce_thresholds.json"

ROW_H = 28
HEADER_H = 34
INDEX_W = 46
FONT = ("Microsoft YaHei UI", -12)
HEADER_FONT = ("Microsoft YaHei UI", -12, "bold")

PARENT_COLUMNS = [
    ("pcb_code", "PCB编码", 224),
    ("sn_code", "SN编码", 136),
    ("project_name", "项目名称", 104),
    ("pcb_type", "PCB板类型", 96),
    ("date_yyyymm", "日期", 72),
    ("report_issue_date", "报告出具时间", 104),
    ("layer_count_category", "板层类型", 80),
    ("resin_plug_category", "树脂塞孔分类", 96),
    ("manufacturer", "厂家", 144),
    ("source_pdf", "来源文件", 184),
]

STACKUP_COLUMNS = [
    ("row_label", "叠层名称", 90),
    ("layer_type", "层类型", 90),
    ("comparator", "比较符", 70),
    ("requirement", "要求厚度", 120),
    ("unit", "单位", 60),
    ("measured", "实测值", 90),
    ("ounce_category", "盎司分类", 90),
    ("anomaly_status", "异常与否", 90),
    ("metal_position", "内外层", 80),
    ("source_line", "来源行", 520),
    ("remark", "备注", 180),
]

ALL_COLUMNS = PARENT_COLUMNS + STACKUP_COLUMNS
PARENT_KEYS = {key for key, _label, _width in PARENT_COLUMNS}
STACK_KEYS = {key for key, _label, _width in STACKUP_COLUMNS}

# Compatibility names for the existing grid; values come only from theme tokens.
globals().update(LIGHT)


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def dataset_path() -> Path:
    if getattr(sys, "frozen", False) or (app_dir() / "data" / "pcb_library.sqlite").exists():
        return app_dir() / DATASET_NAME
    direct = app_dir() / DATASET_NAME
    if direct.exists():
        return direct
    nested = app_dir() / "数据处理工具" / DATASET_NAME
    return nested


def overrides_path() -> Path:
    return dataset_path().parent / OVERRIDES_NAME


def read_json(path: Path) -> dict:
    from library_store import legacy_read
    managed = legacy_read(path)
    if managed is not None:
        return managed
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    from library_store import legacy_write
    if legacy_write(path, data):
        return
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def display_path(value: str) -> str:
    if not value:
        return ""
    return Path(value).name if Path(value).name else value


def packaged_source_root() -> Path:
    return dataset_path().parent / "source_files"


class LegacyPcbReportApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        from library_store import APP_VERSION
        self.title(f'{APP_TITLE} {APP_VERSION}')
        self.geometry("1680x940")
        self.minsize(1250, 720)

        self.rows: list[dict] = []
        self.filtered_rows: list[dict] = []
        self.visual_rows: list[dict] = []
        self.overrides: dict = {"cells": {}, "rows": {}, "stack_rows": {}}
        self.filters: dict[str, set[str]] = {}
        self.sort_key: str | None = None
        self.sort_reverse = False
        self.hidden_columns: set[str] = set()
        self.selection: set[str] = set()
        self.anchor_cell: tuple[int, str] | None = None
        self.drag_start: tuple[int, str] | None = None
        self.edit_widget: ttk.Entry | None = None
        self.zoom = 1.0
        self.preview_visible = False
        self.preview_loaded_path = ""
        self.preview_cache: dict[str, list[tuple[str, str]]] = {}
        self._column_cache_key: tuple[float, tuple[str, ...]] | None = None
        self._column_cache: list[tuple[str, str, int, int]] = []
        self._draw_job: str | None = None
        self.search_var = tk.StringVar()
        self.status_var = tk.StringVar()
        self.zoom_var = tk.StringVar(value="100%")

        self._load_all()
        self._build_ui()
        self._apply_filters()

    def destroy(self) -> None:
        self.update_idletasks()
        for job in self.tk.call('after', 'info'):
            self.tk.call('after', 'cancel', job)
        super().destroy()

    def _load_all(self) -> None:
        if not dataset_path().exists():
            raise FileNotFoundError(f"未找到数据文件: {dataset_path()}")
        self.rows = read_json(dataset_path()).get("rows", [])
        self.overrides = read_json(overrides_path()) if overrides_path().exists() else {"cells": {}, "rows": {}, "stack_rows": {}}
        self.overrides.setdefault("cells", {})
        self.overrides.setdefault("rows", {})
        self.overrides.setdefault("stack_rows", {})
        self._remap_source_paths()
        self._apply_derived_fields()
        self._migrate_old_overrides()
        self._apply_overrides()

    def _apply_derived_fields(self) -> None:
        thresholds = excel_dataset_builder.ensure_ounce_config(dataset_path().parent)
        for row in self.rows:
            row.setdefault("resin_plug_category", "非树脂塞孔")
            row.setdefault("manufacturer", "")
            table = row.get("stackup_table") or []
            normalized = []
            for item in table:
                if isinstance(item, dict):
                    normalized.append(excel_dataset_builder.StackupRow(
                        row_order=int(item.get("row_order") or len(normalized) + 1),
                        source_page=int(item.get("source_page") or 0),
                        row_label=str(item.get("row_label") or ""),
                        layer_type=str(item.get("layer_type") or ""),
                        comparator=str(item.get("comparator") or ""),
                        requirement=str(item.get("requirement") or ""),
                        unit=str(item.get("unit") or ""),
                        measured=str(item.get("measured") or ""),
                        ounce_category=str(item.get("ounce_category") or ""),
                        anomaly_status=str(item.get("anomaly_status") or ""),
                        metal_position=str(item.get("metal_position") or ""),
                        status=str(item.get("status") or ""),
                        source_line=str(item.get("source_line") or ""),
                        remark=str(item.get("remark") or ""),
                        item_id=str(item.get("item_id") or ""),
                        source_id=str(item.get("source_id") or ""),
                        **{key:item[key] for key in ('sheet','source_cell','source_row','requirement_cell','formula','raw_value','diagnostic') if key in item},
                    ))
            excel_dataset_builder.apply_metal_position_and_ounce(normalized, thresholds)
            row["stackup_table"] = [excel_dataset_builder.asdict(item) for item in normalized]

    def _resolve_packaged_source_path(self, row: dict, value: str) -> str:
        if value and Path(value).exists():
            return value
        candidates = []
        for rel_key in ("relative_path",):
            rel = str(row.get(rel_key) or "")
            if rel:
                candidates.append(packaged_source_root() / rel)
        if value:
            candidates.append(packaged_source_root() / Path(value).name)
        for source_file in row.get("source_files") or []:
            if source_file:
                candidates.append(packaged_source_root() / Path(source_file).name)
        for candidate in candidates:
            if candidate.exists():
                return str(candidate)
        return value

    def _remap_source_paths(self) -> None:
        root = packaged_source_root()
        if not root.exists():
            return
        for row in self.rows:
            source_pdf = self._resolve_packaged_source_path(row, str(row.get("source_pdf") or ""))
            row["source_pdf"] = source_pdf
            row["review_md"] = self._resolve_packaged_source_path(row, str(row.get("review_md") or source_pdf))
            row["document_dir"] = str(Path(source_pdf).parent) if source_pdf else str(root)
            remapped_files = []
            for source_file in row.get("source_files") or []:
                remapped_files.append(self._resolve_packaged_source_path(row, str(source_file or "")))
            if remapped_files:
                row["source_files"] = remapped_files

    def _migrate_old_overrides(self) -> None:
        if self.overrides.get("cells") or not self.overrides.get("rows"):
            self.overrides.setdefault("cells", {})
            return
        cells = self.overrides.setdefault("cells", {})
        for row_id, data in self.overrides.get("rows", {}).items():
            values = data.get("values", {})
            locked = set(data.get("locked_fields", []))
            for field, value in values.items():
                if field == "stackup_table":
                    for idx, item in enumerate(value or []):
                        for stack_field, stack_value in item.items():
                            key = self._cell_key_parts(row_id, "stack", idx, stack_field)
                            cells[key] = {"value": stack_value, "locked": "stackup_table" in locked}
                else:
                    key = self._cell_key_parts(row_id, "parent", 0, field)
                    cells[key] = {"value": value, "locked": field in locked}

    def _apply_overrides(self) -> None:
        cells = self.overrides.setdefault("cells", {})
        for row in self.rows:
            row_id = row.get("row_id", "")
            for field, _label, _width in PARENT_COLUMNS:
                key = self._cell_key_parts(row_id, "parent", 0, field)
                if key in cells:
                    row[field] = cells[key].get("value", "")
            table = row.get("stackup_table") or []
            if row_id in self.overrides.setdefault("stack_rows", {}):
                table = [dict(item) for item in self.overrides["stack_rows"].get(row_id, [])]
                row["stackup_table"] = table
            for idx, item in enumerate(table):
                for field, _label, _width in STACKUP_COLUMNS:
                    key = self._cell_key_parts(row_id, "stack", idx, field)
                    if key in cells:
                        item[field] = cells[key].get("value", "")
            row["stackup_preview"] = self._stackup_preview(table)

    def _save_overrides(self) -> None:
        write_json(overrides_path(), self.overrides)

    def _build_ui(self) -> None:
        self.configure(bg=APP_BG)
        for name in ("TkDefaultFont","TkTextFont","TkMenuFont","TkHeadingFont","TkCaptionFont","TkSmallCaptionFont","TkTooltipFont"):
            try:tkfont.nametofont(name,root=self).configure(family="Microsoft YaHei UI",size=-12)
            except tk.TclError:pass
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", font=FONT, background=APP_BG, foreground=TEXT, borderwidth=0)
        style.configure("TFrame", background=APP_BG)
        style.configure("Glass.TFrame", background=GLASS_BG, relief="flat")
        style.configure("TLabel", background=APP_BG, foreground=TEXT)
        style.configure("TButton", padding=(12, 6), background=ELEVATED_BG, foreground=TEXT, bordercolor=GRID, focusthickness=1, focuscolor=SELECT_OUTLINE, relief="flat")
        style.map("TButton", background=[("active", HOVER_BG), ("pressed", PRESSED_BG)], relief=[("pressed", "flat"), ("active", "flat")])
        style.configure("TEntry", fieldbackground=GLASS_BG, bordercolor=CONTROL_BORDER)
        style.configure("TCombobox", fieldbackground=GLASS_BG, background=ELEVATED_BG)
        style.configure("TMenubutton",padding=(12,6),background=ELEVATED_BG,foreground=TEXT,relief="flat")
        style.map("TMenubutton",background=[("active",HOVER_BG)])
        style.map("TButton",foreground=[("disabled",MUTED_TEXT)],bordercolor=[("focus",SELECT_OUTLINE)])
        style.configure("Treeview", rowheight=28, background=GLASS_BG, fieldbackground=GLASS_BG, foreground=TEXT, bordercolor=GRID)
        style.configure("Treeview.Heading", background=HEADER_BG, foreground=TEXT, font=HEADER_FONT)

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        toolbar = ttk.Frame(self, padding=(10, 8, 10, 6), style="Glass.TFrame")
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.columnconfigure(7, weight=1)

        file_bar = ttk.Frame(toolbar, style="Glass.TFrame")
        edit_bar = ttk.Frame(toolbar, style="Glass.TFrame")
        view_bar = ttk.Frame(toolbar, style="Glass.TFrame")
        search_bar = ttk.Frame(toolbar, style="Glass.TFrame")
        file_bar.grid(row=0, column=0, columnspan=8, sticky="ew")
        edit_bar.grid(row=1, column=0, sticky="w", pady=(6, 0))
        view_bar.grid(row=1, column=1, sticky="w", padx=(14, 0), pady=(6, 0))
        search_bar.grid(row=1, column=7, sticky="ew", pady=(6, 0))
        search_bar.columnconfigure(1, weight=1)

        def add_button(parent: ttk.Frame, col: int, text: str, command) -> None:
            ttk.Button(parent, text=text, command=command).grid(row=0, column=col, padx=(0, 6))

        add_button(file_bar, 0, "导入报告", self._open_source_root)
        add_button(file_bar, 1, "刷新提取", self._refresh_extract)
        add_button(file_bar, 2, "打开源文件", self._open_source_file)
        add_button(file_bar, 3, "预览源文件", self._toggle_preview)
        add_button(file_bar, 4, "金属层厚度统计", self._open_statistics_window)
        add_button(file_bar, 5, "导出CSV", self._export_visible_csv)
        add_button(file_bar, 6, "导出Excel/Word/PDF", self._export_office_table)
        add_button(file_bar, 7, "导出数据库", self._export_database)
        add_button(file_bar, 8, "导入数据库", self._import_database)

        add_button(edit_bar, 0, "锁定单元格", self._lock_selected_cells)
        add_button(edit_bar, 1, "解锁单元格", self._unlock_selected_cells)
        add_button(edit_bar, 2, "新增子行", self._add_stack_row)
        add_button(edit_bar, 3, "删除子行", self._delete_stack_rows)
        add_button(edit_bar, 4, "隐藏列", self._hide_selected_columns)
        add_button(edit_bar, 5, "还原隐藏项", self._restore_hidden_columns)
        add_button(edit_bar, 6, "复原显示", self._reset_view)

        ttk.Button(view_bar, text="-", width=3, command=lambda: self._set_zoom(self.zoom - 0.1)).grid(row=0, column=0, padx=(0, 2))
        ttk.Label(view_bar, textvariable=self.zoom_var, width=6).grid(row=0, column=1, padx=2)
        ttk.Button(view_bar, text="+", width=3, command=lambda: self._set_zoom(self.zoom + 0.1)).grid(row=0, column=2, padx=2)
        ttk.Button(view_bar, text="100%", command=lambda: self._set_zoom(1.0)).grid(row=0, column=3, padx=(6, 0))

        ttk.Label(search_bar, text="筛选").grid(row=0, column=0, padx=(0, 6))
        search = ttk.Entry(search_bar, textvariable=self.search_var)
        search.grid(row=0, column=1, sticky="ew")
        search.bind("<KeyRelease>", lambda _event: self._apply_filters())
        ttk.Label(search_bar, textvariable=self.status_var).grid(row=0, column=2, padx=(12, 0))

        self.main_pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        self.main_pane.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 4))
        copyright_label = ttk.Label(self, text=COPYRIGHT_NOTICE, anchor="center", foreground=MUTED_TEXT)
        copyright_label.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 6))

        grid = ttk.Frame(self.main_pane)
        self.main_pane.add(grid, weight=5)
        grid.columnconfigure(0, weight=1)
        grid.rowconfigure(1, weight=1)

        self.preview_frame = ttk.Frame(self.main_pane)
        self.preview_frame.columnconfigure(0, weight=1)
        self.preview_frame.rowconfigure(1, weight=1)
        ttk.Label(self.preview_frame, text="源文件预览", font=HEADER_FONT).grid(row=0, column=0, sticky="w", padx=8, pady=6)
        self.preview_tabs = ttk.Notebook(self.preview_frame)
        self.preview_tabs.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))

        self.header = tk.Canvas(grid, height=HEADER_H, bg=HEADER_BG, highlightthickness=0)
        self.header.grid(row=0, column=0, sticky="ew")
        self.canvas = tk.Canvas(grid, bg=GLASS_BG, highlightthickness=0)
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self.vbar = ttk.Scrollbar(grid, orient="vertical", command=self._yview)
        self.vbar.grid(row=1, column=1, sticky="ns")
        self.hbar = ttk.Scrollbar(grid, orient="horizontal", command=self._xview)
        self.hbar.grid(row=2, column=0, sticky="ew")
        self.canvas.configure(yscrollcommand=self.vbar.set, xscrollcommand=self.hbar.set)
        self.header.configure(xscrollcommand=self.hbar.set)

        self.header.bind("<Button-3>", self._header_context)
        self.header.bind("<Button-1>", self._header_left_click)
        self.canvas.bind("<Button-1>", self._cell_click)
        self.canvas.bind("<B1-Motion>", self._cell_drag)
        self.canvas.bind("<Double-1>", self._cell_double_click)
        self.canvas.bind("<Configure>", lambda _event: self._schedule_draw())
        self.canvas.bind("<MouseWheel>", self._on_mousewheel)
        self.canvas.configure(takefocus=True)
        for direction in ('Left','Right','Up','Down'):
            self.canvas.bind('<'+direction+'>',self._navigate_selection)
            self.canvas.bind('<Shift-'+direction+'>',self._navigate_selection)
        self.canvas.bind('<Return>',self._edit_keyboard_cell)
        self.canvas.bind('<F2>',self._edit_keyboard_cell)
        self.header.bind("<MouseWheel>", self._on_mousewheel)
        self.bind("<Control-l>", lambda _event: self._lock_selected_cells())
        self.bind("<Control-u>", lambda _event: self._unlock_selected_cells())

    def _xview(self, *args: object) -> None:
        self.canvas.xview(*args)
        self.header.xview(*args)
        self._schedule_draw()

    def _yview(self, *args: object) -> None:
        self.canvas.yview(*args)
        self._schedule_draw()

    def _row_h(self) -> int:
        return max(18, int(ROW_H * self.zoom))

    def _row_top(self,index):return index*self._row_h()

    def _row_at(self,y):return int(y)//self._row_h()

    def _header_h(self) -> int:
        return max(24, int(HEADER_H * self.zoom))

    def _font(self) -> tuple[str, int]:
        return ("Microsoft YaHei UI", -max(9, int(12 * self.zoom)))

    def _header_font(self) -> tuple[str, int, str]:
        return ("Microsoft YaHei UI", -max(9, int(12 * self.zoom)), "bold")

    def _set_zoom(self, value: float) -> None:
        self.zoom = min(2.0, max(0.6, round(value, 2)))
        self.zoom_var.set(f"{int(self.zoom * 100)}%")
        self._column_cache_key = None
        self.header.configure(height=self._header_h())
        self._draw()

    def _on_mousewheel(self, event: tk.Event) -> str:
        from ui_design_system import wheel_units
        steps=wheel_units(event)
        if not steps:return 'break'
        delta=-steps
        ctrl = bool(event.state & 0x0004)
        shift = bool(event.state & 0x0001)
        if ctrl:
            old=self.zoom;local_y=self.canvas.canvasy(getattr(event,'y',0));local_x=self.canvas.canvasx(getattr(event,'x',0))
            self._set_zoom(self.zoom + .1*steps)
            if old:
                box=self.canvas.bbox('all')
                if box:
                    self.canvas.xview_moveto(max(0,(local_x*self.zoom/old-getattr(event,'x',0))/max(1,box[2])))
                    self.canvas.yview_moveto(max(0,(local_y*self.zoom/old-getattr(event,'y',0))/max(1,box[3])))
                    self.header.xview_moveto(self.canvas.xview()[0]);self._schedule_draw()
        elif shift:
            self._xview("scroll", delta * 4, "units")
        else:
            self.canvas.yview_scroll(delta * 3, "units")
            self._schedule_draw()
        return "break"

    def _visible_columns(self) -> list[tuple[str, str, int]]:
        return [column for column in ALL_COLUMNS if column[0] not in self.hidden_columns]

    def _column_positions(self) -> list[tuple[str, str, int, int]]:
        cache_key = (self.zoom, tuple(sorted(self.hidden_columns)))
        if self._column_cache_key == cache_key:
            return self._column_cache
        x = INDEX_W
        positions = []
        for key, label, width in self._visible_columns():
            scaled_width = max(42, int(width * self.zoom))
            positions.append((key, label, x, scaled_width))
            x += scaled_width
        self._column_cache_key = cache_key
        self._column_cache = positions
        return positions

    def _total_width(self) -> int:
        return INDEX_W + sum(max(42, int(width * self.zoom)) for _key, _label, width in self._visible_columns())

    def _flatten_rows(self) -> None:
        visual = []
        for group_number, row in enumerate(self.filtered_rows, 1):
            stack = row.get("stackup_table") or [{}]
            group_start = len(visual)
            group_size = len(stack)
            for idx, item in enumerate(stack):
                visual.append(
                    {
                        "row": row,
                        "stack": item,
                        "stack_index": idx,
                        "group_start": group_start,
                        "group_size": group_size,
                        "group_number": group_number,
                        "first": idx == 0,
                    }
                )
        self.visual_rows = visual

    def _draw(self) -> None:
        self._draw_job = None
        self._flatten_rows()
        row_h = self._row_h()
        header_h = self._header_h()
        total_w = self._total_width()
        total_h = max(self._row_top(len(self.visual_rows)), self.canvas.winfo_height())
        self.header.delete("all")
        self.canvas.delete("all")
        self.header.configure(height=header_h, scrollregion=(0, 0, total_w, header_h))
        self.canvas.configure(scrollregion=(0, 0, total_w, total_h))
        self._draw_header()
        self._draw_body()
        self.status_var.set(f"显示 {len(self.filtered_rows)} / {len(self.rows)} 个PCB，{len(self.visual_rows)} 行叠层")

    def _schedule_draw(self) -> None:
        if self._draw_job:
            self.after_cancel(self._draw_job)
        self._draw_job = self.after(30, self._draw)

    def _draw_header(self) -> None:
        header_h = self._header_h()
        self.header.create_rectangle(0, 0, INDEX_W, header_h, fill=HEADER_BG, outline=GRID)
        self.header.create_text(INDEX_W / 2, header_h / 2, text="#", font=self._header_font(), fill=TEXT)
        for key, label, x, width in self._column_positions():
            fill = SOURCE_BG if key == "source_pdf" else (PARENT_BG if key in PARENT_KEYS else STACK_BG)
            if key in self.filters:
                fill = FILTER_BG
            self.header.create_rectangle(x, 0, x + width, header_h, fill=fill, outline=GRID)
            arrow = ""
            if self.sort_key == key:
                arrow = " ▲" if not self.sort_reverse else " ▼"
            mark = " *" if key in self.filters else ""
            self.header.create_text(x + 6, header_h / 2, text=label + mark + arrow, anchor="w", font=self._header_font(), fill=TEXT)

    def _draw_body(self) -> None:
        row_h = self._row_h()
        font = self._font()
        if not self.visual_rows:
            return
        view_top = max(0, int(self.canvas.canvasy(0)) - row_h * 3)
        view_bottom = int(self.canvas.canvasy(self.canvas.winfo_height())) + row_h * 3
        start_idx = max(0, self._row_at(view_top))
        end_idx = min(len(self.visual_rows), self._row_at(view_bottom) + 1)
        view_left = int(self.canvas.canvasx(0)) - 80
        view_right = int(self.canvas.canvasx(self.canvas.winfo_width())) + 80
        columns = [col for col in self._column_positions() if col[2] + col[3] >= view_left and col[2] <= view_right]
        drawn_parent_groups: set[tuple[int, str]] = set()
        for idx in range(start_idx, end_idx):
            visual = self.visual_rows[idx]
            y = self._row_top(idx)
            row_h = self._row_top(idx+1)-y
            self.canvas.create_rectangle(0, y, INDEX_W, y + row_h, fill=SOURCE_BG, outline=GRID)
            if visual["first"]:
                self.canvas.create_text(INDEX_W / 2, y + row_h / 2, text=str(visual["group_number"]), font=font, fill=MUTED_TEXT)
            for key, _label, x, width in columns:
                if key in PARENT_KEYS:
                    group_key = (visual["group_start"], key)
                    if group_key in drawn_parent_groups:
                        continue
                    drawn_parent_groups.add(group_key)
                cell_y = self._row_top(visual['group_start']) if key in PARENT_KEYS else y
                cell_h = self._row_top(visual['group_start']+visual['group_size'])-cell_y if key in PARENT_KEYS else row_h
                value = self._cell_value(idx, key)
                cell_key = self._cell_key(idx, key)
                fill = self._cell_fill(key, cell_key, idx)
                self.canvas.create_rectangle(x, cell_y, x + width, cell_y + cell_h, fill=fill, outline=GRID)
                clipped = self._grid_cell_text(value,width,cell_h) if hasattr(self,'_grid_cell_text') else self._clip_text(value,width)
                text_y=cell_y+cell_h/2
                if key in PARENT_KEYS:
                    visible_top=max(cell_y,self.canvas.canvasy(0))
                    visible_bottom=min(cell_y+cell_h,self.canvas.canvasy(self.canvas.winfo_height()))
                    text_y=(visible_top+visible_bottom)/2
                self.canvas.create_text(x + 6, text_y, text=clipped, anchor="w", font=font, fill=self._cell_foreground(idx,key,fill))
                if cell_key in self.selection:
                    self.canvas.create_rectangle(x + 1, cell_y + 1, x + width - 1, cell_y + cell_h - 1, outline=SELECT_OUTLINE, width=2)

    def _cell_foreground(self,idx,key,fill):
        return foreground_for(fill,TEXT)

    def _cell_fill(self, key: str, cell_key: str, idx: int) -> str:
        if cell_key in self.selection:
            return SELECT_BG
        if self._is_locked(cell_key):
            return LOCK_BG
        if key == "source_pdf":
            return SOURCE_BG
        if key == "anomaly_status":
            value = self._cell_value(idx, key)
            if value == "异常":
                return ANOMALY_BG
            if value == "正常":
                return NORMAL_BG
        if key in PARENT_KEYS:
            return PARENT_BG
        return STACK_BG

    def _clip_text(self, value: object, width: int) -> str:
        text = str(value or "").replace("\n", " ")
        limit = max(4, int(width / max(6, 8 * self.zoom)))
        return text if len(text) <= limit else text[: limit - 1] + "…"

    def _cell_value(self, visual_idx: int, key: str) -> str:
        visual = self.visual_rows[visual_idx]
        if key in PARENT_KEYS:
            value = visual["row"].get(key, "")
            return display_path(value) if key == "source_pdf" else str(value or "")
        return str((visual["stack"] or {}).get(key, "") or "")

    def _set_cell_value(self, visual_idx: int, key: str, value: str) -> None:
        visual = self.visual_rows[visual_idx]
        if key in PARENT_KEYS:
            visual["row"][key] = value
        else:
            table = visual["row"].setdefault("stackup_table", [])
            while len(table) <= visual["stack_index"]:
                table.append({})
            table[visual["stack_index"]][key] = value
            if key in {"measured", "layer_type", "metal_position"}:
                self._refresh_derived_stack_fields(visual["row"], visual["stack_index"])
            visual["row"]["stackup_preview"] = self._stackup_preview(table)
        self._store_cell_override(visual_idx, key, value, self._is_locked(self._cell_key(visual_idx, key)))

    def _refresh_derived_stack_fields(self, row: dict, stack_index: int | None = None, thresholds=None) -> None:
        if thresholds is None:thresholds = excel_dataset_builder.ensure_ounce_config(dataset_path().parent)
        table = row.get("stackup_table") or []
        if stack_index is None:
            for idx, _item in enumerate(table):
                self._refresh_derived_stack_fields(row, idx, thresholds)
            return
        if stack_index >= len(table):
            return
        item = table[stack_index]
        row_id = row.get("row_id", "")
        if not self._is_locked(self._cell_key_parts(row_id, "stack", stack_index, "ounce_category")):
            item["ounce_category"] = excel_dataset_builder.ounce_category(
                str(item.get("measured") or ""),
                str(item.get("layer_type") or ""),
                thresholds,
                str(item.get("metal_position") or ""),
                str(item.get('unit') or 'um'),
            )
        if not self._is_locked(self._cell_key_parts(row_id, "stack", stack_index, "anomaly_status")):
            item["anomaly_status"] = excel_dataset_builder.copper_anomaly_status(
                str(item.get("measured") or ""),
                str(item.get("layer_type") or ""),
                str(item.get("metal_position") or ""),
                str(item.get('unit') or 'um'),
            )

    def _cell_key(self, visual_idx: int, key: str) -> str:
        visual = self.visual_rows[visual_idx]
        kind = "parent" if key in PARENT_KEYS else "stack"
        index = 0 if key in PARENT_KEYS else visual["stack_index"]
        return self._cell_key_parts(visual["row"].get("row_id", ""), kind, index, key)

    def _cell_key_parts(self, row_id: str, kind: str, index: int, field: str) -> str:
        return f"{row_id}|{kind}|{index}|{field}"

    def _is_locked(self, cell_key: str) -> bool:
        return bool(self.overrides.get("cells", {}).get(cell_key, {}).get("locked"))

    def _store_cell_override(self, visual_idx: int, key: str, value: str, locked: bool) -> None:
        cell_key = self._cell_key(visual_idx, key)
        self.overrides.setdefault("cells", {})[cell_key] = {"value": value, "locked": locked}

    def _hit_cell(self, event: tk.Event) -> tuple[int, str] | None:
        y = int(self.canvas.canvasy(event.y))
        x = int(self.canvas.canvasx(event.x))
        idx = self._row_at(y)
        if idx < 0 or idx >= len(self.visual_rows):
            return None
        for key, _label, col_x, width in self._column_positions():
            if col_x <= x < col_x + width:
                if key in PARENT_KEYS:
                    idx = self.visual_rows[idx]["group_start"]
                return idx, key
        return None

    def _hit_header(self, event: tk.Event) -> str | None:
        x = int(self.header.canvasx(event.x))
        for key, _label, col_x, width in self._column_positions():
            if col_x <= x < col_x + width:
                return key
        return None

    def _cell_click(self, event: tk.Event) -> None:
        self.canvas.focus_set()
        self._finish_edit()
        hit = self._hit_cell(event)
        if not hit:
            return
        idx, key = hit
        self.keyboard_cell=hit
        ctrl = bool(event.state & 0x0004)
        shift = bool(event.state & 0x0001)
        if shift and self.anchor_cell:
            self.selection = self._range_keys(self.anchor_cell, hit)
        elif ctrl:
            cell_key = self._cell_key(idx, key)
            if cell_key in self.selection:
                self.selection.remove(cell_key)
            else:
                self.selection.add(cell_key)
            self.anchor_cell = hit
        else:
            self.selection = {self._cell_key(idx, key)}
            self.anchor_cell = hit
        self.drag_start = hit
        self._draw()
        self._update_preview()

    def _navigate_selection(self,event):
        if not self.visual_rows:return 'break'
        columns=[key for key,label,width in self._visible_columns()]
        if not columns:return 'break'
        idx,key=getattr(self,'keyboard_cell',None) or self.anchor_cell or (0,columns[0])
        idx=min(idx,len(self.visual_rows)-1)
        if key not in columns:key=columns[0]
        if self.anchor_cell and self.anchor_cell[1] not in columns:self.anchor_cell=(idx,key)
        if event.keysym in ('Left','Right'):
            key=columns[max(0,min(len(columns)-1,columns.index(key)+(1 if event.keysym=='Right' else -1)))]
        else:
            delta=1 if event.keysym=='Down' else -1
            if key in PARENT_KEYS:
                group=self.visual_rows[idx]
                idx=group['group_start']+group['group_size'] if delta>0 else group['group_start']-1
            else:idx+=delta
            idx=max(0,min(len(self.visual_rows)-1,idx))
        hit=(idx,key)
        if event.state&1 and self.anchor_cell:self.selection=self._range_keys(self.anchor_cell,hit)
        else:self.selection={self._cell_key(idx,key)};self.anchor_cell=hit
        self.keyboard_cell=hit
        y=self._row_top(idx);total=max(1,self._row_top(len(self.visual_rows)))
        if y<self.canvas.canvasy(0) or self._row_top(idx+1)>self.canvas.canvasy(self.canvas.winfo_height()):self._yview('moveto',y/total)
        for col,label,x,width in self._column_positions():
            if col==key and (x<self.canvas.canvasx(0) or x+width>self.canvas.canvasx(self.canvas.winfo_width())):
                self._xview('moveto',max(0,x-INDEX_W)/max(1,float(self.canvas.cget('scrollregion').split()[2])))
        self._draw();self._update_preview();return 'break'

    def _edit_keyboard_cell(self,event=None):
        hit=getattr(self,'keyboard_cell',None) or self.anchor_cell
        if hit:self._start_edit(*hit)
        return 'break'

    def _cell_drag(self, event: tk.Event) -> None:
        hit = self._hit_cell(event)
        if not hit or not self.drag_start:
            return
        self.selection = self._range_keys(self.drag_start, hit)
        self._draw()
        self._update_preview()

    def _range_keys(self, start: tuple[int, str], end: tuple[int, str]) -> set[str]:
        start_idx, start_key = start
        end_idx, end_key = end
        keys = [key for key, _label, _width in self._visible_columns()]
        c1, c2 = keys.index(start_key), keys.index(end_key)
        r1, r2 = sorted((start_idx, end_idx))
        c1, c2 = sorted((c1, c2))
        selected = set()
        for ridx in range(r1, r2 + 1):
            if ridx >= len(self.visual_rows):
                continue
            for key in keys[c1 : c2 + 1]:
                selected.add(self._cell_key(ridx, key))
        return selected

    def _cell_double_click(self, event: tk.Event) -> None:
        hit = self._hit_cell(event)
        if hit:
            self._start_edit(*hit)

    def _start_edit(self, visual_idx: int, key: str) -> None:
        if not self.visual_rows:
            return
        self._finish_edit()
        row_top = self._row_top(visual_idx)
        row_h = self._row_top(visual_idx+1)-row_top
        if key in PARENT_KEYS:
            start=self.visual_rows[visual_idx]['group_start']
            row_top = self._row_top(start)
            height = self._row_top(start+self.visual_rows[visual_idx]['group_size'])-row_top
        else:
            height = row_h
        x = next(col_x for col_key, _label, col_x, _width in self._column_positions() if col_key == key)
        width = next(width for col_key, _label, _col_x, width in self._column_positions() if col_key == key)
        value = self._cell_value(visual_idx, key)
        sx = x - self.canvas.canvasx(0)
        sy = row_top - self.canvas.canvasy(0)
        self.edit_widget = ttk.Entry(self.canvas)
        self.edit_widget.insert(0, value)
        self.edit_widget.select_range(0, tk.END)
        self.edit_widget.focus_set()
        self.edit_widget.place(x=sx + 1, y=sy + 1, width=width - 2, height=min(height, row_h) - 2)

        def commit(_event: object | None = None) -> None:
            if self.edit_widget:
                self._set_cell_value(visual_idx, key, self.edit_widget.get())
            self._finish_edit()
            self._draw()
            self._save_overrides()

        self.edit_widget.bind("<Return>", commit)
        self.edit_widget.bind("<FocusOut>", commit)
        self.edit_widget.bind("<Escape>", lambda _event: self._finish_edit())

    def _finish_edit(self) -> None:
        if self.edit_widget:
            widget=self.edit_widget;self.edit_widget=None;widget.destroy()

    def _lock_selected_cells(self) -> None:
        for cell_key in self.selection:
            row_idx, key = self._resolve_cell_key(cell_key)
            if row_idx is None:
                continue
            value = self._cell_value(row_idx, key)
            self.overrides.setdefault("cells", {})[cell_key] = {"value": value, "locked": True}
        self._save_overrides()
        self._draw()

    def _unlock_selected_cells(self) -> None:
        for cell_key in self.selection:
            if cell_key in self.overrides.setdefault("cells", {}):
                self.overrides["cells"][cell_key]["locked"] = False
        self._save_overrides()
        self._draw()

    def _resolve_cell_key(self, cell_key: str) -> tuple[int | None, str]:
        parts = cell_key.split("|")
        if len(parts) != 4:
            return None, ""
        row_id, kind, index_text, field = parts
        for idx, visual in enumerate(self.visual_rows):
            if visual["row"].get("row_id") != row_id:
                continue
            if kind == "parent" and field in PARENT_KEYS:
                return visual["group_start"], field
            if kind == "stack" and visual["stack_index"] == int(index_text):
                return idx, field
        return None, field

    def _header_left_click(self, event: tk.Event) -> None:
        key = self._hit_header(event)
        if not key:
            return
        if self.sort_key == key:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_key = key
            self.sort_reverse = False
        self._apply_filters()

    def _header_context(self, event: tk.Event) -> None:
        key = self._hit_header(event)
        if not key:
            return
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="升序排列", command=lambda: self._set_sort(key, False))
        menu.add_command(label="降序排列", command=lambda: self._set_sort(key, True))
        menu.add_separator()
        menu.add_command(label="按值筛选...", command=lambda: self._open_filter_dialog(key))
        menu.add_command(label="清除此列筛选", command=lambda: self._clear_filter(key))
        if key == "ounce_category":
            menu.add_separator()
            menu.add_command(label="设置盎司判定区间...", command=self._open_ounce_threshold_dialog)
        menu.add_separator()
        menu.add_command(label="隐藏此列", command=lambda: self._hide_column(key))
        menu.tk_popup(event.x_root, event.y_root)

    def _open_ounce_threshold_dialog(self) -> None:
        config_path = dataset_path().parent / OUNCE_CONFIG_NAME
        config = excel_dataset_builder.ensure_ounce_config(dataset_path().parent)
        win = tk.Toplevel(self)
        win.title("设置盎司判定区间")
        win.geometry("860x680")
        win.transient(self)
        win.grab_set()
        win.columnconfigure(0, weight=1)
        win.rowconfigure(2, weight=1)
        ttk.Label(win, text="按 um 设置多个判定区间；最大值留空表示无上限。外层和内层可分别设置，保存后会重新计算未锁定的盎司分类和异常状态。", wraplength=800).grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 8))
        reference = config["reference_thresholds"]
        reference_box = ttk.LabelFrame(win, text="参考区间（首次升级时保存，不随当前设置修改）", padding=8)
        reference_box.grid(row=1, column=0, sticky="ew", padx=12, pady=(0,8))
        for index, (key, title) in enumerate((("outer_thresholds", "外层"), ("inner_thresholds", "内层"))):
            parts = [f"[{item.get('min_um') if item.get('min_um') is not None else '-∞'}, {item.get('max_um') if item.get('max_um') is not None else '+∞'}) um = {item['label']}" for item in reference[key]]
            ttk.Label(reference_box, text=title + "：" + "；".join(parts), wraplength=790).grid(row=index,column=0,sticky="w",pady=3)
        notebook = ttk.Notebook(win)
        notebook.grid(row=2, column=0, sticky="nsew", padx=12)
        threshold_groups: dict[str, list[tuple[tk.StringVar, tk.StringVar, tk.StringVar]]] = {}

        def add_threshold_tab(title: str, key: str) -> None:
            frame = ttk.Frame(notebook, padding=8)
            frame.columnconfigure(0, weight=1)
            frame.rowconfigure(1, weight=1)
            notebook.add(frame, text=title)
            toolbar = ttk.Frame(frame)
            toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
            rows_frame = ttk.Frame(frame)
            rows_frame.grid(row=1, column=0, sticky="nsew")
            for col in range(4):
                rows_frame.columnconfigure(col, weight=1 if col < 3 else 0)
            threshold_groups[key] = []

            def render_rows() -> None:
                for child in rows_frame.winfo_children():
                    child.destroy()
                for col, label in enumerate(["标签", "最小um(含)", "最大um(不含)", "操作"]):
                    ttk.Label(rows_frame, text=label, font=HEADER_FONT).grid(row=0, column=col, sticky="w", padx=4, pady=4)
                for ridx, (label_var, min_var, max_var) in enumerate(threshold_groups[key], 1):
                    ttk.Entry(rows_frame, textvariable=label_var, width=18).grid(row=ridx, column=0, padx=4, pady=3, sticky="ew")
                    ttk.Entry(rows_frame, textvariable=min_var, width=18).grid(row=ridx, column=1, padx=4, pady=3, sticky="ew")
                    ttk.Entry(rows_frame, textvariable=max_var, width=18).grid(row=ridx, column=2, padx=4, pady=3, sticky="ew")
                    ttk.Button(rows_frame, text="删除", command=lambda index=ridx - 1: delete_row(index)).grid(row=ridx, column=3, padx=4, pady=3)

            def add_row(item: dict | None = None) -> None:
                item = item or {}
                label_var = tk.StringVar(value=str(item.get("label") or ""))
                min_var = tk.StringVar(value="" if item.get("min_um") is None else str(item.get("min_um")))
                max_var = tk.StringVar(value="" if item.get("max_um") is None else str(item.get("max_um")))
                threshold_groups[key].append((label_var, min_var, max_var))
                render_rows()

            def delete_row(index: int) -> None:
                if 0 <= index < len(threshold_groups[key]):
                    del threshold_groups[key][index]
                    render_rows()

            def reset_default() -> None:
                threshold_groups[key].clear()
                for item in excel_dataset_builder.DEFAULT_OUNCE_THRESHOLDS:
                    threshold_groups[key].append((
                        tk.StringVar(value=str(item.get("label") or "")),
                        tk.StringVar(value="" if item.get("min_um") is None else str(item.get("min_um"))),
                        tk.StringVar(value="" if item.get("max_um") is None else str(item.get("max_um"))),
                    ))
                render_rows()

            ttk.Button(toolbar, text="新增区间", command=add_row).pack(side="left")
            ttk.Button(toolbar, text="恢复默认", command=reset_default).pack(side="left", padx=8)
            def restore_reference():
                threshold_groups[key].clear()
                for item in reference[key]:
                    threshold_groups[key].append((
                        tk.StringVar(value=item["label"]),
                        tk.StringVar(value="" if item.get("min_um") is None else str(item["min_um"])),
                        tk.StringVar(value="" if item.get("max_um") is None else str(item["max_um"]))))
                render_rows()
            ttk.Button(toolbar, text="恢复参考区间", command=restore_reference).pack(side="left")
            for item in config.get(key, []):
                threshold_groups[key].append((
                    tk.StringVar(value=str(item.get("label") or "")),
                    tk.StringVar(value="" if item.get("min_um") is None else str(item.get("min_um"))),
                    tk.StringVar(value="" if item.get("max_um") is None else str(item.get("max_um"))),
                ))
            if not threshold_groups[key]:
                reset_default()
            else:
                render_rows()

        add_threshold_tab("外层铜厚", "outer_thresholds")
        add_threshold_tab("内层铜厚", "inner_thresholds")
        buttons = ttk.Frame(win)
        buttons.grid(row=3, column=0, sticky="ew", padx=12, pady=12)

        def parse_number(value: str) -> float | None:
            value = value.strip()
            return None if value == "" else float(value)

        def save() -> None:
            new_config = {"reference_thresholds": copy.deepcopy(reference)}
            try:
                for key, entries in threshold_groups.items():
                    new_thresholds = []
                    for label_var, min_var, max_var in entries:
                        label = label_var.get().strip()
                        if not label:
                            continue
                        min_um = parse_number(min_var.get())
                        max_um = parse_number(max_var.get())
                        if min_um is not None and max_um is not None and max_um <= min_um:
                            raise ValueError(f"{label} 的最大值必须大于最小值")
                        new_thresholds.append({"min_um": min_um, "max_um": max_um, "label": label})
                    if not new_thresholds:
                        raise ValueError("内层和外层都至少保留一个盎司区间")
                    new_config[key] = new_thresholds
            except Exception as exc:
                messagebox.showerror(APP_TITLE, f"区间设置无效: {exc}")
                return
            write_json(config_path, new_config)
            for row in self.rows:
                for idx, _item in enumerate(row.get("stackup_table") or []):
                    self._refresh_derived_stack_fields(row, idx)
            self._save_overrides()
            self._draw()
            win.destroy()
            messagebox.showinfo(APP_TITLE, "盎司判定区间已保存并重新计算。")

        ttk.Button(buttons, text="保存", command=save).pack(side="right")
        ttk.Button(buttons, text="取消", command=win.destroy).pack(side="right", padx=8)

    def _set_sort(self, key: str, reverse: bool) -> None:
        self.sort_key = key
        self.sort_reverse = reverse
        self._apply_filters()

    def _column_value_for_row(self, row: dict, key: str) -> str:
        if key in PARENT_KEYS:
            return display_path(row.get(key, "")) if key == "source_pdf" else str(row.get(key, "") or "")
        values = [str(item.get(key, "") or "") for item in row.get("stackup_table", [])]
        return " / ".join(value for value in values if value)

    def _filter_values(self, key: str) -> list[str]:
        values = {self._column_value_for_row(row, key) for row in self.rows}
        return sorted(values, key=lambda item: (item == "", item))

    def _open_filter_dialog(self, key: str) -> None:
        win = tk.Toplevel(self)
        win.title(f"筛选 - {self._column_label(key)}")
        win.geometry("360x520")
        win.transient(self)
        win.grab_set()
        win.columnconfigure(0, weight=1)
        win.rowconfigure(2, weight=1)
        query = tk.StringVar()
        ttk.Label(win, text=self._column_label(key), font=HEADER_FONT).grid(row=0, column=0, sticky="w", padx=10, pady=(10, 6))
        entry = ttk.Entry(win, textvariable=query)
        entry.grid(row=1, column=0, sticky="ew", padx=10)
        frame = ttk.Frame(win)
        frame.grid(row=2, column=0, sticky="nsew", padx=10, pady=8)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        listbox = tk.Listbox(frame, selectmode=tk.MULTIPLE, exportselection=False)
        listbox.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=listbox.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        listbox.configure(yscrollcommand=scrollbar.set)
        all_values = self._filter_values(key)
        selected_values = self.filters.get(key, set(all_values))
        visible_tokens=[]

        def render_values() -> None:
            listbox.delete(0, tk.END)
            visible_tokens.clear()
            needle = query.get().strip().lower()
            for value in all_values:
                label = self._filter_label(key,value) if hasattr(self,'_filter_label') else value or "(空)"
                if needle and needle not in label.lower():
                    continue
                listbox.insert(tk.END, label)
                visible_tokens.append(value)
                if value in selected_values:
                    listbox.selection_set(tk.END)

        def apply() -> None:
            chosen = set()
            for idx in listbox.curselection():
                chosen.add(visible_tokens[idx])
            if len(chosen) == len(all_values):
                self.filters.pop(key, None)
            else:
                self.filters[key] = chosen
            self._apply_filters()
            win.destroy()

        query.trace_add("write", lambda *_args: render_values())
        buttons = ttk.Frame(win)
        buttons.grid(row=3, column=0, sticky="ew", padx=10, pady=10)
        ttk.Button(buttons, text="全选", command=lambda: listbox.selection_set(0, tk.END)).pack(side="left")
        ttk.Button(buttons, text="清空", command=lambda: listbox.selection_clear(0, tk.END)).pack(side="left", padx=6)
        ttk.Button(buttons, text="确定", command=apply).pack(side="right")
        ttk.Button(buttons, text="取消", command=win.destroy).pack(side="right", padx=6)
        render_values()

    def _column_label(self, key: str) -> str:
        for col_key, label, _width in ALL_COLUMNS:
            if col_key == key:
                return label
        return key

    def _clear_filter(self, key: str) -> None:
        self.filters.pop(key, None)
        self._apply_filters()

    def _hide_column(self, key: str) -> None:
        self.hidden_columns.add(key)
        self._column_cache_key = None
        self._draw()

    def _hide_selected_columns(self) -> None:
        for cell_key in self.selection:
            parts = cell_key.split("|")
            if len(parts) == 4:
                self.hidden_columns.add(parts[3])
        self._column_cache_key = None
        self._draw()

    def _restore_hidden_columns(self) -> None:
        self.hidden_columns.clear()
        self._column_cache_key = None
        self._draw()

    def _reset_view(self) -> None:
        self.filters.clear()
        self.sort_key = None
        self.sort_reverse = False
        self.hidden_columns.clear()
        self._column_cache_key = None
        self.search_var.set("")
        self.selection.clear()
        self._apply_filters()

    def _apply_filters(self) -> None:
        query = self.search_var.get().strip().lower()
        rows = []
        for row in self.rows:
            if query:
                text = json.dumps(row, ensure_ascii=False).lower()
                if query not in text:
                    continue
            blocked = False
            for key, allowed in self.filters.items():
                if self._column_value_for_row(row, key) not in allowed:
                    blocked = True
                    break
            if not blocked:
                rows.append(row)
        if self.sort_key:
            rows.sort(key=lambda item: self._column_value_for_row(item, self.sort_key or ""), reverse=self.sort_reverse)
        self.filtered_rows = rows
        self._draw()

    def _stackup_preview(self, table: list[dict]) -> str:
        parts = []
        for item in table[:16]:
            label = str(item.get("row_label") or "")
            value = str(item.get("requirement") or "")
            measured = str(item.get("measured") or "")
            unit = str(item.get("unit") or "")
            if measured:
                value = f"{value}/{measured}" if value else measured
            parts.append(f"{label} {value}{unit}".strip())
        return "；".join(part for part in parts if part)

    def _selected_parent_row(self) -> dict | None:
        if not self.selection:
            return self.visual_rows[0]["row"] if self.visual_rows else None
        first = next(iter(self.selection))
        row_idx, _key = self._resolve_cell_key(first)
        if row_idx is None:
            return None
        return self.visual_rows[row_idx]["row"]

    def _selected_stack_context(self) -> tuple[dict | None, int | None]:
        if not self.selection:
            return (self.visual_rows[0]["row"], 0) if self.visual_rows else (None, None)
        first = next(iter(self.selection))
        row_idx, _key = self._resolve_cell_key(first)
        if row_idx is None:
            return None, None
        visual = self.visual_rows[row_idx]
        return visual["row"], visual["stack_index"]

    def _new_stack_row(self, row_order: int) -> dict:
        return {
            "row_order": row_order,
            "source_page": 0,
            "row_label": "",
            "layer_type": "metal",
            "comparator": "",
            "requirement": "",
            "unit": "um",
            "measured": "",
            "ounce_category": "",
            "anomaly_status": "",
            "metal_position": "",
            "status": "",
            "source_line": "用户新增",
            "remark": "",
        }

    def _persist_stack_structure(self, row: dict) -> None:
        row_id = row.get("row_id", "")
        table = row.get("stackup_table") or []
        for idx, item in enumerate(table, 1):
            item["row_order"] = idx
        self.overrides.setdefault("stack_rows", {})[row_id] = [dict(item) for item in table]
        prefix = f"{row_id}|stack|"
        cells = self.overrides.setdefault("cells", {})
        for cell_key in list(cells):
            if cell_key.startswith(prefix):
                cells.pop(cell_key, None)
        self._save_overrides()

    def _add_stack_row(self) -> None:
        row, stack_idx = self._selected_stack_context()
        if not row:
            messagebox.showinfo(APP_TITLE, "请先选择一个PCB项目。")
            return
        table = row.setdefault("stackup_table", [])
        insert_at = len(table) if stack_idx is None else stack_idx + 1
        table.insert(insert_at, self._new_stack_row(insert_at + 1))
        self._persist_stack_structure(row)
        row["stackup_preview"] = self._stackup_preview(table)
        self._apply_filters()

    def _delete_stack_rows(self) -> None:
        row = self._selected_parent_row()
        if not row:
            messagebox.showinfo(APP_TITLE, "请先选择要删除的子级行。")
            return
        row_id = row.get("row_id", "")
        indexes = set()
        for cell_key in self.selection:
            parts = cell_key.split("|")
            if len(parts) == 4 and parts[0] == row_id and parts[1] == "stack":
                indexes.add(int(parts[2]))
        if not indexes:
            messagebox.showinfo(APP_TITLE, "请先选择一个或多个叠层子级行。")
            return
        if not messagebox.askyesno(APP_TITLE, f"确认删除 {len(indexes)} 个子级行？"):
            return
        table = row.get("stackup_table") or []
        row["stackup_table"] = [item for idx, item in enumerate(table) if idx not in indexes]
        self.selection.clear()
        self._persist_stack_structure(row)
        row["stackup_preview"] = self._stackup_preview(row["stackup_table"])
        self._apply_filters()

    def _export_rows_for_table(self) -> tuple[list[str], list[list[str]]]:
        headers = [label for _key, label, _width in ALL_COLUMNS]
        rows = []
        self._flatten_rows()
        for visual in self.visual_rows:
            output = []
            for key, _label, _width in ALL_COLUMNS:
                if key in PARENT_KEYS:
                    output.append(str(visual["row"].get(key, "") if visual["first"] else ""))
                else:
                    output.append(str(visual["stack"].get(key, "") if visual["stack"] else ""))
            rows.append(output)
        return headers, rows

    def _export_database(self) -> None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = filedialog.asksaveasfilename(
            title="导出软件数据库",
            defaultextension=".zip",
            initialfile=f"PCB数据库备份_{timestamp}.zip",
            filetypes=[("ZIP", "*.zip")],
        )
        if not path:
            return
        root = dataset_path().parent
        names = [
            DATASET_NAME,
            OVERRIDES_NAME,
            OUNCE_CONFIG_NAME,
            "pcb_report_dataset.csv",
            "pcb_report_stackup_tables.csv",
            "pcb_report_tree.json",
            "excel_extract_summary.json",
        ]
        manifest = {"exported_at": datetime.now().isoformat(timespec="seconds"), "app": APP_TITLE, "files": []}
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name in names:
                file_path = root / name
                if file_path.exists():
                    zf.write(file_path, arcname=name)
                    manifest["files"].append(name)
            added_sources = set()
            current = read_json(dataset_path()) if dataset_path().exists() else {}
            source_root = Path(current.get("source_root") or current.get("source_audit_root") or "")
            package_root = packaged_source_root()
            for row in self.rows:
                for source_file in [row.get("source_pdf", "")] + list(row.get("source_files") or []):
                    if source_file and Path(source_file).exists():
                        source_path = Path(source_file)
                        rel = None
                        for base in (source_root, package_root):
                            try:
                                if str(base) and base.exists():
                                    rel = source_path.relative_to(base)
                                    break
                            except ValueError:
                                pass
                        if rel is None:
                            rel = Path(row.get("relative_path") or source_path.name)
                        arcname = "source_files/" + str(rel).replace("\\", "/")
                        if arcname in added_sources:
                            stem = source_path.stem
                            suffix = source_path.suffix
                            idx = 2
                            while f"source_files/{stem}_{idx}{suffix}" in added_sources:
                                idx += 1
                            arcname = f"source_files/{stem}_{idx}{suffix}"
                        zf.write(source_path, arcname=arcname)
                        added_sources.add(arcname)
            manifest["source_files"] = sorted(added_sources)
            zf.writestr("backup_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        messagebox.showinfo(APP_TITLE, f"数据库已导出:\n{path}")

    def _import_database(self) -> None:
        path = filedialog.askopenfilename(title="导入软件数据库", filetypes=[("ZIP", "*.zip")])
        if not path:
            return
        root = dataset_path().parent
        allowed = {
            DATASET_NAME,
            OVERRIDES_NAME,
            OUNCE_CONFIG_NAME,
            "pcb_report_dataset.csv",
            "pcb_report_stackup_tables.csv",
            "pcb_report_tree.json",
            "excel_extract_summary.json",
        }
        try:
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                if DATASET_NAME not in names:
                    raise ValueError("备份包中缺少 pcb_report_dataset.json")
                for name in names:
                    if name in allowed or name.startswith("source_files/"):
                        target = root / name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(name) as src, target.open("wb") as dst:
                            shutil.copyfileobj(src, dst)
            self._reload_data()
            messagebox.showinfo(APP_TITLE, "数据库已导入并重新载入。")
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"数据库导入失败: {exc}")

    def _export_office_table(self) -> None:
        folder = filedialog.askdirectory(title="选择导出目录")
        if not folder:
            return
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base = Path(folder) / f"PCB数据表_{timestamp}"
        headers, rows = self._export_rows_for_table()
        try:
            self._write_xlsx(base.with_suffix(".xlsx"), headers, rows)
            self._write_word_doc(base.with_suffix(".doc"), headers, rows)
            self._write_pdf_table(base.with_suffix(".pdf"), headers, rows)
            messagebox.showinfo(APP_TITLE, f"已导出:\n{base.with_suffix('.xlsx')}\n{base.with_suffix('.doc')}\n{base.with_suffix('.pdf')}")
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"导出失败: {exc}")

    def _write_xlsx(self, path: Path, headers: list[str], rows: list[list[str]]) -> None:
        def col_name(index: int) -> str:
            name = ""
            index += 1
            while index:
                index, rem = divmod(index - 1, 26)
                name = chr(65 + rem) + name
            return name

        def cell_xml(row_idx: int, col_idx: int, value: str) -> str:
            ref = f"{col_name(col_idx)}{row_idx}"
            escaped = html.escape(str(value or ""))
            return f'<c r="{ref}" t="inlineStr"><is><t>{escaped}</t></is></c>'

        all_rows = [headers] + rows
        sheet_rows = []
        for ridx, row in enumerate(all_rows, 1):
            cells = "".join(cell_xml(ridx, cidx, value) for cidx, value in enumerate(row))
            sheet_rows.append(f'<row r="{ridx}">{cells}</row>')
        sheet = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData>' + "".join(sheet_rows) + '</sheetData></worksheet>'
        )
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
            zf.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
            zf.writestr("xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="PCB数据" sheetId="1" r:id="rId1"/></sheets></workbook>')
            zf.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
            zf.writestr("xl/worksheets/sheet1.xml", sheet)

    def _write_word_doc(self, path: Path, headers: list[str], rows: list[list[str]]) -> None:
        lines = ['<html><head><meta charset="utf-8"><style>table{border-collapse:collapse;font-family:Microsoft YaHei;font-size:9pt}td,th{border:1px solid #999;padding:4px}th{background:#eef3f8}</style></head><body><table>']
        lines.append("<tr>" + "".join(f"<th>{html.escape(value)}</th>" for value in headers) + "</tr>")
        for row in rows:
            lines.append("<tr>" + "".join(f"<td>{html.escape(value)}</td>" for value in row) + "</tr>")
        lines.append("</table></body></html>")
        path.write_text("\n".join(lines), encoding="utf-8")

    def _write_pdf_table(self, path: Path, headers: list[str], rows: list[list[str]]) -> None:
        page_w, page_h = 842, 595
        left, top = 28, 550
        line_h = 12
        columns = headers[:8] + headers[8:14]
        col_widths = [80, 55, 55, 45, 50, 55, 72, 95, 45, 50, 45, 45, 45, 60][: len(columns)]

        def esc_pdf_text(text: str, limit: int = 18) -> str:
            text = str(text or "").replace("\n", " ")[:limit]
            return (b"\xfe\xff" + text.encode("utf-16-be", errors="ignore")).hex().upper()

        pages = []
        table_rows = [headers] + rows
        rows_per_page = 38
        for start in range(0, len(table_rows), rows_per_page):
            chunk = table_rows[start : start + rows_per_page]
            content = ["BT /F1 7 Tf 1 0 0 1 0 0 Tm"]
            y = top
            for row in chunk:
                x = left
                for cidx, width in enumerate(col_widths):
                    value = row[cidx] if cidx < len(row) else ""
                    content.append(f"1 0 0 1 {x} {y} Tm <{esc_pdf_text(value, max(6, int(width / 5)))}> Tj")
                    x += width
                y -= line_h
            content.append("ET")
            pages.append("\n".join(content).encode("ascii"))

        objects: list[bytes] = []
        objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        page_refs = " ".join(f"{3 + idx * 2} 0 R" for idx in range(len(pages))).encode("ascii")
        objects.append(b"<< /Type /Pages /Kids [" + page_refs + b"] /Count " + str(len(pages)).encode("ascii") + b" >>")
        font_obj = b"<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light /Encoding /UniGB-UCS2-H /DescendantFonts [<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light /CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 2 >> >>] >>"
        for idx, content in enumerate(pages):
            content_id = 4 + idx * 2
            objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Resources << /Font << /F1 " + str(3 + len(pages) * 2).encode("ascii") + b" 0 R >> >> /Contents " + str(content_id).encode("ascii") + b" 0 R >>")
            objects.append(b"<< /Length " + str(len(content)).encode("ascii") + b" >>\nstream\n" + content + b"\nendstream")
        objects.append(font_obj)

        offsets = []
        data = bytearray(b"%PDF-1.4\n")
        for idx, obj in enumerate(objects, 1):
            offsets.append(len(data))
            data.extend(f"{idx} 0 obj\n".encode("ascii"))
            data.extend(obj)
            data.extend(b"\nendobj\n")
        xref = len(data)
        data.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode("ascii"))
        for offset in offsets:
            data.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
        data.extend(f"trailer << /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode("ascii"))
        path.write_bytes(data)

    def _open_source_root(self) -> None:
        current = read_json(dataset_path()) if dataset_path().exists() else {}
        initial = current.get("source_root") or str(packaged_source_root() if packaged_source_root().exists() else app_dir())
        path = filedialog.askdirectory(title="选择Excel源报告目录", initialdir=initial if Path(initial).exists() else str(app_dir()))
        if not path:
            return
        self._refresh_extract(Path(path))

    def _toggle_preview(self) -> None:
        if self.preview_visible:
            self.main_pane.forget(self.preview_frame)
            self.preview_visible = False
            return
        self.main_pane.add(self.preview_frame, weight=2)
        self.preview_visible = True
        self._update_preview(force=True)

    def _update_preview(self, force: bool = False) -> None:
        if not self.preview_visible:
            return
        row = self._selected_parent_row()
        if not row:
            return
        path = self._resolve_packaged_source_path(row, row.get("source_pdf") or row.get("review_md") or "")
        if not force and path == self.preview_loaded_path:
            return
        self.preview_loaded_path = path
        for tab in self.preview_tabs.tabs():
            self.preview_tabs.forget(tab)
        if not path or not Path(path).exists():
            frame = ttk.Frame(self.preview_tabs)
            text = tk.Text(frame, wrap="none")
            text.pack(fill="both", expand=True)
            text.insert("1.0", f"源文件不存在: {path}")
            self.preview_tabs.add(frame, text="错误")
            return
        try:
            import zipfile

            if path not in self.preview_cache:
                cached_tabs = []
                with zipfile.ZipFile(path) as zf:
                    shared = excel_dataset_builder.read_shared_strings(zf)
                    for sheet_name, target in excel_dataset_builder.read_sheet_map(zf)[:12]:
                        rows = excel_dataset_builder.read_sheet_rows(zf, target, shared, max_rows=80)
                        lines = []
                        for ridx, cells in enumerate(rows[:80], 1):
                            shown = [str(value) for value in cells[:30]]
                            if any(shown):
                                lines.append(f"{ridx:>3}  " + " | ".join(shown))
                        cached_tabs.append((sheet_name[:18] or "Sheet", "\n".join(lines) or "(空)"))
                self.preview_cache[path] = cached_tabs
            for sheet_title, content in self.preview_cache[path]:
                frame = ttk.Frame(self.preview_tabs)
                frame.columnconfigure(0, weight=1)
                frame.rowconfigure(0, weight=1)
                text = tk.Text(frame, wrap="none", font=("Consolas", -12), bg=GLASS_BG, fg=TEXT, relief="flat")
                ybar = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
                xbar = ttk.Scrollbar(frame, orient="horizontal", command=text.xview)
                text.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
                text.grid(row=0, column=0, sticky="nsew")
                ybar.grid(row=0, column=1, sticky="ns")
                xbar.grid(row=1, column=0, sticky="ew")
                text.insert("1.0", content)
                text.configure(state="disabled")
                self.preview_tabs.add(frame, text=sheet_title)
        except Exception as exc:
            frame = ttk.Frame(self.preview_tabs)
            text = tk.Text(frame, wrap="word")
            text.pack(fill="both", expand=True)
            text.insert("1.0", f"预览失败: {exc}")
            self.preview_tabs.add(frame, text="错误")

    def _reload_data(self) -> None:
        self._load_all()
        self.selection.clear()
        self._apply_filters()

    def _refresh_extract(self, source_override: Path | None = None) -> None:
        try:
            current = read_json(dataset_path())
            source_root = source_override or Path(current.get("source_root") or current.get("source_audit_root") or packaged_source_root())
            if not source_root.is_absolute():
                source_root = dataset_path().parent / source_root
            if not source_root.exists() and packaged_source_root().exists():
                source_root = packaged_source_root()
            if not source_root.exists():
                messagebox.showwarning(APP_TITLE, f"源数据目录不存在: {source_root}")
                return
            output = dataset_path().parent
            thresholds = excel_dataset_builder.ensure_ounce_config(output)
            rows = excel_dataset_builder.build_rows(source_root, thresholds)
            excel_dataset_builder.clear_previous_outputs(output)
            excel_dataset_builder.write_json(
                output / "pcb_report_dataset.json",
                {
                    "schema_version": 2,
                    "generated_at": excel_dataset_builder.now_iso(),
                    "mode": "excel",
                    "source_root": str(source_root),
                    "processed_documents": len(rows),
                    "rows": [excel_dataset_builder.asdict(row) for row in rows],
                },
            )
            excel_dataset_builder.write_dataset_csv(output / "pcb_report_dataset.csv", rows)
            excel_dataset_builder.write_stackup_csv(output / "pcb_report_stackup_tables.csv", rows)
            excel_dataset_builder.write_measurement_csv(output / "pcb_hole_copper_tables.csv", rows, "hole_copper_tables")
            excel_dataset_builder.write_measurement_csv(output / "pcb_solder_mask_tables.csv", rows, "solder_mask_tables")
            excel_dataset_builder.write_tree(output / "pcb_report_tree.json", rows)
            excel_dataset_builder.write_json(
                output / "excel_extract_summary.json",
                {
                    "generated_at": excel_dataset_builder.now_iso(),
                    "rows": len(rows),
                    "with_stackup_table": sum(1 for row in rows if row.stackup_table),
                    "stackup_rows": sum(len(row.stackup_table) for row in rows),
                    "hole_copper_tables": sum(len(row.hole_copper_tables) for row in rows),
                    "solder_mask_tables": sum(len(row.solder_mask_tables) for row in rows),
                    "with_layer_category": sum(1 for row in rows if row.layer_count_category),
                    "with_resin_plug": sum(1 for row in rows if row.resin_plug_category == "树脂塞孔"),
                    "needs_review": sum(1 for row in rows if row.needs_review),
                },
            )
            self._reload_data()
            messagebox.showinfo(APP_TITLE, "已从Excel源数据重新提取，并保留已锁定单元格。")
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"刷新提取失败: {exc}")

    def _open_source_file(self) -> None:
        row = self._selected_parent_row()
        if not row:
            messagebox.showinfo(APP_TITLE, "请先选择一个单元格。")
            return
        path = self._resolve_packaged_source_path(row, row.get("source_pdf") or row.get("review_md") or "")
        if not path or not Path(path).exists():
            messagebox.showwarning(APP_TITLE, f"路径不存在: {path}")
            return
        os.startfile(path)

    def _statistics_samples(self, filters: dict[str, str]) -> tuple[list[dict], int]:
        samples = []
        skipped = 0
        for row in self.rows:
            date_value = str(row.get("date_yyyymm") or "")
            if filters.get("date_from") and date_value < filters["date_from"].replace("-", ""):
                continue
            if filters.get("date_to") and date_value > filters["date_to"].replace("-", ""):
                continue
            if filters.get("layer_category") and row.get("layer_count_category") != filters["layer_category"]:
                continue
            if filters.get("resin") and row.get("resin_plug_category") != filters["resin"]:
                continue
            if filters.get("manufacturer") and row.get("manufacturer") != filters["manufacturer"]:
                continue
            if filters.get("project") and row.get("project_name") != filters["project"]:
                continue
            for item in row.get("stackup_table") or []:
                if item.get("layer_type") != "metal":
                    continue
                if filters.get("ounce") and item.get("ounce_category") != filters["ounce"]:
                    continue
                if filters.get("position") and item.get("metal_position") != filters["position"]:
                    continue
                value = excel_dataset_builder.parse_measurement_um(str(item.get("measured") or ""))
                if value is None:
                    skipped += 1
                    continue
                sample = {
                    "value": value,
                    "pcb_code": row.get("pcb_code", ""),
                    "project_name": row.get("project_name", ""),
                    "manufacturer": row.get("manufacturer", ""),
                    "date_yyyymm": row.get("date_yyyymm", ""),
                    "layer_count_category": row.get("layer_count_category", ""),
                    "resin_plug_category": row.get("resin_plug_category", ""),
                    "row_label": item.get("row_label", ""),
                    "ounce_category": item.get("ounce_category", ""),
                    "metal_position": item.get("metal_position", ""),
                    "measured": item.get("measured", ""),
                    "source_pdf": row.get("source_pdf", ""),
                }
                samples.append(sample)
        return samples, skipped

    def _open_statistics_window(self) -> None:
        win = tk.Toplevel(self)
        win.title("金属层厚度统计")
        win.geometry("1480x820")
        win.configure(bg=APP_BG)
        win.transient(self)
        win.columnconfigure(0, weight=1)
        win.rowconfigure(2, weight=1)

        filters = ttk.Frame(win, padding=10)
        filters.grid(row=0, column=0, sticky="ew")
        for idx in range(16):
            filters.columnconfigure(idx, weight=1)

        date_from = tk.StringVar(value="2024-05")
        date_to = tk.StringVar(value="2025-01")
        layer_var = tk.StringVar(value="4层板")
        resin_var = tk.StringVar(value="树脂塞孔")
        manufacturer_var = tk.StringVar(value="")
        ounce_var = tk.StringVar(value="1盎司")
        position_var = tk.StringVar(value="外层")
        project_var = tk.StringVar(value="")
        result_var = tk.StringVar()

        layer_values = [""] + sorted({str(row.get("layer_count_category") or "") for row in self.rows if row.get("layer_count_category")})
        resin_values = ["", "树脂塞孔", "非树脂塞孔"]
        manufacturer_values = [""] + sorted({str(row.get("manufacturer") or "") for row in self.rows if row.get("manufacturer")})
        ounce_values = [""] + sorted({str(item.get("ounce_category") or "") for row in self.rows for item in row.get("stackup_table", []) if item.get("ounce_category")})
        project_values = [""] + sorted({str(row.get("project_name") or "") for row in self.rows if row.get("project_name")})

        controls = [
            ("起始", ttk.Entry(filters, textvariable=date_from, width=9)),
            ("结束", ttk.Entry(filters, textvariable=date_to, width=9)),
            ("板层", ttk.Combobox(filters, textvariable=layer_var, values=layer_values, width=9, state="readonly")),
            ("树脂", ttk.Combobox(filters, textvariable=resin_var, values=resin_values, width=12, state="readonly")),
            ("厂家", ttk.Combobox(filters, textvariable=manufacturer_var, values=manufacturer_values, width=16, state="readonly")),
            ("盎司", ttk.Combobox(filters, textvariable=ounce_var, values=ounce_values, width=9, state="readonly")),
            ("内外层", ttk.Combobox(filters, textvariable=position_var, values=["", "外层", "内层"], width=8, state="readonly")),
            ("项目", ttk.Combobox(filters, textvariable=project_var, values=project_values, width=14, state="readonly")),
        ]
        for idx, (label, widget) in enumerate(controls):
            ttk.Label(filters, text=label).grid(row=0, column=idx * 2, sticky="e", padx=(0, 4))
            widget.grid(row=0, column=idx * 2 + 1, sticky="ew", padx=(0, 8))

        toolbar = ttk.Frame(win, padding=(10, 0, 10, 8))
        toolbar.grid(row=1, column=0, sticky="ew")

        content = ttk.PanedWindow(win, orient=tk.HORIZONTAL)
        content.grid(row=2, column=0, sticky="nsew", padx=10, pady=(0, 10))
        chart_frame = ttk.Frame(content, style="Glass.TFrame")
        chart_frame.columnconfigure(0, weight=1)
        chart_frame.rowconfigure(0, weight=1)
        side = ttk.Frame(content, style="Glass.TFrame")
        side.columnconfigure(0, weight=1)
        side.rowconfigure(2, weight=1)
        content.add(chart_frame, weight=4)
        content.add(side, weight=2)

        chart = tk.Canvas(chart_frame, bg=GLASS_BG, highlightthickness=1, highlightbackground=GRID)
        chart.grid(row=0, column=0, sticky="nsew")
        selected_bin_var = tk.StringVar(value="当前显示全部样本")
        ttk.Label(side, text="被选中的项目列表", font=HEADER_FONT).grid(row=0, column=0, sticky="w", padx=8, pady=(6, 2))
        ttk.Label(side, textvariable=selected_bin_var).grid(row=1, column=0, sticky="w", padx=8, pady=(0, 4))
        sample_columns = ("pcb_code", "project_name", "manufacturer", "date_yyyymm", "layer", "position", "ounce", "value", "source")
        sample_tree = ttk.Treeview(side, columns=sample_columns, show="headings", height=20)
        sample_ybar = ttk.Scrollbar(side, orient="vertical", command=sample_tree.yview)
        sample_xbar = ttk.Scrollbar(side, orient="horizontal", command=sample_tree.xview)
        sample_tree.configure(yscrollcommand=sample_ybar.set, xscrollcommand=sample_xbar.set)
        sample_tree.grid(row=2, column=0, sticky="nsew", padx=(8, 0), pady=(0, 8))
        sample_ybar.grid(row=2, column=1, sticky="ns", pady=(0, 8))
        sample_xbar.grid(row=3, column=0, sticky="ew", padx=(8, 0))
        for col, label, width in [
            ("pcb_code", "PCB编码", 220),
            ("project_name", "项目", 100),
            ("manufacturer", "厂家", 130),
            ("date_yyyymm", "日期", 70),
            ("layer", "层名", 70),
            ("position", "内外层", 60),
            ("ounce", "盎司", 70),
            ("value", "实测um", 70),
            ("source", "来源", 180),
        ]:
            sample_tree.heading(col, text=label)
            sample_tree.column(col, width=width, minwidth=50, stretch=col in {"pcb_code", "manufacturer", "source"})
        sample_tree.tag_configure("selected_bin", background=LOCK_BG)
        samples_holder: dict[str, list[dict]] = {"samples": []}

        def render_sample_list(highlight: set[int] | None = None, bin_text: str = "当前显示全部样本") -> None:
            highlight = highlight or set()
            selected_bin_var.set(bin_text)
            sample_tree.delete(*sample_tree.get_children())
            for idx, sample in enumerate(samples_holder["samples"]):
                tags = ("selected_bin",) if idx in highlight else ()
                sample_tree.insert(
                    "",
                    tk.END,
                    iid=str(idx),
                    values=(
                        sample.get("pcb_code", ""),
                        sample.get("project_name", ""),
                        sample.get("manufacturer", ""),
                        sample.get("date_yyyymm", ""),
                        sample.get("row_label", ""),
                        sample.get("metal_position", ""),
                        sample.get("ounce_category", ""),
                        f"{sample.get('value', 0):.2f}",
                        display_path(sample.get("source_pdf", "")),
                    ),
                    tags=tags,
                )
            if highlight:
                first = str(sorted(highlight)[0])
                sample_tree.see(first)
                sample_tree.selection_set(first)

        def highlight_bin(_bin_idx: int, bucket: list[dict], low: float, high: float) -> None:
            selected_indexes = {sample["sample_index"] for sample in bucket}
            render_sample_list(selected_indexes, f"选中区间 {low:.2f} - {high:.2f} um，样本 {len(bucket)} 个")

        def current_filters() -> dict[str, str]:
            return {
                "date_from": date_from.get().strip(),
                "date_to": date_to.get().strip(),
                "layer_category": layer_var.get().strip(),
                "resin": resin_var.get().strip(),
                "manufacturer": manufacturer_var.get().strip(),
                "ounce": ounce_var.get().strip(),
                "position": position_var.get().strip(),
                "project": project_var.get().strip(),
            }

        def run() -> None:
            samples, skipped = self._statistics_samples(current_filters())
            for sample_idx, sample in enumerate(samples):
                sample["sample_index"] = sample_idx
            samples_holder["samples"] = samples
            render_sample_list()
            self._draw_statistics_chart(chart, samples, skipped, result_var, highlight_bin)

        def save_chart() -> None:
            path = filedialog.asksaveasfilename(title="另存统计图", defaultextension=".ps", filetypes=[("PostScript", "*.ps")])
            if path:
                chart.postscript(file=path, colormode="color")

        def export_samples() -> None:
            path = filedialog.asksaveasfilename(title="导出统计样本", defaultextension=".csv", filetypes=[("CSV", "*.csv")])
            if not path:
                return
            columns = ["value", "pcb_code", "project_name", "manufacturer", "date_yyyymm", "layer_count_category", "resin_plug_category", "row_label", "ounce_category", "metal_position", "source_pdf"]
            with open(path, "w", newline="", encoding="utf-8-sig") as handle:
                writer = csv.DictWriter(handle, fieldnames=columns)
                writer.writeheader()
                writer.writerows(samples_holder["samples"])

        ttk.Button(toolbar, text="生成统计图", command=run).pack(side="left")
        ttk.Button(toolbar, text="另存图像", command=save_chart).pack(side="left", padx=8)
        ttk.Button(toolbar, text="导出样本CSV", command=export_samples).pack(side="left", padx=8)
        ttk.Label(toolbar, textvariable=result_var).pack(side="left", padx=16)
        run()

    def _draw_statistics_chart(self, canvas: tk.Canvas, samples: list[dict], skipped: int, result_var: tk.StringVar, on_bin_click=None, filter_description="", chart_palette=None) -> None:
        colors=chart_palette or {name:globals()[name] for name in ('TEXT','MUTED_TEXT','GRID_LIGHT','BAR_BG','BAR_SELECTED','CURVE')}
        TEXT,MUTED_TEXT,GRID_LIGHT,BAR_BG,BAR_SELECTED,CURVE=(colors[k] for k in ('TEXT','MUTED_TEXT','GRID_LIGHT','BAR_BG','BAR_SELECTED','CURVE'))
        canvas.delete("all")
        canvas.update_idletasks()
        width = max(canvas.winfo_width(), 260)
        height = max(canvas.winfo_height(), 220)
        values = [sample["value"] for sample in samples]
        count=len(values)
        from measurement_units import display_um,SYMBOLS
        length_unit=getattr(self,'length_unit','um');symbol=SYMBOLS[length_unit]
        display=lambda value:display_um(value,length_unit)
        mean=statistics.fmean(values) if values else 0
        stdev=statistics.pstdev(values) if len(values)>1 else 0
        title=f"正态分布拟合：N={count}, μ={display(mean)}, σ={display(stdev)} {symbol}"
        if filter_description:title+='；'+filter_description
        heading=canvas.create_text(82,12,text=title,anchor="nw",width=max(160,width-118),font=HEADER_FONT,fill=TEXT)
        header_bottom=canvas.bbox(heading)[3]
        if values:
            detail=canvas.create_text(82,header_bottom+8,text=f"最小 {display(min(values))} {symbol}；最大 {display(max(values))} {symbol}；跳过 {skipped}；柱形：样本频数 / 曲线：正态拟合",anchor="nw",width=max(160,width-118),font=FONT,fill=MUTED_TEXT)
            header_bottom=canvas.bbox(detail)[3]
        height=max(height,header_bottom+340)
        canvas.configure(scrollregion=(0,0,width,height))
        if not values:
            result_var.set(f"样本数 0，跳过非数值 {skipped}")
            canvas.create_text(width / 2, height / 2, text="没有符合条件的厚度样本", font=("Microsoft YaHei UI", 14), fill=TEXT)
            return
        count = len(values)
        mean = statistics.fmean(values)
        stdev = statistics.pstdev(values) if count > 1 else 0.0
        min_v, max_v = min(values), max(values)
        result_var.set(f"样本 {count}；均值 {display(mean)} {symbol}；标准差 {display(stdev)}；最小 {display(min_v)}；最大 {display(max_v)}；跳过 {skipped}")

        left, right, top, bottom = 82, width - 36, header_bottom+32, height - 78
        plot_w, plot_h = right - left, bottom - top
        bins = min(18, max(6, int(math.sqrt(count)) + 2))
        span = max_v - min_v or 1.0
        step = span / bins
        counts = [0 for _ in range(bins)]
        buckets: list[list[dict]] = [[] for _ in range(bins)]
        for sample in samples:
            value = sample["value"]
            idx = min(bins - 1, int((value - min_v) / step))
            counts[idx] += 1
            buckets[idx].append(sample)
        max_count = max(counts) or 1
        if stdev > 0:
            max_count = max(max_count, math.ceil(count * step / (stdev * math.sqrt(2 * math.pi))))
        y_ticks = min(8, max_count)
        for tick in range(y_ticks + 1):
            count_label = max_count * tick / y_ticks
            y = bottom - count_label / max_count * plot_h
            canvas.create_line(left, y, right, y, fill=GRID_LIGHT)
            canvas.create_text(left - 10, y, text=f"{count_label:.0f}", anchor="e", font=FONT, fill=MUTED_TEXT)
        x_ticks = min(10, bins, max(2, int(plot_w / 65)))
        for tick in range(x_ticks + 1):
            value_label = min_v + span * tick / x_ticks
            x = left + plot_w * tick / x_ticks
            canvas.create_line(x, top, x, bottom, fill=GRID_LIGHT)
            canvas.create_text(x, bottom + 18, text=display(value_label), anchor="n", font=FONT, fill=MUTED_TEXT)
        canvas.create_line(left, bottom, right, bottom, fill=TEXT, width=1)
        canvas.create_line(left, bottom, left, top, fill=TEXT, width=1)
        for idx, item_count in enumerate(counts):
            x0 = left + idx * plot_w / bins
            x1 = left + (idx + 1) * plot_w / bins - 2
            bar_h = item_count / max_count * plot_h
            tag = f"hist_bar_{idx}"
            canvas.create_rectangle(x0, bottom - bar_h, x1, bottom, fill=BAR_BG, outline=(chart_palette or globals())['SELECT_OUTLINE'], tags=(tag, "hist_bar"))
            if item_count:
                canvas.create_text((x0 + x1) / 2, bottom - bar_h - 10, text=str(item_count), font=FONT, fill=MUTED_TEXT)
            low = min_v + idx * step
            high = min_v + (idx + 1) * step if idx < bins - 1 else max_v

            def click(_event: tk.Event, bin_idx: int = idx, bin_low: float = low, bin_high: float = high) -> None:
                canvas.itemconfigure("hist_bar", fill=BAR_BG)
                canvas.itemconfigure(f"hist_bar_{bin_idx}", fill=BAR_SELECTED)
                if on_bin_click:
                    on_bin_click(bin_idx, buckets[bin_idx], bin_low, bin_high)

            canvas.tag_bind(tag, "<Button-1>", click)
            canvas.tag_bind(tag, "<Enter>", lambda _event: canvas.configure(cursor="hand2"))
            canvas.tag_bind(tag, "<Leave>", lambda _event: canvas.configure(cursor=""))
        canvas.create_text((left + right) / 2, height - 24, text="实测尺寸 "+symbol, font=HEADER_FONT,fill=TEXT)
        canvas.create_text(22, (top + bottom) / 2, text="频数", angle=90, font=HEADER_FONT,fill=TEXT)

        if stdev > 0:
            points = []
            normal_peak = 1 / (stdev * math.sqrt(2 * math.pi))
            for i in range(160):
                x_value = min_v + span * i / 159
                density = math.exp(-0.5 * ((x_value - mean) / stdev) ** 2) / (stdev * math.sqrt(2 * math.pi))
                scaled_count = density * count * step
                x = left + (x_value - min_v) / span * plot_w
                y = bottom - scaled_count / max_count * plot_h
                points.extend([x, y])
            canvas.create_line(points, fill=CURVE, width=2, smooth=True)

    def _export_visible_csv(self) -> None:
        path = filedialog.asksaveasfilename(
            title="导出表格",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            initialfile="pcb_visible_table.csv",
        )
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=[label for _key, label, _width in ALL_COLUMNS])
            writer.writeheader()
            for visual in self.visual_rows:
                output = {}
                for key, label, _width in ALL_COLUMNS:
                    if key in PARENT_KEYS:
                        output[label] = visual["row"].get(key, "") if visual["first"] else ""
                    else:
                        output[label] = visual["stack"].get(key, "") if visual["stack"] else ""
                writer.writerow(output)
        messagebox.showinfo(APP_TITLE, f"已导出: {path}")


import measurement_ui
measurement_ui.configure(sys.modules[__name__])


from managed_library_ui import ManagedLibraryMixin


from slice_ui import SliceViewsMixin
from unit_display_ui import UnitDisplayMixin

from grid_editing import GridEditingMixin

from comparison_ui import ComparisonViewsMixin

class PcbReportApp(GridEditingMixin, ComparisonViewsMixin, UnitDisplayMixin, SliceViewsMixin, ManagedLibraryMixin, measurement_ui.MeasurementViewsMixin, LegacyPcbReportApp):
    pass


def main() -> int:
    if len(sys.argv)==4 and sys.argv[1]=='--statistics-probe':
        from library_store import LibraryStore
        from image_statistics import group_options,image_samples
        try:
            store=LibraryStore(Path(sys.argv[2]),register=False)
            try:
                rows=store.dataset(include_history=False)['rows'];overrides=store.get_state('overrides',{})
                checks=[]
                for kind in ('image_stack','image_via'):
                    assert image_samples(rows,{'kind':kind,'group_ids':[]},overrides)==([],0)
                    for gid,label in group_options(rows,kind).items():
                        for basis in ('primary','geometry'):
                            metrics=('wall_thickness','visible_diameter') if kind=='image_via' else ('wall_thickness',)
                            for metric in metrics:
                                samples,skipped=image_samples(rows,dict(kind=kind,group_ids=[gid],basis=basis,via_metric=metric),overrides)
                                checks.append(dict(kind=kind,group=label,basis=basis,metric=metric,count=len(samples),skipped=skipped))
                from measurement_units import display_um
                mask_checks=[]
                for gid,label in group_options(rows,'image_stack').items():
                    filters=dict(kind='image_stack',group_ids=[gid],materials=['solder_mask'])
                    normal,_=image_samples(rows,filters,overrides)
                    included,_=image_samples(rows,{**filters,'include_replacements':True},overrides)
                    assert not any(s['provenance']=='replacement' for s in normal)
                    assert all(s['value']==25 for s in included if s['provenance']=='replacement')
                    mask_checks.append(dict(group=label,default_count=len(normal),with_replacements=len(included)))
                data=dict(reports=len(rows),sn_nonempty=sum(bool(r.get('sn_code')) for r in rows),checks=checks,mask_checks=mask_checks,
                          unit_conversion={u:display_um('25.4',u) for u in ('um','mm','cm','mil','inch')})
            finally:store.close()
            Path(sys.argv[3]).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
            return 0
        except Exception as exc:
            Path(sys.argv[3]).write_text(json.dumps({'error':str(exc),'error_type':type(exc).__name__},ensure_ascii=False),encoding='utf-8')
            return 1
    if len(sys.argv)==4 and sys.argv[1]=='--image-probe':
        from slice_vision import measure_image,parse_name
        try:
            result=measure_image(Path(sys.argv[2]),parse_name(Path(sys.argv[2])))
            Path(sys.argv[3]).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            return 0
        except Exception as exc:
            Path(sys.argv[3]).write_text(json.dumps({'error':str(exc)},ensure_ascii=False),encoding='utf-8')
            return 1
    try:
        app = PcbReportApp()
    except Exception as exc:
        messagebox.showerror(APP_TITLE, str(exc))
        return 1
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
