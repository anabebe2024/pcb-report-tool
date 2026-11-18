"""Source fidelity, sample counting and GUI migration regressions. Offline only."""
import copy
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape

import excel_dataset_builder as builder
import measurement_data as measurements
import pcb_report_app as gui


class LegacyTestApp(gui.measurement_ui.MeasurementViewsMixin, gui.LegacyPcbReportApp):
    """Retain tests for the v12 migration input adapter independently of SQLite."""
    pass


def make_workbook(path):
    def cell(ref,value,formula=None):
        if formula is not None:
            return f'<c r="{ref}"><f>{escape(formula)}</f>{"<v>"+escape(value)+"</v>" if value else ""}</c>'
        return f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
    rows={100:[cell("A100","1.0  孔铜厚的测量(单位:µm)")],
          102:[cell("A102","测试点"),cell("C102","PTH"),cell("G102","盲孔")],
          103:[cell("A103","A"),cell("C103","35"),cell("E103","35","C103"),cell("F103","","C103")],
          104:[cell("A104","B"),cell("C104","35"),cell("E104","36")],
          105:[cell("A105","Avg."),cell("C105","35","AVERAGE(C103:C104)")],
          110:[cell("A110","2.0 阻焊厚度测量(单位:µm)")],
          111:[cell("A111","阻焊厚度测量点：")],
          113:[cell("A113","测试点"),cell("C113","要求"),cell("F113","实测结果"),cell("I113","判定结果")],
          114:[cell("A114","A"),cell("C114","≤100"),cell("F114","70"),cell("I114","Acc.")],
          115:[cell("A115","C"),cell("C115","覆盖导体"),cell("F115","30"),cell("I115","Acc.")],
          120:[cell("A120","3.0 孔壁粗糙度")],
          121:[cell("A121","孔铜厚度(µm)"),cell("C121","25")]}
    ns=builder.NS['a']
    sheet=f'<worksheet xmlns="{ns}"><sheetData>'+''.join(f'<row r="{r}">'+''.join(c)+'</row>' for r,c in rows.items())+'</sheetData><mergeCells><mergeCell ref="C102:F102"/><mergeCell ref="G102:J102"/>'+''.join(f'<mergeCell ref="C{r}:D{r}"/><mergeCell ref="G{r}:J{r}"/>' for r in (103,104,105))+'</mergeCells></worksheet>'
    with zipfile.ZipFile(path,'w') as z:
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{ns}" xmlns:r="{builder.NS["r"]}"><sheets><sheet name="切片报告" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels',f'<Relationships xmlns="{builder.NS["rel"]}"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml',sheet)


class MeasurementTests(unittest.TestCase):
    def test_classification_colors_are_distinct_from_lock_color(self):
        from measurement_ui import DEFAULT_COLORS,resembles_lock_color
        self.assertTrue(resembles_lock_color(gui.LOCK_BG))
        self.assertTrue(resembles_lock_color('#FFDEB0'))
        self.assertFalse(any(resembles_lock_color(c) for c in DEFAULT_COLORS.values()))

    @classmethod
    def setUpClass(cls):
        # Explicit user-designated scratch volume; never the Windows default C: temp.
        root=Path(os.environ.get('PCB_TEST_TEMP',r'E:\AI_TempFile\pcb_measurements_tests'))
        root.mkdir(parents=True,exist_ok=True)
        cls.temp=tempfile.TemporaryDirectory(dir=root)
        cls.root=Path(cls.temp.name)
        cls.source=cls.root/'source_files';cls.source.mkdir()
        cls.workbook=cls.source/'sample.xlsx';make_workbook(cls.workbook)
        cls.data=measurements.extract_measurements(cls.workbook,'sample.xlsx')

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def test_sections_coordinates_merges_and_formula_cache(self):
        hole=self.data['hole_copper_tables'];mask=self.data['solder_mask_tables']
        self.assertEqual((len(hole),len(mask)),(1,1))
        self.assertEqual([r['point'] for r in hole[0]['rows']],['A','B','Avg.'])
        self.assertEqual([c['key'] for c in hole[0]['columns']],['c3','c5','c6','c7'])
        item=hole[0]['rows'][0]
        self.assertEqual(item['source_row'],103)
        self.assertEqual(item['values']['c5']['cell'],'E103')
        self.assertEqual(item['values']['c5']['formula'],'C103')
        self.assertEqual(item['values']['c6']['diagnostic'],'formula_without_cache')
        self.assertEqual(item['values']['c6']['value'],'')
        self.assertTrue(hole[0]['rows'][-1]['is_summary'])
        self.assertEqual(mask[0]['rows'][1]['requirement'],'覆盖导体')
        self.assertEqual(mask[0]['rows'][0]['status'],'Acc.')
        self.assertIn('C102:F102',hole[0]['merged_cells'])
        again=measurements.extract_measurements(self.workbook,'sample.xlsx')
        self.assertEqual(hole[0]['rows'][0]['item_id'],again['hole_copper_tables'][0]['rows'][0]['item_id'])

    def test_sparse_sheet_row_numbers(self):
        with zipfile.ZipFile(self.workbook) as z:
            rows=builder.read_sheet_rows(z,'xl/worksheets/sheet1.xml',[])
        self.assertEqual(rows[99][0],'1.0  孔铜厚的测量(单位:µm)')
        self.assertEqual(rows[102][0],'A')

    def test_samples_do_not_count_aggregates_or_dedup_equal_measurements(self):
        app=object.__new__(gui.PcbReportApp)
        app.rows=[{'row_id':'pcb',**copy.deepcopy(self.data)}]
        samples,skipped=app._statistics_samples({'kind':'hole'})
        self.assertEqual(len(samples),4)
        self.assertEqual(sum(s['value']==35 for s in samples),3)
        self.assertEqual(skipped,4)
        samples,skipped=app._statistics_samples({'kind':'mask'})
        self.assertEqual([s['value'] for s in samples],[70,30])
        self.assertEqual(len(app._statistics_samples({'kind':'hole','measurement_column':'测量2'})[0]),2)
        self.assertEqual(len(app._statistics_samples({'kind':'hole','point':['A','B'],'measurement_column':['测量1','测量2']})[0]),4)
        self.assertEqual(len(app._statistics_samples({'kind':'hole','point':[]})[0]),0)
        self.assertEqual(len(app._statistics_samples({'kind':'mask','point':['A','C']})[0]),2)
        self.assertEqual(len(app._statistics_samples({'kind':'mask','point':['C']})[0]),1)
        app.rows[0].update(manufacturer='厂家甲',layer_count_category='四层板')
        second=copy.deepcopy(app.rows[0]);second['manufacturer']='厂家乙';second['layer_count_category']='六层板'
        app.rows.append(second)
        self.assertEqual(len(app._statistics_samples({'kind':'mask','manufacturer':['厂家甲','厂家乙'],'layer_category':['四层板']})[0]),2)
        self.assertEqual(len(app._statistics_samples({'kind':'mask','manufacturer':['厂家甲','厂家乙'],'layer_category':['四层板','六层板']})[0]),4)
        self.assertEqual(len(app._statistics_samples({'kind':'mask','manufacturer':[]})[0]),0)

    def test_multiselect_dropdown_and_membership(self):
        import tkinter as tk
        from tkinter import ttk
        from statistics_filters import MultiSelectDropdown, matches_selection
        self.assertTrue(matches_selection('四层板',['四层板','六层板']))
        self.assertFalse(matches_selection('八层板',['四层板','六层板']))
        self.assertFalse(matches_selection('四层板',[]))
        self.assertTrue(matches_selection('',None))
        root=tk.Tk()
        try:
            control=MultiSelectDropdown(root,values=['四层板','六层板','八层板'])
            control.pack();root.update()
            self.assertIsNone(control.selection_values())
            control.open_popup();root.update()
            body=control.popup.winfo_children()[0]
            first=body.winfo_children()[0]
            first.invoke();self.assertEqual(control.selection_values(),[])
            canvas=next(w for w in body.winfo_children()[2].winfo_children() if isinstance(w,tk.Canvas))
            options=canvas.winfo_children()[0]
            options.winfo_children()[0].invoke()
            options.winfo_children()[1].invoke()
            self.assertEqual(control.selection_values(),['六层板','四层板'])
            first.invoke();self.assertIsNone(control.selection_values())
            control.close_popup();self.assertIsNone(control.popup)
            control.set_values(['A','B','C']);self.assertIsNone(control.selection_values())
        finally:root.destroy()

    def test_reference_thresholds_survive_current_edits_and_reload(self):
        original={'outer_thresholds':[{'min_um':0,'max_um':55,'label':'原外层'}],
                  'inner_thresholds':[{'min_um':0,'max_um':30,'label':'原内层'}]}
        normalized=builder.normalize_ounce_config(original)
        self.assertEqual(normalized['reference_thresholds'],original)
        normalized['outer_thresholds'][0]['max_um']=99
        self.assertEqual(normalized['reference_thresholds']['outer_thresholds'][0]['max_um'],55)
        folder=self.root/'reference';folder.mkdir(exist_ok=True)
        builder.write_json(folder/builder.OUNCE_CONFIG_NAME,normalized)
        reloaded=builder.ensure_ounce_config(folder)
        self.assertEqual(reloaded['reference_thresholds'],original)
        self.assertEqual(reloaded['outer_thresholds'][0]['max_um'],99)

    def test_views_edit_lock_reload_delete_and_backup_roundtrip(self):
        folder=self.root/'app';folder.mkdir(exist_ok=True)
        row={'row_id':'pcb','pcb_code':'GC202401-TEST','source_pdf':str(self.workbook),'source_files':[str(self.workbook)],
             'relative_path':'sample.xlsx','stackup_table':[{'row_label':'top','layer_type':'metal','measured':'40','unit':'um'}],**copy.deepcopy(self.data)}
        path=folder/gui.DATASET_NAME
        path.write_text(json.dumps({'schema_version':2,'source_root':str(self.source),'rows':[row]},ensure_ascii=False),encoding='utf-8')
        with patch.object(gui,'dataset_path',return_value=path):
            app=LegacyTestApp();app.withdraw();app.update()
            try:
                app._switch_view('hole');app.update()
                app.deiconify();app.update()
                self.assertFalse(app.sampling_button.instate(['disabled']))
                app._open_sampling_diagram();app.update()
                hole_window=app.sampling_window
                self.assertEqual(hole_window.sampling_kind,'hole')
                self.assertEqual(hole_window.cget('background'),'white')
                self.assertEqual(hole_window.sampling_image.width(),846)
                # Repeated clicks replace the popup rather than accumulating windows.
                app._open_sampling_diagram();app.update()
                self.assertFalse(hole_window.winfo_exists())
                hole_window=app.sampling_window
                hole_window.focus_force();app.update()
                hole_window.event_generate('<Escape>');app.update()
                self.assertFalse(hole_window.winfo_exists())
                app._switch_view('mask');app._open_sampling_diagram();app.update()
                mask_window=app.sampling_window
                self.assertEqual(mask_window.sampling_kind,'mask')
                self.assertEqual(mask_window.sampling_image.width(),804)
                mask_window.focus_force();app.update()
                mask_window.event_generate('<Escape>');app.update()
                self.assertFalse(mask_window.winfo_exists())
                app._switch_view('all')
                self.assertTrue(app.sampling_button.instate(['disabled']))
                app._switch_view('hole');app.update()
                self.assertEqual(len(app.visual_rows),3)
                key='hole.c3';app._set_cell_value(0,key,'44')
                locked=app._cell_key(0,key);app.selection={locked};app._lock_selected_cells()
                app._reload_data();self.assertEqual(app._cell_value(0,key),'44')
                self.assertEqual(app._cell_fill(key,locked,0),gui.LOCK_BG)
                app._switch_view('all');app.update()
                self.assertEqual(app._cell_value(0,key),'44')
                app._switch_view('mask');app.selection={app._cell_key(0,'mask.point')}
                app._add_stack_row();app.update()
                self.assertEqual(len(app._items(app.rows[0],'mask')),3)
                idx=2;app._set_cell_value(idx,'mask.point','D');app._set_cell_value(idx,'mask.measured','55');app._save_overrides()
                app._reload_data();self.assertEqual(app._cell_value(2,'mask.measured'),'55')
                app.selection={app._cell_key(1,'mask.point')}
                with patch('measurement_ui.messagebox.askyesno',return_value=True):app._delete_stack_rows()
                app._reload_data();self.assertEqual(len(app._items(app.rows[0],'mask')),2)
                app._open_statistics_window();app.update()
                app._open_ounce_threshold_dialog();app.update()
                dialog=next(w for w in app.winfo_children() if isinstance(w,gui.tk.Toplevel) and w.title()=='设置盎司判定区间')
                def descendants(widget):
                    for child in widget.winfo_children():
                        yield child
                        yield from descendants(child)
                buttons=[w for w in descendants(dialog) if isinstance(w,gui.ttk.Button)]
                self.assertEqual(sum(w.cget('text')=='恢复参考区间' for w in buttons),2)
                next(w for w in buttons if w.cget('text')=='恢复参考区间').invoke()
                buttons=[w for w in descendants(dialog) if isinstance(w,gui.ttk.Button)]
                with patch('pcb_report_app.messagebox.showinfo'):
                    next(w for w in buttons if w.cget('text')=='保存').invoke()
                saved=builder.ensure_ounce_config(folder)
                self.assertIn('reference_thresholds',saved)
                backup=folder/'test_backup.zip'
                with patch('measurement_ui.filedialog.asksaveasfilename',return_value=str(backup)),patch('measurement_ui.messagebox.showinfo'):
                    app._export_database()
                with zipfile.ZipFile(backup) as z:
                    self.assertIn('source_files/sample.xlsx',z.namelist())
                app._set_cell_value(0,'mask.measured','999');app._save_overrides()
                with patch('measurement_ui.filedialog.askopenfilename',return_value=str(backup)),patch('measurement_ui.messagebox.showinfo'):
                    app._import_database()
                self.assertEqual(app._cell_value(0,'mask.measured'),'70')
                self.assertEqual(app._cell_value(1,'mask.measured'),'55')
                self.assertTrue(Path(app.rows[0]['source_pdf']).is_file())
                headers,export_rows=app._export_rows_for_table()
                app._write_xlsx(folder/'test.xlsx',headers,export_rows)
                app._write_word_doc(folder/'test.doc',headers,export_rows)
                app._write_pdf_table(folder/'test.pdf',headers,export_rows)
                with zipfile.ZipFile(folder/'test.xlsx') as z:
                    self.assertIn('55',z.read('xl/worksheets/sheet1.xml').decode())
                self.assertIn('55'.encode('utf-16-be').hex().upper().encode(),(folder/'test.pdf').read_bytes())
                # Unlocked edits refresh, while locks/manual additions/deletions survive.
                app._refreshing=True;app._reload_data();app._refreshing=False
                app._switch_view('hole');self.assertEqual(app._cell_value(0,'hole.c3'),'44')
                app.selection={app._cell_key(0,'hole.point')};app._add_stack_row();app.update()
                app._switch_view('all');app.update()
                app._yview('moveto',1);app.update();app._draw()
                self.assertGreater(len(app.canvas.find_all()),0)
            finally:app.destroy()

    def test_legacy_migration_keeps_edited_and_locked_stack_cell(self):
        folder=self.root/'legacy';folder.mkdir(exist_ok=True)
        path=folder/gui.DATASET_NAME
        row={'row_id':'legacy','pcb_code':'GC202401-TEST','source_pdf':str(self.workbook),'source_files':[str(self.workbook)],
             'relative_path':'sample.xlsx','stackup_table':[{'row_label':'top','layer_type':'metal','measured':'40','unit':'um'}]}
        path.write_text(json.dumps({'source_root':str(self.source),'rows':[row]}),encoding='utf-8')
        (folder/gui.OVERRIDES_NAME).write_text(json.dumps({'cells':{'legacy|stack|0|measured':{'value':'66','locked':True}}}),encoding='utf-8')
        with patch.object(gui,'dataset_path',return_value=path):
            app=LegacyTestApp();app.withdraw()
            try:
                self.assertEqual(app.rows[0]['stackup_table'][0]['measured'],'66')
                self.assertEqual(len(app.rows[0]['hole_copper_tables']),1)
                app._switch_view('stack')
                key=app._cell_key(0,'measured')
                self.assertTrue(app._is_locked(key))
                app._switch_view('hole');app._set_cell_value(0,'hole.c3','77')
                app.selection={app._cell_key(0,'hole.c3')};app._lock_selected_cells()
                data=json.loads(path.read_text(encoding='utf-8'))
                data['rows'][0]['hole_copper_tables'][0]['rows'].reverse()
                path.write_text(json.dumps(data),encoding='utf-8')
                app._reload_data()
                self.assertEqual(app._cell_value(2,'hole.c3'),'77')
                self.assertTrue(app._is_locked(app._cell_key(2,'hole.c3')))
            finally:app.destroy()

    def test_pdf_preserves_last_columns_and_long_values(self):
        from table_export import write_pdf_table
        file=self.root/'wide.pdf'
        last='阻焊末列完整数据'*100
        headers=['PCB','项目']+[f'列{i}' for i in range(32)]
        values=['pcb','project']+['value']*31+[last]
        write_pdf_table(file,headers,[values])
        raw=file.read_bytes()
        self.assertIn('列31'.encode('utf-16-be').hex().upper().encode(),raw)
        self.assertIn('阻焊末列完整数据'.encode('utf-16-be').hex().upper().encode(),raw)


if __name__=='__main__':unittest.main(verbosity=2)
