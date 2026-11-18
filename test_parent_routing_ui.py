"""Real Tk dialogs with isolated backend mocks; no application database."""
import threading
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock, patch

from parent_routing_ui import ParentRoutingMixin, _report_date
from ui_design_system import ThemeManager


class FakeApp(ParentRoutingMixin, tk.Tk):
    pass


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


class ParentRoutingTests(unittest.TestCase):
    def setUp(self):
        self.app = FakeApp()
        self.app.store = Mock()
        self.app.store.get_state.return_value = {}
        self.app.rows = [{'row_id': 'old', 'sn_code': 'SN202401'}]
        self.candidates = [
            {'id': 'old', 'sn': 'SN202401', 'report_issue_date': '2026-10-01',
             'project_name': '项目甲', 'pcb_code': 'PCB甲', 'source_names': ['甲.xlsx']},
            {'id': 'other', 'sn': 'SN202401', 'report_issue_date': '2026-10-01',
             'project_name': '项目乙', 'pcb_code': 'PCB乙', 'source_names': ['乙.xlsx']},
            {'id': 'image', 'sn': 'SN202401', 'report_issue_date': '',
             'report_reference_date': '2026-09-30', 'report_date_note': '仅有批准日期',
             'project_name': '图片工程', 'source_names': []}]
        self.app.store.parent_candidates.return_value = self.candidates
        self.app._selected_slice = Mock(return_value=(
            'old', 'image_stack', {'_table': {'table_id': 'group', 'name': '切片组'}}))
        self.app._run_library_task = Mock()
        self.app._show_import_result = Mock()
        self.results = []

    def tearDown(self):
        self.app.update()
        self.app.destroy()

    def dialog(self, **kwargs):
        window = self.app._choose_import_parent_dialog(
            {'sn': 'SN202401', 'source_names': ['切片.png'], 'current_parent_id': 'old'},
            self.candidates, self.results.append, **kwargs)
        self.app.update()
        return window

    def tree(self, window):
        return next(w for w in descendants(window) if isinstance(w, ttk.Treeview))

    def button(self, window, text):
        return next(w for w in descendants(window) if isinstance(w, ttk.Button) and w.cget('text') == text)

    def choose(self, window, index):
        self.tree(window).selection_set(str(index))
        self.app.update()
        self.button(window, '确认归属').invoke()

    def test_nonblocking_explicit_selection_and_same_date(self):
        window = self.dialog()
        tree = self.tree(window)
        self.assertEqual(tree.selection(), ())
        self.assertTrue(self.button(window, '确认归属').instate(['disabled']))
        self.assertEqual(self.results, [])
        self.assertIn('当前',tree.item('0', 'values')[0])
        self.assertEqual(tree.item('0', 'values')[1], '2026-10-01')
        self.assertEqual(tree.item('1', 'values')[-1], '乙.xlsx')
        self.assertIn('未提供源文件', tree.item('2', 'values'))
        self.choose(window, 1)
        self.assertEqual(self.results, ['other'])

    def test_dates_use_only_supplied_report_fields(self):
        self.assertEqual(_report_date({'sn': 'SN202401', 'mtime': '2025-01-01'}), '报告出具时间未识别')
        text = _report_date(self.candidates[2])
        self.assertIn('2026-09-30', text)
        self.assertIn('批准日期', text)
        self.assertIn('仅有批准日期', text)
        self.assertEqual(_report_date(self.candidates[0]), '2026-10-01')

    def test_cancel_close_and_escape_complete_once(self):
        for action in ('later', 'close', 'escape'):
            with self.subTest(action=action):
                self.results.clear()
                window = self.dialog()
                if action == 'later':
                    self.button(window, '稍后选择').invoke()
                elif action == 'close':
                    window.tk.call(window.protocol('WM_DELETE_WINDOW'))
                else:
                    window.focus_force()
                    self.app.update()
                    window.event_generate('<Escape>')
                    self.app.update()
                self.assertEqual(self.results, [None])

    def test_no_reports_requires_explicit_new_or_cancel(self):
        self.candidates = []
        window = self.dialog()
        self.assertEqual(self.results, [])
        self.button(window, '独立录入为图片工程').invoke()
        self.assertEqual(self.results, ['__new__'])
        window = self.dialog(allow_new=False)
        self.assertFalse(any(isinstance(w, ttk.Button) and w.cget('text') == '独立录入为图片工程'
                             for w in descendants(window)))
        self.button(window, '稍后选择').invoke()
        self.assertEqual(self.results, ['__new__', None])

    def test_move_submits_whole_group_to_worker(self):
        window = self.app._change_image_parent()
        self.app.update()
        self.app.store.parent_candidates.assert_called_once_with('SN202401')
        self.choose(window, 1)
        title, operation = self.app._run_library_task.call_args.args
        self.assertEqual(title, '更换图片组归属')
        self.assertIs(self.app._run_library_task.call_args.kwargs['done'], self.app._show_import_result)
        worker_store = Mock()
        worker = threading.Thread(target=lambda: operation(worker_store))
        worker.start()
        worker.join()
        worker_store.move_image_group.assert_called_once_with('old', 'group', 'other')
        self.app.store.move_image_group.assert_not_called()

    def test_move_current_cancel_and_invalid_target_are_noops(self):
        for target in ('old', None, '__new__', 'unknown'):
            with self.subTest(target=target), patch.object(self.app, '_choose_import_parent_dialog') as chooser:
                self.app._change_image_parent()
                self.assertFalse(chooser.call_args.kwargs['allow_new'])
                chooser.call_args.args[2](target)
                self.app._run_library_task.assert_not_called()

    def test_missing_selection_and_busy(self):
        self.app._selected_slice.return_value = None
        with patch('parent_routing_ui.messagebox.showinfo') as notice:
            self.app._change_image_parent()
            notice.assert_called_once()
        self.app._busy = True
        self.app._selected_slice.reset_mock()
        self.app._change_image_parent()
        self.app._selected_slice.assert_not_called()

    def test_theme_contrast_motion_and_simulated_scaling(self):
        manager = ThemeManager(self.app, Mock())
        try:
            for theme in ('light', 'dark'):
                for scale in (1.0, 1.5, 2.0):
                    manager.settings.update(theme=theme, high_contrast=True, reduce_motion=True)
                    manager.apply()
                    self.app.tk.call('tk', 'scaling', scale)
                    window = self.dialog()
                    window.geometry('640x420')
                    self.app.update()
                    self.assertTrue(self.tree(window).winfo_ismapped())
                    self.choose(window, 0)
        finally:
            manager.destroy()


if __name__ == '__main__':
    unittest.main()
