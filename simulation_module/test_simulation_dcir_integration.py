"""Mounted DCIR/parent task contract, without browser or native-ANSYS claims."""
from html.parser import HTMLParser
import json
import re
import shutil
import subprocess
import unittest

from simulation_dcir_workbench import integrated_body,integrated_script,integrated_style
from simulation_frontend import CONTROLLER,render_preview
from simulation_frontend_logic import LOGIC
from simulation_model import new_task
from simulation_parameters import upgrade_task


class DCIRIntegrationTests(unittest.TestCase):
    def task(self):
        t=upgrade_task(new_task());t['design']={'sha256':'synthetic','step':'board'}
        t['layers']=[dict(id='layer',name='Metal-1',category='metal',thickness='35',unit='um',material='')]
        t['inventory']={'layers':[], 'nets':['VDD','GND'], 'components':{'U1':{'p':'VDD','g':'GND'},'U2':{'p':'VDD','g':'GND'}}}
        t['net_review']={'roles':{'VDD':{'role':'power','selected':True},'GND':{'role':'ground','selected':True}}}
        return t

    def node(self,code,syntax=False):
        node=shutil.which('node')
        if not node:self.skipTest('Node required for mounted UI contract')
        run=subprocess.run([node,'--check' if syntax else '-'],input=code,text=True,encoding='utf8',capture_output=True,timeout=20)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_actual_composition_has_one_workbench_and_no_old_batch_form(self):
        html=render_preview(self.task())
        self.assertIn('DCIRWorkbench.mount',html);self.assertNotIn('data-pi-field-on',html)
        self.assertIn("task.dc_sources=sources;changed()",CONTROLLER)
        self.assertNotIn('return piWorkspace()',CONTROLLER)
        script='\n'.join(re.findall(r'<script>(.*?)</script>',html,re.S))
        self.node(script,True)

    def test_ids_and_styles_are_scoped_and_no_network_or_download_is_added(self):
        class IDs(HTMLParser):
            def __init__(self):super().__init__();self.ids=[];self.refs=[]
            def handle_starttag(self,tag,attrs):
                a=dict(attrs)
                if 'id' in a:self.ids.append(a['id'])
                for key in ('for','list','aria-labelledby'):
                    if key in a:self.refs.append(a[key])
        parser=IDs();parser.feed(integrated_body())
        self.assertEqual(len(parser.ids),len(set(parser.ids)))
        self.assertTrue(all(i.startswith('dcir-') for i in parser.ids))
        self.assertTrue(set(parser.refs)<=set(parser.ids))
        self.assertNotIn('body{',integrated_style())
        self.assertIn('.dcir-host .grid-scroll',integrated_style())
        script=integrated_script()
        self.assertNotIn("window.addEventListener('beforeunload'",script)
        self.assertNotIn('URL.createObjectURL',script);self.assertNotIn('fetch(',script)
        self.assertNotIn('id="close-dialog"',script)

    def harness(self):
        return LOGIC+integrated_script()+r'''
const assert=require('node:assert/strict');let serial=0,changes=0,nextCalls=0;
globalThis.crypto={randomUUID:()=>String(++serial)};
globalThis.document={activeElement:null};
globalThis.window={addEventListener(){throw Error('Owned listeners must not leak across mounts');}};
class Element {
 constructor(){this.value='';this.checked=false;this.disabled=false;this.hidden=false;this.open=false;this.options=[{text:'请选择',value:''}];this.dataset={};this.classList={toggle(){}};this.isConnected=true;this.innerHTML='';this.child=null;}
 addEventListener(){} focus(){} select(){} showModal(){this.open=true;} close(){this.open=false;} setAttribute(){}
 querySelector(){return this.child||(this.child=new Element());}
}
function hostFixture(){
 const nodes=new Map(),updates=['net','reference_net','kind','distribution','magnitude'].map(field=>{const e=new Element();e.dataset.update=field;return e;});
 const lookup=s=>{if(!nodes.has(s))nodes.set(s,new Element());return nodes.get(s);};
 let cached='',rows=[];
 const host={isConnected:true,querySelector:lookup,querySelectorAll(s){
  if(s==='[data-update]')return updates;
  if(s==='[data-row]'){
   const html=lookup('#dcir-rows').innerHTML;
   if(html!==cached){cached=html;rows=[...html.matchAll(/data-row="([^"]+)"/g)].map(m=>{const e=new Element();e.dataset.row=m[1].replace(/&quot;/g,'"').replace(/&amp;/g,'&');return e;});}
   return rows;
  }
  return [];
 }};
 lookup('#dcir-hide-rlc').checked=true;
 return {host,lookup,updates};
}
'''+ 'let parent='+json.dumps(self.task())+r''';parent.net_review.confirmed_state=Circuit.state(parent);
const apply=rows=>{parent.dc_sources=rows;parent.confirmations={};changes++;};
'''

    def test_mounted_updates_undo_remount_and_detached_callbacks(self):
        self.node(self.harness()+r'''
const {host,lookup,updates}=hostFixture(),before=JSON.stringify(parent);
DCIRWorkbench.mount(host,parent,apply,()=>nextCalls++);
assert.equal(JSON.stringify(parent),before);assert.equal(changes,0);
assert(lookup('#dcir-rows').innerHTML.includes('value="GND"'));
let row=host.querySelectorAll('[data-row]')[0];row.onclick({target:{type:'td',closest:()=>null}});
lookup('#dcir-kind').value='current';updates.find(e=>e.dataset.update==='kind').onclick();
assert.equal(parent.dc_sources.length,1);assert.equal(parent.dc_sources[0].reference_net,'GND');assert.equal(changes,1);
lookup('#dcir-magnitude').value='2';lookup('#dcir-unit').value='A';updates.find(e=>e.dataset.update==='magnitude').onclick();
assert.equal(parent.dc_sources[0].value,'2');const stableId=parent.dc_sources[0].id;
parent.layers[0].thickness='999';lookup('#dcir-undo').onclick();assert.equal(parent.layers[0].thickness,'999');assert.equal(parent.dc_sources[0].id,stableId);assert.equal(parent.dc_sources[0].value,undefined);
lookup('#dcir-next').onclick();assert.equal(nextCalls,1);
const replacement=hostFixture(),saved=JSON.stringify(parent);DCIRWorkbench.mount(replacement.host,parent,apply,()=>{});assert.equal(JSON.stringify(parent),saved);
assert(replacement.lookup('#dcir-rows').innerHTML.includes('Current Source'));
const count=changes;host.isConnected=false;lookup('#dcir-kind').value='voltage';updates.find(e=>e.dataset.update==='kind').onclick();assert.equal(changes,count);assert.equal(parent.dc_sources[0].kind,'current');
''')

    def test_import_response_after_leaving_page_cannot_modify_parent(self):
        self.node(self.harness()+r'''
const {host,lookup}=hostFixture();DCIRWorkbench.mount(host,parent,apply,()=>{});
let complete;const bytes=new Promise(resolve=>complete=resolve);
const pending=lookup('#dcir-file').onchange({target:{files:[{size:1,arrayBuffer:()=>bytes}],value:'selected'}});
host.isConnected=false;complete(new TextEncoder().encode('bad,csv').buffer);
(async()=>{await pending;assert.equal(changes,0);assert.equal(parent.dc_sources.length,0);assert(!lookup('#dcir-dialog').open);})();
''')


if __name__=='__main__':unittest.main()
