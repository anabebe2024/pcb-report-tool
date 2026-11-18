"""Design tokens, persistence and actual Tk keyboard/theme regressions."""
import copy
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pcb_report_app as gui
from library_store import LibraryStore
from test_library_store import workbook
from ui_design_system import (LIGHT,DARK,DATA_LIGHT,DATA_DARK,ThemeManager,
                              contrast,foreground_for,normalize_ui,merge_view_settings)


class DesignSystemTests(unittest.TestCase):
    def setUp(self):
        base=Path(r'E:\AI_TempFile\pcb_theme_tests');base.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=base);self.root=Path(self.temp.name)
        self.source=self.root/'source.xlsx';workbook(self.source)
        self.folder=self.root/'app';store=LibraryStore(self.folder)
        store.migrate_legacy(self.folder/gui.DATASET_NAME);store.import_reports([self.source]);store.close()
        self.path_patch=patch.object(gui,'dataset_path',return_value=self.folder/gui.DATASET_NAME);self.path_patch.start()
        self.app=gui.PcbReportApp();self.app.update()

    def tearDown(self):
        self.app.destroy();self.path_patch.stop();self.temp.cleanup()

    def test_contrast_for_semantic_and_custom_backgrounds(self):
        for p in (LIGHT,DARK):
            for key in ('APP_BG','GLASS_BG','ELEVATED_BG'):
                self.assertGreaterEqual(contrast(p[key],p['TEXT']),4.5)
                self.assertGreaterEqual(contrast(p[key],p['MUTED_TEXT']),4.5)
                self.assertGreaterEqual(contrast(p[key],p['SELECT_OUTLINE']),3)
                self.assertGreaterEqual(contrast(p[key],p['CONTROL_BORDER']),3)
            for bg in list(DATA_LIGHT.values())+list(DATA_DARK.values())+['#FF0000','#777777',p['LOCK_BG'],p['NORMAL_BG'],p['ANOMALY_BG']]:
                self.assertGreaterEqual(contrast(bg,foreground_for(bg,p['TEXT'])),4.5)
        self.app.theme_manager.set_preferences(theme='light')
        self.app._switch_view('hole');self.app.colors['hole']='#101010'
        self.app.filters['hole.point']={'A'};self.app._apply_filters();self.app.update()
        position=next((x,w) for key,label,x,w in self.app._column_positions() if key=='hole.point')
        texts=[item for item in self.app.header.find_all() if self.app.header.type(item)=='text' and self.app.header.itemcget(item,'text').startswith('测试点')]
        self.assertTrue(texts)
        self.assertGreaterEqual(contrast(gui.FILTER_BG,self.app.header.itemcget(texts[0],'fill')),4.5)

    def test_switch_updates_existing_and_new_windows_without_image_growth(self):
        self.app._open_statistics_window();self.app.update()
        stats=next(w for w in self.app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='厚度统计')
        images=len(self.app.theme_manager.images)
        for mode in ('dark','light','dark','light'):
            self.app.theme_manager.set_preferences(theme=mode);self.app.update()
            self.assertEqual(self.app.canvas.cget('bg'),(DARK if mode=='dark' else LIGHT)['GLASS_BG'])
            self.assertEqual(stats.chart_canvas.cget('bg'),(DARK if mode=='dark' else LIGHT)['GLASS_BG'])
            self.assertEqual(stats.cget('bg'),(DARK if mode=='dark' else LIGHT)['APP_BG'])
            self.assertEqual(len(self.app.theme_manager.images),images)
        self.app.theme_manager.set_preferences(theme='dark')
        win=tk.Toplevel(self.app);text=tk.Text(win);text.pack();self.app.update()
        self.assertEqual(text.cget('fg'),DARK['TEXT'])
        self.assertEqual(win.cget('bg'),DARK['APP_BG'])

    def test_color_settings_cancel_and_save_preserve_unknown_values(self):
        self.app.store.set_state('view',{'future_setting':{'keep':True},'colors':dict(DATA_LIGHT),'ui':{'theme':'light'},'performance':{'mode':'auto','future':1}})
        self.app.theme_manager.set_preferences(theme='light')
        original=copy.deepcopy(self.app.store.get_state('view'))
        self.app._open_color_settings();self.app.update()
        win=self.app.appearance_window;win.ui_variables['theme'].set('dark');self.app.update()
        self.assertEqual(self.app.theme_manager.resolved,'dark')
        self.assertEqual(self.app.store.get_state('view'),original)
        win.tk.eval(win.protocol('WM_DELETE_WINDOW'));self.app.update()
        self.assertEqual(self.app.theme_manager.resolved,'light')
        self.app._open_color_settings();self.app.update();win=self.app.appearance_window
        win.ui_variables['theme'].set('dark');win.ui_variables['high_contrast'].set(True);win.ui_variables['performance'].set('low')
        def walk(w):
            for child in w.winfo_children():yield child;yield from walk(child)
        next(w for w in walk(win) if isinstance(w,ttk.Button) and w.cget('text')=='保存').invoke()
        saved=self.app.store.get_state('view')
        self.assertEqual(saved['performance']['mode'],'low')
        self.assertEqual(saved['performance']['future'],1)
        self.assertEqual(saved['future_setting'],{'keep':True})
        self.assertEqual(saved['ui']['theme'],'dark');self.assertTrue(saved['ui']['high_contrast'])

    def test_theme_backup_and_locked_custom_color_roundtrip(self):
        self.app.theme_manager.set_preferences(theme='dark',reduce_motion=True,high_contrast=True)
        self.app.colors['hole']='#88BBDD';self.app.theme_manager.save(colors=self.app.colors)
        self.app._switch_view('hole');key=self.app._cell_key(0,'hole.c3');self.app.selection={key}
        self.app._lock_selected_cells();self.app._draw()
        self.assertEqual(self.app._cell_fill('hole.c3',key,0),LIGHT['LOCK_BG'])
        self.assertEqual(self.app.theme_manager.data_color('hole'),'#88BBDD')
        bundle=self.root/'light.zip';self.app.store.export_bundle(bundle,'light')
        remote=LibraryStore(self.root/'remote')
        try:
            remote.import_bundle(bundle)
            self.assertEqual(remote.get_state('view')['ui']['theme'],'dark')
            self.assertTrue(remote.get_state('overrides')['cells'][key]['locked'])
            self.assertEqual(remote.get_state('view')['colors']['hole'],'#88BBDD')
        finally:remote.close()

    def test_keyboard_selection_and_dropdown_escape_restore_focus(self):
        self.app._switch_view('hole');self.app.update()
        self.app.anchor_cell=(0,'hole.point');self.app.keyboard_cell=(0,'hole.point')
        self.app._navigate_selection(SimpleNamespace(keysym='Right',state=0))
        first=next(iter(self.app.selection));self.assertTrue(first.endswith('|hole.c3'))
        self.app._navigate_selection(SimpleNamespace(keysym='Down',state=1))
        self.assertGreaterEqual(len(self.app.selection),2)
        self.app._open_statistics_window();self.app.update()
        win=next(w for w in self.app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='厚度统计')
        control=win.statistics_controls['pcb_type'];control.open_popup();self.app.update()
        popup=control.popup;popup.focus_force();self.app.update();popup.event_generate('<Escape>');self.app.update()
        self.assertIsNone(control.popup);self.assertEqual(self.app.focus_get(),control)

    def test_system_follow_only_checks_on_focus_and_bad_settings_default(self):
        self.assertEqual(normalize_ui({'theme':'invalid'})['theme'],'system')
        with patch('ui_design_system.system_theme',return_value='dark'):
            self.app.theme_manager.set_preferences(theme='system');self.assertEqual(self.app.theme_manager.resolved,'dark')
        with patch('ui_design_system.system_theme',return_value='light'):
            self.app.theme_manager.focus_changed();self.assertEqual(self.app.theme_manager.resolved,'light')
        self.assertEqual(merge_view_settings({'colors':{'x':1},'other':3},ui={'theme':'dark'})['other'],3)

    def test_print_exports_stay_light_in_dark_theme(self):
        from chart_images import save_chart
        from PIL import Image
        self.app.theme_manager.set_preferences(theme='dark')
        path=self.root/'dark_export.png'
        save_chart(self.app,path,[{'value':35},{'value':40}],0,'深色界面的浅色打印导出')
        with Image.open(path) as image:self.assertEqual(image.getpixel((0,0)),(255,255,255))
        ps=self.root/'print.ps';save_chart(self.app,ps,[{'value':35}],0,'打印测试')
        self.assertTrue(ps.read_bytes().startswith(b'%!PS-Adobe'))

    def test_busy_only_disables_conflicting_toolbar_actions(self):
        file_bar=self.app.winfo_children()[0].winfo_children()[0]
        controls={w.cget('text'):w for w in file_bar.winfo_children() if isinstance(w,(ttk.Button,ttk.Menubutton))}
        self.app._busy=True;self.app._set_busy_controls(True)
        try:
            self.assertTrue(controls['导入报告'].instate(['disabled']))
            self.assertTrue(controls['编辑表格'].instate(['disabled']))
            for text in ('设置','预览','操作手册'):self.assertFalse(controls[text].instate(['disabled']))
            self.app._start_edit(0,'pcb_code');self.assertIsNone(getattr(self.app,'edit_widget',None))
        finally:self.app._busy=False;self.app._set_busy_controls(False)
        self.assertFalse(controls['导入报告'].instate(['disabled']))


if __name__=='__main__':unittest.main(verbosity=2)
