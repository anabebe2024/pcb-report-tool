"""Independent review-only PI interactions; no solver or browser automation."""
import copy
import json
import shutil
import subprocess
import unittest

from simulation_frontend_logic import LOGIC
from simulation_model import new_task
from simulation_parameters import upgrade_task
from simulation_pi_preview import CORE, UI, render_review
from simulation_pi_ui import SCRIPT


class PIReviewTests(unittest.TestCase):
    def task(self):
        task=upgrade_task(new_task())
        task['design']={'sha256':'synthetic','step':'pcb'}
        task['inventory']={'layers':[], 'nets':['V1','V2','G'],
                           'components':{'U1':{'p1':'V1','p2':'G','p3':'V2'},'U2':{'p1':'V1','p2':'G'},'R1':{'p1':'V1','p2':'G'}}}
        return task

    def node(self, body, syntax=False):
        node=shutil.which('node')
        if not node:self.skipTest('Node required for browser logic tests')
        code=LOGIC+SCRIPT.split('const piView=',1)[0]+CORE
        code+=UI if syntax else '\nconst assert=require("node:assert/strict"),t='+json.dumps(self.task())+';let serial=0;const id=()=>"id-"+serial++;\n'+body
        run=subprocess.run([node,'--check' if syntax else '-'],input=code,text=True,encoding='utf8',capture_output=True,timeout=20)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_syntax_and_isolated_output(self):
        self.node('',True)
        task=self.task();task['notes']='</script><img src=x onerror=alert(1)>'
        before=copy.deepcopy(task);html=render_review(task)
        self.assertEqual(task,before)
        self.assertIn("connect-src 'none'",html)
        self.assertNotIn('fetch(',html)
        self.assertNotIn('data-pi-field-on',html)
        self.assertNotIn('<img src=x onerror',html)
        self.assertEqual(html.count('id="help"'),1)

    def test_projection_does_not_create_sources_or_hide_existing_duplicates(self):
        self.node('''
const before=JSON.stringify(t),rows=Workbench.rows(t);assert.equal(t.dc_sources.length,0);assert.equal(JSON.stringify(t),before);
assert.equal(rows.filter(r=>r.component==='U1').length,3);
t.dc_sources=[{id:'a',component:'U1',net:'V1',name:'one'},{id:'b',component:'U1',net:'V1',name:'two'}];
const projected=Workbench.rows(t).filter(r=>r.component==='U1'&&r.net==='V1');assert.equal(projected.length,2);assert(projected.every(r=>r.configured));
''')

    def test_default_gnd_projection_materializes_only_on_edit(self):
        self.node('''
t.inventory.nets.push('GND');t.inventory.components.U1.p2='GND';
const before=JSON.stringify(t),row=Workbench.rows(t).find(r=>r.component==='U1'&&r.net==='V1');
assert.equal(row.reference_net,'GND');assert.deepEqual(row.reference_pins,['p2']);assert.equal(JSON.stringify(t),before);assert.equal(t.dc_sources.length,0);
const n=Workbench.update(t,[row.key],'kind','current',id);assert.equal(n.dc_sources[0].reference_net,'GND');assert.deepEqual(n.dc_sources[0].reference_pins,['p2']);assert.equal(n.dc_sources[0].ground_terminal,'none');assert(!('default_reference' in n.dc_sources[0]));
const unresolved=Workbench.rows(t).find(r=>r.component==='U2'&&r.net==='V1');assert.equal(unresolved.reference_net,'GND');assert.equal(unresolved.reference_component,'');assert.deepEqual(unresolved.reference_pins,[]);
assert.equal(Workbench.status({...unresolved,configured:true,kind:'current'},t),'请选择参考器件和引脚');
''')

    def test_no_gnd_stays_blank_and_confirmed_ground_is_reused(self):
        self.node('''
assert.equal(Workbench.defaultGround(t),'');assert(Workbench.rows(t).every(r=>!r.reference_net));
t.net_review={roles:{G:{role:'ground',selected:true},V1:{role:'power',selected:true}}};t.net_review.confirmed_state=Circuit.state(t);
assert.equal(Workbench.defaultGround(t),'G');assert.equal(Workbench.rows(t).find(r=>r.component==='U1').reference_net,'G');
t.inventory.nets.push('AGND');t.net_review.roles.AGND={role:'ground',selected:true};t.net_review.confirmed_state=Circuit.state(t);assert.equal(Workbench.defaultGround(t),'');
t.inventory.nets.push('GND');t.net_review.roles.GND={role:'ground',selected:true};t.net_review.confirmed_state=Circuit.state(t);assert.equal(Workbench.defaultGround(t),'GND');
''')

    def test_manual_reference_and_explicit_blank_are_not_overwritten(self):
        self.node('''
t.inventory.nets.push('GND');t.dc_sources=[{id:'a',component:'U1',net:'V1',reference_net:'G',reference_component:'U1',reference_pins:['p2'],future:1},{id:'b',component:'U2',net:'V1',reference_net:''},{id:'c',component:'R1',net:'V1'}];
const rows=Workbench.rows(t);assert.equal(rows.find(r=>r.id==='a').reference_net,'G');assert.equal(rows.find(r=>r.id==='b').reference_net,'');assert.equal(rows.find(r=>r.id==='c').reference_net,'GND');
const n=Workbench.update(t,['record:a'],'kind','voltage',id);assert.equal(n.dc_sources[0].reference_net,'G');assert.equal(n.dc_sources[0].future,1);assert.equal(n.dc_sources[1].reference_net,'');
t.net_review={roles:{GND:{role:'other',selected:false}}};assert.equal(Workbench.defaultGround(t),'');
''')

    def test_selected_only_updates_preserve_ids_history_and_unknowns(self):
        self.node('''
t.dc_sources=[{id:'a',name:'A',component:'U1',net:'V1',pins:['p1'],kind:'voltage',value:'1',unit:'V',future:{x:1}},{id:'b',name:'B',component:'U2',net:'V1',pins:['p1'],kind:'voltage',value:'2',unit:'V'}];
const before=JSON.stringify(t),n=Workbench.update(t,['record:a'],'reference_net','G',id);
assert.equal(JSON.stringify(t),before);assert.deepEqual(n.dc_sources[1],t.dc_sources[1]);
assert.equal(n.dc_sources[0].id,'a');assert.equal(n.dc_sources[0].value,'1');assert.deepEqual(n.dc_sources[0].future,{x:1});
assert.deepEqual(n.dc_sources[0].reference_pins,['p2']);assert.equal(n.dc_sources[0].revisions.length,1);
''')

    def test_partial_drafts_bind_real_pins_and_never_guess_cross_component_reference(self):
        self.node('''
const key=Workbench.rows(t).find(r=>r.component==='U1'&&r.net==='V1').key;
let n=Workbench.update(t,[key],'kind','current',id),r=n.dc_sources[0];assert.equal(r.value,undefined);assert.equal(r.unit,undefined);assert.equal(r.current_direction,undefined);
assert.deepEqual(r.pins,['p1']);const key2='record:'+r.id;n=Workbench.update(n,[key2],'reference_net','G',id);assert.equal(n.dc_sources[0].reference_component,'U1');
const v2=Workbench.rows(t).find(r=>r.component==='U2'&&r.net==='V1').key;
const unresolved=Workbench.update(t,[v2],'reference_net','V2',id).dc_sources[0];assert.equal(unresolved.reference_component,'');assert.deepEqual(unresolved.reference_pins,[]);
assert.equal(Workbench.status({...unresolved,kind:'current',configured:true},t),'请选择参考器件和引脚');
''')

    def test_units_probe_type_changes_and_failed_updates_are_atomic(self):
        self.node('''
t.dc_sources=[{id:'a',name:'A',component:'U1',net:'V1',kind:'current',value:'2',unit:'A',distribution:'total',current_direction:'draw',ground_terminal:'negative'}];
for(const value of [{value:'',unit:'A'},{value:'NaN',unit:'A'},{value:'1',unit:'V'}])assert.throws(()=>Workbench.update(t,['record:a'],'magnitude',value,id));
const before=JSON.stringify(t);assert.throws(()=>Workbench.update(t,['record:a'],'reference_net','V1',id));assert.equal(JSON.stringify(t),before);
const voltage=Workbench.update(t,['record:a'],'kind','voltage',id).dc_sources[0];assert.equal(voltage.value,undefined);assert.equal(voltage.distribution,undefined);
const probe=Workbench.update(t,['record:a'],'kind','probe',id).dc_sources[0];assert.equal(probe.unit,undefined);assert.equal(probe.ground_terminal,'none');
assert.throws(()=>Workbench.update(t,['record:a'],'kind','terminal',id));assert.throws(()=>Workbench.update(t,['missing'],'kind','voltage',id));
''')

    def test_bulk_current_is_per_source_and_no_automatic_division(self):
        self.node('''
t.dc_sources=['U1','U2'].map((component,i)=>({id:String(i),name:component,component,net:'V1',kind:'current'}));
const n=Workbench.update(t,['record:0','record:1'],'magnitude',{value:'2.5',unit:'A'},id);
assert.deepEqual(n.dc_sources.map(r=>r.value),['2.5','2.5']);assert.equal(Workbench.common(n.dc_sources,'value'),'2.5');
n.dc_sources[1].value='1';assert.equal(Workbench.common(n.dc_sources,'value'),null);
assert.deepEqual(Workbench.update(n,['record:0'],'kind','none',id).dc_sources.map(r=>r.id),['1']);
''')

    def test_positive_net_rebinds_only_real_pins_and_preserves_identity(self):
        self.node('''
t.dc_sources=[{id:'a',name:'A',component:'U1',net:'V1',pins:['p1'],kind:'voltage',reference_net:'G',reference_component:'U1',reference_pins:['p2'],future:42},{id:'b',name:'B',component:'U2',net:'V1',pins:['p1']}];
const before=JSON.stringify(t),n=Workbench.update(t,['record:a'],'net','V2',id);assert.equal(n.dc_sources[0].id,'a');assert.deepEqual(n.dc_sources[0].pins,['p3']);assert.deepEqual(n.dc_sources[0].reference_pins,['p2']);assert.equal(n.dc_sources[0].future,42);assert.deepEqual(n.dc_sources[1],t.dc_sources[1]);
assert.throws(()=>Workbench.update(t,['record:a','record:b'],'net','V2',id));assert.throws(()=>Workbench.update(t,['record:a'],'net','G',id));assert.equal(JSON.stringify(t),before);
''')

    def test_csv_preview_does_not_apply_and_preserves_unrelated_rows(self):
        self.node('''
t.dc_sources=[{id:'a',name:'A',component:'U1',net:'V1',pins:['p1'],reference_net:'G',reference_component:'U1',reference_pins:['p2'],kind:'voltage',value:'1',unit:'V',future:42},{id:'b',name:'B'}];
const row={...t.dc_sources[0],value:'1.5'},text=Electrical.csv([row],Electrical.contract.dc_fields),before=JSON.stringify(t),plan=Workbench.importCSV(t,text,id);
assert.equal(JSON.stringify(t),before);assert.equal(plan.task.dc_sources[0].id,'a');assert.equal(plan.task.dc_sources[0].future,42);assert.equal(plan.task.dc_sources[0].value,'1.5');assert.deepEqual(plan.task.dc_sources[1],t.dc_sources[1]);assert.equal(plan.changes[0].action,'替换同名配置');
assert.throws(()=>Workbench.importCSV(t,Electrical.csv([{...row,pins:['missing']}],Electrical.contract.dc_fields),id));assert.equal(JSON.stringify(t),before);
''')

    def test_update_buttons_selection_undo_and_import_cancel_in_controller(self):
        harness=r'''
class Element {
 constructor(){this.value='';this.checked=false;this.disabled=false;this.hidden=false;this.open=false;this.options=[{text:'请选择',value:''}];this.dataset={};this.classList={toggle(){}};this.isConnected=true;}
 addEventListener(){} focus(){} showModal(){this.open=true;} close(){this.open=false;}
}
const nodes=new Map(),updates=['net','kind','reference_net','distribution','magnitude'].map(field=>{const e=new Element();e.dataset.update=field;return e;});
const lookup=s=>{if(!nodes.has(s))nodes.set(s,new Element());return nodes.get(s);};
const source=structuredClone(t);lookup('#task-data').textContent=JSON.stringify(source);lookup('#hide-rlc').checked=true;
globalThis.document={activeElement:lookup('#help'),getElementById:id=>lookup('#'+id),querySelector:lookup,querySelectorAll:s=>s==='[data-update]'?updates:[]};
globalThis.window={addEventListener(){}};globalThis.crypto={randomUUID:id};
'''
        # A controller fixture, not a substitute for real-browser visual acceptance.
        after=r'''
assert.equal(task.dc_sources.length,0);netFilter.add('V1');renderRows();
const device=Workbench.rows(task).find(r=>r.component==='U1'&&r.net==='V1');selected.add(device.key);paintSelection();
$('#kind').value='current';updates.find(e=>e.dataset.update==='kind').onclick();
assert.equal(task.dc_sources.length,1);assert.equal(selected.size,1);const record=task.dc_sources[0].id;
$('#reference').value='G';updates.find(e=>e.dataset.update==='reference_net').onclick();assert.equal(task.dc_sources[0].reference_component,'U1');
assert.equal(task.dc_sources[0].id,record);assert.equal(selected.size,1);
$('#undo').onclick();assert.equal(task.dc_sources[0].reference_net,undefined);assert.equal(selected.size,0);assert($('#undo').disabled);
const other=Workbench.rows(task).find(r=>r.component==='U2'&&r.net==='V1');const originalRow=JSON.stringify(task.dc_sources[0]);
updateInline({dataset:{key:other.key,inline:'kind'},value:'voltage'});assert.equal(task.dc_sources.length,2);assert.equal(JSON.stringify(task.dc_sources[0]),originalRow);
const cells=inlineCells(Workbench.rows(task).find(r=>r.id===record));assert(cells.includes('data-inline="kind"'));assert(cells.includes('Current Source'));assert(cells.includes('Terminal · 尚未实现'));assert(!cells.includes('data-pi-field-on'));assert(!inlineCells({...Workbench.rows(task).find(r=>r.id===record),unit:'<svg/onload=x>'}).includes('<svg'));
const stable=JSON.stringify(task);updateInline({dataset:{key:'record:'+record,inline:'magnitude'},value:'NaN'});assert.equal(JSON.stringify(task),stable);
const before=JSON.stringify(task);openDialog('取消测试','x');$('#close-dialog').onclick();assert.equal(JSON.stringify(task),before);
selected.add('record:'+record);$('#row-search').value='other';$('#row-search').oninput();assert.equal(selected.size,0);
const csv=Electrical.csv([{name:'imported',kind:'voltage',value:'1',unit:'V',component:'U2',net:'V1',pins:['p1'],reference_component:'U2',reference_net:'G',reference_pins:['p2']}],Electrical.contract.dc_fields);
(async()=>{await $('#file').onchange({target:{files:[{size:csv.length,arrayBuffer:async()=>new TextEncoder().encode(csv).buffer}],value:'file'}});assert($('#dialog').open);assert.equal(JSON.stringify(task),before);$('#close-dialog').onclick();assert.equal(JSON.stringify(task),before);})();
'''
        self.node(harness+UI+after)


if __name__=='__main__':unittest.main()
