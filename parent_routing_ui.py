"""UI-thread parent routing; the host owns the worker question queue.

Mix into the Tk app and bind toolbar/edit commands to _change_image_parent.
Import workers must populate_report_dates(sn) before queueing the chooser.
Move candidates use cached dates; this module never parses reports on the UI thread.
"""
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk

from ui_design_system import clamp_window, command_button, flow_layout


def _report_date(record):
    issue = record.get('report_issue_date')
    if issue:
        return str(issue)
    text = '报告出具时间未识别'
    if record.get('report_reference_date'):
        text = str(record['report_reference_date'])+'（批准日期参考；出具时间未识别）'
    if record.get('report_date_note') and '未识别' not in record['report_date_note']:
        text += '；' + str(record['report_date_note'])
    return text


def _sources(record):
    names = record.get('source_names') or []
    return names if isinstance(names, str) else '；'.join(str(name) for name in names)


class ParentRoutingMixin:
    def _choose_import_parent_dialog(self, info, candidates, complete, allow_new=True):
        """Return immediately; complete receives an ID, '__new__', or None once."""
        window = tk.Toplevel(self)
        window.title('选择图片组归属')
        window.transient(self.winfo_toplevel())
        clamp_window(window, 1000, 520)
        body = ttk.Frame(window, padding=12)
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(2, weight=1)
        description = (f"图片组：{info.get('group_name') or _sources(info) or info.get('name') or '待导入图片组'}"
                       f"    SN：{info.get('sn') or '未识别'}")
        if _sources(info):
            description += '\n图片文件：' + _sources(info)
        ttk.Label(body, text=description, wraplength=900).grid(row=0, column=0, sticky='w')
        hint = '请选择归属报告；同日报告请按文件名和父组标识区分，不自动选择最新报告。'
        if not candidates:
            hint = '没有可选报告，请明确选择独立录入或稍后选择。' if allow_new else '没有可选报告，可稍后选择。'
        ttk.Label(body, text=hint, wraplength=900).grid(row=1, column=0, sticky='w', pady=8)
        table = ttk.Frame(body)
        table.grid(row=2, column=0, sticky='nsew')
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)
        columns = ('current', 'date', 'project', 'pcb', 'files')
        tree = ttk.Treeview(table, columns=columns, show='headings', selectmode='browse')
        for key, title, width in zip(columns, ('父组标识', '报告出具时间', '项目', 'PCB 编码', '源文件'), (110, 300, 160, 160, 300)):
            tree.heading(key, text=title)
            tree.column(key, width=width, minwidth=60, stretch=False)
        tree.grid(row=0, column=0, sticky='nsew')
        for orient, command, position in (('vertical', tree.yview, {'row': 0, 'column': 1, 'sticky': 'ns'}),
                                          ('horizontal', tree.xview, {'row': 1, 'column': 0, 'sticky': 'ew'})):
            bar = ttk.Scrollbar(table, orient=orient, command=command)
            bar.grid(**position)
            tree.configure(**{('yscrollcommand' if orient == 'vertical' else 'xscrollcommand'): bar.set})
        targets = {}
        for index, candidate in enumerate(candidates):
            rid = candidate['id']
            if not rid or rid == '__new__':
                continue
            iid = str(index)
            targets[iid] = rid
            tree.insert('', 'end', iid=iid, values=(
                rid[-6:]+('（当前）' if rid == info.get('current_parent_id') else ''),
                _report_date(candidate), candidate.get('project_name', ''),
                candidate.get('pcb_code', ''), _sources(candidate) or '未提供源文件'))
        font=tkfont.nametofont('TkDefaultFont')
        tree.column('files',width=max([300]+[font.measure(_sources(c))+24 for c in candidates]))
        selected_detail=tk.StringVar(window)
        ttk.Label(body,textvariable=selected_detail,wraplength=900).grid(row=3,column=0,sticky='w',pady=4)
        finished = False

        def finish(value):
            nonlocal finished
            if finished:
                return
            finished = True
            window.destroy()
            complete(value)

        def confirm(_event=None):
            selected = tree.selection()
            if selected:
                finish(targets[selected[0]])
            return 'break'

        footer = ttk.Frame(body)
        footer.grid(row=4, column=0, sticky='ew', pady=(8, 0))
        accept = command_button(footer, '确认归属', confirm, primary=True, state='disabled')
        actions = [accept]
        if allow_new:
            actions.append(command_button(footer, '独立录入为图片工程', lambda: finish('__new__')))
        actions.append(command_button(footer, '稍后选择', lambda: finish(None)))
        footer.bind('<Configure>', lambda _event: flow_layout(footer, actions))
        def selection_changed(_event=None):
            accept.state(['!disabled'] if tree.selection() else ['disabled'])
            if tree.selection():
                candidate=next(c for c in candidates if c['id']==targets[tree.selection()[0]])
                selected_detail.set(_report_date(candidate)+'\n'+_sources(candidate))
        tree.bind('<<TreeviewSelect>>',selection_changed)
        tree.bind('<Return>', confirm)
        window.bind('<Escape>', lambda _event: finish(None))
        window.protocol('WM_DELETE_WINDOW', lambda: finish(None))
        tree.focus_set()
        window.parent_choice_tree=tree;window.parent_choice_targets=targets;window.parent_choice_confirm=accept
        return window

    def _change_image_parent(self):
        if getattr(self, '_busy', False):
            return
        selection = self._selected_slice()
        if not selection:
            messagebox.showinfo('更换图片组归属', '请先选择图片子项。', parent=self)
            return
        rid, kind, item = selection
        gid = item['_table']['table_id']
        parent = next(row for row in self.rows if row['row_id'] == rid)
        sn = parent.get('sn') or parent.get('sn_code', '')
        candidates = list(self.store.parent_candidates(sn))
        info = {'sn': sn, 'current_parent_id': rid,
                'group_name': item['_table'].get('title') or item.get('group') or gid,
                'source_names': item['_table'].get('source_names') or
                                item['_table'].get('source_file') or item.get('source_file', '')}

        def chosen(newrid):
            if newrid is None or newrid == rid or newrid == '__new__':
                return
            if newrid not in {candidate['id'] for candidate in candidates}:
                return
            self._run_library_task('更换图片组归属',
                                   lambda store: store.move_image_group(rid, gid, newrid),
                                   done=self._show_import_result)

        if any(not c.get('dates_cached',True) for c in candidates):
            def load(store):store.populate_report_dates(sn);return store.parent_candidates(sn)
            return self._run_library_task('读取报告出具时间',load,
                done=lambda values:self._choose_import_parent_dialog(info,values,chosen,allow_new=False))
        return self._choose_import_parent_dialog(info, candidates, chosen, allow_new=False)
