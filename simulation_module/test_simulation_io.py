import copy
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import patch,Mock
from types import SimpleNamespace
import zipfile
from library_store import LibraryStore
from simulation_bridge import from_report,from_image
from simulation_io import (write_table,read_table,external_layers,LAYER_FIELDS,design_info,
                           write_bundle,read_bundle,load_task,atomic_json)
from simulation_model import confirm
from simulation_service import save_task,saved_tasks,run_worker
from simulation_adapter import capabilities,apply_plan,read_inventory,stage_design,native_error
from test_simulation_model import configured_task


class SimulationIOTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='simulation_',dir=os.environ.get('TEMP'))
        self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)

    def test_region_history_roundtrip_does_not_grant_native_execution(self):
        from simulation_parameters import upgrade_task
        from simulation_model import operation_plan
        task=upgrade_task(configured_task())
        task['inventory'].update(multizone=None,stack_region_review={'answer':'single','legacy':True})
        task['inventory']['future_field']={'value':1}
        atomic_json(self.root/'task.json',task)
        restored=load_task(json.loads((self.root/'task.json').read_text(encoding='utf8')))
        self.assertEqual(restored['inventory'],task['inventory'])
        self.assertEqual(restored['mapping'],task['mapping'])
        with self.assertRaises(ValueError):operation_plan(restored)
        with self.assertRaises(ValueError):confirm(restored,'task')

    def design(self):
        path=self.root/'board.zip'
        with zipfile.ZipFile(path,'w') as z:
            z.writestr('board/matrix/matrix','synthetic');z.writestr('board/steps/pcb/eda/data','synthetic')
        return path

    def task(self):
        task=configured_task();task['design']=design_info(self.design());task['inventory']['design_sha256']=task['design']['sha256']
        confirm(task,'stack');confirm(task,'task');return task

    def test_csv_and_xlsx_roundtrip(self):
        for suffix in ('.csv','.xlsx'):
            path=self.root/('template'+suffix);rows=[dict(name='铜一',category='metal',thickness='0.035',unit='mm',material='cu',notes='测试 & < >')]
            write_table(path,LAYER_FIELDS,rows);self.assertEqual(read_table(path),rows)
            result=external_layers(path);self.assertEqual(result[0]['source']['raw'],rows[0]);self.assertTrue(result[0]['id'])

    def test_duplicate_headers_rejected(self):
        for suffix in ('.csv','.xlsx'):
            path=self.root/('bad'+suffix);write_table(path,('name','name'),[dict(name='x')])
            with self.assertRaises(ValueError):read_table(path)

    def test_empty_template_and_missing_columns(self):
        path=self.root/'empty.xlsx';write_table(path,LAYER_FIELDS);self.assertEqual(external_layers(path),[])
        write_table(path,('name',),[dict(name='bad')])
        with self.assertRaises(ValueError):external_layers(path)

    def test_formula_without_cache_stays_missing(self):
        path=self.root/'formula.xlsx';write_table(path,LAYER_FIELDS,[dict(name='Metal-1',category='metal',thickness='35',unit='um')])
        with zipfile.ZipFile(path) as z:files={n:z.read(n) for n in z.namelist()}
        files['xl/worksheets/sheet1.xml']=files['xl/worksheets/sheet1.xml'].replace(b'<c r="C2" t="inlineStr"><is><t xml:space="preserve">35</t></is></c>',b'<c r="C2"><f>30+5</f></c>')
        with zipfile.ZipFile(path,'w') as z:
            for name,value in files.items():z.writestr(name,value)
        self.assertEqual(external_layers(path)[0]['thickness'],'')

    def test_odb_hash_and_directory(self):
        info=design_info(self.design());folder=self.root/'layout'
        (folder/'matrix').mkdir(parents=True);(folder/'steps'/'pcb').mkdir(parents=True)
        (folder/'matrix'/'matrix').write_text('x');(folder/'steps'/'pcb'/'data').write_text('y')
        before=design_info(folder);(folder/'steps'/'pcb'/'data').write_text('z');self.assertNotEqual(before['sha256'],design_info(folder)['sha256'])
        self.assertEqual(info['format'],'odb++')

    def test_odb_rejects_traversal_and_links(self):
        path=self.design()
        with zipfile.ZipFile(path,'a') as z:z.writestr('../escape','bad')
        with self.assertRaises(ValueError):design_info(path)
        tar=self.root/'bad.tgz'
        with tarfile.open(tar,'w:gz') as z:
            info=tarfile.TarInfo('link');info.type=tarfile.SYMTYPE;info.linkname='../escape';z.addfile(info)
        with self.assertRaises(ValueError):design_info(tar)

    def test_bundle_integrity_and_unknown_fields(self):
        task=self.task();task['future']={'retain':True};path=self.root/'task.zip';write_bundle(path,task)
        self.assertEqual(read_bundle(path),task)
        with zipfile.ZipFile(path) as z:files={n:z.read(n) for n in z.namelist()}
        files['task.json']=b'{}'
        with zipfile.ZipFile(path,'w') as z:
            for n,b in files.items():z.writestr(n,b)
        with self.assertRaises(ValueError):read_bundle(path)

    def test_manifest_cannot_omit_task(self):
        task=self.task();path=self.root/'task.zip';write_bundle(path,task)
        with zipfile.ZipFile(path) as z:files={n:z.read(n) for n in z.namelist()}
        files['manifest.json']=json.dumps(dict(schema_version=1,files={})).encode()
        with zipfile.ZipFile(path,'w') as z:
            for n,b in files.items():z.writestr(n,b)
        with self.assertRaises(ValueError):read_bundle(path)

    def test_changed_design_blocks_export(self):
        task=self.task()
        with zipfile.ZipFile(task['design']['path'],'a') as z:z.writestr('change','new')
        with self.assertRaises(ValueError):write_bundle(self.root/'result.zip',task)
        self.assertFalse((self.root/'result.zip').exists())

    def test_bridge_uses_effective_records_and_detaches_copy(self):
        parent=dict(row_id='p',metal_layer_count=2,stackup_table=[dict(row_label='top',layer_type='metal',measured='35',unit='um',item_id='r')])
        original=copy.deepcopy(parent);rows=from_report(parent);rows[0]['thickness']='99';self.assertEqual(parent,original)
        self.assertEqual(rows[0]['name'],'Metal-1');self.assertEqual(rows[0]['source']['record_id'],'r')
        table=dict(table_id='group',rows=[dict(item_id='one',layer='Metal-1',category='metal',unit='um',values={'measured':{'value':35}},
            source_selection={'candidate_id':'chosen'},observations=['large history'],acquisition_eligible=True)])
        rows=from_image(parent,table);self.assertEqual(rows[0]['thickness'],35)
        self.assertEqual(rows[0]['source']['source_selection'],{'candidate_id':'chosen'});self.assertNotIn('observations',rows[0]['source']['raw'])

    def test_bridge_substitute_and_missing(self):
        table=dict(table_id='g',rows=[dict(layer='SolderMask-Top',values={'measured':{'value':25}},is_substitute=True),
                                    dict(layer='Metal-1',values={'measured':{'value':''}})])
        self.assertEqual([r['status'] for r in from_image(dict(row_id='p'),table)],['substitute','missing'])

    def test_store_preserves_other_state_and_measurements(self):
        store=LibraryStore(self.root/'store',register=False);self.addCleanup(store.close)
        store.set_state('simulation_transfer',{'future':42});store.set_state('view',{'unchanged':True})
        task=configured_task();task['future']=7;save_task(store,task)
        self.assertEqual(saved_tasks(store,'parent'),[task]);self.assertEqual(saved_tasks(store,'other'),[])
        self.assertEqual(store.get_state('view'),{'unchanged':True});self.assertEqual(store.get_state('simulation_transfer')['future'],42)
        self.assertEqual(store.conn.execute('select count(*) from reports').fetchone()[0],0)

    def test_full_and_light_backup_keep_tasks(self):
        store=LibraryStore(self.root/'store',register=False);self.addCleanup(store.close);task=configured_task();save_task(store,task)
        for mode in ('full','light'):
            package=self.root/(mode+'.zip');store.export_bundle(package,mode)
            with store.read_bundle(package) as (incoming,manifest):
                value=incoming.get_state('simulation_transfer')
                self.assertEqual(value['tasks'][task['task_id']],task)

    def test_backend_normalization_does_not_create_empty_edb(self):
        path=self.design();self.root.joinpath('staged').mkdir()
        staged=stage_design(path,self.root/'staged');self.assertEqual(staged.suffix,'.tgz')
        self.assertEqual(design_info(staged)['format'],'odb++')

    def test_native_odb_staging_removes_wrapper_for_every_input_format(self):
        from simulation_odb import ODBSource
        source=self.design()
        folder=self.root/'directory';folder.mkdir()
        with zipfile.ZipFile(source) as archive:
            for name in archive.namelist():
                target=folder/name;target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(archive.read(name))
        packed=self.root/'wrapped.tgz'
        with tarfile.open(packed,'w:gz') as archive:archive.add(folder/'board',arcname='outer/board')
        for i,path in enumerate((source,folder,folder/'board',packed)):
            before=design_info(path)
            staged=stage_design(path,self.root/('normalize'+str(i)))
            header=staged.read_bytes()[:64]
            self.assertEqual(header[3]&8,8)
            self.assertEqual(header[10:].split(b'\0',1)[0],b'input.tar')
            with tarfile.open(staged) as archive:
                self.assertEqual(set(archive.getnames()),{'matrix/matrix','steps/pcb/eda/data'})
            with ODBSource(staged) as result:
                self.assertEqual(result.root,'')
                self.assertEqual(result.text('matrix/matrix'),[(1,'synthetic')])
            self.assertEqual(design_info(path),before)

    def test_native_staging_rejects_ambiguous_design_roots(self):
        path=self.design()
        with zipfile.ZipFile(path,'a') as archive:
            archive.writestr('second/matrix/matrix','other')
            archive.writestr('second/steps/pcb/eda/data','other')
        with self.assertRaisesRegex(ValueError,'一个ODB'):stage_design(path,self.root/'ambiguous')
        self.assertFalse((self.root/'ambiguous/input.tgz').exists())

    def test_edb_input_and_byte_preserving_copy(self):
        for suffix in ('.edb','.aedb'):
            source=self.root/('native'+suffix);source.mkdir();(source/'edb.def').write_bytes(b'synthetic native database')
            info=design_info(source);self.assertEqual(info['format'],'edb')
            staged=stage_design(source,self.root/('stage'+suffix))
            self.assertEqual(staged.suffix,'.aedb');self.assertEqual(design_info(staged)['sha256'],info['sha256'])
            self.assertEqual(design_info(source),info)
            with self.assertRaisesRegex(ValueError,'源设计内'):stage_design(source,source/'bad')
            with self.assertRaisesRegex(ValueError,'不能覆盖'):stage_design(source,staged.parent)
            (source/'edb.def').write_bytes(b'changed');self.assertNotEqual(design_info(source)['sha256'],info['sha256'])

    def test_edb_empty_or_missing_def_rejected(self):
        source=self.root/'empty.edb'
        with self.assertRaisesRegex(ValueError,'非空'):design_info(source)
        source.mkdir()
        with self.assertRaisesRegex(ValueError,'非空'):design_info(source)
        (source/'edb.def').touch()
        with self.assertRaisesRegex(ValueError,'非空'):stage_design(source,self.root/'target')
        self.assertFalse((self.root/'target').exists())

    def test_native_edb_failure_never_opens_original(self):
        source=self.root/'board.edb';source.mkdir();(source/'edb.def').write_bytes(b'synthetic EDB')
        info=design_info(source);factory=Mock(side_effect=RuntimeError("Can't acquire license"))
        with patch('simulation_adapter.capabilities',return_value={'available':True}),patch.dict(sys.modules,pyedb=SimpleNamespace(Edb=factory)):
            with self.assertRaisesRegex(RuntimeError,'acquire license'):
                read_inventory(dict(design=info,version='2025.2'),self.root/'job')
        kwargs=factory.call_args.kwargs
        self.assertNotEqual(Path(kwargs['edbpath']).parent,source);self.assertEqual(Path(kwargs['edbpath']).name,'edb.def')
        self.assertTrue(kwargs['isreadonly']);self.assertFalse(kwargs['grpc'])
        self.assertEqual(design_info(source),info)

    def test_multi_cell_requires_selection_before_inventory(self):
        source=self.root/'board.edb';source.mkdir();(source/'edb.def').write_bytes(b'synthetic EDB')
        edb=Mock();edb.cell_names=['first','second']
        with patch('simulation_adapter.capabilities',return_value={'available':True}),patch.dict(sys.modules,pyedb=SimpleNamespace(Edb=Mock(return_value=edb))):
            result=read_inventory(dict(design=design_info(source),version='2025.2'),self.root/'job')
        self.assertEqual(result['state'],'requires_cell_selection');self.assertNotIn('layers',result)
        edb.close_edb.assert_called_once();self.assertFalse(result['native_settings_applied'])

    def test_native_error_codes_do_not_claim_license_check_or_success(self):
        self.assertEqual(native_error('legacy Provider loading failed\nEVP_DecryptInit')[0],'EDB_OPENSSL_CONFLICT')
        self.assertEqual(native_error("Can't acquire license")[0],'EDB_AUTHORIZATION_UNAVAILABLE')
        self.assertEqual(native_error('Error: Cannot checkout al4odb++ or siwave_level1')[0],'ODB_TRANSLATOR_AUTHORIZATION_UNAVAILABLE')
        self.assertEqual(native_error(ValueError('bad cell')),('EDB_NATIVE_ERROR','bad cell'))

    def test_native_process_exit_without_json_has_meaningful_error(self):
        def failed_process(*args,**kwargs):
            kwargs['stdout'].write('legacy Provider loading failed\nEVP_DecryptInit');kwargs['stdout'].flush()
            return Mock(poll=Mock(return_value=1),returncode=1)
        with patch('simulation_service.subprocess.Popen',side_effect=failed_process):
            with self.assertRaisesRegex(RuntimeError,'EDB_OPENSSL_CONFLICT'):
                run_worker(sys.executable,{'action':'inventory'},workspace=self.root)

    def test_invalid_task_schema(self):
        for data in ({'schema_version':99},dict(configured_task(),layers='bad')):
            with self.assertRaises(ValueError):load_task(data)

    def test_worker_probe_and_error_receipt(self):
        result=run_worker(sys.executable,{'action':'probe','backend':'clarity'},workspace=self.root)
        self.assertEqual(result['result']['status'],'尚未实现');self.assertFalse(result['result']['can_apply'])
        with self.assertRaises(RuntimeError):run_worker(sys.executable,{'action':'unknown'},workspace=self.root)

    def test_worker_monitor_retries_transient_sharing_without_killing_child(self):
        read=Path.read_text;attempts=[]
        sharing=PermissionError('progress being replaced');sharing.winerror=32
        def read_busy(path,*args,**kwargs):
            if path.name=='progress.json' and not attempts:
                attempts.append(1);raise sharing
            return read(path,*args,**kwargs)
        def launch(args,**kwargs):
            job=Path(args[-1]).parent
            atomic_json(job/'progress.json',dict(phase='exporting'))
            atomic_json(job/'response.json',dict(ok=True,result=dict(done=True)))
            return Mock(poll=Mock(side_effect=[None,0,0]),returncode=0)
        with patch('simulation_service.subprocess.Popen',side_effect=launch),patch.object(Path,'read_text',read_busy):
            result=run_worker(sys.executable,dict(action='postprocess_export'),workspace=self.root,progress=lambda v:None)
        self.assertTrue(result['result']['done']);self.assertEqual(attempts,[1])

    def test_longer_progress_contention_does_not_abort_native_work(self):
        read=Path.read_text;attempts=[];messages=[]
        sharing=PermissionError('progress handle busy');sharing.winerror=32
        def busy(path,*args,**kwargs):
            if path.name=='progress.json':
                attempts.append(1)
                if len(attempts)<=10:raise sharing
            return read(path,*args,**kwargs)
        process=Mock(poll=Mock(side_effect=[None,None,0,0]),returncode=0)
        def launch(args,**kwargs):
            job=Path(args[-1]).parent
            atomic_json(job/'progress.json',dict(phase='exporting'))
            atomic_json(job/'response.json',dict(ok=True,result=dict(done=True)))
            return process
        with patch('simulation_service.subprocess.Popen',side_effect=launch),patch.object(Path,'read_text',busy),patch('simulation_service.time.sleep'):
            result=run_worker(sys.executable,dict(action='postprocess_export'),workspace=self.root,progress=messages.append)
        self.assertTrue(result['result']['done']);self.assertGreater(len(attempts),10);process.terminate.assert_not_called()
        self.assertTrue(any('仍在执行' in m.get('phase','') for m in messages))

    def test_worker_cancellation_and_timeout(self):
        cancel=threading.Event();cancel.set()
        with self.assertRaises(InterruptedError):run_worker(sys.executable,{'action':'probe'},cancel=cancel,workspace=self.root)
        with self.assertRaises(TimeoutError):run_worker(sys.executable,{'action':'probe'},timeout=-1,workspace=self.root)

    def test_worker_rejects_source_overlap_before_creating_job(self):
        source=self.root/'source';source.mkdir()
        with self.assertRaisesRegex(ValueError,'源设计内'):
            run_worker(sys.executable,{'action':'source_inventory','design':{'path':str(source)}},workspace=source/'jobs')
        self.assertEqual(list(source.iterdir()),[])

    def test_native_apply_is_explicitly_unavailable(self):
        self.assertFalse(capabilities('clarity')['available'])
        with self.assertRaises(NotImplementedError):apply_plan({})
        request=dict(backend='ansys',design=design_info(self.design()),version='2022.2')
        with patch('simulation_adapter.capabilities',return_value={'available':True}):
            with self.assertRaisesRegex(RuntimeError,'尚未通过'):read_inventory(request,self.root/'job')

    def test_atomic_json_rejects_nonfinite_preserves_previous(self):
        path=self.root/'value.json';atomic_json(path,{'value':1})
        with self.assertRaises(ValueError):atomic_json(path,{'value':float('nan')})
        self.assertEqual(json.loads(path.read_text()),{'value':1})


    def test_atomic_json_retries_windows_reader_sharing_but_preserves_real_errors(self):
        path=self.root/'progress.json';atomic_json(path,{'value':1});replace=Path.replace
        sharing=PermissionError('reader owns handle');sharing.winerror=32
        calls=[]
        def briefly_busy(source,target):
            calls.append(1)
            if len(calls)==1:raise sharing
            return replace(source,target)
        with patch.object(Path,'replace',briefly_busy),patch('simulation_io.time.sleep'):
            atomic_json(path,{'value':2})
        self.assertEqual(len(calls),2);self.assertEqual(json.loads(path.read_text()),{'value':2})
        with patch.object(Path,'replace',side_effect=PermissionError('read only')):
            with self.assertRaises(PermissionError):atomic_json(path,{'value':3})
        self.assertEqual(json.loads(path.read_text()),{'value':2});self.assertFalse(list(self.root.glob('progress.json.*.tmp')))

if __name__=='__main__':unittest.main()
