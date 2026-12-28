"""Draft protocol, browser logic and parser checks, without browser/native execution."""
import copy
import json
import shutil
import subprocess
import unittest
from simulation_frontend import CONTROLLER,sample_task,render_preview,BOOTSTRAP
from simulation_frontend_logic import LOGIC
from simulation_frontend_bridge import BRIDGE,OFFLINE_BRIDGE
from simulation_circuit_ui import SCRIPT
from simulation_parameters import upgrade_task,parameter_catalog
from simulation_io import load_task
from simulation_model import new_task,confirm,operation_plan,snapshot,fingerprint


class SimulationFrontendTests(unittest.TestCase):
    def test_current_model_default_roundtrip_and_preflight_without_native_launch(self):
        from simulation_native_ui import SCRIPT as native_script
        task=upgrade_task(new_task());task['execution'].pop('current_parallel_ohm')
        code=LOGIC+'\nconst seed='+json.dumps(task)+';\n'
        start=native_script[native_script.index('async function startNative('):native_script.index('function bindNative(')]
        bind=native_script[native_script.index('function bindNative('):]
        self.node(code+'''
const assert=require('node:assert/strict'),C=SimCore,task=C.normalize(seed);
assert.equal(task.execution.current_parallel_ohm,'50000000');assert(!Object.hasOwn(seed.execution,'current_parallel_ohm'));
task.dc_sources=[{kind:'current'}];task.execution.via_plating_um='25';task.execution.timeout_s='3600';
assert.deepEqual(C.nativeExecutionProblems(task),[]);
task.execution.current_parallel_ohm='';assert(C.nativeExecutionProblems(C.normalize(task)).some(p=>p.field==='current_parallel_ohm'));
const nativeState={busy:false,preview:{}},button={};let page=5,calls=0;
function notice(){}function renderPage(){}function changed(){}function all(){return []}
function $(id){return id==='#native-default-resistance'?button:null;}
async function bridgeAPI(){calls++;throw Error('must not submit');}
'''+start+bind+'''
(async()=>{await startNative('dcir_preview');assert.equal(calls,0);assert.equal(page,4);assert.equal(nativeState.preview,null);
bindNative();button.onclick();assert.equal(task.execution.current_parallel_ohm,'50000000');assert(task.parameter_sources['execution.current_parallel_ohm'].includes('默认'));
task.execution.current_parallel_ohm='7000000';assert.equal(C.normalize(task).execution.current_parallel_ohm,'7000000');assert.deepEqual(C.nativeExecutionProblems(task),[]);
task.execution.current_parallel_ohm='';task.dc_sources=[];assert.deepEqual(C.nativeExecutionProblems(task),[]);
})().catch(e=>{console.error(e);process.exitCode=1});
''')

    def test_default_materials_preserve_edits_and_missing_mask_uses_18um(self):
        code=CONTROLLER[CONTROLLER.index('function applyDefaultStackMaterials('):CONTROLLER.index('function materialChoices(')]
        self.node("""const assert=require('node:assert/strict');
const task={materials:{}};
function libraryData(){return {materials:Object.fromEntries(['copper','FR4_epoxy','SolderMask'].map(name=>[name,{id:name,name,library_status:'scalar'}]))};}
"""+code+"""
const rows=[{category:'metal',thickness:'35'},{category:'dielectric',material:'user',thickness:'100'},{category:'solder_mask',thickness:''},{category:'solder_mask',thickness:'25'}];
applyDefaultStackMaterials(rows);assert.equal(rows[0].material,'copper');assert.equal(rows[1].material,'user');assert.equal(rows[2].material,'SolderMask');assert.equal(rows[2].thickness,'18');assert.equal(rows[3].thickness,'25');
rows[0].material='';applyDefaultStackMaterials(rows);assert.equal(rows[0].material,'');assert.equal(task.materials.copper.category,'metal');
""")

    def test_source_failure_preserves_structured_diagnostic_for_copy_and_export(self):
        code=BRIDGE[BRIDGE.index('async function bridgePoll('):BRIDGE.index('function chooseSource(')]
        self.node("""const assert=require('node:assert/strict');
const bridgeState={job:'j',input:{},busy:true};let page=0,renders=0;
async function bridgeAPI(){return {state:'failed',phase:'读取器件',error:{code:'ODB_SOURCE_ERROR',message:'具体原因',diagnostic_files:['response.json']}};}
function renderPage(){renders++;}function notice(){}
"""+code+"""
(async()=>{await bridgePoll('j');assert.equal(bridgeState.busy,false);assert.equal(bridgeState.diagnostics.code,'ODB_SOURCE_ERROR');assert.equal(bridgeState.error,'具体原因');assert.equal(renders,1);})().catch(e=>{console.error(e);process.exitCode=1});
""")
        self.assertIn('source-copy-error',BRIDGE);self.assertIn('source-export-diagnostic',BRIDGE)

    def test_import_preflight_prevents_double_click_and_releases_after_ambiguous_choice(self):
        code=BRIDGE[BRIDGE.index("$('#read-source').onclick="):BRIDGE.index("$('#cancel-source').onclick=")]
        self.node('''const assert=require('node:assert/strict');const button={};function $(id){return button;}
const bridgeState={busy:false,input:{path:'E:/parent'}};let calls=0,release;
function resolveDesign(){calls++;return new Promise(r=>{release=r});}function renderPage(){}
'''+code+'''
(async()=>{const first=button.onclick();await button.onclick();assert.equal(calls,1);assert.equal(bridgeState.busy,true);release(false);await first;assert.equal(bridgeState.busy,false);})().catch(e=>{console.error(e);process.exitCode=1});''')

    def test_design_discovery_preserves_step_and_never_picks_first_of_many(self):
        code=BRIDGE[BRIDGE.index('function chooseSource('):BRIDGE.index('function bindBridge(){')]
        self.node('''const assert=require('node:assert/strict');
const bridgeState={input:{path:'E:/board.zip',step:'PCB2'},result:{keep:true}};
let candidates=['E:/board.zip'],html='';
async function bridgeAPI(){return {candidates};}
function renderPage(){} function esc(v){return v;} function all(){return [];}
function modal(title,content){html=content;}
'''+code+'''
(async()=>{
assert.equal(await resolveDesign('E:/board.zip'),true);
assert.equal(bridgeState.input.step,'PCB2');assert.deepEqual(bridgeState.result,{keep:true});
candidates=['E:/one.zip','E:/two.zip'];
assert.equal(await resolveDesign('E:/parent'),false);
assert.equal(bridgeState.input.path,'E:/board.zip');assert.ok(html.includes('E:/two.zip'));
candidates=['E:/unpacked/odb'];await resolveDesign('E:/unpacked');
assert.equal(bridgeState.input.path,'E:/unpacked/odb');assert.equal(bridgeState.input.step,'');
})().catch(e=>{console.error(e);process.exitCode=1});''')

    def test_legacy_browser_bootstrap_before_task_initialization(self):
        self.node('globalThis.window={addEventListener(){}};globalThis.structuredClone=undefined;'+BOOTSTRAP+'\n'+LOGIC+'\nconst t=SimCore.normalize('+json.dumps(sample_task())+');if(!t.layers.length)throw Error("startup");const x=structuredClone({a:undefined,b:NaN,c:[{v:1}]});if(x.a!==undefined||!Number.isNaN(x.b))throw Error("loss");x.c[0].v=2;')
        page=render_preview(sample_task());self.assertLess(page.index(BOOTSTRAP),page.index('const SimCore'))
    def node(self,code,syntax=False):
        node=shutil.which('node')
        if not node:self.skipTest('Node is required for frontend JavaScript acceptance')
        result=subprocess.run([node,'--check' if syntax else '-'],input=code,text=True,encoding='utf8',capture_output=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr)

    def js(self,body):
        self.node(LOGIC+'\nconst assert=require("node:assert/strict");\nconst seed='+json.dumps(sample_task())+
                  ';const catalog='+json.dumps(parameter_catalog())+';\n'+body)

    def test_v1_upgrade_preserves_unknown_fields_and_invalidates_confirmation(self):
        old=new_task();old['future']={'nested':[1]};old['confirmations']={'task':{'sha256':'old'}}
        before=copy.deepcopy(old);new=upgrade_task(load_task(old))
        self.assertEqual(old,before);self.assertEqual(new['future'],old['future'])
        self.assertEqual(new['schema_version'],2);self.assertEqual(new['confirmations'],{})
        self.assertEqual(new['migration']['from_version'],1)

    def test_v2_round_trip_and_new_fields_cannot_be_silently_applied(self):
        task=sample_task();task['execution']['cores']=4;task['boundaries']['region']='open'
        task['future']={'x':3};restored=load_task(json.loads(json.dumps(task)))
        self.assertEqual(restored,task)
        for callback in (lambda:operation_plan(task),lambda:confirm(task,'task')):
            with self.assertRaisesRegex(ValueError,'v2'):callback()
        for key in ('execution','boundaries','parameter_modes','component_rules'):
            altered=copy.deepcopy(task);altered[key]=[{}] if key!='component_rules' else {'bad':True}
            with self.assertRaises(ValueError):load_task(altered)

    def test_engineering_fingerprint_includes_new_sections(self):
        task=sample_task();base=fingerprint(snapshot(task,'task'))
        for key in ('execution','boundaries','project','parameter_modes','parameter_sources'):
            changed=copy.deepcopy(task);changed[key]['new']='value'
            self.assertNotEqual(fingerprint(snapshot(changed,'task')),base)
        changed=copy.deepcopy(task);changed['notes']='a note';changed['view']={'scaled':True}
        self.assertEqual(fingerprint(snapshot(changed,'task')),base)

    def test_javascript_syntax_and_parameter_catalog(self):
        self.node(LOGIC+CONTROLLER,syntax=True)
        fields=parameter_catalog();self.assertEqual(len({p['key'] for p in fields}),len(fields))
        self.assertTrue(all(p['native']=='unimplemented' for p in fields))
        html=render_preview(sample_task());self.assertIn('自定义叠层文件输入',html)
        self.assertIn('叠层配置数据来源',html);self.assertIn('解析服务待接入',html)

    def test_live_bridge_syntax_and_source_rows_do_not_invent_values(self):
        self.node(LOGIC+BRIDGE+SCRIPT+CONTROLLER,syntax=True)
        self.node(LOGIC+OFFLINE_BRIDGE+SCRIPT+CONTROLLER,syntax=True)
        code=BRIDGE[BRIDGE.index('function sourceRows('):BRIDGE.index('function bridgeSummary(')]
        self.node('const assert=require("node:assert/strict");\n'+code+r'''
const inv={design_sha256:'abc123',step:'pcb',layers:[{id:'odb:1',name:'Top',category:'metal',source:{file:'matrix/matrix',line:2}}]};
const rows=sourceRows(inv);assert.equal(rows[0].thickness,'');assert.equal(rows[0].material,'');assert.equal(rows[0].status,'missing');assert.equal(rows[0].source.record_id,'odb:1');assert.deepEqual(sourceRows(inv),rows);
inv.layers[0].thickness_um=40;inv.layers[0].thickness_status='valid';assert.equal(sourceRows(inv)[0].thickness,'40');assert.equal(sourceRows(inv)[0].status,'valid');
inv.layers[0].thickness_status='candidate';assert.equal(sourceRows(inv)[0].status,'candidate');assert.equal(sourceRows(inv)[0].material,'');
''')

    def test_restore_design_thickness_by_identity_preserves_other_parameters(self):
        self.js(r'''
const t=structuredClone(seed);t.design={sha256:'sha',step:'pcb'};t.inventory={origin:'odb_source_verified',design_sha256:'sha',step:'pcb',layers:[{id:'original',thickness_um:40,thickness_status:'candidate',thickness_source:{attribute:'.copper_weight'}}]};
t.layers=[{id:'edited',name:'Renamed',category:'metal',thickness:99,unit:'um',material:'keep',status:'manual',future:7,source:{kind:'odb_source',record_id:'original',design_sha256:'sha',step:'pcb'}}];t.mapping={edited:'original'};t.confirmations={stack:{value:1}};
const before=JSON.stringify(t),plan=SimCore.restoreSourceThickness(t),r=plan.task.layers[0];assert.equal(JSON.stringify(t),before);assert.equal(r.thickness,'40');assert.equal(r.status,'candidate');assert.equal(r.acknowledged,false);assert.equal(r.material,'keep');assert.equal(r.name,'Renamed');assert.equal(r.future,7);assert.deepEqual(plan.task.mapping,t.mapping);assert.deepEqual(plan.task.confirmations,{});assert.equal(r.edit_history[0].before.thickness,99);
assert.equal(SimCore.restoreSourceThickness(plan.task).changes.length,0);assert(SimCore.layerProblems(plan.task).some(m=>m.includes('尚未经用户确认')));
''')

    def test_restore_does_not_guess_missing_copied_or_stale_source_rows(self):
        self.js(r'''
const t=structuredClone(seed);t.design={sha256:'sha',step:'pcb'};t.inventory={origin:'odb_source_verified',design_sha256:'sha',step:'pcb',layers:[{id:'a',thickness_um:null},{id:'b',thickness_um:NaN}]};
t.layers=[{id:'1',thickness:'50',unit:'um',source:{kind:'odb_source',record_id:'a',design_sha256:'sha',step:'pcb'}},{id:'2',thickness:'60',unit:'um',source:{kind:'manual_copy',original:{record_id:'a'}}},{id:'3',source:{kind:'odb_source',record_id:'b',design_sha256:'sha',step:'pcb'}}];
const p=SimCore.restoreSourceThickness(t);assert.equal(p.changes.length,0);assert.equal(p.skipped.length,3);assert.equal(p.task.layers[0].thickness,'50');assert.equal(p.task.layers[1].thickness,'60');
t.inventory.origin='external_unverified';assert.throws(()=>SimCore.restoreSourceThickness(t));t.inventory.origin='odb_source_verified';t.design.step='another';assert.throws(()=>SimCore.restoreSourceThickness(t));
''')

    def test_one_click_mapping_prefers_source_identity_and_preserves_existing_edits(self):
        self.js(r'''
const t=structuredClone(seed);t.design={sha256:'sha',step:'pcb'};t.inventory={design_sha256:'sha',step:'pcb',multizone:false,layers:[{id:'a',name:'Top',category:'metal',order:0},{id:'b',name:'Core',category:'dielectric',order:1}]};
t.layers=[{id:'s1',name:'Renamed',category:'metal',source:{kind:'odb_source',design_sha256:'sha',step:'pcb',record_id:'a'}},{id:'s2',name:'Core',category:'dielectric',future:7}];t.mapping={s2:'b'};t.confirmations={task:{old:true}};
const original=JSON.stringify(t),p=SimCore.planLayerMapping(t);assert.equal(JSON.stringify(t),original);assert.equal(p.task.mapping.s1,'a');assert.equal(p.task.mapping.s2,'b');assert.equal(p.preserved.length,1);assert.equal(p.changes[0].reason,'设计源层ID一致');assert.equal(p.task.layers[1].future,7);assert.deepEqual(p.task.confirmations,{});
assert.equal(SimCore.planLayerMapping(p.task).changes.length,0);
''')

    def test_one_click_mapping_uses_unique_names_without_fuzzy_or_positional_matching(self):
        self.js(r'''
const t=structuredClone(seed);t.inventory={multizone:false,layers:[{id:'a',name:' TOP ',category:'metal',order:0},{id:'b',name:'Core',category:'dielectric',order:1}]};t.layers=[{id:'x',name:'top',category:'metal'},{id:'y',name:'Core',category:'metal'},{id:'z',name:'TOP_1',category:'metal'}];t.mapping={};
const p=SimCore.planLayerMapping(t);assert.deepEqual(p.task.mapping,{x:'a'});assert.equal(p.unresolved.length,2);
t.inventory.layers.push({id:'c',name:'top',category:'metal',order:2});assert.equal(SimCore.planLayerMapping(t).changes.length,0);
''')

    def test_one_click_mapping_never_assigns_competing_targets_or_stale_source_identity(self):
        self.js(r'''
const t=structuredClone(seed);t.design={sha256:'new',step:'pcb'};t.inventory={design_sha256:'new',step:'pcb',layers:[{id:'a',name:'Top',category:'metal',order:0}]};t.layers=[{id:'x',name:'Top',category:'metal'},{id:'y',name:'Top',category:'metal'}];t.mapping={};
assert.equal(SimCore.planLayerMapping(t).changes.length,0);t.mapping={x:'a'};assert.equal(SimCore.planLayerMapping(t).changes.length,0);
t.mapping={};t.layers=[{id:'x',name:'Top',category:'metal',source:{kind:'odb_source',design_sha256:'old',step:'pcb',record_id:'a'}}];assert.equal(SimCore.planLayerMapping(t).changes.length,0);
''')

    def test_one_click_mapping_rejects_crossing_but_keeps_explicit_reverse_direction(self):
        self.js(r'''
const t=structuredClone(seed);t.inventory={multizone:false,layers:[{id:'a',name:'A',category:'metal',order:0},{id:'b',name:'B',category:'metal',order:1},{id:'c',name:'C',category:'metal',order:2}]};t.mapping={};t.layers=['A','C','B'].map(n=>({id:n,name:n,category:'metal'}));
let p=SimCore.planLayerMapping(t);assert.equal(p.changes.length,0);assert.deepEqual(p.task.mapping,{});assert.equal(p.unresolved.length,3);
t.layers.reverse();t.layers=['C','B','A'].map(n=>({id:n,name:n,category:'metal'}));p=SimCore.planLayerMapping(t);assert.equal(p.changes.length,3);assert(!p.issues.includes('层映射方向交叉'));
''')

    def test_mapping_completion_is_independent_of_region_answer_and_native_execution(self):
        self.js(r'''
const t=structuredClone(seed);t.inventory={multizone:null,layers:t.layers.map((r,i)=>({id:'x'+i,name:r.name,category:r.category,order:i}))};t.mapping=Object.fromEntries(t.layers.map((r,i)=>[r.id,'x'+i]));
assert(SimCore.mappingReview(t).complete);assert.deepEqual(SimCore.mappingProblems(t),[]);assert(SimCore.mappingReview(t).rows.every(r=>r.label==='已匹配'));
const issues=SimCore.draftIssues(t,catalog);for(const value of [true,false,null]){t.inventory.multizone=value;assert(SimCore.mappingReview(t).complete);assert.deepEqual(SimCore.draftIssues(t,catalog),issues);}assert.equal(SimCore.regionProblems,undefined);assert(!SimCore.capabilityIssues(t).some(p=>p.page===2));assert(SimCore.capabilityIssues(t).some(p=>p.message.includes('后续程序能力')));
''')

    def test_mapping_rows_show_actionable_errors_instead_of_an_indefinite_pending_status(self):
        self.js(r'''
const t=structuredClone(seed);t.inventory={layers:[{id:'a',category:'metal',order:0},{id:'b',category:'dielectric',order:1}]};t.layers=[{id:'x',name:'X',category:'metal'},{id:'y',name:'Y',category:'metal'}];t.mapping={x:'a',y:'a'};
let p=SimCore.mappingReview(t);assert(!p.complete);assert(p.rows.every(r=>!r.matched&&r.label.includes('重复')));
t.mapping={x:'b',y:'gone'};p=SimCore.mappingReview(t);assert(p.rows[0].label.includes('类别'));assert(p.rows[1].label.includes('重新选择'));
t.mapping={};p=SimCore.mappingReview(t);assert(p.rows.every(r=>r.label.includes('一键配置')));
''')

    def test_actual_mapping_page_has_completion_without_region_question(self):
        start=CONTROLLER.index('function mapping(){');end=CONTROLLER.index('function autoLayerMapping(',start)
        self.node(LOGIC+'\nconst assert=require("node:assert/strict"),task='+json.dumps(sample_task())+r''';
const C=SimCore,esc=v=>String(v??''),selectField=(label,value,options)=>label+JSON.stringify(options),panel=(name,body)=>name+body,sourceMappingPanel=()=>'',componentPanel=()=>'',options=()=>'';
task.inventory={multizone:null,layers:task.layers.map((r,i)=>({id:'x'+i,name:r.name,category:r.category,order:i}))};task.mapping=Object.fromEntries(task.layers.map((r,i)=>[r.id,'x'+i]));
'''+CONTROLLER[start:end]+r'''
const html=mapping();assert(html.includes('层映射已完成'));assert(html.includes('已匹配'));assert(!html.includes('待核验'));assert(!html.includes('单区域叠层状态尚未确认'));assert(!html.includes('stack-region-choice'));assert(!html.includes('内部结构是否'));assert(!html.includes('单区域'));assert(html.includes('无需逐层确认'));
''')

    def test_reread_preserves_history_without_using_it_to_override_source_metadata(self):
        start=BRIDGE.index('function bindBridge(){if(!bridgeConfig)');end=BRIDGE.index('function sourceMappingPanel(){const inv=',start)
        self.node(LOGIC+'\nconst assert=require("node:assert/strict");let task='+json.dumps(sample_task())+r''';
const C=SimCore,nodes=new Map(),$=k=>{if(!nodes.has(k))nodes.set(k,{});return nodes.get(k)},bridgeConfig={},confirm=()=>true,changed=()=>{},show=()=>{},notice=()=>{},netUI={};let fileToken=0;
task.design={sha256:'same',step:'pcb'};task.inventory={stack_region_review:{answer:'single',design_sha256:'same',step:'pcb'}};
const bridgeState={input:{},result:{design:{sha256:'same'},inventory:{origin:'odb_source_verified',design_sha256:'same',step:'pcb',multizone:null,layers:[]}}};
'''+BRIDGE[start:end]+r'''
bindBridge();$('#adopt-source').onclick();assert.equal(task.inventory.multizone,null);assert.equal(task.inventory.stack_region_review.answer,'single');
bridgeState.result={design:{sha256:'different'},inventory:{origin:'odb_source_verified',design_sha256:'different',step:'pcb',multizone:null,layers:[]}};$('#adopt-source').onclick();assert.equal(task.inventory.multizone,null);assert(!task.inventory.stack_region_review);
''')

    def test_csv_quotes_bom_errors_and_structural_success_not_valid_measurement(self):
        self.js(r'''
const parsed=SimCore.csv('\uFEFFname,notes\r\n"A,B","line1\nline2 ""quoted"""\r\n');
assert.equal(SimCore.decodeText(new TextEncoder().encode('中文')),'中文');assert.throws(()=>SimCore.decodeText(new Uint8Array([0xff,0xfe])));
assert.equal(parsed.rows[0].name,'A,B');assert.equal(parsed.rows[0].notes,'line1\nline2 "quoted"');
for(const value of ['a,a\n1,2','a,b\n1','a\n"unclosed','a\n"x"oops'])assert.throws(()=>SimCore.csv(value));
let serial=0;const rows=SimCore.layerImport('name,category,thickness,unit,material,notes\nM1,metal,,um,missing,check','layers.csv',()=>String(++serial));
assert.equal(rows.length,1);assert.equal(rows[0].source.row,2);
const t=SimCore.normalize(seed);const oldMaterials=structuredClone(t.materials);t.mapping={old:'target'};t.confirmations={x:1};SimCore.replaceLayers(t,rows);
assert.deepEqual(t.materials,oldMaterials);assert.deepEqual(t.mapping,{});assert.deepEqual(t.confirmations,{});assert(SimCore.layerProblems(t).length>0);
''')

    def test_units_elevation_order_and_mapping_do_not_rename_or_guess(self):
        self.js(r'''
const rows=[{id:'m1',name:'Metal-1',thickness:'1',unit:'mil',category:'metal'},{id:'d1',name:'Dielectric-1',thickness:'100',unit:'um',category:'dielectric'}];
const z=SimCore.elevations(rows);assert.equal(z.m1.bottom,100);assert.equal(z.m1.top,125.4);assert.equal(z.d1.bottom,0);
SimCore.convert(rows[0],'mm');assert.equal(rows[0].thickness,'0.0254');assert(Math.abs(SimCore.um(rows[0])-25.4)<1e-10);
SimCore.move(rows,'m1',1);assert.equal(rows[1].id,'m1');assert.equal(rows[1].name,'Metal-1');
const t=SimCore.normalize(seed);t.inventory={multizone:false,layers:t.layers.map((r,i)=>({id:'x'+i,category:r.category,order:i}))};t.mapping=Object.fromEntries(t.layers.map((r,i)=>[r.id,'x'+i]));assert.deepEqual(SimCore.mappingProblems(t),[]);
t.mapping[t.layers[0].id]='x1';assert(SimCore.mappingProblems(t).some(s=>s.includes('重复')));
assert.equal(SimCore.um({thickness:'Infinity',unit:'um'}),null);
''')

    def test_defaults_conditional_fields_and_no_fake_native_readiness(self):
        self.js(r'''
const t=SimCore.normalize(seed), p=catalog.find(p=>p.key==='execution.cores');
assert.equal(SimCore.parameterProblem(t,p),'未配置');t.parameter_modes[p.key]='version_default';assert(SimCore.parameterProblem(t,p).includes('待目标'));
t.parameter_modes[p.key]='explicit';t.execution.cores='1.5';assert(SimCore.parameterProblem(t,p));t.execution.cores='4';assert.equal(SimCore.parameterProblem(t,p),'');
t.task_type='si';t.boundaries.extent='full_board';assert(!SimCore.applicable(t,catalog.find(p=>p.key==='boundaries.cutout')));
t.boundaries.extent='cutout';assert(SimCore.applicable(t,catalog.find(p=>p.key==='boundaries.cutout')));
t.inventory={origin:'synthetic',layers:[],nets:[],components:{}};assert(SimCore.issues(t,catalog).some(p=>p.message.includes('原生核验')));
const snapshot=SimCore.snapshot(t);t.view={scaled:true};t.notes='view note';assert.deepEqual(SimCore.snapshot(t),snapshot);
t.layers[1].status='candidate';assert(SimCore.layerProblems(t).some(s=>s.includes('未经用户确认')));t.layers[1].acknowledged=true;assert(!SimCore.layerProblems(t).some(s=>s.includes('未经用户确认')));
''')

    def test_multi_connections_require_exact_pins_and_proper_reference(self):
        self.js(r'''
const t=SimCore.normalize(seed);t.inventory={nets:['V','G','P','N'],components:{U:{'1':'V','2':'G','3':'P','4':'N'}}};
const r={id:'source',name:'source',kind:'voltage',value:'1',unit:'V',ground_terminal:'negative',net:'V',component:'U',pins:['1'],reference_net:'G',reference_component:'U',reference_pins:['2']};
t.dc_sources=[r];assert.deepEqual(SimCore.electricalProblems(t),[]);
t.dc_sources.push({...r,id:'probe',name:'probe',kind:'probe',ground_terminal:'none'});assert.deepEqual(SimCore.electricalProblems(t),[]);
t.dc_sources[1].pins=['not-real'];assert(SimCore.electricalProblems(t).length);
t.task_type='si';t.setup.output_basis='single_ended';t.si_ports=[{...r,id:'port',name:'port',mode:'single',net:'P',pins:['3'],impedance_ohm:'50',port_number:1,port_type:'circuit',deembed:'off',renormalize:'off'}];
assert.deepEqual(SimCore.electricalProblems(t),[]);t.si_ports[0].mode='differential';assert(SimCore.electricalProblems(t).length);

''')

    def test_untrusted_task_shapes_rejected_before_mutation(self):
        self.js(r'''
const before=structuredClone(seed);SimCore.normalize(seed);assert.deepEqual(seed,before);
for(const patch of [{schema_version:99},{inventory:{components:{bad:[]}}},{materials:{bad:null}},{materials:{bad:{frequency_table:[null]}}},{layers:[{id:'x',name:'x'},{id:'x',name:'y'}]},{mapping:[]},{execution:[]},{task_type:'unknown'}])assert.throws(()=>SimCore.normalize({...seed,...patch}));
const untrusted=SimCore.normalize({...seed,inventory:{origin:'native_verified',layers:[]}});assert.equal(untrusted.inventory.origin,'external_unverified');
''')

    def test_wizard_display_units_preserve_source_until_actual_edit(self):
        self.js(r'''
const t=SimCore.normalize(seed),before=structuredClone(t),r=t.layers[1];
assert.equal(SimCore.displayedThickness(r,'mm'),'0.035');
assert.equal(SimCore.displayedThickness(r,'um'),'35');assert.deepEqual(t,before);
const raw=structuredClone(r.source),id=r.id;
SimCore.editDisplayedThickness(r,'0.04','mm');assert.equal(r.unit,'um');assert.equal(r.thickness,'40');assert.equal(r.id,id);assert.deepEqual(r.source,raw);
const edited=structuredClone(r);for(const value of ['-1','Infinity','bad']){assert.throws(()=>SimCore.editDisplayedThickness(r,value,'mm'));assert.deepEqual(r,edited);}
const mil={id:'mil',thickness:'1',unit:'mil',source:{raw:'original'}};
SimCore.editDisplayedThickness(mil,'0.0508','mm');assert.equal(mil.thickness,'2');assert.equal(mil.unit,'mil');
assert.equal(SimCore.displayLength(null,'mm'),'—');
''')

    def test_wizard_section_normalized_and_proportional_geometry_are_view_only(self):
        self.js(r'''
const before=structuredClone(seed),a=SimCore.sectionBands(seed.layers,false),b=SimCore.sectionBands(seed.layers,true);
assert.deepEqual(seed,before);assert.equal(a.bands.length,seed.layers.length);
assert(a.bands.every(r=>Math.abs(r.height-a.bands[0].height)<1e-10));
assert(Math.abs(b.bands[1].height/b.bands[4].height-35/750)<1e-10);
for(let i=1;i<a.bands.length;i++)assert.equal(a.bands[i].y,a.bands[i-1].y+a.bands[i-1].height);
assert.deepEqual(a.bands.map(r=>r.id),seed.layers.map(r=>r.id));
assert.equal(SimCore.sectionBands([],false).bands.length,0);
''')

    def test_wizard_render_filters_do_not_remove_records_or_change_selection(self):
        # Execute the actual pure render functions, without a DOM/browser or native app.
        renderers=CONTROLLER[CONTROLLER.index('function libraryData('):CONTROLLER.index('function mapping(')]
        form_helpers=CONTROLLER[CONTROLLER.index('function input('):CONTROLLER.index('function paramHTML(')]
        escape=CONTROLLER[CONTROLLER.index('const esc='):CONTROLLER.index('const catalog=')]
        options=CONTROLLER[CONTROLLER.index('const options='):CONTROLLER.index('function notice(')]
        self.js(escape+options+form_helpers+renderers+r'''
const C=SimCore,task=SimCore.normalize(seed),selected=task.layers[1].id;
const catNames={metal:'金属',dielectric:'介质',solder_mask:'阻焊'};
const view={scaled:false,hidden:new Set(),unit:'mm',filter:'dielectric',labels:true,elevations:true};
const before=structuredClone(task),html=layers();
const ids=[...html.matchAll(/<tr data-layer="([^"]+)"/g)].map(m=>m[1]);
assert.deepEqual(ids,task.layers.filter(r=>r.category==='dielectric').map(r=>r.id));
assert(html.includes('仍编辑该层'));assert(html.includes('顺序叠压'));assert(html.includes('统一显示单位'));
assert(html.includes('编辑选中层'));assert(html.includes('确认采用候选'));assert(html.includes('data-layer-action="insert-after"'));
assert.equal((html.match(/id="ack-layer"/g)||[]).length,1);assert.deepEqual(task,before);
task.layers[0].thickness='';assert(layers().includes('已知厚度合计'));
task.layers[1].name='<img src=x>';const unsafe=properties();assert(!unsafe.includes('<img src=x>'));assert(unsafe.includes('&lt;img'));
''')

    def test_symmetric_thickness_uses_physical_order_and_each_source_unit(self):
        self.js(r'''
const t=SimCore.normalize(seed),a=t.layers[1],b=t.layers[7],center=t.layers[4],original=structuredClone(t);
b.thickness=String(35/25.4);b.unit='mil';const before=structuredClone(t);
const plan=SimCore.planLayerEdit(t,[a.id],{thickness:{value:'0.04',unit:'mm'}},true);
assert.deepEqual(t,before);assert.equal(plan.changes.length,2);
assert.equal(plan.task.layers[1].thickness,'40');assert.equal(plan.task.layers[7].unit,'mil');assert(Math.abs(SimCore.um(plan.task.layers[7])-40)<1e-9);
assert.deepEqual(plan.task.layers.map(r=>r.id),t.layers.map(r=>r.id));assert.deepEqual(plan.task.layers.map(r=>r.name),t.layers.map(r=>r.name));
assert.deepEqual(plan.task.layers.map(r=>r.source),t.layers.map(r=>r.source));assert.equal(plan.task.layers[2].thickness,t.layers[2].thickness);
const one=SimCore.planLayerEdit(t,[center.id],{thickness:{value:'0.8',unit:'mm'}},true);assert.equal(one.changes.length,1);assert.equal(one.task.layers[4].edit_history.length,1);
const both=SimCore.planLayerEdit(t,[a.id,b.id],{thickness:{value:'0.04',unit:'mm'}},true);assert.equal(both.changes.length,2);assert.equal(both.task.layers[7].edit_history.length,1);
const independent=SimCore.planLayerEdit(t,[a.id],{thickness:{value:'0.05',unit:'mm'}},false);assert.equal(independent.changes.length,1);assert.deepEqual(independent.task.layers[7],t.layers[7]);
''')

    def test_symmetric_material_changes_preserve_unselected_aliases_and_unknown_fields(self):
        self.js(r'''
const t=SimCore.normalize(seed),a=t.layers[1],b=t.layers[7];t.future={keep:true};a.future={unknown:'preserve'};
t.materials['material-'+a.id]={...t.materials.cu,name:'Shared previous custom'};a.material='material-'+a.id;t.layers[3].material=a.material;
const before=structuredClone(t),plan=SimCore.planLayerEdit(t,[a.id],{material:{conductivity_s_m:'57000000'}},true);
assert.deepEqual(t,before);assert.equal(plan.changes.length,2);
assert.equal(plan.task.materials[plan.task.layers[1].material].conductivity_s_m,'57000000');assert.equal(plan.task.materials[plan.task.layers[7].material].conductivity_s_m,'57000000');
assert.deepEqual(plan.task.layers[3],t.layers[3]);assert.deepEqual(plan.task.materials[t.layers[3].material],t.materials[t.layers[3].material]);
assert.deepEqual(plan.task.future,t.future);assert.deepEqual(plan.task.layers[1].future,t.layers[1].future);assert.notEqual(plan.task.layers[1].material,plan.task.layers[7].material);
assert.equal(plan.task.layers[1].edit_history[0].before.material_values.name,'Shared previous custom');
''')

    def test_bulk_edit_is_atomic_and_does_not_modify_unchecked_fields(self):
        self.js(r'''
const t=SimCore.normalize(seed);t.confirmations={old:'confirmed'};const ids=[t.layers[1].id,t.layers[3].id],before=structuredClone(t);
const plan=SimCore.planLayerEdit(t,ids,{layer:{'etch.enabled':'on','etch.factor':'2'}},false);
assert.deepEqual(t,before);assert.equal(plan.changes.length,2);assert.deepEqual(plan.task.confirmations,{});
for(const i of [1,3]){assert.deepEqual(plan.task.layers[i].etch,{enabled:'on',factor:'2'});assert.equal(plan.task.layers[i].thickness,t.layers[i].thickness);assert.equal(plan.task.layers[i].material,t.layers[i].material);}
assert.deepEqual(plan.task.layers[7],t.layers[7]);
for(const [badIds,patch] of [[ids,{}],[ids,{layer:{name:'must-not-rename'}}],[[ids[0],t.layers[2].id],{layer:{'etch.enabled':'on'}}],[ids,{thickness:{value:'-1',unit:'mm'}}],[ids,{layer:{material:'resin'}}]]){
 assert.throws(()=>SimCore.planLayerEdit(t,badIds,patch,false));assert.deepEqual(t,before);
}
''')

    def test_symmetric_invalid_structure_and_single_mask_are_not_guessed(self):
        self.js(r'''
const t=SimCore.normalize(seed),broken=structuredClone(t);broken.layers.splice(3,1);assert.throws(()=>SimCore.symmetryPairs(broken.layers));
const oneMask=structuredClone(t);oneMask.layers.pop();const pairs=SimCore.symmetryPairs(oneMask.layers);assert.equal(pairs.get(oneMask.layers[1].id),oneMask.layers.at(-1).id);
const before=structuredClone(oneMask);assert.throws(()=>SimCore.planLayerEdit(oneMask,[oneMask.layers[0].id],{thickness:{value:'0.02',unit:'mm'}},true));assert.deepEqual(oneMask,before);
const masks=SimCore.planLayerEdit(t,[t.layers[0].id],{thickness:{value:'0.03',unit:'mm'}},true);assert.equal(masks.changes.length,2);assert.equal(masks.task.layers.at(-1).thickness,'30');
''')

    def test_ctrl_shift_selection_uses_visible_rows_without_reordering_physical_stack(self):
        self.js(r'''
const rows=seed.layers,visible=rows.filter(r=>r.category==='metal').map(r=>r.id),before=structuredClone(rows);
let s=SimCore.selectLayers(rows,[],visible[0],'',false,false,visible);assert.deepEqual(s.ids,[visible[0]]);
s=SimCore.selectLayers(rows,s.ids,visible[2],s.anchor,true,false,visible);assert.deepEqual(s.ids,[visible[0],visible[2]]);
s=SimCore.selectLayers(rows,s.ids,visible[3],visible[0],false,true,visible);assert.deepEqual(s.ids,visible);
s=SimCore.selectLayers(rows,s.ids,visible[1],s.anchor,true,false,visible);assert(!s.ids.includes(visible[1]));assert.deepEqual(rows,before);
assert.throws(()=>SimCore.selectLayers(rows,[],'missing','',false,false,visible));
''')

    def test_ansys_material_role_copy_preserves_exact_parameters_and_review_flags(self):
        self.js(r'''
const t=SimCore.normalize(seed),record={id:'ansys:fixture',name:'Synthetic library copper',category:'ansys_library',compatible_categories:['metal'],conductivity_s_m:123456,library_status:'scalar',source:'synthetic fixture',library_origin:{sha256:'original',file_name:'test.amat'}};
t.materials[record.id]=record;const before=structuredClone(t);
const plan=SimCore.planLayerEdit(t,[t.layers[1].id],{layer:{material:record.id}},true);
assert.deepEqual(t,before);for(const i of [1,7]){const m=plan.task.materials[plan.task.layers[i].material];assert.equal(m.category,'metal');assert.equal(m.conductivity_s_m,123456);assert.equal(m.library_origin.sha256,'original');}
assert.throws(()=>SimCore.planLayerEdit(t,[t.layers[2].id],{layer:{material:record.id}},false));
record.library_review_required=true;record.library_status='complex';const pending=SimCore.planLayerEdit(t,[t.layers[1].id],{layer:{material:record.id}},false);assert(SimCore.layerProblems(pending.task).some(s=>s.includes('原生解析')));
''')


if __name__=='__main__':unittest.main()
