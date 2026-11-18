import copy
import csv
from decimal import Decimal
from pathlib import Path
import unittest
from unittest.mock import patch
import tkinter as tk
import test_image_navigation as fixtures
from measurement_units import convert,length_text,scalar_um,display_um,dimension_field
from slice_ui import SliceReview


class ConversionTests(unittest.TestCase):
    def test_exact_relationships(self):
        self.assertEqual(convert('25.4','um','mil'),Decimal(1))
        self.assertEqual(convert(1,'mil','mm'),Decimal('.0254'))
        self.assertEqual(convert(1,'inch','um'),25400)
        self.assertEqual(convert(1,'cm','mm'),10)

    def test_ranges_and_comparators(self):
        self.assertEqual(length_text('≥25.4','um','mil'),'≥1')
        self.assertEqual(length_text('25.4 - 50.8 um','um','mil'),'1 – 2')
        self.assertEqual(length_text('≤0.0254 mm','um','mil'),'≤1')
        self.assertEqual(length_text('1 mil','um','μm'),'25.4')
        self.assertEqual(length_text('覆盖导体','um','mil'),'覆盖导体')

    def test_unknown_empty_zero_and_tiny(self):
        self.assertEqual(length_text('', 'um','mm'),'')
        self.assertEqual(length_text(0,'um','mil'),'0')
        self.assertEqual(length_text('12','unknown','mil'),'12')
        self.assertNotEqual(display_um(.00000001,'mm'),'0')
        self.assertIsNone(scalar_um('nan','um'))
        self.assertIsNone(scalar_um('1–2','um'))
        self.assertIsNone(scalar_um('>1','um'))
        self.assertEqual(scalar_um('1mil','um'),25.4)

    def test_dimension_whitelist(self):
        for key in ('pcb_code','date_yyyymm','sn_code','ounce_category','image_via.pixels','hole.point'):
            self.assertFalse(dimension_field(key))
        for key in ('measured','hole.c3','image_via.geometry_um','mask.requirement'):
            self.assertTrue(dimension_field(key))

    def test_classifications_use_physical_um(self):
        from excel_dataset_builder import ounce_category,copper_anomaly_status
        self.assertEqual(ounce_category('0.07','metal',metal_position='外层',unit='mm'),'2盎司')
        self.assertEqual(copper_anomaly_status('2','metal','外层',unit='mil'),'正常')
        self.assertEqual(copper_anomaly_status('5','metal','外层',unit='mil'),'异常')


class UnitUITests(unittest.TestCase):
    def setUp(self):
        fixtures.ImageNavigationTests.setUp(self)
        self.dataset_patch=patch.object(fixtures.gui,'dataset_path',return_value=self.root/'app'/fixtures.gui.DATASET_NAME)
        self.dataset_patch.start()

    def tearDown(self):
        try:fixtures.ImageNavigationTests.tearDown(self)
        finally:self.dataset_patch.stop()

    def test_switching_changes_only_display_and_preserves_unknown_settings(self):
        app=self.app;before=copy.deepcopy(app.rows);overrides=copy.deepcopy(app.overrides)
        view=app.store.get_state('view',{});app.store.set_state('view',{**view,'other':123,'display_units':{'unknown':7}})
        for unit in ('mil','mm','cm','inch','um'):
            app._set_length_unit(unit);app.update()
        self.assertEqual(app.rows,before);self.assertEqual(app.overrides,overrides)
        self.assertEqual(app.store.get_state('view')['display_units'],{'unknown':7,'length':'um'})
        self.assertEqual(app.store.get_state('view')['other'],123)

    def test_edit_and_lock_in_mil_stores_original_um(self):
        app=self.app;key=self.image_key;app._set_length_unit('mil')
        app._set_cell_value(self.image_idx,key,'1');app.selection={app._cell_key(self.image_idx,key)};app._lock_selected_cells()
        saved=app.overrides['cells'][app._cell_key(self.image_idx,key)]
        self.assertEqual(Decimal(str(saved['value'])),Decimal('25.4'));self.assertTrue(saved['locked'])
        app._set_length_unit('mm');self.assertEqual(app._cell_value(self.image_idx,key),'0.0254')
        app._set_length_unit('um');self.assertEqual(app._cell_value(self.image_idx,key),'25.4')
        self.assertEqual(app.overrides['cells'][app._cell_key(self.image_idx,key)],saved)

    def test_confirming_rounded_display_does_not_round_the_stored_value(self):
        app=self.app;field=self.image_key.rsplit('.',1)[0]+'.geometry_um';item=app._child(self.image_idx,field);item['geometry_um']=25.4123456789
        app._set_length_unit('mil');shown=app._cell_value(self.image_idx,field)
        app._set_cell_value(self.image_idx,field,shown)
        self.assertEqual(item['geometry_um'],25.4123456789)
        app.selection={app._cell_key(self.image_idx,field)};app._lock_selected_cells()
        self.assertEqual(app.overrides['cells'][app._cell_key(self.image_idx,field)]['value'],25.4123456789)

    def test_filter_tokens_survive_unit_change(self):
        app=self.app;key=self.image_key;app._set_cell_value(self.image_idx,key,'25.4')
        app.filters={key:{'25.4 μm'}};app._apply_filters();expected=len(app.filtered_rows)
        app._set_length_unit('mil');app._apply_filters()
        self.assertEqual(len(app.filtered_rows),expected);self.assertEqual(app._filter_label(key,'25.4 μm'),'1 mil')

    def test_units_do_not_reopen_review_image_or_change_selection(self):
        app=self.app;table=app._image_table(self.rid,self.gid);review=SliceReview(app,self.rid,'image_stack',table)
        app.update();review.tree.selection_set('0');review.select_measurement();before=copy.deepcopy(app.image_link)
        with patch.object(review.image_cache,'source',side_effect=AssertionError('must not read source')):
            app._set_length_unit('mil');app.update()
        self.assertEqual(app.image_link,before)
        self.assertEqual(review.tree.item('0','values')[-1],'mil');review.close()

    def test_statistics_snapshot_is_not_resampled(self):
        app=self.app;app.selection={app._cell_key(self.image_idx,self.image_key)};app._open_statistics_window();app.update()
        win=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='厚度统计')
        before=copy.deepcopy(win.statistics_snapshot)
        with patch.object(app,'_statistics_samples',side_effect=AssertionError('no resampling')):
            app._set_length_unit('mil');app.update()
        self.assertEqual(win.statistics_snapshot,before);win.close_statistics()

    def test_lock_keeps_physical_value_if_source_unit_changes_on_refresh(self):
        import json
        app=self.app;field=self.image_key;app._set_cell_value(self.image_idx,field,'25.4')
        app.selection={app._cell_key(self.image_idx,field)};app._lock_selected_cells();app._save_overrides()
        raw=json.loads(app.store.conn.execute('SELECT data FROM reports WHERE id=?',(self.rid,)).fetchone()[0])
        for table in raw['image_stack_tables']:
            for row in table['rows']:row['unit']='mm'
        app.store.conn.execute('UPDATE reports SET data=? WHERE id=?',(json.dumps(raw),self.rid));app.store.conn.commit()
        app._reload_data();app._set_length_unit('mil')
        self.assertEqual(app._cell_value(self.image_idx,field),'1')

    def test_converted_table_exports_and_csv_units(self):
        import zipfile
        app=self.app;field=self.image_key;app._set_cell_value(self.image_idx,field,'25.4');app._set_length_unit('mil')
        headers,rows=app._export_rows_for_table()
        index=next(i for i,h in enumerate(headers) if '主测量值' in h)
        self.assertIn('mil',headers[index]);self.assertEqual(rows[self.image_idx][index],'1')
        file=self.root/'table.xlsx';app._write_xlsx(file,headers,rows)
        with zipfile.ZipFile(file) as archive:self.assertIn('mil',archive.read('xl/worksheets/sheet1.xml').decode())
        word=self.root/'table.doc';app._write_word_doc(word,headers,rows);self.assertIn('mil',word.read_text(encoding='utf-8-sig'))
        pdf=self.root/'table.pdf';app._write_pdf_table(pdf,headers,rows);self.assertTrue(pdf.read_bytes().startswith(b'%PDF'))

    def test_statistics_csv_and_chart_export_keep_canonical_value(self):
        app=self.app;field=self.image_key;app._set_cell_value(self.image_idx,field,'25.4')
        # This test exercises export units, not admission of the legacy mock image group.
        for parent in app.rows:
            for table in parent.get('image_stack_tables',[]):
                table['result']['layer_matching']={'state':'passed','statistics_allowed':True,'message':'测试层序已校验'}
        app.selection={app._cell_key(self.image_idx,field)};app._open_statistics_window();app.update()
        win=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='厚度统计')
        app._set_length_unit('mil');app.update()
        button=next(w for w in win.statistics_actions if w.cget('text')=='导出样本CSV');file=self.root/'samples.csv'
        with patch('measurement_ui.filedialog.asksaveasfilename',return_value=str(file)):button.invoke()
        with file.open(encoding='utf-8-sig') as stream:rows=list(csv.DictReader(stream))
        self.assertEqual(rows[0]['unit'],'mil');self.assertEqual(float(rows[0]['value_um']),25.4);self.assertEqual(rows[0]['value'],'1')
        from chart_images import save_chart
        image=self.root/'chart.png';save_chart(app,image,win.statistics_snapshot['samples'],0,'单位导出验证')
        from PIL import Image
        with Image.open(image) as picture:self.assertEqual(picture.format,'PNG')
        win.close_statistics()


if __name__=='__main__':unittest.main()
