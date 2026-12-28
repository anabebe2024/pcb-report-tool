import copy
from pathlib import Path
import tempfile
import unittest
from PIL import Image, ImageDraw
from simulation_postprocess import default_config,validate_config,export_plan,validate_html,validate_image,NATIVE_REPORT_WAIT


class PostprocessTests(unittest.TestCase):
    def test_defaults_and_expansion_do_not_mutate_context(self):
        config=default_config();context=dict(networks=['VDD','GND'],layers=['L1','L2'])
        before=copy.deepcopy((config,context));jobs=export_plan(config,context)
        self.assertEqual(len(jobs),19);self.assertEqual(config['trigger'],'manual')
        self.assertEqual((config,context),before)
        config['net_layout']='combined';self.assertEqual(len(export_plan(config,context)),13)

    def test_shared_matrix_expands_only_selected_pairs(self):
        config=default_config();config.update(items=['voltage','power_density','power_tree'],matrix_mode='explicit',matrix={'L2':['voltage'],'L1':['power_density']})
        jobs=export_plan(config,dict(networks=['VDD','GND'],layers=['L1','L2'],run_id='run-A'))
        self.assertEqual([(j['item'],j['layers']) for j in jobs],[('power_tree',[]),('voltage',['L2']),('voltage',['L2']),('power_density',['L1']),('power_density',['L1'])])
        self.assertTrue(all(j['run_id']=='run-A' for j in jobs))
        config['matrix']['OLD']=['voltage']
        with self.assertRaisesRegex(ValueError,'未匹配'):export_plan(config,dict(networks=['VDD'],layers=['L1','L2']))

    def test_via_current_is_not_duplicated_across_copper_layers(self):
        config=default_config();config['items']=['via_current','probe_plot']
        jobs=export_plan(config,dict(networks=['VDD','GND'],layers=['L1','L2']))
        self.assertEqual(len(jobs),3)
        self.assertEqual([j['layers'] for j in jobs],[['@vias'],['@vias'],[]])

    def test_item_capabilities_and_settings_remain_independent(self):
        config=default_config();config['items']=['report','power_tree'];config['power_tree']['nodes']=[dict(id='actual-node',minimum='1.2',unit='V')]
        jobs=export_plan(config,dict(networks=[],layers=[],capabilities={'power_tree':dict(state='needs_input',reason='需要原生阈值CSV')}))
        self.assertEqual(jobs[0]['readiness']['state'],'needs_input')
        self.assertEqual(jobs[1]['readiness']['state'],'unverified')
        self.assertEqual(jobs[0]['settings']['nodes'][0]['minimum'],'1.2')
        jobs[0]['settings']['nodes'][0]['minimum']='0'
        self.assertEqual(config['power_tree']['nodes'][0]['minimum'],'1.2')

    def test_legacy_migration_preserves_selection_and_unknown_fields(self):
        legacy=default_config();legacy['schema_version']=1;legacy['items']=['voltage','diagnostics'];legacy['future']={'a':1}
        for key in ('matrix_mode','matrix','power_tree','queries'):legacy.pop(key)
        migrated=validate_config(legacy)
        self.assertEqual(migrated['schema_version'],2)
        self.assertEqual(migrated['items'],legacy['items'])
        self.assertEqual(migrated['future'],{'a':1})
        self.assertEqual(migrated['migration']['from'],1)
        legacy['layers']=dict(mode='selected',selected=['L2'])
        migrated=validate_config(legacy)
        self.assertEqual(migrated['matrix'],{'L2':['voltage']})
        jobs=export_plan(migrated,dict(networks=['GND'],layers=['L1','L2']))
        self.assertEqual([j['layers'] for j in jobs if j['item']=='voltage'],[['L2']])

    def test_invalid_matrix_and_nonfinite_tree_limits_rejected(self):
        config=default_config()
        for change in [dict(matrix_mode='guess'),dict(matrix={'L1':['voltage','voltage']}),dict(matrix={'L1':['unknown']}),dict(layers=dict(mode='all_results',selected=[])),dict(power_tree=dict(aggregate_pins=True,net_power=True,nodes=[dict(id='a',maximum='nan')]))]:
            with self.subTest(change=change),self.assertRaises(ValueError):validate_config(dict(config,**change))

    def test_tree_presets_do_not_bind_other_project_nodes(self):
        config=default_config();config['power_tree']['nodes']=[dict(id='OLD',current_limit='',voltage_mode='none',voltage_limit='')]
        with self.assertRaisesRegex(ValueError,'未匹配'):export_plan(config,dict(networks=[],layers=[],power_tree_nodes=[dict(id='NEW')]))
        config['power_tree']['nodes']*=2
        with self.assertRaisesRegex(ValueError,'重复'):validate_config(config)

    def test_native_units_are_preserved_per_quantity(self):
        config=default_config();config['units']['voltage']='mV'
        jobs=export_plan(config,dict(networks=['GND'],layers=['L1']))
        self.assertEqual(next(j for j in jobs if j['item']=='voltage')['unit'],'mV')
        self.assertEqual(next(j for j in jobs if j['item']=='power_density')['unit'],'W/mm^3')
        config['units']['voltage']='guess'
        with self.assertRaisesRegex(ValueError,'单位'):validate_config(config)

    def test_missing_tree_limits_use_disclosed_defaults_without_changing_input(self):
        config=default_config();config['items']=['power_tree','report']
        context=dict(networks=[],layers=[],power_tree_nodes=[dict(id='real')],capabilities={'power_tree':dict(state='needs_input',requires_node_limits=True,native_thresholds=True),'report':dict(state='available',reason='verified')})
        jobs=export_plan(config,context)
        self.assertEqual(jobs[0]['readiness']['state'],'available')
        self.assertEqual(jobs[0]['settings']['nodes'][0]['current_limit'],'1')
        self.assertEqual(jobs[0]['settings']['nodes'][0]['voltage_limit'],'5')
        self.assertEqual(len(jobs[0]['settings']['defaulted_fields']),2)
        self.assertEqual(jobs[1]['readiness']['state'],'available')
        self.assertEqual(config['power_tree']['nodes'],[])
        config['power_tree']['nodes']=[dict(id='real',current_limit=0,voltage_mode='percentage',voltage_limit=0)]
        plan=export_plan(config,context)[0]
        self.assertEqual(plan['readiness']['state'],'available')
        self.assertEqual(plan['settings']['nodes'][0]['current_limit'],0)
        self.assertEqual(plan['settings']['defaulted_fields'],[])

    def test_cross_project_bindings_cannot_expand_to_all(self):
        config=default_config();config['networks']=dict(mode='selected',selected=['OLD'])
        with self.assertRaisesRegex(ValueError,'未匹配'):export_plan(config,dict(networks=['NEW'],layers=['L1']))

    def test_invalid_config_and_unknown_metadata(self):
        config=default_config();config['future_note']={'keep':True}
        self.assertTrue(validate_config(config)['future_note']['keep'])
        for change in [dict(items=['unknown']),dict(trigger='execute_script'),dict(networks=dict(mode='selected',selected=['GND','GND'])),dict(scale=[]),dict(scales=[]),dict(scale=dict(mode='fixed',minimum='nan',maximum='2',logarithmic=False)),dict(scale=dict(mode='fixed',minimum='0',maximum='2',logarithmic=True))]:
            with self.subTest(change=change),self.assertRaises(ValueError):validate_config(dict(config,**change))

    def test_physical_quantities_keep_independent_scales(self):
        config=default_config();config['scales']={'voltage':dict(mode='fixed',minimum=0,maximum=1.3,logarithmic=False)}
        jobs=export_plan(config,dict(networks=['VDD'],layers=['L1']))
        self.assertEqual(next(r for r in jobs if r['item']=='voltage')['scale']['maximum'],1.3)
        self.assertEqual(next(r for r in jobs if r['item']=='current_density')['scale']['mode'],'auto')

    def test_zero_byte_html_and_missing_images_fail(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'report.html';p.touch()
            with self.assertRaisesRegex(ValueError,'0字节'):validate_html(p)
            p.write_text('<html><body>DCIR simulation result source data and voltage report<img src="missing.png"></body></html>')
            with self.assertRaises(FileNotFoundError):validate_html(p)

    def test_valid_uniform_field_with_legend_is_not_blank(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);image=Image.new('RGB',(320,240),'white');draw=ImageDraw.Draw(image)
            draw.rectangle((20,20,220,220),fill='blue');draw.text((240,30),'1.3V',fill='black');image.save(root/'field.png')
            self.assertEqual(validate_image(root/'field.png')['width'],320)
            p=root/'report.html';p.write_text('<html><body>DCIR simulation result source data and voltage report<img src="field.png"></body></html>')
            self.assertEqual(validate_html(p)['images'],1)
            Image.new('RGB',(320,240),'white').save(root/'blank.png')
            with self.assertRaisesRegex(ValueError,'空白'):validate_image(root/'blank.png')

    def test_native_render_wait_handles_delayed_output_and_cancellation(self):
        import io,os,time,types
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'report.html';p.touch();events=[]
            def pump():
                events.append('event')
                if len(events)==2:p.write_text('<html><body>Rendered native DCIR report</body></html>')
            forms=types.ModuleType('System.Windows.Forms');forms.Application=types.SimpleNamespace(DoEvents=pump)
            clr=types.ModuleType('clr');clr.AddReference=lambda name:None
            scope=dict(io=io,os=os,time=time,boundary=lambda:None)
            exec(NATIVE_REPORT_WAIT,scope)
            with patch.dict('sys.modules',{'clr':clr,'System.Windows.Forms':forms}):
                scope['wait_report'](str(p),3)
                self.assertGreater(len(events),2);validate_html(p)
                def cancelled():raise InterruptedError('cancelled')
                scope['boundary']=cancelled
                with self.assertRaises(InterruptedError):scope['wait_report'](str(p),3)


if __name__=='__main__':unittest.main()
