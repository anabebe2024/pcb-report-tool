"""Isolated import feedback checks; no application database is opened."""
import queue
import threading
import unittest
from unittest.mock import Mock
from import_feedback_ui import normalize_result, TaskProgress


class ImportFeedbackTests(unittest.TestCase):
    def test_unified_details_and_counters(self):
        value = {'created': 2, 'failed': 1, 'details': [
            {'file': '样本.xlsx', 'sn': 'SN01', 'report_id': 'r1', 'status': 'failed', 'error': '格式错误'}]}
        result = normalize_result(value)
        self.assertEqual(result['details'], value['details'])
        self.assertEqual(result['created'], 2)
        self.assertEqual(result['failed'], 1)
        self.assertEqual(result['pending'], 0)
        self.assertNotIn('pending', value)

    def test_legacy_reports_and_images(self):
        result = normalize_result({'imported': 3, 'failed': [{'file': 'bad.xlsx', 'error': '损坏'}]})
        self.assertEqual(result['failed'], 1)
        self.assertEqual(result['details'][0]['error'], '损坏')
        result = normalize_result({'groups': [{'id': 'g1', 'report_id': None, 'warnings': ['未关联']}], 'pending': 1})
        self.assertEqual(result['details'][0]['status'], 'pending')
        self.assertEqual(result['details'][0]['file'], 'g1')

    def test_worker_coalesces_without_tk_calls(self):
        progress = TaskProgress.__new__(TaskProgress)
        progress.events = queue.Queue(maxsize=1)
        progress.label = Mock()
        def work():
            for i in range(10000):
                progress.publish({'phase': 'file', 'current': i, 'total': 10000})
        thread = threading.Thread(target=work)
        thread.start();thread.join()
        self.assertEqual(progress.events.qsize(), 1)
        self.assertEqual(progress.events.get_nowait()['current'], 9999)
        progress.label.configure.assert_not_called()

class TaskContractTests(unittest.TestCase):
    def test_operation_callbacks_and_existing_done_api(self):
        from unittest.mock import patch
        from managed_library_ui import ManagedLibraryMixin
        import time
        app = Mock()
        app._busy = False
        app.store.root = 'unused'
        scheduled = []
        app.after.side_effect = lambda delay, callback: scheduled.append((delay, callback))
        store = Mock()
        snapshot={'rows':[]};store.dataset.return_value=snapshot
        feedback = Mock()
        feedback.publish = lambda event: None
        feedback.cancelled = threading.Event()
        worker_threads = []
        def operation(worker_store):
            worker_threads.append(threading.get_ident())
            self.assertIs(worker_store, store)
            self.assertFalse(worker_store.cancelled())
            worker_store.progress({'phase': 'file', 'current': 1, 'total': 1, 'file': 'a.xlsx'})
            return {'value': 42}
        done = Mock()
        def reload():self.assertIs(app._prepared_library_dataset,snapshot)
        app._reload_data.side_effect=reload
        with patch('managed_library_ui.LibraryStore', return_value=store), patch('managed_library_ui.TaskProgress', return_value=feedback):
            ManagedLibraryMixin._run_library_task(app, '其他任务', operation, done)
            deadline = time.monotonic() + 3
            while not done.called and time.monotonic() < deadline:
                if scheduled:
                    delay, callback = scheduled.pop(0)
                    self.assertEqual(delay, 100)
                    callback()
                time.sleep(.005)
        done.assert_called_once_with({'value': 42})
        self.assertNotEqual(worker_threads[0], threading.get_ident())
        self.assertFalse(app._busy)
        store.close.assert_called_once()

class FeedbackWidgetTests(unittest.TestCase):
    def test_real_widgets_theme_scaling_and_cancel(self):
        import tkinter as tk
        from types import SimpleNamespace
        from ui_design_system import ThemeManager
        from import_feedback_ui import show_result
        app = tk.Tk()
        app.store = SimpleNamespace(get_state=lambda *_: {})
        manager = ThemeManager(app, SimpleNamespace())
        app.theme_manager = manager
        app.rows = [{'row_id': 'r1', 'project_name': '测试工程'}]
        app._view_import_group = lambda detail: None
        app._open_sn_management = lambda: None
        app._handle_import_problem = Mock()
        try:
            for theme in ('light', 'dark'):
                manager.settings.update(theme=theme, high_contrast=True, reduce_motion=True)
                manager.apply()
                for scale in (1, 1.5, 2):
                    app.tk.call('tk', 'scaling', scale)
                    event = threading.Event()
                    progress = TaskProgress(app, '导入测试', event)
                    progress.publish({'phase': 'group', 'current': 2, 'total': 4, 'file': '样本'})
                    progress.update()
                    win = show_result(app, {'details': [{'file': '样本', 'sn': 'SN1', 'report_id': 'r1', 'status': 'created', 'error': ''}]})
                    win.geometry('540x380')
                    app.update()
                    self.assertEqual(float(progress.bar['value']), 2)
                    self.assertTrue(progress.cancel.cget('takefocus'))
                    def descendants(widget):
                        for child in widget.winfo_children():
                            yield child
                            yield from descendants(child)
                    from tkinter import ttk
                    widgets=list(descendants(win))
                    tree=next(w for w in widgets if isinstance(w,ttk.Treeview))
                    self.assertEqual(tree.heading('report_id')['text'], '项目名称')
                    self.assertEqual(tree.item('0', 'values')[2], '测试工程')
                    tree.selection_set('0')
                    button=next(w for w in widgets if isinstance(w,ttk.Button) and w.cget('text')=='处理问题 / SN 管理')
                    button.invoke()
                    self.assertEqual(app._handle_import_problem.call_args.args[0]['report_id'],'r1')
                    progress.cancel.invoke()
                    self.assertTrue(event.is_set())
                    self.assertTrue(progress.cancel.instate(['disabled']))
                    win.destroy();progress.window.destroy()
        finally:
            manager.destroy()
            app.destroy()


class SNUpgradeIntegrationTests(unittest.TestCase):
    def make_app(self, checked=False, reports=True):
        from managed_library_ui import ManagedLibraryMixin
        class Parent:
            def _load_all(self):self.rows=[]
        class App(ManagedLibraryMixin, Parent):
            pass
        app=App()
        app.store=Mock()
        app.store.get_state.return_value=checked
        app.store.conn.execute.return_value.fetchone.return_value=(1,) if reports else None
        app.after=Mock()
        app._run_library_task=Mock()
        app._open_sn_management=Mock()
        return app

    def test_schedule_once_only_for_unchecked_existing_reports(self):
        from sn_management_ui import SNManagementMixin
        from managed_library_ui import ManagedLibraryMixin
        self.assertTrue(issubclass(ManagedLibraryMixin,SNManagementMixin))
        app=self.make_app()
        app._load_all();app._load_all()
        app.after.assert_called_once_with(400,app._upgrade_sn_library)
        for checked,reports in ((True,True),(False,False)):
            app=self.make_app(checked,reports)
            app._load_all()
            app.after.assert_not_called()

    def test_busy_deferral_and_checked_before_execution(self):
        app=self.make_app()
        app._busy=True
        app._upgrade_sn_library()
        app.after.assert_called_once_with(400,app._upgrade_sn_library)
        app._run_library_task.assert_not_called()
        app._busy=False
        app.store.get_state.return_value=True
        app._upgrade_sn_library()
        app._run_library_task.assert_not_called()

    def test_worker_contract_and_completion_routes(self):
        from unittest.mock import patch
        app=self.make_app()
        app._upgrade_sn_library()
        title,operation,done=app._run_library_task.call_args.args
        self.assertEqual(title,'升级SN工程文件库（先完整备份）')
        worker_store=Mock()
        self.assertIs(operation(worker_store),worker_store.migrate_sn_library.return_value)
        for key in ('duplicates','missing','pending'):
            done({key:[{'id':'r1'}]})
        self.assertEqual(app._open_sn_management.call_count,3)
        with patch('managed_library_ui.messagebox.showinfo') as info:
            done({'backup':'D:/backup.zip'})
            self.assertIn('D:/backup.zip',info.call_args.args[1])
            done({'backup':None})
            self.assertIn('无需迁移',info.call_args.args[1])


class ImportReviewRegressionTests(unittest.TestCase):
    def test_metadata_survives_normalization_without_mutating_source(self):
        detail={'problem_id':'p1','kind':'image','path':'library/pending/a.png',
                'original_name':'a.png','sn_candidates':['SN1'],'status':'待关联'}
        for result in ({'details':[detail]}, {'failed':[detail]}):
            row=normalize_result(result)['details'][0]
            for key in ('problem_id','kind','path','original_name','sn_candidates'):
                self.assertEqual(row[key],detail[key])
            self.assertIn('report_id',row)
        self.assertNotIn('report_id',detail)

    def test_selected_problem_routes_to_retry_and_busy_guard(self):
        from managed_library_ui import ManagedLibraryMixin
        app=Mock()
        app._busy=False
        detail={'problem_id':'p1','kind':'image','path':'pending/a.png'}
        ManagedLibraryMixin._handle_import_problem(app,detail)
        app._process_import_problem.assert_called_once_with(detail)
        app._invoke_sn_management.assert_not_called()
        ManagedLibraryMixin._handle_import_problem(app,{})
        app._invoke_sn_management.assert_called_once()
        app._busy=True
        ManagedLibraryMixin._handle_import_problem(app,detail)
        self.assertEqual(app._process_import_problem.call_count,1)

    def test_hidden_category_switches_all_then_clears_restored_filters(self):
        from managed_library_ui import ManagedLibraryMixin
        from unittest.mock import patch
        app=Mock()
        app._busy=False
        app.active_view='image_stack'
        app.filters={}
        app.search_var.get.return_value=''
        app.visual_rows=[]
        app._visible_columns.return_value=[('sn_code','SN',140)]
        def switch(kind):
            app.active_view=kind
            app.filters={'manufacturer':{'saved filter'}}
        app._switch_view.side_effect=switch
        def clear():
            self.assertEqual(app.active_view,'all')
            app.filters={}
            app.visual_rows=[{'row':{'row_id':'r1'}}]
        app._clear_main_filters.side_effect=clear
        app._cell_key.return_value='r1|parent|0|sn_code'
        app._row_top.side_effect=lambda index:index*28
        with patch('managed_library_ui.messagebox.askyesno',return_value=True):
            ManagedLibraryMixin._view_import_group(app,{'report_id':'r1'})
        app._switch_view.assert_called_once_with('all')
        app._cell_key.assert_called_once_with(0,'sn_code')
        self.assertEqual(app.selection,{'r1|parent|0|sn_code'})
        self.assertEqual(app.keyboard_cell,(0,'sn_code'))
        app.canvas.focus_set.assert_called_once()

    def test_declining_view_switch_preserves_state(self):
        from managed_library_ui import ManagedLibraryMixin
        from unittest.mock import patch
        app=Mock()
        app._busy=False;app.active_view='image_stack';app.visual_rows=[]
        with patch('managed_library_ui.messagebox.askyesno',return_value=False):
            ManagedLibraryMixin._view_import_group(app,{'report_id':'r1'})
        app._switch_view.assert_not_called()
        app._clear_main_filters.assert_not_called()

    def test_pending_only_legacy_library_schedules_upgrade(self):
        app=SNUpgradeIntegrationTests().make_app(reports=False)
        app.store.get_state.side_effect=lambda key,default: {'legacy-group':{}} if key=='image_pending' else False
        app._load_all()
        app.after.assert_called_once_with(400,app._upgrade_sn_library)


class ImportFinalIntegrationTests(unittest.TestCase):
    def make_progress(self, reduced=False):
        import time
        progress=TaskProgress.__new__(TaskProgress)
        progress.app=Mock()
        progress.app.theme_manager.settings={'reduce_motion':reduced}
        progress._animating=False
        progress.events=queue.Queue(maxsize=1)
        progress.latest={}
        progress.cancelled=threading.Event()
        progress.started=time.monotonic()
        progress.bar=Mock();progress.label=Mock();progress.elapsed=Mock()
        return progress

    def test_busy_progress_animates_once_and_returns_to_completed_count(self):
        progress=self.make_progress()
        progress.publish({'phase':'group','current':2,'total':5,'file':'样本','busy':True})
        progress.update();progress.update()
        progress.bar.start.assert_called_once_with(15)
        self.assertIn('2 / 5',progress.label.configure.call_args.kwargs['text'])
        progress.publish({'phase':'group','current':3,'total':5})
        progress.update()
        progress.bar.stop.assert_called_once()
        self.assertEqual(progress.bar.configure.call_args.kwargs,{'maximum':5,'value':3})
        self.assertIn(unittest.mock.call(mode='determinate'),progress.bar.configure.call_args_list)

    def test_busy_progress_respects_reduced_motion(self):
        progress=self.make_progress(reduced=True)
        progress.publish({'phase':'group','current':0,'total':1,'busy':True})
        progress.update()
        progress.bar.start.assert_not_called()
        progress.bar.configure.assert_called_with(mode='indeterminate')
        progress.app.theme_manager.settings['reduce_motion']=False
        progress.update()
        progress.bar.start.assert_called_once()
        progress.app.theme_manager.settings['reduce_motion']=True
        progress.update()
        progress.bar.stop.assert_called_once()

    def test_validation_failure_restores_and_does_not_reenter_save(self):
        from managed_library_ui import ManagedLibraryMixin
        from unittest.mock import patch
        app=Mock()
        app._restoring_overrides=False;app._loading_library=False
        app.store.save_overrides.side_effect=ValueError('已有同SN父组')
        saved={'cells':{}}
        app.store.get_state.return_value=saved
        app._reload_data.side_effect=lambda: ManagedLibraryMixin._save_overrides(app)
        with patch('managed_library_ui.messagebox.showerror') as error:
            ManagedLibraryMixin._save_overrides(app)
            error.assert_called_once_with('修改未保存','已有同SN父组',parent=app)
        self.assertIs(app.overrides,saved)
        app.store.save_overrides.assert_called_once()
        app._reload_data.assert_called_once()
        self.assertFalse(app._restoring_overrides)

    def test_load_time_failure_defers_reload_and_success_is_silent(self):
        from managed_library_ui import ManagedLibraryMixin
        from unittest.mock import patch
        app=Mock()
        app._restoring_overrides=False;app._loading_library=True
        app.store.save_overrides.side_effect=ValueError('SN格式错误')
        with patch('managed_library_ui.messagebox.showerror') as error:
            ManagedLibraryMixin._save_overrides(app)
            app._reload_data.assert_not_called();error.assert_not_called()
            restore=app.after_idle.call_args.args[0]
            app._loading_library=False
            restore()
            app._reload_data.assert_called_once();error.assert_called_once()
            error.reset_mock()
            app.store.save_overrides.side_effect=None
            ManagedLibraryMixin._save_overrides(app)
            error.assert_not_called()


if __name__ == '__main__':
    unittest.main()
