"""PI batch identity, draft isolation and actual render/binding contracts."""
import json
import shutil
import subprocess
import unittest
from simulation_frontend import render_preview,sample_task,CONTROLLER
from simulation_frontend_logic import LOGIC
from simulation_frontend_bridge import BRIDGE,OFFLINE_BRIDGE
from simulation_circuit_ui import SCRIPT as CIRCUIT_UI
from simulation_pi_ui import SCRIPT


class PIWorkbenchTests(unittest.TestCase):
    def node(self,body,syntax=False):
        node=shutil.which('node')
        if not node:self.skipTest('Node required for PI frontend contract acceptance')
        code=body if syntax else LOGIC+SCRIPT+"\nconst assert=require('node:assert/strict');\nconst seed="+json.dumps(self.task())+';\n'+body
        result=subprocess.run([node,'--check' if syntax else '-'],input=code,text=True,encoding='utf8',capture_output=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr)

    def task(self):
        t=sample_task();t['design']={'sha256':'design','step':'board'}
        t['inventory']={'nets':['V1','V2','G'],'components':{'U1':{'T:0':'V1','T:1':'G','T:2':'V2'},'U2':{'T:0':'V1','T:1':'G'},'R1':{'T:0':'V1','T:1':'G'}},'component_details':{}}
        t['component_rules']=[];t['dc_sources']=[];return t

    def test_page_syntax_in_live_and_static_composition(self):
        for bridge in [BRIDGE,OFFLINE_BRIDGE]:self.node(LOGIC+bridge+CIRCUIT_UI+SCRIPT+CONTROLLER,True)
        html=render_preview(sample_task());self.assertIn('DCIRWorkbench.mount',html);self.assertIn('Source/Probe',html);self.assertNotIn('data-pi-field-on',html)

    def test_candidates_preserve_rails_and_hide_only_classified_passives(self):
        self.node('''
const t=structuredClone(seed);assert.equal(PI.candidates(t,['V1'],true).length,2);
assert.equal(PI.candidates(t,['V1','V2'],true).filter(r=>r.component==='U1').length,2);
t.component_rules=[{component:'R1',mode:'not_passive'},{component:'U2',mode:'exclude'}];
assert.deepEqual(PI.candidates(t,['V1'],true).map(r=>r.component),['U1','R1']);assert.deepEqual(PI.candidates(t,['missing'],false),[]);
''')

    def test_coverage_only_attributes_relevant_pin_conflicts(self):
        self.node("""
const t=structuredClone(seed);t.inventory.component_details={U9:{source_file:'components',pins:{a:{net:'V2',eligible:false,label:'A'}}}};
assert.equal(PI.coverage(t,['V1'],true).blocked.length,0);
const c=PI.coverage(t,['V2'],true);assert.equal(c.related,2);assert.equal(c.configurable,1);assert.equal(c.blocked[0].component,'U9');
assert.equal(PI.candidates(t,['V2'],false).length,1);
""")

    def test_create_is_atomic_names_unique_and_never_guesses_values_or_pins(self):
        self.node('''
const t=structuredClone(seed),before=JSON.stringify(t),keys=PI.candidates(t,['V1'],true).map(r=>r.key);let n=0;
const rows=PI.create(t,[],keys,{kind:'voltage'},()=>String(n++));assert.equal(rows.length,2);assert(rows.every(r=>r.value===undefined&&r.pins.length===0));assert.equal(JSON.stringify(t),before);
assert.throws(()=>PI.create(t,rows,[...keys,'stale'],{},()=>String(n++)));assert.equal(rows.length,2);
const next=PI.create(t,rows,[keys[0]],{kind:'voltage'},()=>String(n++));assert.notEqual(next[0].name,next[2].name);assert.notEqual(next[0].id,next[2].id);
assert.throws(()=>PI.create(t,rows,[keys[0]],{},()=>rows[0].id));
''')

    def test_explicit_groups_respect_selected_source_network_and_shared_reference(self):
        self.node('''
const t=structuredClone(seed),key=PI.candidates(t,['V2'],true)[0].key;
const [r]=PI.create(t,[],[key],{kind:'current',value:'2',unit:'A',reference_net:'G',same_reference:true,bind_groups:true,distribution:'total',current_direction:'draw'},()=> 'a');
assert.deepEqual(r.pins,['T:2']);assert.deepEqual(r.reference_pins,['T:1']);assert.equal(r.reference_component,'U1');assert(!r.bind_groups);assert(!r.same_reference);
assert.equal(Electrical.binding(r,t.inventory),'');assert.equal(r.value,'2');
const [shared]=PI.create(t,[],[key],{reference_component:'U2',reference_net:'G',bind_groups:true},()=> 'b');assert.equal(shared.reference_component,'U2');assert.deepEqual(shared.reference_pins,['T:1']);
''')

    def test_batch_patch_only_selected_ids_preserves_unknowns_and_clears_stale_pins(self):
        self.node('''
const t=structuredClone(seed),rows=[{id:'a',name:'A',net:'V1',component:'U1',pins:['T:0'],reference_net:'G',reference_component:'U1',reference_pins:['T:1'],future:{x:1}},{id:'b',name:'B',value:'5'}],before=JSON.stringify(rows);
const result=PI.patch(t,rows,['a'],{net:'V2',value:'0'});assert.deepEqual(result[0].pins,[]);assert.deepEqual(result[0].reference_pins,['T:1']);assert.equal(result[0].id,'a');assert.equal(result[0].value,'0');assert.deepEqual(result[0].future,{x:1});assert.deepEqual(result[1],rows[1]);assert.equal(result[0].revisions.length,1);assert.equal(JSON.stringify(rows),before);
assert.throws(()=>PI.patch(t,rows,['missing'],{value:1}));assert.throws(()=>PI.patch(t,[rows[0],rows[0]],['a'],{value:1}));assert.throws(()=>PI.patch(t,rows,['a'],{id:'changed'}));
''')

    def test_existing_validation_still_rejects_missing_units_and_duplicate_endpoints(self):
        self.node('''
const t=structuredClone(seed),key=PI.candidates(t,['V1'],true)[0].key;let n=0;
t.dc_sources=PI.create(t,[],[key],{kind:'voltage',value:'1',reference_net:'G',same_reference:true,bind_groups:true,ground_terminal:'negative'},()=>String(n++));assert(Electrical.issues(t).some(s=>s.includes('数值或单位')));
t.dc_sources=PI.patch(t,t.dc_sources,['0'],{unit:'V'});assert.deepEqual(Electrical.issues(t),[]);
t.dc_sources=PI.create(t,t.dc_sources,[key],{kind:'voltage',value:1,unit:'V',reference_net:'G',same_reference:true,bind_groups:true},()=>String(n++));assert(Electrical.issues(t).some(s=>s.includes('冲突')));
''')

    def test_render_binding_filter_selection_and_cancel_do_not_mutate_task(self):
        self.node('''
let task=structuredClone(seed),html='',closed=false;const C=SimCore,esc=v=>String(v??''),input=()=>'',selectField=()=>'',panel=(a,b)=>a+b,uid=()=> 'new',nodes=new Map(),$=k=>{if(!nodes.has(k))nodes.set(k,{classList:{toggle(){},add(){}},close(){closed=true},textContent:''});return nodes.get(k)},all=()=>[],notice=()=>{},renderPage=()=>{},show=()=>{},changed=()=>{},connectionCSV=()=>{},modal=(title,value)=>{html=value};
piView.identity=JSON.stringify([task.task_id,task.design.sha256,task.design.step]);piView.nets=new Set(['V1']);const before=JSON.stringify(task);assert(piWorkspace().includes('U1'));bindPI();$('#pi-select-all').onclick();assert.equal(piView.selection.size,2);
$('#pi-extra-net').onchange({target:{value:'V2'}});assert.equal(piView.selection.size,0);assert.equal(JSON.stringify(task),before);
piPreview([{id:'a'}]);$('#pi-reject').onclick();assert(closed);assert.equal(JSON.stringify(task),before);
piPreview([{id:'a'}]);task.design.sha256='changed';$('#pi-accept').onclick();assert.equal(task.dc_sources.length,0);
''')


if __name__=='__main__':unittest.main()
