"""Target identity, output choices and non-destructive contextual-help contracts."""
import json
import shutil
import subprocess
import unittest
from simulation_parameters import parameter_catalog
from simulation_guidance import VERSIONS,DETAILS,OUTPUTS,SCRIPT
from simulation_frontend import CONTROLLER,sample_task,render_preview
from simulation_frontend_logic import LOGIC
from simulation_frontend_bridge import BRIDGE,OFFLINE_BRIDGE
from simulation_circuit_ui import SCRIPT as CIRCUIT
from simulation_pi_ui import SCRIPT as PI


class GuidanceTests(unittest.TestCase):
    def node(self,body,syntax=False):
        node=shutil.which('node')
        if not node:self.skipTest('Node required for frontend guidance acceptance')
        code=body if syntax else LOGIC+SCRIPT+'\nconst assert=require("node:assert/strict"),catalog='+json.dumps(parameter_catalog())+';const seed='+json.dumps(sample_task())+';\n'+body
        result=subprocess.run([node,'--check' if syntax else '-'],input=code,text=True,encoding='utf8',capture_output=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_parameter_guidance_covers_every_registered_engineering_field(self):
        fields=parameter_catalog();self.assertEqual({p['key'] for p in fields},set(DETAILS))
        for p in fields:
            for key in ['title','meaning','effect','stage','format','example','requirements']:self.assertTrue(p['help'][key],(p['key'],key))
        self.assertEqual(VERSIONS[0],'2020.1');self.assertEqual(VERSIONS[-1],'2026.2');self.assertEqual(len(set(VERSIONS)),14)
        self.assertFalse(next(p for p in fields if p['key']=='setup.name')['allow_default'])

    def test_target_dropdown_and_task_engine_are_validated_without_native_claim(self):
        self.node('''
const t=structuredClone(seed),p=k=>catalog.find(p=>p.key===k);t.project.version='2020.1';assert.equal(SimCore.parameterProblem(t,p('project.version')),'');t.project.version='2027.1';assert(SimCore.parameterProblem(t,p('project.version')));
t.project.engine='siwave_dcir';assert.equal(SimCore.parameterProblem(t,p('project.engine')),'');t.task_type='si';assert(SimCore.parameterProblem(t,p('project.engine')));t.project.engine='hfss_3d_layout';assert.equal(SimCore.parameterProblem(t,p('project.engine')),'');
t.setup.name='SI_Setup1';assert.equal(SimCore.parameterProblem(t,p('setup.name')),'');t.setup.name='HFSS;run()';assert(SimCore.parameterProblem(t,p('setup.name')));assert(Guidance.engines.every(e=>e.native_verified===false));
''')

    def test_output_selection_is_scoped_and_old_values_stay_explicitly_invalid(self):
        self.node('''
const t=structuredClone(seed),p=catalog.find(p=>p.key==='execution.outputs');t.execution.outputs='project_copy,dcir_report';assert.equal(SimCore.parameterProblem(t,p),'');
t.task_type='si';assert(SimCore.parameterProblem(t,p));t.execution.outputs='touchstone,sparameter_report';assert.equal(SimCore.parameterProblem(t,p),'');t.execution.outputs='touchstone,touchstone';assert(SimCore.parameterProblem(t,p));t.execution.outputs='export everything';assert(SimCore.parameterProblem(t,p));assert.equal(t.execution.outputs,'export everything');
''')

    def test_actual_parameter_render_has_localized_options_and_no_output_freetext(self):
        a=CONTROLLER.index('const options=');b=CONTROLLER.index('function notice(',a)
        helpers=CONTROLLER[a:b]+CONTROLLER[CONTROLLER.index('function paramHTML('):CONTROLLER.index('function bindParams(')]
        self.node('''const bridgeConfig=null;let task=structuredClone(seed);const C=SimCore,esc=v=>String(v??'');'''+helpers+'''
task.project.version='2025.2';let html=paramHTML(catalog.find(p=>p.key==='project.version'));assert(html.includes('2020 R1'));assert(html.includes('2026 R2'));assert(html.includes('2025 R2'));
html=paramHTML(catalog.find(p=>p.key==='project.engine'));assert(html.includes('SIwave DCIR'));assert(!html.includes('HFSS 3D Layout'));
task.execution.outputs='legacy';html=paramHTML(catalog.find(p=>p.key==='execution.outputs'));assert(html.includes('type="checkbox"'));assert(!html.includes('data-param="execution.outputs"'));assert(html.includes('legacy'));assert(html.includes('后续求解成功'));
''')

    def test_help_uses_separate_dialog_and_never_mutates_task_or_workbench(self):
        self.node('''
let page=4;const titles=Array(6).fill('边界与求解设置'),task=structuredClone(seed),before=JSON.stringify(task),esc=v=>String(v??'');let closed=false,shown=false;
const original={innerHTML:'unsaved workbench'},dialog={innerHTML:'',setAttribute(){},querySelector(){return {set onclick(v){dialog.closeAction=v}}},showModal(){shown=true},close(){closed=true}};
const document={querySelector:k=>k==='#parameter-help'?dialog:original};
const data=helpDescription('setup.name','',null);assert(data.meaning.includes('不是求解器'));openParameterHelp(data);assert(shown);for(const word of ['参数含义','仿真中的作用','流程位置','填写格式与规范','格式示例／模板'])assert(dialog.innerHTML.includes(word));dialog.closeAction();assert(closed);assert.equal(original.innerHTML,'unsaved workbench');assert.equal(JSON.stringify(task),before);
assert(helpDescription('reference_net','参考网络',null).meaning.includes('零电位'));assert(helpDescription('R','',null).meaning.includes('DCR'));
''')

    def test_help_install_is_idempotent_and_preserves_control_values(self):
        self.node('''
let installed=null;const host={childNodes:[{nodeType:3,textContent:'厚度'}],querySelector:()=>installed,insertBefore(button){installed=button}},control={value:'0.035',dataset:{field:'thickness'},parentElement:host,closest:k=>k==='label'?host:null,getAttribute:()=>null,hasAttribute:()=>false};
const document={createElement:()=>({dataset:{},setAttribute(){}})};const root={querySelectorAll:()=>[control]};installParameterHelp(root);assert(installed);assert.equal(installed.textContent,'?');const first=installed;installParameterHelp(root);assert.equal(installed,first);assert.equal(control.value,'0.035');
''')

    def test_repeated_table_controls_share_one_help_button_in_column_heading(self):
        self.node('''
let buttons=0,installed=null;const header={textContent:'厚度',childNodes:[],querySelector:()=>installed,insertBefore(button){installed=button}},table={querySelector:()=>({children:[header]})};
const controls=Array.from({length:21},()=>{const cell={cellIndex:0,closest:()=>table};return {value:'40',dataset:{field:'thickness'},closest:k=>k==='td'?cell:null,parentElement:cell,getAttribute:()=>null,hasAttribute:()=>false}});
const document={createElement:()=>{buttons++;return {dataset:{},setAttribute(){}}}};installParameterHelp({querySelectorAll:()=>controls});assert.equal(buttons,1);assert.equal(installed.textContent,'?');assert(controls.every(c=>c.value==='40'));installParameterHelp({querySelectorAll:()=>controls});assert.equal(buttons,1);
''')

    def test_both_actual_page_compositions_parse(self):
        for bridge in [BRIDGE,OFFLINE_BRIDGE]:self.node(LOGIC+bridge+CIRCUIT+PI+SCRIPT+CONTROLLER,syntax=True)
        html=render_preview(sample_task());self.assertIn('目标仿真环境（先确认）',html);self.assertIn('parameter-help',html)


if __name__=='__main__':unittest.main()
