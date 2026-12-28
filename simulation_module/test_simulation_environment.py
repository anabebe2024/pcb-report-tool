"""Metadata preflight, no SDK loading, licensing or solver invocation."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from simulation_environment import environment_report,storage_info,probe_metadata,installations
from simulation_environment_ui import SCRIPT
from simulation_frontend import CONTROLLER,sample_task
from simulation_frontend_logic import LOGIC
from simulation_frontend_bridge import BRIDGE,OFFLINE_BRIDGE
from simulation_circuit_ui import SCRIPT as CIRCUIT
from simulation_pi_ui import SCRIPT as PI
from simulation_guidance import SCRIPT as HELP
from simulation_parameters import parameter_catalog


class EnvironmentTests(unittest.TestCase):
    def test_explicit_installation_precedes_discovered_same_version(self):
        with patch('simulation_runtime.settings',return_value={'ansys_directory':'E:/Chosen/AnsysEM'}),patch('simulation_environment.executable_version',return_value='2025.2'),patch.object(Path,'glob',return_value=[]),patch.object(Path,'is_file',return_value=True),patch.dict(os.environ,{'ANSYSEM_ROOT252':'D:/Detected/AnsysEM'},clear=True):
            found=installations()
        self.assertIn('Chosen',found[0]['path']);self.assertEqual(len(found),2)
    def report(self,version='2025.2',missing=False):
        packages={k:None if missing else 'test' for k in ['pyaedt','pyedb','ansys-pythonnet','pywin32','clr_loader','cffi']}
        return environment_report(version,'siwave_dcir',dict(python=dict(executable='D:/env/python.exe',version='3.12',bits=64),versions=packages),
            dict(system='Windows',os='Windows test',cpu='test CPU',logical_cpus=4,architecture='AMD64',memory_total=16*1024**3,memory_available=8*1024**3,runtimes={'dotnet_release':528040,'vc_x64':1}),
            [] if missing else [dict(version=version,path='D:/AEDT/ansysedt.exe')],dict(path='E:/jobs',writable=not missing,free_bytes=10*1024**3,error=''))

    def node(self,code,syntax=False):
        node=shutil.which('node')
        if not node:self.skipTest('Node required for environment UI acceptance')
        result=subprocess.run([node,'--check' if syntax else '-'],input=code,text=True,encoding='utf8',capture_output=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_present_metadata_never_claims_automatic_simulation_or_native_success(self):
        result=self.report();self.assertEqual(result['missing'],0)
        for key in ['can_apply','can_simulate','native_verified','license_checked','sdk_imported']:self.assertFalse(result[key])
        self.assertEqual(next(r for r in result['checks'] if r['key']=='native_load')['status'],'not_checked')
        self.assertEqual(next(r for r in result['checks'] if r['key']=='adapter')['status'],'blocked')

    def test_missing_items_and_legacy_adapter_are_reported_with_actions(self):
        result=self.report('2020.1',True);self.assertGreaterEqual(result['missing'],8)
        self.assertEqual(next(r for r in result['checks'] if r['key']=='version_matrix')['status'],'blocked')
        self.assertTrue(all(r['action'] and r['required'] for r in result['checks']))

    def test_storage_probe_removes_only_its_temporary_file(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('TEMP')) as folder:
            root=Path(folder);keep=root/'keep.txt';keep.write_text('original',encoding='utf8')
            result=storage_info(root);self.assertTrue(result['writable']);self.assertEqual(list(root.iterdir()),[keep]);self.assertEqual(keep.read_text('utf8'),'original')

    def test_official_script_preflight_does_not_require_external_sdk(self):
        base=self.report()
        with patch.object(Path,'is_file',return_value=True):
            result=environment_report('2025.2','siwave_dcir',dict(python=base['python'],versions={}),base['machine'],base['installations'],base['storage'],native_workflow=True)
        self.assertEqual(result['missing'],0)
        self.assertNotIn('pyedb',[r['key'] for r in result['checks']])
        self.assertEqual(next(r for r in result['checks'] if r['key']=='adapter')['status'],'warning')
        self.assertFalse(result['can_simulate']);self.assertFalse(result['license_checked'])

    def test_registered_versions_use_local_cli_without_claiming_native_acceptance(self):
        from simulation_parameters import VERSIONS
        base=self.report()
        for version in VERSIONS:
            with self.subTest(version=version),patch.object(Path,'is_file',return_value=True):
                installed=[dict(version=version,path='D:/AEDT/ansysedt.exe')]
                result=environment_report(version,'siwave_dcir',dict(python=base['python'],versions={}),base['machine'],installed,base['storage'],native_workflow=True)
                self.assertEqual(result['missing'],0);self.assertFalse(result['native_verified'])
                self.assertNotIn('pyedb',[r['key'] for r in result['checks']])

    def test_package_probe_is_metadata_only_without_importing_optional_sdk(self):
        code="from simulation_environment import probe_metadata; import sys,json; r=probe_metadata(); assert 'pyedb' not in sys.modules and 'ansys.aedt.core' not in sys.modules; print(json.dumps(r))"
        result=subprocess.run([sys.executable,'-B','-c',code],text=True,encoding='utf8',capture_output=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr);data=json.loads(result.stdout);self.assertFalse(data['sdk_imported']);self.assertFalse(data['license_checked']);self.assertIn('executable',data['python'])

    def test_live_static_script_composition_and_report_render_are_safe(self):
        for bridge in [BRIDGE,OFFLINE_BRIDGE]:self.node(LOGIC+bridge+CIRCUIT+PI+HELP+SCRIPT+CONTROLLER,True)
        self.node('''const assert=require('node:assert/strict');'''+SCRIPT+'\nlet task='+json.dumps(sample_task())+';const report='+json.dumps(self.report())+''';
let html='',title='';const esc=v=>String(v??''),selectField=()=>'',bridgeConfig=null,modal=(t,h)=>{title=t;html=h},$=()=>({classList:{add(){}}});const before=JSON.stringify(task);
assert(environmentControls().includes('disabled'));envCheck.report=report;envCheck.signature=environmentTarget();showEnvironmentReport();assert(html.includes('当前阻断'));assert(html.includes('未检查'));assert.equal(JSON.stringify(task),before);task.project.version='2020.1';assert(environmentControls().includes('已变化'));showEnvironmentReport();assert(html.includes('目标已变化'));
''')
