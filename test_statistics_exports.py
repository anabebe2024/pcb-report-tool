"""Statistical filter snapshots, raster outputs and board-type migration checks."""
import copy
import json
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image
import excel_dataset_builder as builder
import pcb_report_app as gui
from chart_images import save_chart, RasterCanvas
from statistics_filters import describe_filters
from test_library_store import workbook
from library_store import LibraryStore


class StatisticsTests(unittest.TestCase):
    def setUp(self):
        base=Path(r'E:\AI_TempFile\pcb_statistics_tests');base.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=base);self.root=Path(self.temp.name)

    def tearDown(self):self.temp.cleanup()

    def test_type_rules(self):
        for name,expected in [('评估板','应用板'),('','应用板'),('GC-X_CQFP100C','应用板'),('GC-X-FP-Y','老化板'),('GC-X_ZP_V1','老化板'),('GC-X_HAST','老化板'),('GC-X-HAST-BIB','半岛老化板'),('GC-X半岛','半岛老化板')]:
            self.assertEqual(builder.extract_board_type(name),expected)

    def test_all_raster_formats_have_content_and_real_encoding(self):
        app=object.__new__(gui.PcbReportApp)
        samples=[{'value':35+i,'sample_index':i} for i in range(25)]
        description=describe_filters({'kind':'stack','pcb_type':['应用板','老化板'],'manufacturer':['中文厂家'+str(i) for i in range(50)]})
        for suffix,fmt in [('.png','PNG'),('.jpg','JPEG'),('.tif','TIFF'),('.bmp','BMP')]:
            path=self.root/('chart'+suffix);size=save_chart(app,path,samples,2,description)
            with Image.open(path) as image:
                self.assertEqual(image.format,fmt);self.assertEqual(image.width,2400)
                self.assertEqual(image.size,size)
                extrema=image.convert('RGB').getextrema()
                self.assertTrue(all(low<high for low,high in extrema))
        save_chart(app,self.root/'empty.png',[],3,description)
        with self.assertRaises(ValueError):save_chart(app,self.root/'wrong.gif',samples,0,description)

    def test_empty_and_long_chart_conditions_are_kept_above_plot(self):
        app=object.__new__(gui.PcbReportApp)
        canvas=RasterCanvas(width=500,height=300)
        class Result:
            def set(self,value):self.value=value
        app._draw_statistics_chart(canvas,[],2,Result(),filter_description='厂家：'+('长名称；'*100))
        self.assertGreater(canvas.height,300)
        self.assertLess(canvas.bbox(1)[3],canvas.height-300)

    def test_store_migration_keeps_nonempty_edits_and_locked_flag(self):
        source=self.root/'source.xlsx';workbook(source)
        store=LibraryStore(self.root/'app')
        try:
            store.migrate_legacy(store.root/gui.DATASET_NAME);store.import_reports([source])
            rid=store.dataset()['rows'][0]['row_id']
            item=json.loads(store.conn.execute('select data from reports where id=?',(rid,)).fetchone()[0])
            item.pop('board_type_rule_version',None);item['pcb_type']=''
            with store.conn:store.conn.execute('update reports set data=? where id=?',(json.dumps(item),rid))
            key=rid+'|parent|0|pcb_type'
            store.set_state('overrides',{'cells':{key:{'value':'  ','locked':True}}})
            self.assertEqual(store.dataset()['rows'][0]['pcb_type'],'应用板')
            self.assertEqual(store.get_state('overrides')['cells'][key],{'value':'应用板','locked':True})
            self.assertTrue(list((store.root/'backups').glob('before_board_types*.sqlite')))
            store.save_overrides({'cells':{key:{'value':'自定义板型','locked':True}}})
            store.dataset()
            self.assertEqual(store.get_state('overrides')['cells'][key]['value'],'自定义板型')
            bundle=self.root/'light.zip';store.export_bundle(bundle,'light')
            remote=LibraryStore(self.root/'remote')
            try:
                remote.import_bundle(bundle)
                self.assertEqual(remote.dataset()['rows'][0]['pcb_type'],'应用板')
                self.assertEqual(remote.get_state('overrides')['cells'][key]['value'],'自定义板型')
            finally:remote.close()
        finally:store.close()

    def test_window_filters_and_export_use_applied_snapshot(self):
        source=self.root/'source.xlsx';workbook(source)
        folder=self.root/'ui';store=LibraryStore(folder)
        store.migrate_legacy(folder/gui.DATASET_NAME);store.import_reports([source]);store.close()
        with patch.object(gui,'dataset_path',return_value=folder/gui.DATASET_NAME):
            app=gui.PcbReportApp();app.withdraw();app.update()
            try:
                app._open_statistics_window();app.update()
                win=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='厚度统计')
                self.assertIn('pcb_type',win.statistics_controls)
                original_scale=float(app.tk.call('tk','scaling'))
                for factor in (1,1.5,2):
                    app.tk.call('tk','scaling',4/3*factor)
                    for width in (1000,1480):
                        win.geometry(f'{width}x750');win.update()
                        for control in win.statistics_controls.values():
                            self.assertLessEqual(control.winfo_rootx()+control.winfo_width(),win.winfo_rootx()+win.winfo_width()+2)
                        self.assertGreaterEqual(app._row_h(),abs(app._font()[1])+4)
                app.tk.call('tk','scaling',original_scale)
                variables=win.statistics_variables;controls=win.statistics_controls
                variables['kind'].set('阻焊厚度');controls['kind'].event_generate('<<ComboboxSelected>>');app.update()
                controls['point'].selected={'A','C'}
                controls['pcb_type'].selected={'应用板'}
                win.run_statistics();snapshot=copy.deepcopy(win.statistics_snapshot)
                self.assertIn('PCB板类型：',snapshot['description'])
                self.assertEqual(len(snapshot['samples']),2)
                controls['point'].selected={'C'}
                variables['date_from'].set('2030-01')
                win.chart_canvas.event_generate('<Configure>');app.update()
                path=self.root/'snapshot.png'
                with patch('measurement_ui.filedialog.asksaveasfilename',return_value=str(path)):
                    win.save_statistics_chart()
                self.assertTrue(path.is_file());self.assertEqual(win.statistics_snapshot,snapshot)
                win.run_statistics();self.assertEqual(len(win.statistics_snapshot['samples']),0)
                controls['pcb_type'].selected=set();win.run_statistics()
                self.assertIn('未选择',win.statistics_snapshot['description'])
            finally:app.destroy()


if __name__=='__main__':unittest.main(verbosity=2)
