"""Read-only comparison of effective UI rows; no database or image reconstruction.

Integration: inherit ReportComparisonMixin in ManagedLibraryMixin and bind the
command to _open_report_comparison. build_comparison returns six section lists;
each record has key, field, status and values keyed by comparison column ID.
"""
from collections import Counter
from copy import deepcopy
import csv
import json
from pathlib import PureWindowsPath

from measurement_units import normalize, scalar_um, PATTERN

KINDS = ('stackup_table', 'hole_copper_tables', 'solder_mask_tables',
         'image_stack_tables', 'image_via_tables')
SECTIONS = ('basic',) + KINDS
TITLES = ('基本信息', 'PCB叠层', '孔铜厚', '阻焊厚度', '图片叠层', '图片过孔')
LABELS=dict(pcb_code='PCB编码',sn_code='SN编码',project_name='项目名称',pcb_type='PCB板类型',date_yyyymm='日期',report_issue_date='报告出具时间',
            layer_count_category='板层类型',manufacturer='厂家',resin_plug_category='树脂塞孔分类',row_label='层名',
            layer_type='层类型',comparator='比较符',requirement='要求',measured='实测值',value='测量值',unit='单位',
            minimum='最小值',maximum='最大值',geometry_um='几何代表尺寸(μm)',remark='备注',status='原判定',
            group='图片组',layer='层号/位置',category='测量类别',point='测点',method='取值依据',pixels='轮廓均值(px)',
            ounce_category='盎司分类',anomaly_status='异常与否',metal_position='内外层',presence='数据存在情况')
LEGACY_CAPTION = '旧合组按来源展开测量；父级属性为当前工程值，不代表每份原报告独立抬头'
# Identity and provenance are retained with each value, not treated as measurements.
PROVENANCE = {'row_id', '_parent_id', '_label', 'source_id', 'source_ids',
              'source_file', 'source_files', 'source_pdf', 'item_id', 'table_id',
              'image_id', 'image_item_id', 'attachment_id', 'batch_id', 'sheet',
              'source_page', 'source_line', 'source_row', 'row_order', 'start_cell', 'relative_path',
              'review_md', 'document_dir', 'project_id','source_names','cell','formula','formula_attributes'}
DENSE = {'contour', 'contours', 'dense_contours', 'history', 'result', 'raw_cells',
         'observations', 'profile', 'polygon', 'points', 'contour_points','contour_measurement',
         'legacy_measurement','lines','localization_lines'}
LENGTHS = {'measured', 'value', 'requirement', 'minimum', 'maximum', 'geometry_um',
           'raw_measured_um', 'min_um', 'max_um'}


def _sn(row):
    return str(row.get('sn_code') or '').strip().upper()


def _clean(value):
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if k not in DENSE}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return deepcopy(value)


def _fields(value, prefix=''):
    for key, item in value.items():
        if key in PROVENANCE or key in DENSE or key.startswith('_'):
            continue
        path = f'{prefix}.{key}' if prefix else key
        if isinstance(item, dict) and item:
            yield from _fields(item, path)
        else:
            yield path, _clean(item)


def _equivalent(a, b):
    if isinstance(a, float) and isinstance(b, float):
        return abs(a-b) <= 1e-6
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)):
        return len(a) == len(b) and all(_equivalent(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def _normalized(raw, unit, field):
    leaf = field.split('.')[-1]
    if leaf == 'unit':
        return 'um' if normalize(raw) else raw
    if leaf in LENGTHS or leaf.endswith('_um'):
        unit = 'um' if leaf.endswith('_um') else unit
        value = scalar_um(raw, unit)
        if value is not None:
            return value
        match = PATTERN.fullmatch(str(raw))
        if match and normalize(match['unit'] or unit):
            source_unit = match['unit'] or unit
            return (match['prefix'].strip(), scalar_um(match['a'], source_unit),
                    scalar_um(match['b'], source_unit) if match['b'] else None)
    return raw


def _source(row, table, item):
    return _clean({**{k: v for k, v in row.items() if k in PROVENANCE},
                   **{k: v for k, v in table.items() if k in PROVENANCE},
                   **{k: v for k, v in item.items() if k in PROVENANCE}})


def _entries(row, kind):
    counts = Counter()
    if kind == 'basic':
        fields=('pcb_code','sn_code','project_name','pcb_type','date_yyyymm','report_issue_date','layer_count_category','manufacturer','resin_plug_category','remark')
        yield ('parent',), {}, {k:v for k,v in row.items() if k in fields}
        return
    tables = row.get(kind) or []
    if kind == 'stackup_table':
        tables = [{'rows': tables}]
    for table in tables:
        columns = {c['key']: c for c in table.get('columns', [])}
        for item in table.get('rows', []):
            if kind == 'stackup_table':
                identity = (str(item.get('layer', item.get('layer_name', item.get('row_label', '')))).strip().casefold(),
                            str(item.get('material', item.get('layer_type', ''))).strip().casefold())
            elif kind.startswith('image_'):
                identity = (str(item.get('group', table.get('letter', ''))).upper(),
                            str(item.get('layer', '')), str(item.get('category', '')))
            else:
                identity = (str(item.get('point', '')).strip().casefold(),)
            counts[identity] += 1
            key = identity + (counts[identity],)
            base = {k: v for k, v in item.items() if k != 'values'}
            yield key, table, base
            for column, value in item.get('values', {}).items():
                desc = columns.get(column, {})
                label = str(desc.get('label', column)).strip().casefold()
                cell = value if isinstance(value, dict) else {'value': value}
                yield key + ('column', label), table, {**cell, 'unit': cell.get('unit', item.get('unit', '')),
                                                        **{k: v for k, v in item.items() if k in PROVENANCE}}


def build_comparison(rows):
    """Compare 2+ effective columns of one SN, without mutating input.

    Empty sections contain a missing presence record. Missing values have
    present=False and raw=None, so numeric zero is never interpreted as absent.
    Raw display values and source metadata accompany normalized values.
    """
    rows = list(rows)
    if len(rows) < 2 or len({_sn(r) for r in rows}) != 1 or not _sn(rows[0]):
        raise ValueError('请选择同一SN的至少两列')
    ids = [r['row_id'] for r in rows]
    if len(set(ids)) != len(ids):
        raise ValueError('比较列ID必须唯一')
    result = {kind: [] for kind in SECTIONS}
    for kind in SECTIONS:
        aligned = {}
        for row in rows:
            for key, table, item in _entries(row, kind):
                for field, raw in _fields(item):
                    entry = aligned.setdefault((key, field), {})
                    entry[row['row_id']] = dict(present=raw is not None and raw != '', raw=raw,
                        normalized=_normalized(raw, item.get('unit', table.get('unit', '')), field),
                        source=_source(row, table, item))
        if not aligned:
            aligned[(('category',), 'presence')] = {}
        for (key, field), found in aligned.items():
            values = {rid: found.get(rid, dict(present=False, raw=None, normalized=None, source={})) for rid in ids}
            actual = list(values.values())
            status = ('missing' if any(not v['present'] for v in actual) else
                      'same' if all(_equivalent(actual[0]['normalized'], v['normalized']) for v in actual[1:]) else 'different')
            result[kind].append(dict(key=key, field=field, values=values, status=status))
    return result


def expand_sources(rows, expanded=True):
    """Virtual views only: unassigned/manual measurements live in one shared column."""
    output = []
    for row in rows:
        ids = list(dict.fromkeys(row.get('source_ids') or []))
        rid = row['row_id']
        if not expanded or len(ids) < 2:
            column = dict(row, _parent_id=rid, _label=_label(row))
            output.append(column)
            continue
        for sid in ids + [None]:
            column = {k: v for k, v in row.items() if k not in KINDS}
            column.update(row_id=f'{rid}@{sid if sid is not None else "shared"}', _parent_id=rid)
            filename = ''
            for kind in KINDS:
                children = []
                for item in row.get(kind) or []:
                    if kind == 'stackup_table':
                        if item.get('source_id') == sid or sid is None and not item.get('source_id'):
                            children.append(item)
                    else:
                        selected = [r for r in item.get('rows', [])
                                    if (r.get('source_id') or item.get('source_id') or None) == sid]
                        if selected:
                            children.append(dict(item, rows=selected))
                    if item.get('source_id') == sid and item.get('source_file'):
                        filename = item['source_file']
                column[kind] = children
            if sid is not None:
                files = row.get('source_names') or row.get('source_files') or []
                if not filename and len(files) == len(ids):
                    filename = files[ids.index(sid)]
                column['_label'] = f'{PureWindowsPath(filename).name or sid} / 记录{rid[-6:]}'
            else:
                column['_label'] = f'{rid} / 工程图片/人工共享'
            if sid is not None or any(column[k] for k in KINDS):
                output.append(column)
    return output


def _label(row):
    files = [PureWindowsPath(str(p)).name for p in (row.get('source_names') or row.get('source_files') or [])]
    return f"{row.get('project_name', '')} / {', '.join(files) or '工程图片/人工'} / 记录{row['row_id'][-6:]}"


class ReportComparisonMixin:
    def _open_report_comparison(self, sn=None):
        import tkinter as tk
        from tkinter import ttk, filedialog, messagebox
        from ui_design_system import clamp_window, command_button, ScrollableFrame, flow_layout
        window = tk.Toplevel(self)
        window.title('报告比较（只读）')
        window.transient(self)
        clamp_window(window)
        window.bind('<Escape>', lambda e: window.destroy())
        selected = getattr(self, '_selected_report_ids', set())
        selected = set(selected() if callable(selected) else selected)
        initial = [r for r in self.rows if r['row_id'] in selected]
        chosen_sn = str(sn).strip().upper() if sn else (_sn(initial[0]) if initial else '')
        choice = tk.StringVar(window, value=chosen_sn)
        expanded = tk.BooleanVar(window, value=True)
        differences = tk.BooleanVar(window, value=False)
        controls = ScrollableFrame(window, height=150)
        controls.pack(fill='x')
        body = controls.body
        ttk.Label(body,text='先录入，再比较。使用当前有效值（含人工修改和锁定）；比较本身不修改数据。',wraplength=850).pack(anchor='w')
        combo = ttk.Combobox(body, textvariable=choice, state='readonly')
        combo.pack(fill='x')
        ttk.Label(body, text=LEGACY_CAPTION, wraplength=850).pack(anchor='w')
        checks = ttk.Frame(body)
        checks.pack(fill='x')
        flags = {}
        notebook = ttk.Notebook(window)
        notebook.pack(fill='both', expand=True)
        details = tk.StringVar(window)
        ttk.Label(window, textvariable=details, wraplength=1000).pack(fill='x')
        footer = ttk.Frame(window)
        footer.pack(fill='x')
        state = {'columns': [], 'result': {}, 'rows': []}

        def refresh_checks(reset=False):
            current = [r for r in self.rows if _sn(r) == choice.get()]
            old = {rid: v.get() for rid, v in flags.items()}
            for child in checks.winfo_children():
                child.destroy()
            flags.clear()
            for r in current:
                rid = r['row_id']
                default = rid in selected if len(initial) > 1 and not sn else True
                flags[rid] = tk.BooleanVar(window, value=old.get(rid, default) if not reset else True)
                ttk.Checkbutton(checks, text=_label(r), variable=flags[rid], command=render).pack(anchor='w')

        def render():
            parents = [r for r in self.rows if _sn(r) == choice.get() and r['row_id'] in flags and flags[r['row_id']].get()]
            parents=[dict(r,source_names=[s['name'] for s in self.store.report_sources(r['row_id'])]) for r in parents]
            columns = expand_sources(parents, expanded.get())
            state.update(columns=columns, rows=parents, result={})
            merge.configure(state='normal' if len(parents) > 1 else 'disabled')
            for tab in notebook.tabs():
                notebook.nametowidget(tab).destroy()
            if len(columns) >= 2:
                state['result'] = build_comparison(columns)
            window.comparison_records = state['result']
            window.comparison_rows = [{k: _clean(v) for k, v in col.items()
                                       if k not in DENSE} for col in columns]
            details.set('选择同一SN的至少两列；双击或按Enter查看原值和完整来源。')
            for kind, title in zip(SECTIONS, TITLES):
                page = ttk.Frame(notebook)
                notebook.add(page, text=title)
                page.rowconfigure(0, weight=1)
                page.columnconfigure(0, weight=1)
                ids = ['field', 'status'] + [f'v{i}' for i in range(len(columns))]
                tree = ttk.Treeview(page, columns=ids, show='headings')
                tree.grid(row=0, column=0, sticky='nsew')
                for name, label in zip(ids, ['字段 / 语义位置', '比较状态'] + [r['_label'] for r in columns]):
                    tree.heading(name, text=label)
                    tree.column(name, width=260, stretch=False)
                for orient in ('horizontal', 'vertical'):
                    bar = ttk.Scrollbar(page, orient=orient, command=tree.xview if orient == 'horizontal' else tree.yview)
                    bar.grid(row=1 if orient == 'horizontal' else 0, column=0 if orient == 'horizontal' else 1, sticky='ew' if orient == 'horizontal' else 'ns')
                    tree.configure(**{('xscrollcommand' if orient == 'horizontal' else 'yscrollcommand'): bar.set})
                records = {}
                for rec in state['result'].get(kind, []):
                    if differences.get() and rec['status'] == 'same':
                        continue
                    position=' / '.join(str(k) for k in rec['key'] if k not in ('parent','column'))
                    field=' · '.join(LABELS.get(k,k) for k in rec['field'].split('.'))
                    status={'same':'一致','different':'不同','missing':'缺项/无数据'}[rec['status']]
                    iid = tree.insert('', 'end', values=[f"{position} · {field}", status] +
                        [str(rec['values'][r['row_id']]['raw']) if rec['values'][r['row_id']]['present'] else '无数据' for r in columns])
                    records[iid] = rec
                def inspect(event, tree=tree, records=records):
                    if tree.selection():
                        rec=records[tree.selection()[0]]
                        blocks=[]
                        for col in columns:
                            value=rec['values'][col['row_id']];source=value['source']
                            origin='\n'.join(label+'：'+str(source[key]) for key,label in (('source_file','来源文件'),('source_pdf','Excel来源'),('source_files','关联文件'),('sheet','工作表/图片'),('cell','单元格'),('source_line','原始来源行')) if source.get(key))
                            blocks.append(col['_label']+'\n原值：'+str(value['raw'])+'\n'+origin)
                        text='比较项：'+LABELS.get(rec['field'],rec['field'])+'\n\n'+'\n\n'.join(blocks)
                        popup = tk.Toplevel(window)
                        popup.title('原值及来源（只读）')
                        clamp_window(popup, 900, 650)
                        area = tk.Text(popup, wrap='word')
                        bar = ttk.Scrollbar(popup, command=area.yview)
                        bar.pack(side='right', fill='y')
                        area.configure(yscrollcommand=bar.set)
                        area.pack(fill='both', expand=True)
                        area.insert('1.0', text)
                        area.configure(state='disabled')
                        popup.bind('<Escape>',lambda _e:popup.destroy())
                tree.bind('<Double-1>', inspect)
                tree.bind('<Return>', inspect)

        def refresh():
            counts = Counter(_sn(r) for r in self.rows if _sn(r))
            sns = sorted(s for s, n in counts.items() if n > 1 or any(_sn(r) == s and len(r.get('source_ids') or []) > 1 for r in self.rows))
            combo.configure(values=sns)
            if not choice.get() and sns:
                choice.set(sns[0])
            refresh_checks()
            render()

        def export():
            path = filedialog.asksaveasfilename(parent=window, initialdir=r'E:\AI_TempFile', defaultextension='.csv', filetypes=[('CSV', '*.csv')])
            if not path:
                return
            try:
                with open(path, 'w', newline='', encoding='utf-8-sig') as stream:
                    writer = csv.writer(stream)
                    writer.writerow(['section', 'key', 'field', 'status', 'column', 'parent_id', 'raw', 'source'])
                    for kind, records in state['result'].items():
                        for rec in records:
                            if differences.get() and rec['status'] == 'same':
                                continue
                            for col in state['columns']:
                                val = rec['values'][col['row_id']]
                                writer.writerow([kind, rec['key'], rec['field'], rec['status'], col['_label'], col['_parent_id'], json.dumps(val['raw'], ensure_ascii=False), json.dumps(val['source'], ensure_ascii=False)])
            except OSError as exc:
                messagebox.showerror('导出失败', str(exc), parent=window)

        def merge_clicked():
            real_ids = [r['row_id'] for r in self.rows if _sn(r) == choice.get() and r['row_id'] in flags and flags[r['row_id']].get()]
            if len(real_ids) < 2:
                return
            preview = self.store.sn_migration_preview(real_ids)
            group = next((g for g in preview['duplicates'] if g['sn'] == choice.get()), None)
            if group:
                self._sn_merge_dialog(group, report_ids=real_ids)

        merge = command_button(footer, '确认合并...', merge_clicked)
        buttons = [command_button(footer, '刷新比较', refresh), command_button(footer, '导出CSV', export), merge]
        footer.bind('<Configure>', lambda e: flow_layout(footer, buttons))
        ttk.Checkbutton(body, text='按来源报告展开', variable=expanded, command=render).pack(anchor='w')
        ttk.Checkbutton(body, text='仅显示差异', variable=differences, command=render).pack(anchor='w')
        combo.bind('<<ComboboxSelected>>', lambda e: (refresh_checks(True), render()))
        window.comparison_tabs = notebook
        window.refresh_comparison = refresh
        refresh()
        return window
