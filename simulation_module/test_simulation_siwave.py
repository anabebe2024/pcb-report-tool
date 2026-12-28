import unittest
import copy
from simulation_siwave import component_positions,match_position,reconcile_net_names,source_endpoints,solver_net_name,saved_configuration,verify_configuration,material_definitions,source_values


class SIwaveIdentityTests(unittest.TestCase):
    def test_current_source_native_resistance_is_not_zero(self):
        self.assertEqual(source_values('current','0.1'),(0.,0.,5e7,0.,0.1,0.))
        self.assertEqual(source_values('voltage','2.5'),(0.,0.,0.,0.,2.5,0.))
        for kind,value in [('current','nan'),('current','-1'),('voltage','inf'),('other','1')]:
            with self.assertRaises(ValueError):source_values(kind,value)

    def test_cmp_units_and_coincident_pad_identity(self):
        rows=component_positions('LENGTH_UNITS 0.001\nX 1 2 3 4 10 20 0 part B1 GND\nX 2 2 3 4 10 20 0 part B1 OTHER')
        self.assertEqual(match_position(rows,'B1',10,20,'GND')['net_id'],1)
        with self.assertRaises(ValueError):match_position(rows,'B1',10,20)
        with self.assertRaises(ValueError):component_positions('X 1 2 3 4 10 20 0 part B1 GND')
        with self.assertRaises(ValueError):component_positions('LENGTH_UNITS nan')
        with self.assertRaises(ValueError):match_position(rows,'B1',float('nan'),20)

    def test_name_restoration_requires_unique_physical_membership(self):
        self.assertEqual(reconcile_net_names({'网络':[['U1','p']]},{'garbled':[['U1','p']]}),{'garbled':solver_net_name('网络')})
        self.assertTrue(solver_net_name('网络').isascii())
        self.assertEqual(solver_net_name('GND'),'GND')
        self.assertNotEqual(solver_net_name('网络'),solver_net_name('网络2'))
        for expected,native in [({'n':[]},{}),({'n':[['U1','p']]},{'x':[['U1','p']],'y':[['U1','p']]}),({'n':[['U1','p']]},{'x':[['U1','p']],'n':[['U2','q']]})]:
            with self.assertRaises(ValueError):reconcile_net_names(expected,native)

    def test_source_reference_uses_real_component_pins_and_preserves_input(self):
        t={'dc_sources':[dict(id='a',name='load',component='U1',net='P',pins=['T:0'],reference_net='G',reference_pins=[],kind='current',value='0.1',unit='A')]}
        positions={('U1','T:0'):dict(x_mm=1,y_mm=2,label='p')}
        native=[dict(ref='U1',pin='p',net_id=1,x_mm=1,y_mm=2)]
        membership={'P':[dict(ref='U1',pin='p',part='IC')],'G':[dict(ref='U1',pin='g1',part='IC'),dict(ref='U1',pin='g2',part='IC')]}
        r=source_endpoints(t,positions,native,membership)
        self.assertEqual(r[0]['reference']['pins'],['g1','g2'])
        self.assertNotIn('reference_component',t['dc_sources'][0])
        renamed=[dict(p,ref='NATIVE_U1') for p in native]
        renamed_membership={net:[dict(p,ref='NATIVE_U1') for p in pins] for net,pins in membership.items()}
        mapped=source_endpoints(t,positions,renamed,renamed_membership,{'U1':'NATIVE_U1'})
        self.assertEqual(mapped[0]['positive']['ref'],'NATIVE_U1')
        self.assertEqual(mapped[0]['reference']['ref'],'NATIVE_U1')
        self.assertEqual(t['dc_sources'][0]['component'],'U1')
        membership['G']=[dict(ref='U2',pin='g',part='IC')]
        with self.assertRaises(ValueError):source_endpoints(t,positions,native,membership)

    def test_saved_parameters_and_pin_groups_must_match_plan(self):
        fields=['VSRC','"V1"']+['0']*17;fields[10]='1.3';fields[18]='1'
        text='B_CIRCUIT_ELEMENTS\n'+' '.join(fields)+'\nE_CIRCUIT_ELEMENTS\n'
        text+='B_CIRC_ELEM_PIN_INFO "V1" 0 7\n POS PIN p U1 IC\n REF PINGROUP g U1 IC\nE_CIRC_ELEM_PIN_INFO\n'
        text+='B_PIN_GROUP g 2 1 0\n g1 g2\nE_PIN_GROUP\n'
        text+='DC_SIM_NAME "set1"\nSIDIRECT_MIN_NUM_PASSES 2\nSIDIRECT_MAX_NUM_PASSES 3\nSIDIRECT_ENERGY_ERROR 0.2\nSIDIRECT_ADAPTIVE_REFINE 1\n'
        plan=dict(ground_source_id='a',setup=dict(name='set1',min_passes='2',max_passes='3',energy_error='0.2'),sources=[dict(id='a',name='V1',kind='voltage',value='1.3',unit='V',positive=dict(ref='U1',part='IC',pins=['p']),reference=dict(ref='U1',part='IC',pins=['g1','g2']))])
        snapshot=saved_configuration(text)
        self.assertTrue(verify_configuration(plan,snapshot))
        for invalid in [dict(plan,sources=[]),dict(plan,ground_source_id='missing'),dict(plan,sources=plan['sources']*2)]:
            with self.assertRaises(ValueError):verify_configuration(invalid,snapshot)
        mutations=[lambda s:s['sources']['V1'].update(value=1.4),lambda s:s['sources']['V1'].update(ground=0),lambda s:s['groups']['g'].remove('g2'),lambda s:s['settings'].update(SIDIRECT_MAX_NUM_PASSES='1'),lambda s:s['terminals']['V1']['REF'].update(ref='U2')]
        for mutate in mutations:
            changed=copy.deepcopy(snapshot);mutate(changed)
            with self.assertRaises(ValueError):verify_configuration(plan,changed)
        with self.assertRaises(ValueError):saved_configuration(text+'SIDIRECT_MAX_NUM_PASSES 4\n')
        plan['sources'][0].update(kind='current',unit='A')
        plan['ground_source_id']='a'
        current=saved_configuration(text.replace('VSRC','CSRC'))
        for resistance in [0,-1,float('nan'),float('inf')]:
            current['sources']['V1']['resistance']=resistance
            with self.assertRaises(ValueError):verify_configuration(plan,current)
        current['sources']['V1']['resistance']=source_values('current','1.3')[2]
        self.assertTrue(verify_configuration(plan,current))

    def test_material_comparison_preserves_properties_but_not_internal_ids(self):
        def material(body):return material_definitions('B_MATERIALS\n'+body+'\nE_MATERIALS')
        self.assertEqual(material('INSULATOR "air" 1 0 "vacuum" 3'),material('INSULATOR "air" 1 0 "vacuum" 1'))
        self.assertNotEqual(material('INSULATOR "air" 1 0 "vacuum" 3'),material('INSULATOR "air" 2 0 "vacuum" 3'))
        with self.assertRaises(ValueError):material('CONDUCTOR cu 1 1 vacuum 1\nCONDUCTOR cu 1 1 vacuum 2')


if __name__=='__main__':unittest.main()
