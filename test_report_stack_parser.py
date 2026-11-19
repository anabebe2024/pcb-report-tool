"""Template-driven report extraction; fixtures contain no project-specific rules."""
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import excel_dataset_builder as b
from report_stack_parser import layer_evidence
from sn_library import sn_values, normalize_sn


def workbook(path, layers=4, formula=False, unit='um'):
    rows={1:{1:'板名',4:'GC202609-CP0001-PROJECT'},
          5:{1:'铜厚及介质层厚度测量报告'},
          7:{2:f'铜厚 单位：{unit}',14:f'介质层厚度 单位：{unit}'},
          8:{2:'层数',4:'要求',6:'实际',8:'层数',10:'要求',12:'实际',
             14:'层数',16:'要求',18:'实际',20:'层数',22:'要求',24:'实际'}}
    for layer in range(1,layers+1):
        block=(layer-1)//12; r=9+(layer-1)%12; col=2+6*block
        rows.setdefault(r,{}).update({col:str(layer),col+2:'≥35',col+4:str(40+layer)})
        if layer<layers:
            col=14+6*block
            rows[r].update({col:f'L{layer}-L{layer+1}',col+2:'100±10%',col+4:str(100+layer)})
    rows[30]={1:'镀层厚度',5:'孔壁铜厚',12:'61.2',18:'μm',24:'合格'}
    xml=[]
    for r,values in sorted(rows.items()):
        cells=[]
        for col,value in sorted(values.items()):
            ref=b.excel_column(col)+str(r)
            cells.append(f'<c r="{ref}"><f>A1+1</f></c>' if formula and ref=='F9' else
                         f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
        xml.append(f'<row r="{r}">'+''.join(cells)+'</row>')
    with zipfile.ZipFile(path,'w') as z:
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{b.NS["a"]}" xmlns:r="{b.NS["r"]}"><sheets><sheet name="测量" r:id="r1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels',f'<Relationships xmlns="{b.NS["rel"]}"><Relationship Id="r1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml',f'<worksheet xmlns="{b.NS["a"]}"><sheetData>'+''.join(xml)+'</sheetData></worksheet>')


class ReportTemplateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=r'E:\AI_TempFile')
        self.path=Path(self.temp.name)/'report.xlsx'
    def tearDown(self):self.temp.cleanup()

    def test_horizontal_continuation_22_layers(self):
        workbook(self.path,22)
        values,stack,_=b.read_workbook(self.path)
        self.assertEqual(len(stack),43)
        self.assertEqual(layer_evidence(stack,None),(22,[],'完整连续叠层表'))
        last=next(i for i in stack if i.row_label=='L22')
        self.assertEqual((last.measured,last.source_cell,last.unit),('62','L18','um'))
        self.assertEqual(values['pcb_code'],'GC202609-CP0001-PROJECT')

    def test_formula_without_cache_and_unknown_unit(self):
        workbook(self.path,formula=True,unit='unknown')
        _,stack,_=b.read_workbook(self.path)
        self.assertEqual((stack[0].measured,stack[0].formula,stack[0].diagnostic),('','A1+1','formula_without_cache'))
        self.assertEqual(stack[-1].unit,'')
        self.assertEqual(stack[-1].diagnostic,'unknown_unit')

    def test_summary_is_not_a_sampling_point(self):
        from measurement_data import extract_measurements
        workbook(self.path)
        result=extract_measurements(self.path,'source')
        row=result['hole_copper_tables'][0]['rows'][0]
        self.assertTrue(row['is_summary'])
        self.assertEqual(row['values']['c12']['cell'],'L30')
        self.assertEqual(result['solder_mask_tables'],[])

    def test_numeric_and_alphanumeric_sn_share_parser(self):
        from slice_vision import parse_name
        for text in ('GC202609-CP0033','GC202508-0001'):
            self.assertEqual(b.extract_sn_code(text+'-MODEL'),text)
            self.assertEqual(sn_values(text+'-MODEL'),[text])
            self.assertEqual(normalize_sn(text.lower()),text)
            self.assertEqual(parse_name(text+'-MODEL-LS-L4-A1.jpg')['pcb_key'],text)
        self.assertEqual(sn_values('GC202613-CP001'),[])
        self.assertEqual(b.extract_sn_code('GC202609-CP0033-X GC202609-1234-Y'),'')
        self.assertEqual(sn_values('gc 202609 – cp0033'),['GC202609-CP0033'])

    def test_gaps_and_duplicates_do_not_invent_layer_count(self):
        workbook(self.path)
        _,stack,_=b.read_workbook(self.path)
        broken=[i for i in stack if i.row_label!='L3']
        self.assertIsNone(layer_evidence(broken,None)[0])
        self.assertTrue(layer_evidence(broken,4)[1])
        self.assertTrue(layer_evidence(stack+[stack[0]],4)[1])

    def test_repeated_source_sheets_preserve_layer_count(self):
        from dataclasses import replace
        workbook(self.path)
        _,stack,_=b.read_workbook(self.path)
        repeated=stack+[replace(i,sheet='另一张源表') for i in stack]
        self.assertEqual(layer_evidence(repeated,None)[0:2],(4,[]))
        b.apply_metal_position_and_ounce(repeated)
        self.assertEqual(sum(i.metal_position=='外层' for i in repeated),4)


if __name__=='__main__':unittest.main()
