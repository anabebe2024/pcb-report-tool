"""Import feedback widgets; all Tk access stays on the caller's UI thread."""
from __future__ import annotations

import csv
import os
import queue
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from ui_design_system import command_button, clamp_window, flow_layout

FIELDS = ('file', 'sn', 'report_id', 'status', 'error')
COUNTERS = {'created': '新建', 'updated': '更新', 'imported': '导入',
            'duplicate': '重复', 'pending': '待处理', 'failed': '失败'}
STATUS = {**COUNTERS, 'cancelled': '已取消', 'success': '成功'}


def normalize_result(result):
    """Accept both the unified contract and legacy report/image summaries."""
    summary = dict(result)
    details = [{**dict.fromkeys(FIELDS, ''), **row}
               for row in summary.get('details', [])]
    if not details:
        for group in summary.get('groups', []):
            details.append(dict(group, file=group.get('file', group.get('id', '')),
                                sn=group.get('sn', ''), report_id=group.get('report_id') or '',
                                status='imported' if group.get('report_id') else 'pending',
                                error='；'.join(group.get('warnings', []))))
        failures = summary.get('failed', [])
        if isinstance(failures, list):
            for row in failures:
                if isinstance(row, dict):
                    details.append(dict(row, file=row.get('file', row.get('group', '')),
                                        sn=row.get('sn', ''), report_id=row.get('report_id', row.get('report', '')),
                                        status='failed', error=row.get('error', '')))
                else:
                    details.append(dict(file='', sn='', report_id='', status='failed', error=str(row)))
    for key in COUNTERS:
        value = summary.get(key, 0)
        summary[key] = len(value) if isinstance(value, list) else value
    summary['details'] = details
    return summary


class TaskProgress:
    def __init__(self, app, title, cancelled):
        self.app = app
        self._animating = False
        self.started = time.monotonic()
        self.events = queue.Queue(maxsize=1)
        self.latest = {}
        self.window = tk.Toplevel(app)
        self.window.title(title)
        self.window.transient(app)
        clamp_window(self.window, 620, 240, minimum=(360, 200))
        body = ttk.Frame(self.window, padding=16)
        body.pack(fill='both', expand=True)
        self.label = ttk.Label(body, text=title, wraplength=550)
        self.label.pack(fill='x')
        self.bar = ttk.Progressbar(body, mode='determinate', maximum=1)
        self.bar.pack(fill='x', pady=12)
        self.elapsed = ttk.Label(body)
        self.elapsed.pack(anchor='w')
        def cancel():
            cancelled.set()
            self.bar.stop()
            self._animating = False
            self.cancel.state(['disabled'])
            self.label.configure(text='正在等待当前安全步骤结束，已完成的数据将保留。')
        self.cancelled = cancelled
        self.cancel = command_button(body, '取消任务', cancel)
        self.cancel.pack(anchor='e')
        self.window.protocol('WM_DELETE_WINDOW', cancel)
        self.window.bind('<Escape>', lambda _e: cancel())

    def publish(self, event):
        # Only the newest snapshot is needed, keeping memory and UI work bounded.
        try:
            self.events.put_nowait(dict(event))
        except queue.Full:
            try:
                self.events.get_nowait()
            except queue.Empty:
                pass
            self.events.put_nowait(dict(event))

    def update(self):
        try:
            self.latest = self.events.get_nowait()
        except queue.Empty:
            pass
        event = self.latest
        if event and not self.cancelled.is_set():
            phase = event.get('phase', '处理中')
            phase = {'scan': '扫描文件', 'file': '处理文件', 'group': '处理图片组',
                     'import': '导入', 'extract': '提取报告', 'done': '完成'}.get(phase, phase)
            current, total = event.get('current', 0), event.get('total', 0)
            self.label.configure(text=f"{phase}  {current} / {total or '待统计'}\n{event.get('file', '')}")
            busy = bool(event.get('busy', False))
            reduced = getattr(self.app, 'theme_manager', None)
            reduced = bool(reduced and reduced.settings.get('reduce_motion', False))
            if self._animating and (not busy or reduced):
                self.bar.stop()
                self._animating = False
            self.bar.configure(mode='indeterminate' if busy else 'determinate')
            if busy:
                if not reduced and not self._animating:
                    self.bar.start(15)
                    self._animating = True
            else:
                self.bar.configure(maximum=max(1, total or 0), value=current)
        self.elapsed.configure(text=f'已用时 {int(time.monotonic() - self.started)} 秒')


def show_result(app, result, title='导入结果'):
    summary = normalize_result(result)
    win = tk.Toplevel(app)
    win.title(title)
    win.transient(app)
    clamp_window(win, 1100, 650, minimum=(520, 360))
    win.columnconfigure(0, weight=1)
    win.rowconfigure(1, weight=1)
    caption = '；'.join(f'{label} {summary[key]}' for key, label in COUNTERS.items())
    quality=summary.get('recognition',{})
    if quality:
        caption+='\n'+'；'.join(f'{label} {quality.get(key,0)}' for key,label in (
            ('layer_passed','层序通过组'),('layer_blocked','层序异常组'),('uncalibrated_images','无校准图片'),('missing_values','缺少微米值行'),('mask_replacements','阻焊替代行')))
    for key, label in (('overwritten_originals', '覆盖同源原件'), ('restored_files', '补齐原件'), ('restored_originals', '补齐图片原件'),
                       ('restored_reports', '恢复报告'), ('recycled', '已删除记录跳过')):
        if summary.get(key):caption += f'；{label} {summary[key]}'
    if summary.get('cancelled'):caption = '已取消（保留已完成项）\n' + caption
    elif summary.get('cancel_requested'):caption = '已请求取消，实际完成情况如下\n' + caption
    if summary.get('hidden_groups'):caption+=f"\n当前分类或筛选隐藏了{summary['hidden_groups']}个工程；选择明细后点击“查看组”可清除筛选并定位。"
    ttk.Label(win, text=caption, wraplength=750, padding=12).grid(row=0, column=0, sticky='ew')
    frame = ttk.Frame(win)
    frame.grid(row=1, column=0, sticky='nsew', padx=12)
    frame.columnconfigure(0, weight=1);frame.rowconfigure(0, weight=1)
    tree = ttk.Treeview(frame, columns=FIELDS, show='headings', selectmode='browse')
    tree.grid(row=0, column=0, sticky='nsew')
    for key, label in zip(FIELDS, ('文件 / 图片组', 'SN', '项目名称', '状态', '问题说明')):
        tree.heading(key, text=label);tree.column(key, width=180, minwidth=90)
    project_names = {row['row_id']: row.get('project_name', '') for row in getattr(app, 'rows', [])}
    image_groups={group.get('id'):group for group in summary.get('groups',[])}
    for index, row in enumerate(summary['details']):
        values = [STATUS.get(row[k], row[k]) if k=='status' else row[k] for k in FIELDS]
        group=image_groups.get(row.get('group_id'))
        if group:values[0]=('图片叠层' if group.get('kind')=='image_stack' else '图片过孔')+' · '+str(group.get('letter',''))
        values[2] = row.get('project_name') or project_names.get(row['report_id']) or '未关联项目'
        tree.insert('', 'end', iid=str(index), values=values)
    vertical = ttk.Scrollbar(frame, command=tree.yview)
    vertical.grid(row=0, column=1, sticky='ns')
    horizontal = ttk.Scrollbar(frame, orient='horizontal', command=tree.xview)
    horizontal.grid(row=1, column=0, sticky='ew')
    tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    def selected():
        ids = tree.selection()
        return summary['details'][int(ids[0])] if ids else {}
    def folder():
        row = selected()
        try:
            path = (app.store.report_folder(row['report_id']) if row.get('report_id')
                    else Path(row['file']).parent if Path(row.get('file', '')).is_absolute() else app.store.root)
            os.startfile(str(path))
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror('打开目录失败', str(exc), parent=win)
    def export():
        path = filedialog.asksaveasfilename(parent=win, title='导出导入明细', defaultextension='.csv', filetypes=[('CSV', '*.csv')])
        if not path:return
        try:
            with open(path, 'w', encoding='utf-8-sig', newline='') as handle:
                writer = csv.writer(handle)
                writer.writerow(('文件', 'SN', '报告 ID', '状态', '问题说明'))
                for row in summary['details']:
                    values = [STATUS.get(row[k], row[k]) if k=='status' else row[k] for k in FIELDS]
                    writer.writerow(["'"+str(v) if str(v).startswith(('=', '+', '-', '@')) else v for v in values])
        except OSError as exc:messagebox.showerror('导出失败', str(exc), parent=win)
    bar = ttk.Frame(win, padding=12)
    bar.grid(row=2, column=0, sticky='ew')
    buttons = [command_button(bar, '查看组', lambda: app._view_import_group(selected())),
               command_button(bar, '打开所在文件夹', folder), command_button(bar, '导出明细 CSV', export)]
    if callable(getattr(app,'_review_import_image_group',None)) and any(row.get('group_id') for row in summary['details']):
        buttons.insert(1,command_button(bar,'审查所选图片组',lambda:app._review_import_image_group(selected())))
    if callable(getattr(app, '_open_sn_management', None)):
        buttons.append(command_button(bar, '处理问题 / SN 管理', lambda: app._handle_import_problem(selected())))
    buttons.append(command_button(bar, '关闭', win.destroy))
    bar.bind('<Configure>', lambda _e: flow_layout(bar, buttons))
    flow_layout(bar, buttons)
    win.bind('<Escape>', lambda _e: win.destroy())
    return win
