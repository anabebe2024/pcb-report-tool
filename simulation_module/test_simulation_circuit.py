"""Network review, RLC drafts and batch identity tests; no native solver."""
import copy
import json
import shutil
import subprocess
import unittest

from simulation_circuit import circuit_issues,component_issues,review_state,scalar
from simulation_frontend import sample_task,CONTROLLER
from simulation_frontend_bridge import BRIDGE
from simulation_frontend_logic import LOGIC
from simulation_circuit_ui import SCRIPT
from simulation_io import load_task
from simulation_model import fingerprint,snapshot


def circuit_task():
    t=sample_task();t['design']={'sha256':'design-A','step':'pcb'}
    t['inventory']={'nets':['VDD_1.2V','GND','VREF','TX1'],'components':{n:{'T:0':'VDD_1.2V','T:1':'GND'} for n in ['R1','R2','C1','L1','U1']},'component_details':{}}
    t['net_review']={'roles':{'VDD_1.2V':{'role':'power','selected':True},'GND':{'role':'ground','selected':True}}}
    t['net_review']['confirmed_state']=review_state(t)
    return t


class CircuitTests(unittest.TestCase):
    def node(self,body):
        executable=shutil.which('node')
        if not executable:self.skipTest('Node required for browser policy acceptance')
        code=LOGIC+'\nconst assert=require("node:assert/strict");const seed='+json.dumps(circuit_task())+';\n'+body
        result=subprocess.run([executable,'-'],input=code,text=True,encoding='utf8',capture_output=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr)
        return result.stdout

    def test_roles_are_suggestions_and_separate_rails_not_merged(self):
        self.node(r'''
assert.equal(Circuit.suggest('VDD_1.2V_PS1').role,'power');assert.equal(Circuit.suggest('VDD_1.2V_PS2').role,'power');
assert.equal(Circuit.suggest('GND').role,'ground');assert.equal(Circuit.suggest('VSS').role,'unknown');assert.equal(Circuit.suggest('VREF').role,'unknown');assert.equal(Circuit.suggest('TX1').role,'unknown');
const t=structuredClone(seed);assert(Circuit.netValid(t));t.net_review.roles.GND.selected=false;assert(!Circuit.netValid(t));t.net_review.roles.GND.selected=true;t.design.sha256='changed';assert(!Circuit.netValid(t));
''')

    def test_batch_changes_only_named_ids_and_checked_fields(self):
        self.node(r'''
const t=structuredClone(seed),rules=[{id:'stable',component:'R1',mode:'rlc_override',model:{kind:'R',R:{value:'10',unit:'ohm'}},future:{keep:true}},{component:'R2',mode:'exclude'}],before=structuredClone(rules);
const result=Circuit.batch(t,rules,['R1'],{R:{value:'50',unit:'mohm'}});assert.deepEqual(rules,before);assert.equal(result.rules[0].id,'stable');assert.deepEqual(result.rules[0].future,{keep:true});assert.deepEqual(result.rules[1],rules[1]);assert.equal(result.rules[0].model.R.value,'50');
assert.throws(()=>Circuit.batch(t,rules,['R1','missing'],{mode:'exclude'}));assert.deepEqual(rules,before);
assert.throws(()=>Circuit.batch(t,rules,['R1'],{R:{value:'',unit:'ohm'}}));
''')

    def test_zero_units_terminals_and_dcr(self):
        self.assertEqual(scalar('R',{'value':'50','unit':'mohm'}),.05)
        self.assertIsNone(scalar('R',{'value':'1e309','unit':'ohm'}))
        self.assertIsNone(scalar('R',{'value':True,'unit':'ohm'}))
        self.node(r'''
const t=structuredClone(seed);let result=Circuit.batch(t,[],['R1'],{kind:'R',R:{value:'0',unit:'ohm'},auto_terminals:true});assert(Circuit.ruleIssues(t,result.rules).some(s=>s.includes('零欧姆')));
result=Circuit.batch(t,result.rules,['R1'],{zero_confirmed:true});assert.deepEqual(Circuit.ruleIssues(t,result.rules),[]);
let inductors=Circuit.batch(t,[],['L1'],{kind:'L',L:{value:'10',unit:'uH'},auto_terminals:true}).rules;assert(Circuit.ruleIssues(t,inductors).some(s=>s.includes('DCR')));
inductors=Circuit.batch(t,inductors,['L1'],{R:{value:'20',unit:'mohm'}}).rules;assert.deepEqual(Circuit.ruleIssues(t,inductors),[]);
assert.throws(()=>Circuit.batch(t,result.rules,['R1'],{kind:'C',C:{value:10,unit:'nF'}}));
const reset=Circuit.batch(t,result.rules,['R1'],{reset_model:true,kind:'C',C:{value:10,unit:'nF'}}).rules;assert(!reset[0].model.R);assert.equal(reset[0].id,result.rules[0].id);
assert.throws(()=>Circuit.batch(t,[{component:'R1',mode:'original'}],['R1'],{R:{value:10,unit:'ohm'}}));
assert.equal(Circuit.scalar('R',{value:'1',unit:'Mohm'}),1000000);assert.equal(Circuit.scalar('R',{value:'1',unit:'mohm'}),.001);
''')

    def test_multiterminal_or_conflicted_components_not_auto_bound(self):
        self.node(r'''
const t=structuredClone(seed);t.inventory.component_details.R1={pins:{'T:0':{},'T:1':{},'T:2':{eligible:false}}};
const rules=Circuit.batch(t,[],['R1'],{kind:'R',R:{value:10,unit:'ohm'},auto_terminals:true}).rules;assert(!rules[0].positive_pins);assert(Circuit.ruleIssues(t,rules).some(s=>s.includes('端子')));
''')

    def test_import_export_and_legacy_rules(self):
        self.node(r'''
const t=structuredClone(seed),legacy=[{component:'R1',mode:'rlc_override',rlc_type:'R',value:'10',unit:'ohm',positive_pins:['T:0'],negative_pins:['T:1'],future:7}];
assert.deepEqual(Circuit.ruleIssues(t,legacy),[]);assert.equal(Circuit.expanded(legacy[0]).future,7);
const rows=Circuit.toRows(t,legacy),rules=Circuit.fromRows(t,rows);assert.deepEqual(Circuit.ruleIssues(t,rules),[]);assert.equal(rules[0].model.R.value,'10');assert.throws(()=>Circuit.fromRows(t,[rows[0],rows[0]]));
assert.throws(()=>Circuit.fromRows(t,[{...rows[0],design_sha256:'changed'}]));
const old={...legacy[0],id:'kept',model:{kind:'R',R:{value:2,unit:'ohm'},future:9}};
const restored=Circuit.fromRows(t,[{...rows[0],R:'',kind:'C',C:'2',C_unit:'nF'}],[old])[0];assert.equal(restored.id,'kept');assert.equal(restored.future,7);assert.equal(restored.model.future,9);assert(!restored.model.R);
const original={...old,mode:'original'};assert.equal(Circuit.toRows(t,[original])[0].R,'');assert.equal(Circuit.fromRows(t,Circuit.toRows(t,[original]))[0].mode,'original');
t.inventory.component_details.R1={part_number:'P1'};assert.throws(()=>Circuit.fromRows(t,[{...rows[0],part_number:'P2'}]));
''')

    def test_pending_power_passives_and_manual_nonpassive_classification(self):
        t=circuit_task();self.assertTrue(any('R1：电源关联' in s for s in circuit_issues(t)))
        t['component_rules']=[{'component':'R1','mode':'not_passive'}]
        self.assertFalse(any('R1：电源关联' in s for s in circuit_issues(t)))

    def test_python_browser_validation_parity(self):
        t=circuit_task();t['component_rules']=[dict(component=n,mode='not_passive') for n in ['R2','C1','L1']]
        t['component_rules'].append(dict(component='R1',mode='rlc_override',model={'kind':'R','R':{'value':10,'unit':'ohm'}},positive_pins=['T:0'],negative_pins=['T:1']))
        cases=[t]
        for patch in [{'zero_confirmed':False,'model':{'kind':'R','R':{'value':0,'unit':'ohm'}}},{'negative_pins':['T:0']},{'source_design_sha256':'old'},{'mode':'original'},{'mode':'exclude'}]:
            altered=copy.deepcopy(t);altered['component_rules'][-1].update(patch);cases.append(altered)
        results=json.loads(self.node('console.log(JSON.stringify('+json.dumps(cases)+'.map(t=>Circuit.issues(t))));'))
        self.assertEqual(results,[circuit_issues(t) for t in cases])

    def test_persistence_and_fingerprint_include_new_state(self):
        t=circuit_task();t['future']={'keep':1};t['component_history']=[{'before':[],'after':[]}]
        self.assertEqual(load_task(t),t)
        base=fingerprint(snapshot(t,'task'));t['net_review']['roles']['GND']['selected']=False
        self.assertNotEqual(fingerprint(snapshot(t,'task')),base)
        self.node(r'''
const t=SimCore.normalize(seed);assert(!t.net_review.confirmed_state);assert.throws(()=>SimCore.normalize({...seed,net_review:[]}));
''')

    def test_actual_workbench_filter_selection_targets_filtered_ids(self):
        self.node(SCRIPT+r'''
let task=structuredClone(seed);const C=SimCore,esc=v=>String(v??''),input=()=>'',selectField=()=>'',options=()=>'',panel=(a,b)=>a+b;
const nodes=new Map(),$=key=>{if(!nodes.has(key))nodes.set(key,{classList:{add(){},remove(){}},close(){}});return nodes.get(key);},all=()=>[],modal=(title,html)=>{},notice=()=>{},changed=()=>{},renderPage=()=>{},bridgeConfig=null;
circuitUI.rules=[];circuitUI.kind='R';circuitUI.query='';renderComponents();$('#select-component-filter').onclick();assert.deepEqual([...circuitUI.selection].sort(),['R1','R2']);
circuitUI.kind='C';renderComponents();assert(circuitUI.selection.has('R1'));$('#select-component-page').onclick();assert(!circuitUI.selection.has('R1'));assert(circuitUI.selection.has('C1'));assert(!circuitUI.selection.has('L1'));
''')
