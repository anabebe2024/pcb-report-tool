"""Real loopback HTTP/process tests, no browser rendering or native solver."""
import http.client
import base64
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from simulation_frontend import sample_task
from simulation_server import ReviewServer
from simulation_io import read_table
from test_simulation_odb import odb_zip


class ReviewServerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=os.environ.get('TEMP'));self.root=Path(self.temp.name)
        self.server=ReviewServer(self.root/'service',materials={})
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.02},daemon=True);self.thread.start()

    def tearDown(self):
        self.server.shutdown();self.server.close();self.thread.join(timeout=5);self.temp.cleanup()

    def http(self,path,method='GET',value=None,headers=None,auth=True):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        hdr={'X-Simulation-Token':self.server.token} if auth else {}
        if value is not None:hdr['Content-Type']='application/json'
        hdr.update(headers or {})
        connection.request(method,path,body=json.dumps(value) if value is not None else None,headers=hdr)
        response=connection.getresponse();raw=response.read();status=response.status;content=response.getheader('Content-Type');connection.close()
        return status,raw.decode('utf8') if content.startswith('text/html') else json.loads(raw)

    def test_diagnostic_export_requires_auth_and_uses_registered_job_only(self):
        import zipfile
        jobdir=self.root/'worker';jobdir.mkdir();(jobdir/'response.json').write_text('{"ok":false}','utf8')
        (jobdir/'request.json').write_text('private design and task','utf8')
        self.server.jobs['failed-test']={'id':'failed-test','cancel':threading.Event(),'state':'failed','phase':'对象对应失败','error':{'message':'缺失完整位号','job_directory':str(jobdir)}}
        self.assertEqual(self.http('/api/jobs/failed-test/diagnostics','POST',auth=False)[0],403)
        status,result=self.http('/api/jobs/failed-test/diagnostics','POST',{})
        self.assertEqual(status,200)
        with zipfile.ZipFile(result['path']) as archive:
            self.assertIn('worker/response.json',archive.namelist());self.assertNotIn('worker/request.json',archive.namelist())
        self.assertEqual(self.http('/api/jobs/absent/diagnostics','POST',{})[0],404)

    def wait_job(self,job):
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            _,result=self.http('/api/jobs/'+job)
            if result['state']!='running':return result
            time.sleep(.03)
        self.fail('source job timed out')

    def test_loopback_token_origin_host_and_no_native_api(self):
        self.assertEqual(self.server.server_address[0],'127.0.0.1')
        self.assertEqual(self.http('/api/environment',auth=False)[0],403)
        self.assertEqual(self.http('/api/environment',headers={'Origin':'http://untrusted.test'})[0],403)
        self.assertEqual(self.http('/api/environment',headers={'Host':'untrusted.test'})[0],403)
        self.assertEqual(self.http('/api/environment',headers={'X-Simulation-Token':'\xff'})[0],403)
        status,env=self.http('/api/environment');self.assertEqual(status,200);self.assertFalse(env['can_apply'])
        self.assertEqual(self.http('/api/jobs','POST',dict(action='apply_stack',request_id='bad',path='E:/anything.zip'))[0],400)
        self.assertEqual(self.http('/api/tasks/../../private')[0],404)
        self.assertEqual(self.http('/api/jobs','POST',[])[0],400)

    def test_served_page_is_same_origin_and_empty_live_task(self):
        status,html=self.http('/',auth=False);self.assertEqual(status,200)
        self.assertIn("connect-src 'self'",html);self.assertIn('bridge-settings',html)
        self.assertIn('查看已读取的源资料与引用检查',html);self.assertEqual(self.server.task['layers'],[])

    def test_real_worker_source_job_receipt_and_idempotence(self):
        source=odb_zip(self.root/'board.zip')
        payload=dict(action='source_inventory',request_id='source-job',path=str(source))
        status,response=self.http('/api/jobs','POST',payload);self.assertEqual(status,202)
        result=self.wait_job(response['job_id']);self.assertEqual(result['state'],'completed',result)
        inv=result['result']['inventory'];self.assertEqual(inv['components']['U1'],{'T:0':'V','T:1':'G'})
        self.assertFalse(inv['native_verified']);self.assertTrue((self.server.root/'receipts/source-job.json').is_file())
        self.assertEqual(self.http('/api/jobs','POST',payload)[0],202)
        self.assertEqual(self.http('/api/jobs','POST',dict(payload,encoding='gb18030'))[0],400)

    def test_draft_roundtrip_preserves_unknown_fields_but_not_trusted_confirmation(self):
        task=sample_task();task['future']={'value':3};task['inventory']={'origin':'native_verified'};task['confirmations']={'task':{'fake':True}}
        status,_=self.http('/api/tasks','POST',task);self.assertEqual(status,200)
        status,restored=self.http('/api/tasks/'+task['task_id']);self.assertEqual(status,200)
        self.assertEqual(restored['future'],task['future']);self.assertEqual(restored['confirmations'],{})
        self.assertEqual(restored['inventory']['origin'],'external_unverified')

    def test_integrated_dcir_records_roundtrip_without_enabling_native_execution(self):
        task=sample_task();task['inventory']={'layers':[], 'nets':['VDD','GND'],
            'components':{'U1':{'1':'VDD','2':'GND'}}}
        task['dc_sources']=[dict(id='stable',name='I_U1',component='U1',net='VDD',pins=['1'],
            reference_net='GND',reference_component='U1',reference_pins=['2'],kind='current',
            value='2',unit='A',distribution='total',current_direction='draw',ground_terminal='none',
            future={'keep':True},revisions=[{'value':'1'}])]
        task['future']={'keep':True};status,_=self.http('/api/tasks','POST',task)
        self.assertEqual(status,200)
        status,restored=self.http('/api/tasks/'+task['task_id'])
        self.assertEqual(status,200);self.assertEqual(restored['dc_sources'],task['dc_sources'])
        self.assertEqual(restored['layers'],task['layers']);self.assertEqual(restored['future'],task['future'])
        self.assertFalse(self.http('/api/environment')[1]['can_apply'])
        self.assertEqual(self.http('/api/jobs','POST',{'action':'solve','request_id':'not-allowed'})[0],400)

    def test_component_excel_roundtrip_and_role_reconfirmation(self):
        rows=[dict(component='R1',mode='rlc_override',kind='R',R='0.05',R_unit='ohm',positive_pins='T:0',negative_pins='T:1')]
        status,result=self.http('/api/component-table','POST',dict(operation='write',rows=rows));self.assertEqual(status,200)
        path=Path(result['path']);self.assertTrue(path.is_relative_to(self.server.root));self.assertEqual(read_table(path)[0]['component'],'R1')
        status,result=self.http('/api/component-table','POST',dict(operation='read',name='components.xlsx',content=base64.b64encode(path.read_bytes()).decode()))
        self.assertEqual(status,200);self.assertEqual(result['rows'][0]['R'],'0.05')
        task=sample_task();task['net_review']={'roles':{},'confirmed_state':{'fake':True}}
        self.http('/api/tasks','POST',task);_,restored=self.http('/api/tasks/'+task['task_id']);self.assertNotIn('confirmed_state',restored['net_review'])

    def test_picker_is_explicit_and_returns_only_its_result(self):
        def choose(args,**kwargs):Path(args[-2]).write_text(json.dumps({'path':None}),encoding='utf8')
        with patch('simulation_server.subprocess.run',side_effect=choose) as picker:
            status,result=self.http('/api/pick-design','POST',{});self.assertEqual(status,200);self.assertIsNone(result['path'])
            self.assertIn('simulation_picker.py',picker.call_args.args[0][-3])

    def test_directory_and_candidate_protocol_rejects_invalid_mode(self):
        source=odb_zip(self.root/'one.zip');other=odb_zip(self.root/'two.zip')
        status,result=self.http('/api/design-candidates','POST',dict(path=str(self.root)))
        self.assertEqual(status,200);self.assertEqual(set(result['candidates']),{str(source),str(other)})
        status,browser=self.http('/api/design-browser','POST',dict(path=str(self.root)))
        self.assertEqual(status,200);self.assertIn('one.zip',[r['name'] for r in browser['entries']])
        self.assertEqual(self.http('/api/design-browser','POST',dict(path='C:/'))[0],400)
        with patch('simulation_server.subprocess.run') as run:
            self.assertEqual(self.http('/api/pick-design','POST',dict(mode='invalid'))[0],400)
            run.assert_not_called()

    def test_environment_job_reads_only_allowlisted_interpreter_and_never_enables_apply(self):
        payload=dict(action='environment_check',request_id='env',version='2025.2',engine='siwave_dcir',interpreter='service')
        status,reply=self.http('/api/jobs','POST',payload);self.assertEqual(status,202)
        result=self.wait_job(reply['job_id']);self.assertEqual(result['state'],'completed',result)
        report=result['result'];self.assertFalse(report['can_simulate']);self.assertFalse(report['license_checked']);self.assertFalse(report['sdk_imported'])
        self.assertTrue(any(r['key']=='siwave_script' for r in report['checks']))
        self.assertFalse(any(r['key']=='pyaedt' for r in report['checks']))
        self.assertEqual(self.http('/api/jobs','POST',dict(payload,request_id='bad-python',interpreter='D:/arbitrary.exe'))[0],400)
        self.assertEqual(self.http('/api/jobs','POST',dict(payload,request_id='bad-version',version='2099.1'))[0],400)
        self.assertFalse(self.http('/api/environment')[1]['can_apply'])

    def test_environment_errors_remain_failures_with_visible_phase(self):
        payload=dict(action='environment_check',request_id='env-error',version='2025.2',engine='siwave_dcir',interpreter='service')
        with patch('simulation_server.run_worker',side_effect=TimeoutError('metadata timeout')):
            self.http('/api/jobs','POST',payload);result=self.wait_job('env-error')
        self.assertEqual(result['state'],'failed');self.assertEqual(result['phase'],'环境检测失败');self.assertIn('timeout',result['error']['message'])

    def test_active_job_cancellation_and_busy_rejection(self):
        source=odb_zip(self.root/'board.zip');started=threading.Event()
        def slow(python,request,cancel,**kwargs):
            started.set();cancel.wait(5)
            if cancel.is_set():raise InterruptedError('cancelled')
            raise TimeoutError('test timeout')
        with patch('simulation_server.run_worker',side_effect=slow):
            status,_=self.http('/api/jobs','POST',dict(action='source_inventory',request_id='slow',path=str(source)))
            self.assertEqual(status,202);self.assertTrue(started.wait(2))
            self.assertEqual(self.http('/api/jobs','POST',dict(action='source_inventory',request_id='other',path=str(source)))[0],409)
            self.assertEqual(self.http('/api/shutdown','POST',{})[0],400)
            self.assertFalse(self.server.stopping)
            self.assertEqual(self.http('/api/jobs/slow/cancel','POST',{})[0],200)
            self.assertEqual(self.wait_job('slow')['state'],'cancelled')

    def test_native_monitor_retains_stages_and_restorable_job(self):
        from simulation_io import load_task
        from simulation_model import fingerprint
        task=load_task(sample_task());task['execution']['timeout_s']='3600'
        self.server.native_cache=Path('E:/fixture.json')
        self.server.jobs['preview']=dict(id='preview',action='dcir_preview',state='completed',result=dict(task_sha256=fingerprint(task)),cancel=threading.Event())
        def worker(python,request,progress,**kwargs):
            progress(dict(phase='写入参数',native_stage='apply',native_timestamp=1234))
            progress(dict(phase='执行求解',native_stage='solve',native_timestamp=1235))
            return dict(result=dict(workflow_passed=True),workspace=str(self.root))
        with patch('simulation_server.run_worker',side_effect=worker):
            status,reply=self.http('/api/jobs','POST',dict(action='dcir_run',task=task,request_id='native-monitor',preview_job='preview'))
            self.assertEqual(status,202);job=self.wait_job(reply['job_id'])
        self.assertEqual(job['state'],'completed')
        self.assertEqual(job['timeline'][0],dict(at=1234,phase='写入参数',stage='apply'))
        self.assertEqual(job['timeline'][1]['stage'],'solve')
        latest=self.http('/api/environment')[1]['native_job']
        self.assertEqual(latest,dict(job_id='native-monitor',task_id=task['task_id']))

    def test_receipt_write_failure_never_reports_completed(self):
        source=odb_zip(self.root/'board.zip')
        with patch('simulation_server.run_worker',return_value=dict(result={},workspace=str(self.root))),patch('simulation_server.atomic_json',side_effect=PermissionError('receipt denied')):
            self.http('/api/jobs','POST',dict(action='source_inventory',request_id='storage',path=str(source)))
            result=self.wait_job('storage');self.assertEqual(result['state'],'failed')
            self.assertEqual(result['error']['code'],'ReceiptStorageError')


    def test_postprocess_real_worker_registry_save_export_and_refresh(self):
        from test_simulation_postprocess_run import solved_run
        from simulation_postprocess import default_config
        run=solved_run(self.root/'solved')
        status,registered=self.http('/api/postprocess/register','POST',dict(path=run['receipt_path']))
        self.assertEqual(status,200)
        rid=registered['id'];c=default_config();c['items']=['configuration','convergence'];c['formats']=['md']
        self.assertEqual(self.http('/api/postprocess/save','POST',dict(run_id=rid,config=c,directory=str(self.root/'output')))[0],200)
        status,r=self.http('/api/jobs','POST',dict(action='postprocess_export',request_id='actual-export',run_id=rid,config=c,directory=str(self.root/'output')))
        self.assertEqual(status,202);job=self.wait_job(r['job_id']);self.assertEqual(job['state'],'completed',job)
        self.assertEqual(job['run_id'],rid);self.assertTrue(all(j['state']=='success' for j in job['result']['jobs']))
        status,html=self.http('/postprocess/?run='+rid,auth=False);self.assertEqual(status,200);self.assertIn('actual-export',html)
        self.assertEqual(self.http('/postprocess/?run=unknown',auth=False)[0],404)
        self.assertEqual(self.http('/api/postprocess/artifact/actual-export/Summary.html',auth=False)[0],403)
        self.assertEqual(self.http('/api/postprocess/artifact/actual-export/Summary.html?token='+self.server.token,auth=False)[0],200)
        self.assertEqual(self.http('/api/postprocess/artifact/actual-export/../../outside?token='+self.server.token,auth=False)[0],404)

    def test_postprocess_run_tamper_blocks_submit(self):
        from test_simulation_postprocess_run import solved_run
        from simulation_postprocess import default_config
        run=solved_run(self.root/'solved');self.server.register_run(run['receipt_path'])
        Path(run['prefix']).with_suffix('.dcb').write_bytes(b'changed')
        status,r=self.http('/api/jobs','POST',dict(action='postprocess_export',request_id='bad-result',run_id=run['id'],config=default_config(),directory=str(self.root/'output')))
        self.assertEqual(status,400);self.assertIn('变化',r['error'])

if __name__=='__main__':unittest.main()
