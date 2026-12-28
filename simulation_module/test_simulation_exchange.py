"""Exchange boundary tests using public, synthetic values; never starts the PCB app."""
import base64
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from simulation_exchange import read_stack,read_dcir,stack_export,dcir_export,scheme,read_scheme,import_plan
from simulation_materials import read_amat,constant_material,export_amat
from simulation_model import new_task

STK="""$begin 'StackupLayers'
 Units('mm')
 $begin 'Layers'
 Layer(LayerID=1, LayerName='TOP', LayerType=1, Material='copper', Elevation=0.135, Thickness=0.035, Color(1, 2, 3))
 Layer(LayerID=2, LayerName='CORE', LayerType=0, Material='fr4', Elevation=0.035, Thickness=0.1, Color(1, 2, 3))
 Layer(LayerID=3, LayerName='BOTTOM', LayerType=2, Material='copper', Elevation=0, Thickness=0.035, Color(1, 2, 3))
 $end 'Layers'
 $begin 'Materials'
 $end 'Materials'
$end 'StackupLayers'
"""
FCF='B_FLOW_GEN_CIRCUIT_ELEMENTS\n "Part U" "U1" "Current Source" "Constant Voltage" "100mA" "VDD" "GND"\nE_FLOW_GEN_CIRCUIT_ELEMENTS\n'


def task():
    t=new_task();t.update(read_stack(STK)['payload'])
    t['materials']={'cu':dict(id='cu',name='exchange_copper',category='metal',model='constant',conductivity_s_m=5.8e7),
                    'fr':dict(id='fr',name='exchange_fr4',category='dielectric',model='constant',permittivity=4.1,loss_tangent=.02)}
    for r in t['layers']:r['material']='cu' if r['category']=='metal' else 'fr'
    return t


class ExchangeTests(unittest.TestCase):
    def test_detect_actual_content_not_extension(self):
        self.assertEqual(len(read_stack(STK,'misnamed.xml')['payload']['layers']),3)
        with self.assertRaises(ValueError):read_stack('B_STACKUP\ngeometry data','renamed.stk')

    def test_stk_safe_literal_and_advanced_field_roundtrip(self):
        value=read_stack(STK.replace('LayerID=1','LayerID=1, TopRoughness=0.002'))
        out=stack_export(value['payload'],'siwave-stk')
        again=read_stack(out['content'])
        self.assertEqual(again['payload']['layers'][0]['native_attributes']['TopRoughness'],.002)
        self.assertEqual(again['payload']['layers'][0]['native_attributes']['Color'],[1,2,3])
        with self.assertRaises(ValueError):read_stack(STK.replace('Thickness=0.1',"Thickness=__import__('os').getcwd()"))

    def test_invalid_thickness_elevation_duplicate(self):
        for source in (STK.replace('Thickness=0.1','Thickness=-1'),STK.replace('Elevation=0.135','Elevation=4'),STK.replace("'BOTTOM'","'TOP'")):
            with self.subTest(source=source),self.assertRaises(ValueError):read_stack(source)

    def test_xml_roundtrip_both_target_roots_and_units(self):
        for target in ('siwave-xml','hfss-xml'):
            t=task();out=stack_export(t,target);read=read_stack(out['content'])['payload']
            self.assertEqual([r['name'] for r in read['layers']],['TOP','CORE','BOTTOM'])
            self.assertAlmostEqual(float(read['layers'][1]['thickness']),.1)
            self.assertEqual(len(read['materials']),2)
            out2=stack_export(read,target)
            self.assertEqual(len(read_stack(out2['content'])['payload']['layers']),3)
        t=task();t['layers'][0].update(thickness='1.3779527559055118',unit='mil')
        self.assertAlmostEqual(float(read_stack(stack_export(t,'siwave-xml')['content'])['payload']['layers'][0]['thickness']),.035)

    def test_xml_entities_unknown_type_and_multizone(self):
        xml=stack_export(task(),'siwave-xml')['content']
        for bad in ('<!DOCTYPE x [<!ENTITY a SYSTEM "file:///private">]>'+xml,xml.replace('Type="conductor"','Type="via"'),xml.replace('<Layers','<Zones/><Layers')):
            with self.subTest(bad=bad),self.assertRaises(ValueError):read_stack(bad)

    def test_complex_xml_preserved_without_constant_flattening(self):
        xml=stack_export(task(),'hfss-xml')['content'].replace('<Double>4.0999999999999996</Double>','<Equation>4+Freq*0</Equation>')
        imported=read_stack(xml)['payload']
        models=[m for m in imported['materials'].values() if m.get('library_review_required')]
        self.assertEqual(len(models),1)
        self.assertIn('Equation',stack_export(imported,'hfss-xml')['content'])

    def test_full_export_does_not_drop_roughness(self):
        t=task();t['layers'][0]['native_attributes']['TopRoughness']=.001
        with self.assertRaises(ValueError):stack_export(t,'hfss-xml')
        self.assertTrue(stack_export(t,'hfss-xml',True)['losses'])

    def test_scheme_keeps_unknown_fields(self):
        t=task();t['layers'][0]['future']={'x':1}
        value=read_scheme(json.dumps(scheme(t,'stack')),'stack')
        self.assertEqual(value['payload']['layers'][0]['future'],{'x':1})
        with self.assertRaises(ValueError):read_scheme(json.dumps(t),'stack')

    def test_apply_stack_preserves_ids_and_cancel_input(self):
        t=task();before=copy.deepcopy(t);incoming=scheme(t,'stack');incoming['payload']['layers'][0]['thickness']='.04'
        result=import_plan(t,incoming)
        self.assertEqual(t,before)
        self.assertEqual(result['task']['layers'][0]['id'],t['layers'][0]['id'])
        self.assertEqual(result['task']['layers'][0]['thickness'],'.04')
        self.assertEqual(result['task']['confirmations'],{})
        self.assertEqual(len(result['changes']),3)

    def test_mapping_missing_or_duplicate_is_not_guessed(self):
        t=task();incoming=scheme(t,'stack');incoming['payload']['layers'][0]['name']='NEW'
        self.assertTrue(import_plan(t,incoming)['issues'])
        mapping={r['id']:t['layers'][0]['id'] for r in incoming['payload']['layers']}
        self.assertTrue(import_plan(t,incoming,mapping=mapping)['issues'])

    def test_fcf_preserves_native_type_and_does_not_guess_current_semantics(self):
        payload=read_dcir(FCF)['payload'];row=payload['dc_sources'][0]
        self.assertEqual(row['value'],'100');self.assertEqual(row['unit'],'mA')
        self.assertNotIn('distribution',row);self.assertNotIn('current_direction',row)
        self.assertEqual(row['pins'],[])
        with self.assertRaises(ValueError):dcir_export(payload)
        output=dcir_export(payload,True)['content']
        self.assertIn('"Constant Voltage" "100mA"',output)
        self.assertTrue(output.endswith('E_FLOW_GEN_CIRCUIT_ELEMENTS\n\n'))
        self.assertNotIn('\r',output)

    def test_fcf_rejects_unknown_fields_units_and_duplicate_pair(self):
        for bad in (FCF.replace('100mA','100W'),FCF.replace('"GND"','"GND" injected'),FCF.replace('Current Source','Mystery')):
            with self.subTest(bad=bad),self.assertRaises(ValueError):read_dcir(bad)
        t=read_dcir(FCF)['payload'];t['dc_sources']*=2
        with self.assertRaises(ValueError):dcir_export(t,True)

    def test_dcir_merge_protects_unmentioned_sources_and_binds_only_known_pins(self):
        t=task();t['inventory']={'nets':['VDD','GND'],'components':{'U1':{'A1':'VDD','A2':'VDD','B1':'GND'}}}
        t['dc_sources']=[dict(id='manual',name='untouched',component='U2',net='OTHER',kind='probe')]
        value=import_plan(t,read_dcir(FCF))
        self.assertEqual(len(value['task']['dc_sources']),2)
        row=value['task']['dc_sources'][1]
        self.assertEqual(row['pins'],['A1','A2']);self.assertEqual(row['reference_pins'],['B1'])
        self.assertEqual(value['task']['dc_sources'][0],t['dc_sources'][0])
        t['inventory']['components']={}
        self.assertTrue(import_plan(t,read_dcir(FCF))['changes'][0]['warning'])

    def test_amat_full_complex_definition_and_export_constant(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('TEMP')) as temp:
            p=Path(temp)/'user.amat'
            raw="$begin 'frequency_model'\n$begin 'permittivity'\nproperty_type='AnisoProperty'\n$end 'permittivity'\n$end 'frequency_model'\n"
            p.write_text(raw,'utf8');record=read_amat(p)[0][0]
            self.assertEqual(record['definition_raw'],raw);self.assertEqual(record['library_status'],'complex')
            with self.assertRaises(ValueError):export_amat([record])
            m=constant_material(dict(name="User ' FR4",category='dielectric',permittivity=4.2,loss_tangent=.02))
            p.write_text(export_amat([m]),'utf8');r=read_amat(p)[0][0]
            self.assertEqual(r['name'],m['name']);self.assertEqual(r['permittivity'],4.2)

    def test_module_dcir_restores_analysis_without_confirmation(self):
        t=task();t['analysis_selection']={'power_nets':['VDD'],'reference_nets':['GND'],'confirmed_state':'old','future':1}
        p=import_plan(task(),scheme(t,'dcir'))['task']
        self.assertEqual(p['analysis_selection']['power_nets'],['VDD'])
        self.assertNotIn('confirmed_state',p['analysis_selection'])
        self.assertEqual(p['analysis_selection']['future'],1)

    def test_custom_material_validation(self):
        for m in (dict(name='x',category='metal',conductivity_s_m=float('nan')),dict(name='x',category='dielectric',permittivity=4),dict(name='a\nx',category='metal',conductivity_s_m=1)):
            with self.subTest(m=m),self.assertRaises(ValueError):constant_material(m)

    def test_native_xml_nonphysical_layers_preserved_and_elayers_explicitly_rejected(self):
        xml=stack_export(task(),'hfss-xml')['content'].replace('</Layers>','<Layer Name="Outline" Type="outline"/></Layers>')
        p=read_stack(xml)['payload'];self.assertEqual(len(p['layers']),3)
        self.assertIn('Outline',stack_export(p,'hfss-xml')['content'])
        with self.assertRaisesRegex(ValueError,'ELayers'):read_stack(xml.replace('<Layers ','<ELayers ').replace('</Layers>','</ELayers>'))

    def test_import_missing_values_never_enables_default_material_or_mask_thickness(self):
        t=task();r=t['layers'][0];r.update(category='solder_mask',material='',thickness='')
        plan=import_plan(new_task(),scheme(t,'stack'),mode='replace')
        self.assertEqual(plan['task']['layers'][0]['thickness'],'')
        self.assertTrue(plan['task']['layers'][0]['default_material_checked'])


class ExchangeServerTests(unittest.TestCase):
    def test_exchange_http_and_user_library_persist_without_installation_changes(self):
        import http.client,threading
        from simulation_server import ReviewServer
        def post(server,value,authorized=True):
            c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
            headers={'Content-Type':'application/json'}
            if authorized:headers['X-Simulation-Token']=server.token
            c.request('POST','/api/exchange',json.dumps(value),headers)
            r=c.getresponse();status=r.status;data=json.loads(r.read());c.close();return status,data
        with tempfile.TemporaryDirectory(dir=os.environ.get('TEMP')) as temp:
            root=Path(temp)/'service';server=ReviewServer(root,materials=dict(materials={},files=[],errors=[],status='loaded'))
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                value=dict(operation='parse',kind='stack',name='test.stk',content=base64.b64encode(STK.encode()).decode())
                self.assertEqual(post(server,value,False)[0],403)
                code,result=post(server,value);self.assertEqual(code,200);self.assertEqual(len(result['payload']['layers']),3)
                amat=export_amat([constant_material(dict(name='user_cu',category='metal',conductivity_s_m=58e6))])
                code,parsed=post(server,dict(operation='parse',kind='materials',name='user.amat',content=base64.b64encode(amat.encode()).decode()))
                self.assertEqual(code,200)
                code,saved=post(server,dict(operation='save_materials',kind='materials',records=parsed['records'],conflicts='keep'))
                self.assertEqual(code,200);self.assertEqual(len(saved['catalog']),1)
                forged=copy.deepcopy(parsed['records']);forged[0]['conductivity_s_m']=1
                self.assertEqual(post(server,dict(operation='save_materials',kind='materials',records=forged,conflicts='keep'))[1]['records'][0]['conductivity_s_m'],58e6)
                code,exported=post(server,dict(operation='export',kind='stack',target='hfss-xml',task=task()))
                self.assertEqual(code,200);self.assertIn('Control',exported['content'])
            finally:server.shutdown();server.close();thread.join(timeout=3)
            reopened=ReviewServer(root,materials=dict(materials={},files=[],errors=[],status='loaded'))
            try:self.assertEqual(len(reopened.materials['materials']),1)
            finally:reopened.close()


if __name__=='__main__':unittest.main()
