import copy
import json
import tempfile
import threading
from pathlib import Path
import unittest
from unittest.mock import patch, Mock

from simulation_native import convergence, prepare, read_cache, plating_settings, source_results
from simulation_model import fingerprint
from simulation_io import load_task
from simulation_server import ReviewServer


class NativeWorkflowTests(unittest.TestCase):
    def test_direct_execution_receives_the_same_defaults_as_worker(self):
        from simulation_native import execute
        task,_=self.fixture();task['execution'].pop('current_parallel_ohm');before=copy.deepcopy(task)
        with patch('simulation_native.prepare',side_effect=ValueError('stop before native')) as prepare:
            with self.assertRaisesRegex(ValueError,'stop before native'):execute(task,'cache','workspace',lambda value:None)
        self.assertEqual(prepare.call_args.args[0]['execution']['current_parallel_ohm'],'50000000')
        self.assertEqual(task,before)

    def test_old_generic_cache_is_reconverted_without_overwriting_it(self):
        import simulation_worker
        from simulation_odb import SOURCE_BINDING_VERSION
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);cache=root/'cache.json';original=json.dumps(dict(generic_conversion=True,design_sha256='a'))
            cache.write_text(original,'utf8')
            with self.assertRaisesRegex(ValueError,'旧引脚关联'):read_cache(cache,'a')
            request=root/'request.json';response=root/'response.json'
            task,_=self.fixture()
            request.write_text(json.dumps(dict(action='dcir_preview',cache=str(cache),task=task)),'utf8')
            with patch('sys.argv',['worker',str(request),str(response)]),patch('simulation_native.design_info',return_value=dict(path='E:/fixture.zip',format='odb++',sha256='abc')),patch('simulation_conversion.convert',return_value=dict(cache='new-cache')) as convert,patch('simulation_native.prepare',return_value={}) as prepare:
                self.assertEqual(simulation_worker.main(),0)
                convert.assert_called_once();prepare.assert_called_once_with(json.loads(request.read_text('utf8'))['task'],'new-cache')
            self.assertEqual(cache.read_text('utf8'),original)
            self.assertEqual(json.loads(response.read_text('utf8'))['result']['conversion_cache'],'new-cache')
            import hashlib
            project=root/'valid.siw';project.write_bytes(b'project')
            cache.write_text(json.dumps(dict(generic_conversion=True,source_binding_version=SOURCE_BINDING_VERSION,design_sha256='a',project=project.name,project_sha256=hashlib.sha256(b'project').hexdigest())),'utf8')
            self.assertEqual(read_cache(cache,'a')[1],project)

    def test_model_default_and_early_preflight_preserve_user_values(self):
        from simulation_native import preflight
        import simulation_worker
        task,_=self.fixture();load=copy.deepcopy(task['dc_sources'][0])
        load.update(id='i',name='I1',kind='current',value='.1',unit='A',ground_terminal='none',distribution='total',current_direction='draw')
        task['dc_sources'].append(load);task['execution'].pop('current_parallel_ohm')
        original=copy.deepcopy(task)
        with patch('simulation_native.design_info',return_value=dict(path='E:/fixture.zip',format='odb++',sha256='abc')):
            checked,_=preflight(task)
            self.assertEqual(checked['execution']['current_parallel_ohm'],'50000000')
            self.assertIn('默认',checked['parameter_sources']['execution.current_parallel_ohm'])
            self.assertEqual(task,original)
            task['execution']['current_parallel_ohm']='12345678'
            self.assertEqual(preflight(task)[0]['execution']['current_parallel_ohm'],'12345678')
            for value in ('',None,'NaN','inf','0','-1',True):
                task['execution']['current_parallel_ohm']=value
                with self.subTest(value=value),self.assertRaisesRegex(ValueError,'第五步.*并联电阻'):preflight(task)
            with tempfile.TemporaryDirectory() as folder:
                root=Path(folder);request=root/'request.json';response=root/'response.json'
                task['execution']['current_parallel_ohm']=''
                request.write_text(json.dumps(dict(action='dcir_preview',task=task)),'utf8')
                with patch('sys.argv',['worker',str(request),str(response)]),patch('simulation_conversion.convert') as convert:
                    self.assertEqual(simulation_worker.main(),1);convert.assert_not_called()
                error=json.loads(response.read_text('utf8'));self.assertIn('并联电阻',error['error'])
                self.assertEqual(error['phase'],'检查执行参数；尚未启动SIwave')
            task['dc_sources'].pop();task['execution']['current_parallel_ohm']=''
            self.assertEqual(preflight(task)[0]['execution']['current_parallel_ohm'],'')

    def test_preflight_reports_independent_configuration_errors_together(self):
        from simulation_native import preflight
        task,_=self.fixture();task['setup'].update(name='1',min_passes='3.0',max_passes='2.0')
        task['execution'].update(via_plating_um='1e4',outputs='project_copy,current_density')
        before=copy.deepcopy(task)
        with patch('simulation_native.design_info',return_value=dict(path='E:/fixture.zip',format='odb++',sha256='abc')):
            with self.assertRaises(ValueError) as caught:preflight(task)
            for text in ('尚未调用SIwave','孔壁镀层','分析配置名称','最大迭代','第七步'):
                self.assertIn(text,str(caught.exception))
        self.assertEqual(task,before)

    def test_material_readback_blocks_parameter_drift_and_wrong_layer_before_solve(self):
        from simulation_native import verify_material_plan
        request={'materials':[dict(kind='conductor',name='new',values=[58e6,.999991],layer='top')]}
        before={('CONDUCTOR','original'):('1','1')}
        actual=dict(before);actual[('CONDUCTOR','new')]=('58000000','.999991')
        verify_material_plan(request,actual,before,{'top':'new'})
        with self.assertRaisesRegex(ValueError,'归属'):verify_material_plan(request,actual,before,{'top':'original'})
        actual[('CONDUCTOR','new')]=('58000000','1')
        with self.assertRaisesRegex(ValueError,'参数'):verify_material_plan(request,actual,before,{'top':'new'})

    def test_constant_material_plan_is_stable_and_rejects_incomplete_models(self):
        from simulation_native import layer_material_plan
        task=dict(task_id='task',layers=[dict(id='a',name='top',category='metal',material='cu')],materials={'cu':dict(category='metal',conductivity_s_m=5.8e7,relative_permeability=.999991)})
        before=copy.deepcopy(task);plan=layer_material_plan(task)
        self.assertEqual(plan[0]['values'],[5.8e7,.999991]);self.assertEqual(task,before)
        self.assertEqual(plan,layer_material_plan(task))
        task['materials']['cu']['conductivity_s_m']=float('nan')
        with self.assertRaisesRegex(ValueError,'参数无效'):layer_material_plan(task)
        task['materials']['cu']['model']='debye'
        with self.assertRaisesRegex(ValueError,'模型不可'):layer_material_plan(task)

    def test_publish_native_run_preserves_resources_and_never_overwrites(self):
        from simulation_native import publish_run
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);stage=root/'native';stage.mkdir()
            (stage/'simulation.siw').write_text('saved project')
            (stage/'simulation.siwaveresults').mkdir()
            (stage/'simulation.siwaveresults'/'solution.txt').write_text('real result')
            target=root/'中文 输出'/'run'
            receipt=dict(project=str(stage/'simulation.siw'),output_directory=str(stage),workflow_passed=True)
            published=publish_run(stage,target,receipt)
            self.assertEqual(published['project'],str(target/'simulation.siw'))
            self.assertEqual(published['output_directory'],str(target))
            self.assertEqual((target/'simulation.siwaveresults'/'solution.txt').read_text(),'real result')
            self.assertEqual(json.loads((target/'receipt.json').read_text('utf8')),published)
            self.assertEqual(receipt['output_directory'],str(stage))
            with self.assertRaises(FileExistsError):publish_run(stage,target,receipt)

    def fixture(self):
        task=dict(schema_version=2,task_id='fixture',task_type='dcir',project=dict(version='2025.2',engine='siwave_dcir',output_name='workflow'),
            design=dict(path='E:/fixture.zip',sha256='abc'),layers=[dict(id='a',name='top',category='metal',thickness='35',unit='um',status='valid')],
            materials={},inventory={},mapping={'a':'odb:1'},dc_sources=[dict(id='v',name='V1',kind='voltage',value='1',unit='V',net='VDD',component='U1',pins=['T:1'],reference_net='GND',reference_pins=['T:2'],ground_terminal='negative')],
            si_ports=[],setup=dict(name='set1',precision='balanced',adaptive='on',energy_error='.2',min_passes='2',max_passes='3'),
            execution=dict(directory='E:/output',acceptance='workflow_test',capacitor_policy='test_100nf',material_policy='preserve',reference_binding='explicit',via_plating_um='25',current_parallel_ohm='50000000',timeout_s='3600',existing='new_run',cancel='safe_boundary',outputs='project_copy,configuration_report,dcir_report,voltage_drop'),parameter_modes={})
        cache=dict(layers=[dict(source_id='odb:1',native_name='top',category='metal')])
        return load_task(task), cache

    def test_execution_checks_never_mutate_task(self):
        task, cache=self.fixture();before=copy.deepcopy(task)
        with patch('simulation_native.design_info',return_value=dict(path=task['design']['path'],format='odb++',sha256='abc')),patch('simulation_native.read_cache',return_value=(cache,Path('E:/cache.siw'))):
            self.assertEqual(prepare(task,'cache.json')['task_sha256'],fingerprint(task))
            for mode in ('foreground','background'):
                variant=copy.deepcopy(task);variant['execution']['native_display']=mode
                self.assertEqual(prepare(variant,'cache.json')['task_sha256'],fingerprint(variant))
            changes=[('execution','via_plating_um','nan'),('execution','via_plating_um','0'),('execution','capacitor_policy','stop'),('execution','material_policy','templates'),('execution','memory_gb','8'),('execution','native_display','invalid'),('setup','max_passes','1'),('setup','adaptive','off'),('project','version','2024.2')]
            for section,key,value in changes:
                altered=copy.deepcopy(task);altered[section][key]=value
                with self.subTest(key=key,value=value),self.assertRaises(ValueError):prepare(altered,'cache.json')
            altered=copy.deepcopy(task);altered['layers'][0]['material']='template'
            with self.assertRaises(ValueError):prepare(altered,'cache.json')
        self.assertEqual(task,before)

    def test_native_units_and_plating_block_boundary(self):
        text='UNITS 0.001\nB_VIA_PLATING_INFO\n  1 .9 0\nE_VIA_PLATING_INFO\nB_OTHER\n  2 17 0\nE_OTHER\n'
        result=plating_settings(text,25)
        self.assertIn('  1 0.025 1',result);self.assertIn('  2 17 0',result)
        self.assertEqual(plating_settings(result,25),result)
        with self.assertRaises(ValueError):plating_settings(text.replace('0.001','0.0254'),25)

    def test_native_cancel_waits_for_safe_boundary_without_killing(self):
        import simulation_service
        with tempfile.TemporaryDirectory() as folder:
            child=Mock();child.returncode=0;child.poll.side_effect=[None,0,0]
            cancelled=threading.Event();cancelled.set()
            with patch('simulation_service.subprocess.Popen',return_value=child), patch('simulation_service.time.sleep'), patch('simulation_service.subprocess.run') as kill:
                with self.assertRaises(InterruptedError):simulation_service.run_worker(__import__('sys').executable,dict(action='dcir_run'),cancel=cancelled,workspace=folder)
                self.assertEqual(len(list(Path(folder).rglob('cancel.requested'))),1)
                kill.assert_not_called();child.terminate.assert_not_called()

    def test_native_connect_timeout_is_bounded_before_writes(self):
        import simulation_service
        with tempfile.TemporaryDirectory() as folder:
            child=Mock();child.poll.return_value=None;child.pid=12345
            with patch('simulation_service.subprocess.Popen',return_value=child),patch('simulation_service.time.monotonic',side_effect=[0,61]),patch('simulation_service.subprocess.run') as stop:
                with self.assertRaisesRegex(TimeoutError,'60秒'):simulation_service.run_worker(__import__('sys').executable,dict(action='dcir_run'),workspace=folder)
                stop.assert_called_once();self.assertIn('12345',stop.call_args.args[0])

    def test_official_script_writes_solves_exports_and_reopens(self):
        import types, os
        from simulation_siwave_script import render
        for solver_code in (0,-1):
            with self.subTest(solver_code=solver_code),tempfile.TemporaryDirectory() as folder:
                root=Path(folder)/'中文配置';root.mkdir();doc=Mock();app=Mock()
                doc.GetFilePath.return_value=str(root/'project.siw');doc.ScrGetLayoutLengthUnit.return_value='mm'
                doc.ScrGetNetNameList.return_value=['P','unrelated']
                def get_pins(net,part,ref,pins,parts,refs):
                    pins.append('1');parts.append('PART');refs.append('U1');return 1
                doc.ScrGetPinsOnNet.side_effect=get_pins;doc.ScrGetLayerThickness.return_value=.025
                doc.ScrExportComponentFile.return_value=True;doc.ScrExportSettingsFile.return_value=True
                doc.ScrSetLayerThickness.return_value=True;doc.ScrImportSettingsFile.return_value=True
                doc.ScrPlaceCircuitElement.return_value=True;doc.ScrSetIdealGroundNodeInDcSimulation.return_value=True
                class NativeCode:
                    def __int__(self):return solver_code
                doc.ScrRunDcSimulation.return_value=NativeCode();doc.ScrExportElementData.return_value=0
                def report(*args):
                    output=Path(args[-1]);output.parent.mkdir(parents=True,exist_ok=True);output.write_text('<html><body>DCIR valid native report contents</body></html>');return 0
                doc.ScrExportDcSimReport.side_effect=report
                def read_loops(setup,names,values):
                    names.append('V1');values.append('1');return 0
                doc.ScrReadDCLoopResInfo.side_effect=read_loops
                app.GetActiveProject.return_value=doc;app.GetVersion.return_value='2025.2.0'
                request=dict(project=str(root/'project.siw'),display='foreground' if solver_code==0 else 'background',nets=['P'],layers=[dict(name='top',um=25)],owned_sources=[],setup=dict(name='set1',min_passes='2',max_passes='3',energy_error='.2'))
                for name,data in [('native-request.json',request),('native-plan.json',dict(placements=[dict(groups=[],args=['V1'])],capacitor_parts=['CPart'],via_padstacks=['VIA'],surface_padstacks=['PAD'],via_plating_um=25,ground_name='V1')),('native-continue.json',{})]:
                    (root/name).write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
                system=types.ModuleType('System');io=types.ModuleType('System.IO')
                io.File=types.SimpleNamespace(Exists=lambda p:Path(p).exists(),Replace=lambda a,b,c:os.replace(a,b),Move=os.replace)
                forms=types.ModuleType('System.Windows.Forms');forms.Application=types.SimpleNamespace(DoEvents=lambda:None)
                clr=types.ModuleType('clr');clr.AddReference=lambda name:None
                with patch.dict('sys.modules',{'System':system,'System.IO':io,'System.Windows.Forms':forms,'clr':clr}):
                    exec(compile(render(root/'native-request.json'),'native.py','exec'),dict(oDoc=doc,oApp=app,unicode=str))
                result=json.loads((root/'native-state.json').read_text())
                doc.ScrSetLayerThickness.assert_called_once_with('top',.025,False)
                doc.ScrImportComponentFile.assert_not_called()
                doc.ScrImportSettingsFile.assert_not_called()
                doc.ScrSetRLCValues.assert_called_once_with('CPart','0ohm','0H','100nF')
                doc.ScrSetPadstackViaPlatingAbsolute.assert_called_once_with('VIA','25um')
                doc.ScrSetPadstackViaPlatingRatio.assert_called_once_with('PAD',1.)
                doc.ScrSetPowerGroundNets.assert_called_once_with(request['nets'],False)
                self.assertEqual(doc.ScrSelectNet.call_args_list,[unittest.mock.call('P',1),unittest.mock.call('unrelated',0)])
                doc.ScrRunDcSimulation.assert_called_once_with(1)
                self.assertEqual(result['stage'],'completed' if solver_code==0 else 'failed')
                if solver_code==0:
                    app.RestoreWindow.assert_called_once_with()
                    self.assertEqual(doc.ScrCloseProject.call_count,2);app.OpenProject.assert_called_once_with(request['project'])
                    self.assertEqual(result['loop_names'],['V1'])
                    doc.ScrExportDcSimReport.assert_called_once_with('set1','white',str(root/'DCIR_report.htm'))
                else:
                    self.assertIn('returned -1',result['error']);app.OpenProject.assert_not_called();app.RestoreWindow.assert_not_called()

    def test_convergence_is_not_process_exit_code(self):
        result=convergence(' 1: +.12 +.07 +100\n 3: +.146 +.0007 +4.177546\n')
        self.assertEqual(result['passes'],3);self.assertGreater(result['final_error_percent'],.2)
        with self.assertRaises(ValueError):convergence('solver returned 0')

    def test_busy_native_monitor_does_not_fail_or_skip_events(self):
        from simulation_native import poll_native
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'native-events.jsonl').write_text('{"stage":"solve"}\n');(root/'native-state.json').write_text('{"stage":"solve"}')
            with patch.object(Path,'open',side_effect=PermissionError('busy')):
                self.assertEqual(poll_native(root,0),([],0,None))
            events,offset,state=poll_native(root,0);self.assertEqual(events,[dict(stage='solve')]);self.assertEqual(state['stage'],'solve')
            self.assertEqual(poll_native(root,offset)[0],[])

    def test_plating_never_turns_surface_pads_into_hollow_vias(self):
        from simulation_native import through_padstacks,plating_settings
        ids=through_padstacks('V 1 2 20 7 0 0 0\nV 1 20 20 13 0 0 0\n')
        self.assertEqual(ids,{7})
        text='UNITS 0.001\nB_VIA_PLATING_INFO 2\n 7 0 0\n 13 0 0\nE_VIA_PLATING_INFO\n'
        value=plating_settings(text,25,ids);self.assertIn('7 0.025 1',value);self.assertIn('13 0 0',value)
        value=plating_settings(text,25,ids,{13});self.assertIn('13 1 0',value);self.assertIn('7 0.025 1',value)
        self.assertEqual(plating_settings('UNITS 0.001\n',25,set()),'UNITS 0.001\n')

    def test_exported_voltage_current_must_be_finite_and_complete(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'sources.csv'
            for value in ('1.3','INF','NaN'):
                path.write_text('Current Sources\nSource Name\tVoltage / V\t\nI1\t'+value+'\t\n')
                if value=='1.3':self.assertEqual(len(source_results(path,['I1'])),1)
                else:
                    with self.assertRaises(ValueError):source_results(path,['I1'])
            with self.assertRaises(ValueError):source_results(path,['other'])

    def test_cache_rejects_different_design_and_modified_project(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);project=root/'native.siw';project.write_text('fixture');manifest=root/'cache.json'
            manifest.write_text(json.dumps(dict(design_sha256='a',project='native.siw',project_sha256='wrong')))
            with self.assertRaisesRegex(ValueError,'不一致'):read_cache(manifest,'b')
            with self.assertRaisesRegex(ValueError,'校验失败'):read_cache(manifest,'a')

    def test_server_requires_matching_completed_preview(self):
        task,_=self.fixture()
        with tempfile.TemporaryDirectory() as d:
            server=ReviewServer(d,materials={},native_cache='E:/fixture.json')
            try:
                with self.assertRaises(KeyError):server.submit(dict(action='dcir_run',request_id='r1',task=task,preview_job='absent'))
                server.jobs['preview']=dict(id='preview',action='dcir_preview',state='completed',cancel=threading.Event(),result=dict(task_sha256=fingerprint(task)))
                changed=copy.deepcopy(task);changed['execution']['via_plating_um']='30'
                with self.assertRaisesRegex(ValueError,'配置已变化'):server.submit(dict(action='dcir_run',request_id='r2',task=changed,preview_job='preview'))
                with patch.object(server,'_run') as run:
                    self.assertEqual(server.submit(dict(action='dcir_run',request_id='r3',task=task,preview_job='preview')),'r3')
                    server.thread.join(timeout=2);run.assert_called_once()
            finally:server.close()


if __name__=='__main__':unittest.main()
