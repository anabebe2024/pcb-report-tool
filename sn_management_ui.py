"""Explicit SN migration UI; the parent supplies store and _run_library_task.

Place SNManagementMixin before the parent's other UI mixins in its MRO.
All persistence and backups belong to the store, never to this module.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from ui_design_system import ScrollableFrame, clamp_window, command_button, flow_layout

FIELD_NAMES={'pcb_code':'PCB编码','project_name':'项目名称','date_yyyymm':'日期','pcb_type':'PCB板类型',
             'manufacturer':'厂家','metal_layer_count':'金属层数','layer_count_category':'板层类型','resin_plug_category':'树脂塞孔分类'}


class SNManagementMixin:
    def _sn_dialog(self, title):
        window = tk.Toplevel(self)
        window.title(title)
        window.transient(self)
        window.protocol('WM_DELETE_WINDOW', window.destroy)
        window.bind('<Escape>', lambda _event: window.destroy())
        clamp_window(window, 960, 720, (400, 300))
        windows = getattr(self, '_sn_dialogs', [])
        self._sn_dialogs = [w for w in windows if w.winfo_exists()] + [window]
        footer = ttk.Frame(window, padding=8)
        footer.pack(side='bottom', fill='x')
        scroll = ScrollableFrame(window, fit_width=False)
        scroll.pack(fill='both', expand=True)
        window.after_idle(scroll.body.focus_set)
        return window, scroll.body, footer

    @staticmethod
    def _sn_buttons(footer, commands):
        buttons = [command_button(footer, title, callback, primary=primary)
                   for title, callback, primary in commands]
        footer.bind('<Configure>', lambda _event: flow_layout(footer, buttons))
        flow_layout(footer, buttons)

    def _sn_submit(self, window, title, confirmation, operation):
        if getattr(self, '_busy', False):
            messagebox.showinfo(title, '后台任务正在运行，请稍后重试。', parent=window)
            return
        if not messagebox.askyesno(title, confirmation, parent=window):
            return
        # Only plain values enter the worker; Tk objects stay on the UI thread.
        for dialog in getattr(self, '_sn_dialogs', []):
            if dialog.winfo_exists():
                dialog.destroy()
        self._sn_dialogs = []

        def done(summary):
            messagebox.showinfo(title, str(summary) if summary is not None else '操作完成。', parent=self)
            self._open_sn_management()

        self._run_library_task(title, operation, done)

    def _open_sn_management(self):
        """Read-only preview; each write requires a separate confirmed action."""
        if getattr(self, '_busy', False):
            messagebox.showinfo('SN 管理', '后台任务正在运行，请稍后重试。', parent=self)
            return
        try:
            preview = self.store.sn_migration_preview()
            problems = self.store.get_state('import_problems', {})
        except Exception as exc:
            messagebox.showerror('SN 管理预览失败', str(exc), parent=self)
            return
        window, body, footer = self._sn_dialog('SN 管理')
        ttk.Label(body, text='预览不会修改数据。唯一项迁移、重复合并、补填 SN 和重试导入均须单独确认。',
                  padding=8).pack(anchor='w')
        ttk.Label(body, text='相同 SN 的记录可以保持独立；先比较，再自行决定是否合并',
                  style='Section.TLabel', padding=8).pack(anchor='w')
        for duplicate in preview.get('duplicates', []):
            command_button(body, f"SN {duplicate['sn']} · {len(duplicate['ids'])} 条记录：比较全部类别",
                           lambda sn=duplicate['sn']: self._open_report_comparison(sn)).pack(anchor='w', padx=8, pady=4)
        ttk.Label(body, text='缺失 SN', style='Section.TLabel', padding=8).pack(anchor='w')
        for missing in preview.get('missing', []):
            row = ttk.Frame(body, padding=8)
            row.pack(fill='x')
            ttk.Label(row, text=f"ID {missing['id']} · PCB {missing.get('pcb_code', '')}").pack(anchor='w')
            value = tk.StringVar(master=window)
            ttk.Entry(row, textvariable=value, width=45).pack(side='left', padx=(0, 8))

            def assign(rid=missing['id'], variable=value):
                sn = variable.get().strip()
                if not sn:
                    messagebox.showerror('补填 SN', '请输入非空 SN。', parent=window)
                    return
                self._sn_submit(window, '补填 SN', f'将记录 {rid} 的 SN 设置为 {sn}？',
                                lambda store: store.assign_sn(rid, sn))

            command_button(row, '确认补填', assign).pack(side='left')
        ttk.Label(body, text='待处理导入问题', style='Section.TLabel', padding=8).pack(anchor='w')
        # Persisted mapping keys are problem IDs; preview can also supply details.
        details = {}
        for item in preview.get('pending', []):
            if isinstance(item, dict) and item.get('problem_id') is not None:
                details[item['problem_id']] = dict(item)
        if isinstance(problems, dict):
            for problem_id, detail in problems.items():
                details[problem_id] = {**details.get(problem_id, {}), **detail, 'problem_id': problem_id}
        else:
            for detail in problems:
                details[detail['problem_id']] = dict(detail)
        for detail in details.values():
            command_button(body, f"{detail.get('original_name', detail['problem_id'])} · {detail.get('error', '')}",
                           lambda item=detail: self._process_import_problem(item)).pack(anchor='w', padx=8, pady=4)

        def migrate():
            self._sn_submit(window, '整理工程文件库',
                            '每个父组分别整理到SN工程目录；同SN的不同报告仍独立保留。存储层将先做完整备份。继续？',
                            lambda store: store.migrate_sn_library())

        def refresh():
            window.destroy()
            self._open_sn_management()

        self._sn_buttons(footer, [('整理文件库（完整备份）', migrate, False),
                                  ('刷新预览', refresh, False), ('关闭', window.destroy, False)])

    def _sn_merge_dialog(self, duplicate, report_ids=None):
        window, body, footer = self._sn_dialog(f"合并 SN：{duplicate['sn']}")
        ids = list(duplicate['ids'])
        def record_label(rid):
            record=duplicate.get('records',{}).get(rid,{})
            return f"{record.get('project_name','')} / {record.get('pcb_code','')} / 文件：{', '.join(record.get('sources',[])) or '仅图片或未提供原件'} / 记录{rid[-6:]}"
        target = tk.IntVar(master=window, value=-1)
        ttk.Label(body, text='保留的目标记录（必须选择）', padding=8).pack(anchor='w')
        for index, rid in enumerate(ids):
            ttk.Radiobutton(body, text=record_label(rid), variable=target, value=index).pack(anchor='w', padx=8)
        selections = {}
        for field, sources in duplicate.get('conflicts', {}).items():
            group = ttk.LabelFrame(body, text=FIELD_NAMES.get(field,field), padding=8)
            group.pack(fill='x', padx=8, pady=8)
            candidates = list(sources)
            selected = tk.IntVar(master=window, value=-1)
            selections[field] = (selected, candidates)
            for index, rid in enumerate(candidates):
                ttk.Radiobutton(group, text=f'来源记录{rid[-6:]}：{sources[rid]}', variable=selected,
                                value=index).pack(anchor='w')

        def merge():
            if target.get() < 0 or any(var.get() < 0 for var, _ in selections.values()):
                messagebox.showerror('合并 SN', '请选择目标记录，并逐项选择所有冲突字段的来源。', parent=window)
                return
            rid = ids[target.get()]
            choices = {field: sources[var.get()] for field, (var, sources) in selections.items()}
            sn = duplicate['sn']
            review = '\n'.join(f'{field} ← {source}' for field, source in choices.items())
            self._sn_submit(window, '合并 SN',
                            f'SN：{sn}\n目标：{rid}\n{review}\n\n确认合并这 {len(ids)} 条记录？存储层将先备份并保留锁定、历史和用户值。',
                            lambda store: store.merge_sn_parents(sn, rid, choices, report_ids=report_ids))

        self._sn_buttons(footer, [('确认合并', merge, True), ('取消', window.destroy, False)])

    def _process_import_problem(self, detail):
        """Retry a persisted problem with explicit optional SN/target ID input."""
        if detail.get('problem_id') is None:
            messagebox.showerror('处理导入问题', '缺少 problem_id，无法重试。', parent=self)
            return
        window, body, footer = self._sn_dialog('处理导入问题')
        for key,label in (('original_name','原始文件'),('path','受管位置'),('error','问题说明'),('sn_candidates','候选SN')):
            ttk.Label(body, text=f'{label}：{detail.get(key, "")}', padding=8).pack(anchor='w')
        ttk.Label(body, text='填写正确SN，或从下方选择已有工程。', padding=8).pack(anchor='w')
        sn_value = tk.StringVar(master=window)
        ttk.Label(body,text='SN编码',padding=8).pack(anchor='w')
        ttk.Entry(body,textvariable=sn_value,width=60).pack(anchor='w',padx=8)
        rows=list(getattr(self,'rows',[]))
        from parent_routing_ui import _report_date
        candidates={c['id']:c for sn in {r.get('sn_code','') for r in rows if r.get('sn_code')} for c in self.store.parent_candidates(sn)}
        labels=['不选择工程（使用填写的SN，必要时再次询问父组）']+[f"{r.get('sn_code','未填写SN')} / {_report_date(candidates.get(r['row_id'],{}))} / 记录{r['row_id'][-6:]} / {', '.join(candidates.get(r['row_id'],{}).get('source_names',[])) or r.get('project_name','')}" for r in rows]
        selection=ttk.Combobox(body,values=labels,state='readonly',width=65);selection.pack(anchor='w',padx=8,pady=8);selection.current(0)

        def retry():
            sn = sn_value.get().strip() or None
            rid = rows[selection.current()-1]['row_id'] if selection.current()>0 else None
            problem_id = detail['problem_id']
            self._sn_submit(window, '重试导入',
                            f'问题：{problem_id}\nSN：{sn or "未指定"}\n目标 ID：{rid or "未指定"}\n确认重试？',
                            lambda store: store.retry_import_problem(problem_id, sn=sn, rid=rid))

        self._sn_buttons(footer, [('确认重试', retry, True), ('取消', window.destroy, False)])
