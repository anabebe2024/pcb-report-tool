"""Synthetic protocol tests; no proprietary PCB or native solver required."""
import copy
import unittest
from simulation_model import new_task,confirm,confirmed,stack_issues,task_issues,operation_plan,layer_um,inventory_issues


def configured_task():
    task=new_task('parent')
    task['design']={'sha256':'design-hash','path':'not-a-real-design'}
    task['materials']={'cu':dict(category='metal',conductivity_s_m='58000000',source='synthetic'),
                       'd':dict(category='dielectric',permittivity='4',loss_tangent='0.02',source='synthetic')}
    task['layers']=[dict(id=str(n),name=name,category=kind,thickness=value,unit='um',material=material,status='valid')
                    for n,(name,kind,value,material) in enumerate([
                        ('Metal-1','metal','35','cu'),('Dielectric-1','dielectric','100','d'),('Metal-2','metal','35','cu')])]
    task['inventory']=dict(design_sha256='design-hash',multizone=False,origin='synthetic',
        layers=[dict(id='target'+r['id'],category=r['category'],order=n) for n,r in enumerate(task['layers'])],
        nets=['VCC','GND','P','N'],components={'U1':{'1':'VCC','2':'GND','3':'P','4':'N'}})
    task['mapping']={r['id']:'target'+r['id'] for r in task['layers']}
    task['dc_sources']=[dict(name='V1',kind='voltage',net='VCC',component='U1',pins='1',
        reference_net='GND',reference_component='U1',reference_pins='2',value='1.2',unit='V')]
    confirm(task,'stack');return task


class SimulationModelTests(unittest.TestCase):
    def test_dcir_plan_is_only_configuration(self):
        task=configured_task();self.assertEqual(task_issues(task),[]);confirm(task,'task');plan=operation_plan(task)
        self.assertEqual(plan['solver'],'siwave_dcir');self.assertFalse(plan['native_verified'])
        self.assertEqual(plan['operations'][0]['thickness_um'],35)

    def test_confirmation_invalidation_and_view_only_changes(self):
        for key,value in [('layers',[]),('mapping',{}),('inventory',{}),('materials',{}),('design',{}),('dc_sources',[])]:
            with self.subTest(key=key):
                task=configured_task();confirm(task,'task');task[key]=value;self.assertFalse(confirmed(task,'task'))
        task=configured_task();confirm(task,'task');task['notes']='view comment';task['view_order']=[2,1]
        self.assertTrue(confirmed(task,'task'))

    def test_stack_unknown_units_and_nonfinite_rejected(self):
        for value,unit in [('NaN','um'),('inf','mm'),('1','px'),('25','pm'),('-1','um'),('0','um'),('1-2','um')]:
            with self.subTest(value=value,unit=unit):
                task=configured_task();task['layers'][0].update(thickness=value,unit=unit);self.assertTrue(stack_issues(task))

    def test_shared_unit_conversion(self):
        for value,unit,expected in [('1','mil',25.4),('.035','mm',35),('35000','nm',35),('.0035','cm',35),('.001','inch',25.4)]:
            self.assertAlmostEqual(layer_um(dict(thickness=value,unit=unit)),expected)

    def test_alternation_and_material_contract(self):
        task=configured_task();task['layers'][1]['category']='metal';self.assertTrue(stack_issues(task))
        task=configured_task();task['materials']['d']['loss_tangent']='-1';self.assertTrue(stack_issues(task))
        task=configured_task();task['layers'][0]['material']='missing';self.assertTrue(stack_issues(task))

    def test_candidate_and_substitute_need_explicit_confirmation(self):
        for state in ('candidate','substitute','missing'):
            task=configured_task();task['layers'][0]['status']=state
            with self.assertRaises(ValueError):confirm(task,'stack')
            task['layers'][0]['acknowledged']=True;confirm(task,'stack')
            task['layers'][0]['thickness']=''
            with self.assertRaises(ValueError):confirm(task,'stack')

    def test_full_one_to_one_mapping_and_direction(self):
        task=configured_task();task['mapping']['0']='target2';task['mapping']['2']='target0'
        self.assertEqual(task_issues(task),[])
        task['mapping']['1']='target0';self.assertTrue(task_issues(task))
        task=configured_task();task['inventory']['layers'].append(dict(id='extra',category='metal',order=3))
        self.assertTrue(any('未映射' in e for e in task_issues(task)))

    def test_inventory_identity_and_inert_legacy_region_metadata(self):
        task=configured_task();task['inventory']['design_sha256']='other';self.assertTrue(task_issues(task))
        for value in (None,True,False):
            task=configured_task();task['inventory']['multizone']=value
            self.assertEqual(inventory_issues(task['inventory']),[])
            self.assertEqual(task_issues(task),[])
        task=configured_task();del task['inventory']['multizone']
        self.assertEqual(task_issues(task),[])
        for value in (None,[],{'layers':'bad'}):self.assertTrue(inventory_issues(value))

    def test_electrical_binding_and_sources(self):
        for update in [dict(pins='99'),dict(net='Vcc'),dict(reference_pins='1'),dict(value='NaN'),dict(unit='mV'),dict(kind='current')]:
            task=configured_task();task['dc_sources'][0].update(update);self.assertTrue(task_issues(task))

    def test_si_differential_and_sweep(self):
        task=configured_task();task['task_type']='si'
        task['si_ports']=[dict(task['dc_sources'][0],name='P1',mode='differential',net='P',pins='3',
                              negative_net='N',negative_component='U1',negative_pins='4',impedance_ohm='100')]
        task['setup']=dict(start_hz=1e6,stop_hz=1e9,points=101)
        self.assertEqual(task_issues(task),[]);confirm(task,'task');self.assertEqual(operation_plan(task)['solver'],'hfss_3d_layout')
        task['si_ports'][0]['negative_pins']='3';self.assertTrue(task_issues(task))
        task['setup']['points']=True;self.assertTrue(task_issues(task))

    def test_unconfirmed_never_generates_plan(self):
        with self.assertRaises(ValueError):operation_plan(configured_task())


if __name__=='__main__':unittest.main()
