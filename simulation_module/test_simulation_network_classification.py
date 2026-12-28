"""Source-labelled naming vocabulary and mounted workflow regression (no native solve)."""
import json
import time
import unittest
import test_simulation_circuit as circuit_tests
import test_simulation_dcir_integration as mount_tests
from simulation_frontend import BOOTSTRAP

# Vocabulary comes from official documentation; suffixed cases are explicit derived naming tests,
# not claims that those board files contain every generated name. Holdouts have separate sources.
SOURCES = [
 ('development', 'KiCad power symbols', 'https://raw.githubusercontent.com/KiCad/kicad-symbols/master/power.lib',
  ['+1V8','+2V5','+3V3','+5V','+12V','+24V','VCC','VDD','AVCC','AVDD','VBAT','GND','AGND','DGND','GNDA','GNDD','GNDPWR']),
 ('development', 'Espressif ESP32 hardware guidelines', 'https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32/schematic-checklist.html',
  ['VDDA','VDD3P3','VDD3P3_CPU','VDD3P3_RTC','VDD_SDIO']),
 ('development', 'BeagleBoard cookbook', 'https://docs.beagleboard.org/books/beaglebone-cookbook/09capes/capes.html',
  ['VDD_3V3','VDD_5V']),
 ('holdout', 'Raspberry Pi CM schematic', 'https://www.raspberrypi.org/app/uploads/2014/04/RPI-CM-V1_1-SCHEMATIC.pdf',
  ['3V3','1V8','USB_3V3','USB_1V8','VDDIO0','VDDIO1','USB_AGND1']),
 ('holdout', 'ST STM32C071 datasheet', 'https://www.st.com/resource/en/datasheet/stm32c071k8.pdf',
  ['VDDA','VDDIO1','VDD']),
]

def naming_cases():
    rows=[]
    for split,source,url,names in SOURCES:
        for name in names:
            role='ground' if 'GND' in name else 'power'
            for suffix in ['', '_A', '_DOMAIN1', '_PS2', '_BANK3', '_LOCAL']:
                rows.append(dict(name=name+suffix,role=role,source=source,url=url,split=split,derived=bool(suffix)))
    for name in ['5V','3V3','2V5','1V8','+3.3V','VDDIO','VDDQ','VCCINT','VCCAUX','VCORE']:
        rows.append(dict(name=name,role='power',source='approved naming contract',split='contract',derived=True))
    return rows

class NetworkClassificationTests(unittest.TestCase):
    node=circuit_tests.CircuitTests.node

    def test_official_vocabulary_and_explicit_derived_cases(self):
        cases=naming_cases()
        self.assertGreaterEqual(len(cases),200)
        self.assertEqual(len({r['source'] for r in cases if r['split']!='contract'}),5)
        self.node('const cases='+json.dumps(cases)+'; for(const r of cases) assert.equal(Circuit.suggest(r.name).role,r.role,JSON.stringify(r));')

    def test_controls_references_and_plain_signals_never_preselect(self):
        names=['VDD_EN','VDD_ENB','VDD_REF','VCC_PGOOD','5V_SENSE','3V3_FAULT','VBUS_EN','VSYS_MON','GND_SENSE','VREF','VREF+','VIN','VOUT','VTT','VSS','SW','A12_6_N','CLK1','USB_DP','SPI_MOSI','PCIE_TX_P','NetC1_1']
        self.node('for(const n of '+json.dumps(names)+") assert(!['power','ground'].includes(Circuit.suggest(n).role),n);")

    def test_manual_and_legacy_roles_scope_and_unknown_fields_preserved(self):
        self.node(r"""
const t=structuredClone(seed);t.inventory.nets.push('5V','3V3','USB_DP','USB_DM');
t.net_review.roles['5V']={role:'other',selected:false,classification_origin:'manual',future:9};
const before=JSON.stringify(t),out=Circuit.classify(t);assert.equal(JSON.stringify(t),before);
assert.deepEqual(out.review.roles['5V'],t.net_review.roles['5V']);assert.deepEqual(out.review.roles.GND,t.net_review.roles.GND);
assert.equal(out.review.roles['3V3'].role,'power');assert.equal(out.review.roles['3V3'].selected,false);
assert.equal(out.metadata.entries.USB_DP.pair,'USB_DM');assert.equal(out.metadata.pairs.length,1);
assert.equal(t.dc_sources.length,0);
const special=Circuit.classify({...seed,inventory:{nets:['__proto__','constructor','toString']},net_review:{roles:{}}});assert.equal(Object.keys(special.review.roles).length,3);assert.equal(special.review.roles.constructor.selected,false);
""")

    def test_network_issue_actions_target_analysis_page(self):
        self.node(r"""
const t=structuredClone(seed);delete t.net_review.confirmed_state;t.net_review.roles.GND.selected=false;
const problems=SimCore.issues(t,[]);assert(problems.some(p=>p.page===3&&p.message.includes('至少选择')));
assert(problems.filter(p=>p.message.includes('建议无源器件')).every(p=>p.page===0));
""")

    def test_analysis_confirmation_survives_sorted_json_persistence(self):
        t=circuit_tests.circuit_task()
        restored=json.dumps(t,sort_keys=True)
        self.node('const restored='+restored+";assert(Circuit.netValid(restored));restored.net_review.roles.GND.selected=false;assert(!Circuit.netValid(restored));")

    def test_differential_pairs_require_unique_partner(self):
        self.node(r"""
const r=Circuit.recognize(['A12_P','A12_N','A13_P','VDD_P','VDD_N','USB_DP','USB_DM','X_P','X_N','x_n']);
assert.deepEqual(r.pairs.map(p=>p.positive),['A12_P','USB_DP']);assert(!r.entries.A13_P.pair);
""")

    def test_ten_thousand_nets_classification_budget(self):
        self.node(r"""
const nets=Array.from({length:10000},(_,i)=>i%3===0?'3V3_BANK'+i:'GPIO_'+i),start=performance.now();
const out=Circuit.classify({...seed,inventory:{nets},net_review:{roles:{}}});
assert.equal(Object.keys(out.review.roles).length,10000);assert(performance.now()-start<1500);
console.log(JSON.stringify({classification_ms:performance.now()-start,count:nets.length}));
""")

class NetworkMountTests(unittest.TestCase):
    task=mount_tests.DCIRIntegrationTests.task
    node=mount_tests.DCIRIntegrationTests.node
    harness=mount_tests.DCIRIntegrationTests.harness
    def test_analysis_selection_is_explicit_and_detached_guarded(self):
        self.node(self.harness()+r"""
parent.net_review.roles.VDD.selected=false;parent.net_review.roles.GND.selected=false;delete parent.net_review.confirmed_state;
const {host,lookup}=hostFixture();let reviews=[];DCIRWorkbench.mount(host,parent,apply,()=>{},r=>reviews.push(r));
assert(lookup('#dcir-empty').textContent.includes('左侧'));assert.equal(reviews.length,0);assert.equal(parent.dc_sources.length,0);
lookup('#dcir-apply-analysis').onclick();assert.equal(reviews.length,1);assert(!reviews[0].confirmed_state);
host.isConnected=false;lookup('#dcir-apply-analysis').onclick();assert.equal(reviews.length,1);
""")

    def test_existing_sources_visible_even_without_power_filter(self):
        self.node(self.harness()+r"""
parent.dc_sources=[{id:'existing',name:'manual',component:'R1',net:'VDD',kind:'probe',reference_net:'GND',pins:['p'],reference_pins:['g'],reference_component:'R1'}];
parent.inventory.components.R1={p:'VDD',g:'GND'};parent.net_review.roles.VDD.selected=false;
const {host,lookup}=hostFixture();DCIRWorkbench.mount(host,parent,apply,()=>{});lookup('#dcir-show-existing').onclick();
assert(lookup('#dcir-rows').innerHTML.includes('manual'));assert(lookup('#dcir-empty').hidden);
""")

    def test_old_browser_bootstrap_and_mount(self):
        self.node('globalThis.window={addEventListener(){}};Object.hasOwn=undefined;Array.prototype.at=undefined;'+BOOTSTRAP+self.harness()+r"""
assert(!Object.hasOwn(Object.create({x:1}),'x'));assert(Object.hasOwn(Object.fromEntries([['__proto__',1]]),'__proto__'));
assert.equal([1,2].at(-1),2);assert.equal([1].at(4),undefined);
const {host,lookup}=hostFixture();DCIRWorkbench.mount(host,parent,apply,()=>{});assert(lookup('#dcir-rows').innerHTML.includes('U1'));
""")

    def test_initialization_error_is_visible_and_copyable(self):
        self.node(self.harness()+r"""
const {host,lookup}=hostFixture();const rows=Workbench.rows;Workbench.rows=()=>{throw Error('injected-mount-failure')};
DCIRWorkbench.mount(host,parent,apply,()=>{});Workbench.rows=rows;
assert(host.innerHTML.includes('DCIR工作台未能加载'));assert(lookup('textarea').value.includes('injected-mount-failure'));
lookup('[data-select-diagnostic]').onclick();assert.equal(parent.dc_sources.length,0);
""")

if __name__=='__main__':unittest.main()
