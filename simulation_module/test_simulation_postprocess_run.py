"""Result identity, partial failures and portable export evidence without a solver."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from simulation_io import atomic_json
from simulation_postprocess import default_config
from simulation_postprocess_documents import assemble
from simulation_postprocess_run import read_run,verify_run,execute,table_rows


def solved_run(root):
    root.mkdir();project=root/'board.siw';project.write_text('saved design','utf8')
    task=dict(project=dict(name='fixture'),setup=dict(name='DC1'),dc_sources=[dict(net='VDD',reference_net='GND')])
    atomic_json(root/'frontend-task.json',task)
    result=project.with_suffix('.siwaveresults')/'0000_DC1';result.mkdir(parents=True)
    prefix=result/'0000_DC1'
    prefix.with_suffix('.lmap').write_text('top_1 "top" METAL 1\nresin_2 "resin" DIELECTRIC 0\nbottom_3 "bottom" METAL 0','utf8')
    prefix.with_suffix('.pwrtree').write_text('B_NODE "source"\n IN_NET "VDD"\n OUT_NET "GND"\nE_NODE','utf8')
    prefix.with_suffix('.dcb').write_bytes(b'results')
    prefix.with_suffix('.refine').write_text('native refinement evidence','utf8')
    atomic_json(root/'receipt.json',dict(state='workflow_completed',project=str(project),warnings=['test only']))
    return read_run(root/'receipt.json')


class PostprocessRunTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=os.environ.get('TEMP'));self.root=Path(self.temp.name)
        self.run=solved_run(self.root/'input')
    def tearDown(self):self.temp.cleanup()

    def test_identity_uses_result_content_not_just_receipt(self):
        verify_run(self.run)
        Path(self.run['prefix']).with_suffix('.dcb').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'变化'):verify_run(self.run)

    def test_real_layers_nodes_and_networks_are_preserved(self):
        self.assertEqual(self.run['context']['layers'],['top','bottom'])
        self.assertEqual(self.run['context']['power_tree_nodes'],[dict(id='source')])
        self.assertEqual(self.run['context']['networks'],['GND','VDD'])

    def test_missing_original_project_never_falls_back(self):
        Path(self.run['project']).unlink()
        with self.assertRaisesRegex(ValueError,'缺失'):read_run(self.run['receipt_path'])

    def test_export_does_not_write_inside_source(self):
        with self.assertRaisesRegex(ValueError,'重叠'):execute(self.run,default_config(),self.root/'input'/'output',self.root,lambda v:None)

    def test_header_only_native_table_is_not_a_data_row(self):
        p=self.root/'empty.dc';p.write_text('Vias\nName\tCurrent / A\t\n\n','utf8')
        self.assertEqual(len(table_rows(p)),1)

    def test_native_environment_failure_does_not_block_local_outputs(self):
        c=default_config();c['items']=['configuration','convergence','power_tree'];c['formats']=['md']
        with patch('simulation_environment.installations',return_value=[]):
            r=execute(self.run,c,self.root/'exports',self.root,lambda v:None)
        states={j['item']:j['state'] for j in r['jobs']}
        self.assertEqual(states,dict(configuration='success',convergence='success',power_tree='failed'))
        out=Path(r['directory']);self.assertTrue((out/'Summary.html').is_file());self.assertTrue((out/'reports/Summary.md').is_file());verify_run(self.run)

    def test_immutable_running_event_is_published_only_once(self):
        from unittest.mock import Mock
        c=default_config();c['items']=['voltage_sources'];c['formats']=[];messages=[]
        exe=self.root/'siwave.exe';exe.touch()
        def launch(args,**kwargs):
            stage=Path(args[-1]).parent
            self.assertTrue(str(stage).isascii())
            self.assertEqual(args[1],str(stage/'simulation.siw'))
            (stage/'events').mkdir()
            atomic_json(stage/'events/item-1-running.json',dict(id='item-1',state='running',phase='native stage'))
            return Mock(poll=Mock(side_effect=[None,None,0,0]),returncode=0)
        with patch('simulation_environment.installations',return_value=[dict(path=str(self.root/'ansysedt.exe'),version='2025.2')]),patch('simulation_postprocess_run.subprocess.Popen',side_effect=launch),patch('simulation_postprocess_run.time.sleep'):
            execute(self.run,c,self.root/'events-export',self.root,messages.append)
        self.assertEqual(sum(m['phase']=='native stage' for m in messages),1)

    def test_native_fields_precede_display_mutating_exports_without_reordering_summary(self):
        from unittest.mock import Mock
        c=default_config();c['items']=['power_tree','report','voltage'];c['formats']=[]
        (self.root/'siwave.exe').touch();requests=[]
        def launch(args,**kwargs):
            requests.append(json.loads((Path(args[-1]).parent/'request.json').read_text('utf8')))
            return Mock(poll=Mock(return_value=0),returncode=0)
        with patch('simulation_environment.installations',return_value=[dict(path=str(self.root/'ansysedt.exe'),version='2025.2')]),patch('simulation_postprocess_run.subprocess.Popen',side_effect=launch):
            result=execute(self.run,c,self.root/'ordered-export',self.root,lambda value:None)
        native=[row['item'] for row in requests[0]['jobs']]
        self.assertEqual(native[-2:],['report','power_tree'])
        self.assertTrue(all(item=='voltage' for item in native[:-2]))
        self.assertEqual([row['item'] for row in result['jobs'][:2]],['power_tree','report'])

    def test_docs_do_not_convert_native_text_to_excel_formulas(self):
        out=self.root/'docs';out.mkdir();(out/'values.csv').write_text('name,value\n=HYPERLINK("bad"),2\nnode,INF','utf8')
        manifest=dict(run_id='id',context=dict(name='fixture',warnings=['test']),config=dict(formats=['xlsx']),jobs=[dict(id='a',label='表',item='vias',state='success',networks=[],layers=[],files=['values.csv'])])
        assemble(out,manifest)
        if manifest['documents'][0]['state']=='failed':
            self.assertTrue((out/'Summary.html').exists());self.assertTrue((out/'values.csv').exists());self.assertIn('openpyxl',manifest['documents'][0]['reason']);return
        from openpyxl import load_workbook
        book=load_workbook(out/'reports/Summary.xlsx');tab=book.worksheets[1]
        self.assertEqual(tab['A3'].data_type,'s');self.assertEqual(tab['B3'].value,2);self.assertEqual(tab['B4'].value,'INF');book.close()

    def test_format_failure_keeps_summary_and_other_format(self):
        out=self.root/'partial';out.mkdir()
        m=dict(run_id='id',context=dict(name='fixture'),config=dict(formats=['docx','md']),jobs=[])
        with patch.dict('sys.modules',{'docx':None}):assemble(out,m)
        self.assertEqual([d['state'] for d in m['documents']],['failed','success'])
        self.assertTrue((out/'Summary.html').is_file());self.assertTrue((out/'reports/Summary.md').is_file())

    def test_legend_only_is_not_a_field_but_uniform_blue_copper_is(self):
        from PIL import Image,ImageDraw
        from simulation_postprocess import visible_native_field
        p=self.root/'field.png';image=Image.new('RGB',(500,200),'white');draw=ImageDraw.Draw(image);draw.rectangle((0,0,50,190),fill='red');image.save(p)
        self.assertFalse(visible_native_field(p))
        draw.rectangle((250,80,400,140),fill='blue');image.save(p)
        self.assertTrue(visible_native_field(p));image.close()

    def test_cloud_preview_preserves_native_image_and_records_run_warning(self):
        from PIL import Image
        from file_io import digest
        out=self.root/'images';out.mkdir();Image.new('RGB',(100,100),'red').save(out/'native.png');before=digest(out/'native.png')
        job=dict(id='a',item='voltage',label='电压',unit='V',networks=['VDD'],layers=['top'],state='success',files=['native.png'])
        m=dict(run_id='id',context=dict(name='fixture',run_id='id',test_only=True,convergence=dict(converged=False)),config=dict(formats=['md']),jobs=[job])
        assemble(out,m);self.assertEqual(digest(out/'native.png'),before);self.assertEqual(len(job['preview_files']),1)
        self.assertTrue((out/job['preview_files'][0]).is_file());self.assertIn('![电压]',(out/'reports/Summary.md').read_text('utf8'))

    def test_summary_groups_networks_and_documents_can_all_be_selected(self):
        out=self.root/'grouped';out.mkdir()
        jobs=[dict(id='one',item='voltage',label='电压分布',unit='mV',networks=['GND'],layers=['top'],state='no_data',files=[]),
              dict(id='two',item='voltage',label='电压分布',unit='mV',networks=['VDD'],layers=['bottom'],state='no_data',files=[])]
        m=dict(run_id='id',context=dict(name='fixture'),config=dict(formats=['md','docx','xlsx']),jobs=jobs)
        assemble(out,m);html=(out/'Summary.html').read_text('utf8')
        self.assertIn('<summary>电压分布</summary>',html);self.assertIn('<summary>GND · 1项</summary>',html);self.assertIn('<summary>VDD · 1项</summary>',html)
        self.assertEqual([d['state'] for d in m['documents']],['success']*3)

    def test_fitted_preview_keeps_complete_field_and_native_legend(self):
        from PIL import Image,ImageDraw
        from simulation_postprocess_documents import annotate_plot
        out=self.root/'fitted';out.mkdir();im=Image.new('RGB',(2000,1000),'white');d=ImageDraw.Draw(im)
        d.rectangle((0,20,90,980),fill='green');d.rectangle((800,400,1400,700),fill='red');d.rectangle((1390,690,1400,700),fill='blue');im.save(out/'raw.png');im.close()
        j=dict(id='fit',item='voltage',label='电压',unit='mV',networks=['GND'],layers=['top'],files=['raw.png'])
        result=annotate_plot(out,j,{})
        with Image.open(out/result[0]) as image:
            self.assertEqual(image.size,(1920,1040));colors={rgb:count for count,rgb in image.getcolors(1920*1040)}
            self.assertGreater(colors.get((255,0,0),0),700000)
            self.assertIn((0,0,255),colors);self.assertIn((0,128,0),colors)

    def test_long_legend_labels_are_not_cut_into_the_field(self):
        from PIL import Image,ImageDraw
        from simulation_postprocess_documents import annotate_plot
        out=self.root/'long-legend';out.mkdir();image=Image.new('RGB',(2000,1000),'white');draw=ImageDraw.Draw(image)
        draw.rectangle((0,20,90,980),fill='green');draw.rectangle((110,20,650,150),fill='black');draw.rectangle((900,400,1400,700),fill='red');image.save(out/'raw.png');image.close()
        j=dict(id='legend',item='voltage',label='电压',unit='mV',networks=['GND'],layers=['top'],files=['raw.png'])
        paths=annotate_plot(out,j,{})
        with Image.open(out/paths[0]) as image:
            field=image.crop((420,120,1920,1040));colors={rgb:count for count,rgb in field.getcolors(1920*1040)};field.close()
            self.assertNotIn((0,0,0),colors)

    def test_cancellation_preserves_completed_metadata(self):
        c=default_config();c['items']=['configuration'];c['formats']=[]
        with patch('simulation_environment.installations',return_value=[]):r=execute(self.run,c,self.root/'cancelled',self.root,lambda v:None,lambda:True)
        self.assertEqual(r['state'],'cancelled');self.assertEqual(r['jobs'][0]['state'],'cancelled');self.assertTrue((Path(r['directory'])/'manifest.json').exists())


class NativeScriptProtocolTests(unittest.TestCase):
    def test_power_tree_can_be_first_without_a_report_loading_forms(self):
        import types
        from simulation_postprocess_script import SCRIPT
        from simulation_postprocess import export_plan
        with tempfile.TemporaryDirectory(dir=os.environ.get('TEMP')) as folder:
            root=Path(folder);references=[]
            class Native:
                def ScrFitAll(self):pass
                def ScrGetNetNameList(self):return ['VDD']
                def ScrActivateDcPowerTreePinAggregation(self,value):pass
                def ScrShowDcPowerTreePowerLossOfNets(self,value):pass
                def ScrExportDcPowerTree(self,analysis,csv,path):Path(path).write_bytes(b'native tree fixture');return 0
                def ScrCloseProject(self):pass
            c=default_config();c['items']=['power_tree'];context=dict(networks=['VDD'],layers=['top'],power_tree_nodes=[dict(id='source')],capabilities=dict(power_tree=dict(requires_node_limits=True,native_thresholds=True)))
            atomic_json(root/'request.json',dict(analysis='DC1',jobs=export_plan(c,context),context=context,units=c['units']))
            clr=types.ModuleType('clr');clr.AddReference=lambda name:references.append(name)
            forms=types.ModuleType('System.Windows.Forms');forms.Application=types.SimpleNamespace(DoEvents=lambda:None)
            with patch.dict('sys.modules',{'clr':clr,'System.Windows.Forms':forms}):
                exec(SCRIPT,dict(REQUEST=str(root/'request.json'),unicode=str,oApp=types.SimpleNamespace(GetActiveProject=lambda:Native())))
            event=json.loads((root/'events/item-1-success.json').read_text('utf8'))
            self.assertEqual(event['state'],'success');self.assertEqual(references,['System.Windows.Forms'])
            self.assertIn('Yes,"source",1,Percentage,5,',(root/'power_tree/thresholds.csv').read_text('utf8'))

    def test_unverified_explicit_scale_cannot_be_reported_executable(self):
        from simulation_postprocess import export_plan
        c=default_config();c['items']=['voltage'];c['scale']=dict(mode='fixed',minimum='0',maximum='1',logarithmic=False)
        jobs=export_plan(c,dict(networks=['VDD'],layers=['top'],capabilities=dict(voltage=dict(state='available'))))
        self.assertEqual(jobs[0]['readiness']['state'],'unverified')

    def test_cloud_grouping_keeps_quantity_and_network_filters(self):
        import xml.etree.ElementTree as ET
        from simulation_postprocess_script import SCRIPT
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory(dir=os.environ.get('TEMP')) as directory:
            root=Path(directory);calls=[];settings=[]
            class Native:
                def ScrFitAll(self):pass
                def ScrGetNetNameList(self):return ['VDD','GND','OTHER']
                def ScrExportDcSimReportOptions(self,devices,path):
                    self.xml=ET.parse(path);calls.append(self.xml);return 0
                def ScrExportDcSimReportUnits(self,*units):self.units=units;settings.append(('units',units));return 0
                def ScrExportDcSimReportColorBarProperties(self,*values):settings.append(('precision',values));return 0
                def ScrExportDcSimReportScaling(self,layer,quantity,minimum,maximum,logarithmic):
                    if quantity not in ('Voltage','CurrentDensity','PowerDensity','ViaCurrent'):return 2
                    self.units=('A/m^2','V','W/m^3')
                    self.assert_scale=(minimum,maximum,logarithmic)
                    return 0
                def ScrExportDcSimReport(self,analysis,theme,path):
                    if Path(path).stem=='prepare':self.units=('A/m^2','V','W/m^3')
                    else:assert self.units==('A/mm^2','mV','W/mm^3'),'activation reset requested units'
                    folder=Path(path).with_name(Path(path).stem+'_files');folder.mkdir()
                    prefixes=dict(voltage='VLT',current='CUR',power='PWR')
                    for layer in self.xml.findall('./layers/layer'):
                        for field in layer.findall('./layer_filters/*'):
                            if field.text=='1':(folder/(prefixes[field.tag]+'_'+layer.findtext('layer_name')+'.png')).write_bytes(b'fixture')
                    return 0
                def ScrCloseProject(self):pass
            c=default_config();c['items']=['voltage','current_density','power_density']
            context=dict(networks=['VDD','GND'],layers=['top','bottom'],capabilities={})
            from simulation_postprocess import export_plan
            jobs=export_plan(c,context)
            atomic_json(root/'request.json',dict(analysis='DC1',jobs=jobs,context=context,units=c['units']))
            scope=dict(REQUEST=str(root/'request.json'),unicode=str,oApp=SimpleNamespace(GetActiveProject=lambda:Native()),wait_report=lambda path:None)
            exec(SCRIPT,scope)
            events=[json.loads(p.read_text('utf8')) for p in (root/'events').glob('*.json')]
            self.assertEqual(len(calls),2);self.assertEqual(sum(v['state']=='success' for v in events),12)
            self.assertIn(('units',('A/mm^2','mV','W/mm^3')),settings)
            self.assertIn(('precision',(14,3,False,False)),settings)
            for xml,selected in zip(calls,['VDD','GND']):
                self.assertEqual([n.findtext('net_name') for n in xml.findall('./nets/net') if n.findtext('visible')=='1'],[selected])
                self.assertEqual(xml.findtext('./layers/layer/layer_filters/voltage'),'1')
                self.assertEqual(xml.findtext('./layers/layer/layer_filters/current'),'1')
                self.assertEqual(xml.findtext('./layers/layer/layer_filters/power'),'1')
