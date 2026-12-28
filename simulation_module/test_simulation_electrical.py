"""Electrical boundary regressions and Python/browser contract parity."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from simulation_electrical import electrical_issues,JAVASCRIPT,DC_FIELDS,SI_FIELDS,SI_PAIR_FIELDS
from simulation_frontend import sample_task,CONTROLLER
from simulation_frontend_logic import LOGIC
from simulation_io import load_task,write_table,read_table
from simulation_parameters import parameter_catalog
from simulation_native_ui import SCRIPT as NATIVE_UI
from simulation_dcir_workbench import integrated_script


class ElectricalTests(unittest.TestCase):
    def task(self,si=False):
        t=sample_task();t['task_type']='si' if si else 'dcir'
        t['inventory']={'nets':['V','G','P','N'],'components':{'U':{'1':'V','2':'G','3':'P','4':'N'},'J':{'1':'V','2':'G','3':'P','4':'N'}}}
        base=dict(id='a',name='source',kind='voltage',value='1',unit='V',net='V',component='U',pins=['1'],
                  reference_net='G',reference_component='U',reference_pins=['2'],ground_terminal='negative')
        if si:
            t['setup']['output_basis']='single_ended'
            base.update(name='P1',mode='single',net='P',pins=['3'],port_number=1,impedance_ohm=50,port_type='circuit',deembed='off',renormalize='off')
        t['si_ports' if si else 'dc_sources']=[base]
        return t

    def node(self,code):
        node=shutil.which('node')
        if not node:self.skipTest('Node required for frontend contract acceptance')
        result=subprocess.run([node,'-'],input=code,text=True,encoding='utf8',capture_output=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr)
        return result.stdout

    def test_valid_dc_and_si_and_pin_representations(self):
        for si in (False,True):
            t=self.task(si);self.assertEqual(electrical_issues(t),[])
            r=t['si_ports' if si else 'dc_sources'][0]
            r['pins']=','.join(r['pins']);r['reference_pins']=' 2 '
            self.assertEqual(electrical_issues(t),[])
            self.assertEqual(load_task(t)['si_ports' if si else 'dc_sources'][0]['pins'],['3' if si else '1'])

    def test_binding_duplicates_and_unimplemented_modes_are_rejected(self):
        for patch in ({'reference_net':'P','reference_pins':['3']},{'pins':['missing']},{'pins':['3','3']},
                      {'port_type':'edge'},{'deembed':'on'},{'mode':'differential'},{'port_number':2},
                      {'renormalize':'on','renormalize_ohm':0},{'kind':'probe','reference_net':'P','reference_pins':['3']},{'impedance_ohm':True}):
            t=self.task(True);t['si_ports'][0].update(patch)
            with self.subTest(patch=patch):self.assertTrue(electrical_issues(t))
        t=self.task(True);t['si_ports'].append(dict(t['si_ports'][0],id='b',name='other',port_number=2))
        self.assertTrue(any('重复物理' in s for s in electrical_issues(t)))

    def test_current_direction_probe_and_explicit_ground(self):
        t=self.task();r=t['dc_sources'][0];r.update(kind='current',unit='A',distribution='total',current_direction='draw')
        self.assertEqual(electrical_issues(t),[])  # A voltage source is not compulsory.
        r['current_direction']='';self.assertTrue(electrical_issues(t));r['current_direction']='inject'
        r['ground_terminal']='none';self.assertTrue(electrical_issues(t));r['ground_terminal']='negative'
        t['dc_sources'].append(dict(r,id='p',name='drop',kind='probe',ground_terminal='none',net='V',component='J',pins=['1'],reference_net='V',reference_pins=['1']))
        self.assertEqual(electrical_issues(t),[])
        bad=copy.deepcopy(t);bad['dc_sources'][1].update(component='U',pins=['1']);self.assertTrue(electrical_issues(bad))
        t['dc_sources'][1]['ground_terminal']='positive';self.assertTrue(electrical_issues(t))

    def test_multiple_explicit_references_and_signed_voltage(self):
        t=self.task();t['dc_sources'][0]['value']=-1
        t['dc_sources'].append(dict(t['dc_sources'][0],id='b',name='second',component='J',reference_component='J'))
        self.assertEqual(electrical_issues(t),[])
        t['dc_sources'][0]['contact_radius_um']=0;self.assertTrue(electrical_issues(t))

    def test_mixed_mode_pairs_bind_two_physical_ports(self):
        t=self.task(True);t['setup']['output_basis']='mixed_mode'
        t['si_ports'].append(dict(t['si_ports'][0],id='b',name='P2',port_number=2,net='N',pins=['4']))
        self.assertTrue(electrical_issues(t))
        pair=dict(id='pair',name='D1',positive_port='a',negative_port='b',differential_ohm=100,common_ohm=25)
        t['si_pairs']=[pair];self.assertEqual(electrical_issues(t),[])
        for patch in ({'negative_port':'a'},{'negative_port':'missing'},{'common_ohm':0}):
            changed=copy.deepcopy(t);changed['si_pairs'][0].update(patch);self.assertTrue(electrical_issues(changed))
        t['si_pairs'].append(dict(pair,id='another',name='D2'));self.assertTrue(electrical_issues(t))

    def test_python_browser_error_parity(self):
        cases=[self.task(),self.task(True)]
        for si in (False,True):
            for field,value in [('name',''),('pins','missing'),('pins',['1','1']),('component',{}),('value',True),
                                ('contact_radius_um',0),('ground_terminal','bad'),('port_type','edge'),
                                ('reference_net','V'),('port_number','Infinity'),('renormalize','on')]:
                t=self.task(si);t['si_ports' if si else 'dc_sources'][0][field]=value;cases.append(t)
        code=JAVASCRIPT+'\nconsole.log(JSON.stringify('+json.dumps(cases)+'.map(t=>Electrical.issues(t))));'
        self.assertEqual(json.loads(self.node(code)),[electrical_issues(t) for t in cases])

    def test_csv_contract_round_trip_and_no_pin_stringification(self):
        with tempfile.TemporaryDirectory(dir='E:/AI_TempFile') as folder:
            for fields in (DC_FIELDS,SI_FIELDS,SI_PAIR_FIELDS):
                for ext in ('csv','xlsx'):
                    p=Path(folder)/('template.'+ext);write_table(p,fields,[{'name':'a,"b','pins':['1','2']}])
                    rows=read_table(p);self.assertEqual(rows[0]['name'],'a,"b')
                    if 'pins' in fields:self.assertEqual(rows[0]['pins'],'1,2')

    def test_cross_page_validation_and_snapshot(self):
        code=LOGIC+'\nconst assert=require("node:assert/strict");const seed='+json.dumps(sample_task())+';const catalog='+json.dumps(parameter_catalog())+r''';
const t=SimCore.normalize(seed);const p=k=>catalog.find(p=>p.key===k);
assert.equal(SimCore.um({thickness:'1e308',unit:'mm'}),null);
t.execution.directory='C:\\out';assert(SimCore.parameterProblem(t,p('execution.directory')));
t.execution.directory='E:\\out';assert.equal(SimCore.parameterProblem(t,p('execution.directory')),'');
t.setup.adaptive='off';assert(!SimCore.applicable(t,p('setup.energy_error')));
t.task_type='si';t.setup.delta_s=2;assert(SimCore.parameterProblem(t,p('setup.delta_s')));
t.setup.adaptive_mode='multi';assert(!SimCore.applicable(t,p('setup.adaptive_hz')));
t.setup.adaptive_frequencies='1e9,1e9';assert(SimCore.issues(t,catalog).some(p=>p.message==='多频自适应频率无效'));
t.inventory={multizone:false,layers:t.layers.map((r,i)=>({id:'x'+i,category:r.category,order:i})),components:{U:{'1':'P','2':'G'}},nets:['P','G']};
t.mapping=Object.fromEntries(t.layers.map((r,i)=>[r.id,'x'+i]));assert.deepEqual(SimCore.mappingProblems(t),[]);
t.inventory.layers[1].order=0;assert(SimCore.mappingProblems(t).length);
for(const patch of [{inventory:{layers:[{id:'x'},{id:'x'}]}},{inventory:{nets:['P','P']}},{si_pairs:[null]}])assert.throws(()=>SimCore.normalize({...seed,...patch}));
const before=SimCore.snapshot(t);t.si_pairs.push({id:'pair'});assert.notDeepEqual(SimCore.snapshot(t),before);
t.parameter_modes['execution.directory']='unknown';assert(SimCore.parameterProblem(t,p('execution.directory')));
assert.throws(()=>SimCore.normalize({...seed,si_ports:[{id:0}]}));
assert(SimCore.capabilityIssues(t).length);assert(!SimCore.draftIssues(t,catalog).some(p=>p.message==='设计对象清单尚未通过原生核验'));
'''
        self.node(code)

    def test_postprocess_message_preserves_unknown_task_metadata(self):
        listener=next(line for line in CONTROLLER.splitlines() if "window.addEventListener('message'" in line)
        code="const assert=require('node:assert/strict');let callback;const window={addEventListener:(kind,f)=>callback=f},location={origin:'http://127.0.0.1:1'},task={postprocess:{future:{keep:7}}};const $=()=>({});"+listener+"callback({origin:location.origin,data:{type:'simulation-postprocess-saved',config:{items:[]},directory:'E:/out'}});assert.deepEqual(task.postprocess.future,{keep:7});assert.equal(task.postprocess.directory,'E:/out');"
        self.node(code)

    def test_actual_electrical_and_audit_render_includes_required_controls(self):
        # Run the real pure render functions with a minimal non-DOM harness.
        start=CONTROLLER.index('function bindingFields(');end=CONTROLLER.index('function renderPage()',start)
        code=LOGIC+integrated_script()+'\nconst document={addEventListener(){}};const bridgeConfig=null;'+NATIVE_UI+'\nconst assert=require("node:assert/strict");const task=SimCore.normalize('+json.dumps(self.task(True))+');const C=SimCore,catalog='+json.dumps(parameter_catalog())+r''';
const esc=v=>String(v??''),input=(l)=>l,selectField=(l)=>'[select:'+l+']',panel=(l,b)=>l+b,params=()=>'',titles=Array(6).fill('page'),uid=()=> 'new';let dialogHTML='';const modal=(title,html)=>dialogHTML=html,$=()=>({classList:{add(){}}}),all=()=>[];
'''+CONTROLLER[start:end]+r'''
let html=electrical();for(const term of ['物理端口号','差分配对','标准模板','单端参考阻抗'])assert(html.includes(term),term);
task.task_type='dcir';task.dc_sources=[{id:'s',kind:'voltage',name:'source'}];html=electrical();for(const term of ['Source/Probe','Type','Magnitude','dcir-kind','dcir-reference','dcir-select-all'])assert(html.includes(term),term);assert(!html.includes('data-pi-field-on'));

html=audit();for(const term of ['器件、连接与差分配对','review-ack','ANSYS原生写入与求解尚未实现／验收'])assert(html.includes(term));
'''
        self.node(code)
