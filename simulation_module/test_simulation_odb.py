"""Synthetic source-format cases; private boards never become test fixtures."""
import os
from pathlib import Path
import tempfile
import unittest
import zipfile

from simulation_io import design_info
from simulation_odb import read_source_inventory,source_inventory,layer_thickness


def odb_zip(path,patch=None,encoding='utf8'):
    def block(kind,**values):return kind+' {\n'+'\n'.join(k+'='+str(v) for k,v in values.items())+'\n}\n'
    matrix=block('STEP',COL=1,NAME='PCB')+''.join(block('LAYER',ROW=i+1,CONTEXT='BOARD',TYPE=kind,NAME=name) for i,(name,kind) in enumerate([('comp_+_top','COMPONENT'),('Top','SIGNAL'),('Core','DIELECTRIC'),('Bottom','SIGNAL')]))
    files={'odb/matrix/matrix':matrix,'odb/steps/pcb/eda/data':'NET $NONE$\nNET V\nSNT TOP T 0 0\nNET G\nSNT TOP T 0 1\n',
           'odb/steps/pcb/layers/comp_+_top/components':'CMP 0 0 0 0 N U1 Package\nTOP 0 0 0 0 N 1 0 Shared\nTOP 1 0 1 0 N 2 0 Shared\n'}
    files.update(patch or {})
    with zipfile.ZipFile(path,'w') as archive:
        for key,value in files.items():archive.writestr(key,value.encode(encoding))
    return path


class ODBTests(unittest.TestCase):
    def test_stale_forward_subnet_keeps_unique_same_net_reverse_evidence(self):
        path=odb_zip(self.root/'stale.zip',{
            'odb/steps/pcb/eda/data':'NET $NONE$\nNET V\nSNT TRC\nSNT TOP T 0 0\nNET G\nSNT TOP T 0 1\n',
            'odb/steps/pcb/layers/comp_+_top/components':'CMP 0 0 0 0 N U1 Package\nTOP 0 0 0 0 N 1 99 A\nTOP 1 0 1 0 N 2 0 B\n'})
        result=source_inventory(path)
        self.assertEqual(result['components']['U1'],{'T:0':'V','T:1':'G'})
        self.assertFalse(result['source_validation']['conflicts'])
        self.assertEqual(result['source_validation']['reconciled'][0]['method'],'eda_reverse_same_net')

    def test_shared_pin_needs_matching_cadnet_position_and_net(self):
        for point_net,point_side,label,expected in [('1','B','A',True),('2','B','A',False),('1','D','A',False),('1','B','Other',True)]:
            with self.subTest(point_net=point_net,side=point_side,label=label):
                path=odb_zip(self.root/'shared.zip',{
                    'odb/steps/pcb/eda/data':'NET $NONE$\nNET V\nSNT TOP T 0 0\nSNT TOP T 0 0\nNET G\n',
                    'odb/steps/pcb/layers/comp_+_top/components':'UNITS=MM\nCMP 0 0 0 0 N U1 Package\nTOP 0 0 0 0 N 1 0 A\nTOP 1 1 0 0 N 1 1 '+label+'\n',
                    'odb/steps/pcb/netlists/cadnet/netlist':'UNITS=MM\n$0 $NONE$\n$1 V\n$2 G\n'+point_net+' .5 1 0 '+point_side+' e e\n'})
                result=source_inventory(path)
                self.assertEqual('T:1' in result['components']['U1'],expected)
                if expected:self.assertEqual(result['source_validation']['reconciled'][0]['method'],'cadnet_position_same_net')

    def test_cadnet_never_overrides_an_eda_cross_net_conflict(self):
        result=source_inventory(odb_zip(self.root/'cross.zip',{
            'odb/steps/pcb/eda/data':'NET $NONE$\nNET V\nSNT TOP T 0 0\nNET G\nSNT TOP T 0 0\n',
            'odb/steps/pcb/layers/comp_+_top/components':'UNITS=MM\nCMP 0 0 0 0 N U1 Package\nTOP 0 1 0 0 N 1 0 A\n',
            'odb/steps/pcb/netlists/cadnet/netlist':'UNITS=MM\n$1 V\n1 .5 1 0 B e e\n'}))
        self.assertEqual(result['components']['U1'],{})
        self.assertEqual(len(result['source_validation']['conflicts']),1)

    def test_cadnet_ambiguous_location_and_missing_points_stay_unbound(self):
        for point_rows in ('','1 .5 1 0 B e e\n2 .5 1 0 B e e\n','1 .5 2 0 B e e\n'):
            with self.subTest(points=point_rows):
                result=source_inventory(odb_zip(self.root/'ambiguous-point.zip',{
                    'odb/steps/pcb/eda/data':'NET $NONE$\nNET V\nSNT TOP T 0 0\nNET G\n',
                    'odb/steps/pcb/layers/comp_+_top/components':'UNITS=MM\nCMP 0 0 0 0 N U1 Package\nTOP 0 0 0 0 N 1 0 A\nTOP 1 1 0 0 N 1 1 A\n',
                    'odb/steps/pcb/netlists/cadnet/netlist':'UNITS=MM\n$1 V\n$2 G\n'+point_rows}))
                self.assertNotIn('T:1',result['components']['U1'])

    def test_cadnet_bottom_side_and_coordinate_units(self):
        result=source_inventory(odb_zip(self.root/'bottom-point.zip',{
            'odb/steps/pcb/eda/data':'NET $NONE$\nNET V\nSNT TRC\nNET G\n',
            'odb/steps/pcb/layers/comp_+_bot/components':'UNITS=INCH\nCMP 0 0 0 0 N U2 Package\nTOP 0 1 0 0 N 1 0 A\n',
            'odb/steps/pcb/netlists/cadnet/netlist':'UNITS=MM\n$1 V\n1 .5 25.4 0 D e e\n'}))
        self.assertEqual(result['components']['U2'],{'B:0':'V'})

    def test_unconnected_pin_is_not_reported_as_connection_fault(self):
        result=source_inventory(odb_zip(self.root/'nc.zip',{'odb/steps/pcb/layers/comp_+_top/components':'CMP 0 0 0 0 N U1 Package\nTOP 0 0 0 0 N 0 99 NC\n'}))
        self.assertFalse(result['source_validation']['conflicts'])
        self.assertEqual(result['source_validation']['unconnected'],1)
        self.assertEqual(result['components']['U1'],{})

    def test_explicit_pin_references_preserve_multiple_power_networks(self):
        path=odb_zip(self.root/'power.zip',{
            'odb/steps/pcb/eda/data':'NET $NONE$\nNET 3V3\nSNT TOP T 0 7\nNET 2V5\nSNT TOP T 0 19\nNET 5V\nSNT TOP T 0 31\nNET GND\nSNT TOP T 0 42\n',
            'odb/steps/pcb/layers/comp_+_top/components':'CMP 0 0 0 0 N U1 Package\nTOP 7 0 0 0 N 1 0 A\nTOP 19 1 0 0 N 2 0 B\nTOP 31 2 0 0 N 3 0 C\nTOP 42 3 0 0 N 4 0 D\n'})
        result=source_inventory(path)
        self.assertEqual(result['components']['U1'],{'T:7':'3V3','T:19':'2V5','T:31':'5V','T:42':'GND'})
        self.assertEqual(result['source_validation']['conflicts'],[])

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=os.environ.get('TEMP'));self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)

    def test_sparse_pin_identity_uses_toeprint_record_order(self):
        path=odb_zip(self.root/'sparse.zip',{'odb/steps/pcb/layers/comp_+_top/components':'CMP 0 0 0 0 N U1 Package\nTOP 7 0 0 0 N 1 0 Shared\nTOP 19 0 1 0 N 2 0 Shared\n'})
        result=source_inventory(path)
        self.assertEqual(result['components']['U1'],{'T:7':'V','T:19':'G'})
        self.assertEqual(result['source_validation']['conflicts'],[])

    def test_mixed_backlink_conventions_do_not_select_each_pins_best_match(self):
        path=odb_zip(self.root/'mixed.zip',{
            'odb/steps/pcb/eda/data':'NET $NONE$\nNET V\nSNT TOP T 0 7\nNET G\nSNT TOP T 0 1\n',
            'odb/steps/pcb/layers/comp_+_top/components':'CMP 0 0 0 0 N U1 Package\nTOP 7 0 0 0 N 1 0 A\nTOP 19 0 1 0 N 2 0 B\n'})
        result=source_inventory(path)
        self.assertNotIn('T:7',result['components']['U1'])
        self.assertEqual(len(result['source_validation']['conflicts']),1)

    def test_unrelated_bad_pin_does_not_disable_supported_explicit_convention(self):
        path=odb_zip(self.root/'partial.zip',{
            'odb/steps/pcb/eda/data':'NET $NONE$\nNET V\nSNT TOP T 0 7\nNET G\nSNT TOP T 9 99\n',
            'odb/steps/pcb/layers/comp_+_top/components':'CMP 0 0 0 0 N U1 Package\nTOP 7 0 0 0 N 1 0 A\nTOP 19 0 1 0 N 2 0 B\n'})
        result=source_inventory(path)
        self.assertEqual(result['components']['U1'],{'T:7':'V'})
        self.assertEqual(len(result['source_validation']['conflicts']),1)

    def test_native_attribute_and_id_separator_preserves_net_binding(self):
        from simulation_odb import tokens
        self.assertEqual(tokens('NET V;;ID=99'),['NET','V'])
        self.assertEqual(tokens('NET "POWER DOMAIN";0=1;ID=100'),['NET','POWER DOMAIN'])
        path=odb_zip(self.root/'ids.zip',{'odb/steps/pcb/eda/data':'NET $NONE$;;ID=1\nNET V;;ID=2\nSNT TOP T 0 0;;ID=3\nNET G;0=1;ID=4\nSNT TOP T 0 1\n'})
        result=source_inventory(path)
        self.assertEqual(result['nets'],['V','G'])
        self.assertEqual(result['components']['U1'],{'T:0':'V','T:1':'G'})

    def test_empty_optional_component_metadata_does_not_invent_values(self):
        path=odb_zip(self.root/'empty-meta.zip',{'odb/steps/pcb/layers/comp_+_top/components':'CMP 0 0 0 0 N U1 Package\nPKG \nIPN \nTOP 0 0 0 0 N 1 0 Shared\nTOP 1 0 1 0 N 2 0 Shared\n'})
        result=source_inventory(path)
        self.assertEqual(result['component_details']['U1']['properties']['IPN'][0]['value'],'')
        self.assertEqual(result['components']['U1'],{'T:0':'V','T:1':'G'})

    def test_layer_attributes_supply_real_thickness_and_evidence(self):
        path=odb_zip(self.root/'thickness.zip',{
            'odb/steps/pcb/layers/top/attrlist':'UNITS=MM\n.copper_weight=40\n.layer_dielectric=9\n',
            'odb/steps/pcb/layers/core/attrlist':'UNITS=INCH\n.layer_dielectric=0.004\n',
            'odb/steps/pcb/layers/bottom/attrlist':'UNITS=INCH\n.copper_weight=1\n.layer_dielectric=3\n'})
        top,core,bottom=source_inventory(path)['layers']
        self.assertEqual(top['thickness_um'],40);self.assertEqual(top['thickness_status'],'valid')
        self.assertAlmostEqual(core['thickness_um'],101.6)
        self.assertAlmostEqual(bottom['thickness_um'],34.29);self.assertEqual(bottom['thickness_status'],'candidate')
        self.assertEqual(bottom['thickness_source']['raw_value'],'1');self.assertEqual(bottom['thickness_source']['records'][0]['line'],2)
        self.assertEqual(top['thickness_source']['attribute'],'.copper_weight')

    def test_thickness_missing_invalid_or_conflicting_never_falls_back_to_other_material(self):
        for text in ['.layer_dielectric=1','UNITS=MM\n.layer_dielectric=1', 'UNITS=MM\n.copper_weight=0',
                     'UNITS=MM\n.copper_weight=-1','UNITS=MM\n.copper_weight=nan','UNITS=MM\n.copper_weight=1e999',
                     'UNITS=FURLONG\n.copper_weight=1','UNITS=MM\nUNITS=INCH\n.copper_weight=1',
                     'UNITS=MM\n.copper_weight=1\n.copper_weight=2']:
            with self.subTest(text=text):
                result=layer_thickness(list(enumerate(text.splitlines(),1)),'metal','layers/a/attrlist')
                self.assertIsNone(result['thickness_um']);self.assertEqual(result['thickness_status'],'missing');self.assertTrue(result['thickness_issue'])
        result=layer_thickness([(1,'UNITS=MM'),(2,'.layer_dielectric=.02')],'solder_mask','a')
        self.assertEqual(result['thickness_um'],20)

    def test_real_source_identities_and_same_named_pins_are_separate(self):
        path=odb_zip(self.root/'board.zip');result=source_inventory(path)
        self.assertEqual(len(result['layers']),3);self.assertEqual(len(result['nonstack_layers']),1)
        self.assertEqual(result['components']['U1'],{'T:0':'V','T:1':'G'})
        self.assertEqual(result['source_validation']['selectable_pins'],2)
        self.assertFalse(result['native_verified']);self.assertIsNone(result['layers'][0]['thickness_um'])
        self.assertEqual(result['origin'],'odb_source_verified')

    def test_component_properties_preserve_raw_values_and_only_parse_explicit_units(self):
        content='CMP 0 0 0 0 N U1 Package\nPRP Value \'104\'\nPRP PackageReference \'0805\'\nPRP ManufacturerPartNumber \'P1\'\nTOP 0 0 0 0 N 1 0 A\nTOP 1 0 1 0 N 2 0 B\n'
        result=source_inventory(odb_zip(self.root/'raw.zip',{'odb/steps/pcb/layers/comp_+_top/components':content}))
        d=result['component_details']['U1'];self.assertEqual(d['raw_value'],'104');self.assertNotIn('source_model',d)
        self.assertEqual(d['part_number'],'P1');self.assertEqual(d['package'],'0805')
        result=source_inventory(odb_zip(self.root/'typed.zip',{'odb/steps/pcb/layers/comp_+_top/components':content.replace("'104'","'10nF'")}))
        self.assertEqual(result['component_details']['U1']['source_model']['C'],{'value':'10','unit':'nF'})

    def test_conflicts_are_preserved_and_not_selectable(self):
        path=odb_zip(self.root/'bad.zip',{'odb/steps/pcb/eda/data':'NET $NONE$\nNET V\nSNT TOP T 0 1\nNET G\nSNT TOP T 0 1\nSNT TOP T 0 9\n'})
        result=source_inventory(path)
        self.assertEqual(result['components']['U1'],{})
        self.assertEqual(result['source_validation']['total_pins'],2)
        self.assertEqual(len(result['source_validation']['conflicts']),2)
        self.assertEqual(len(result['source_validation']['orphan_references']),1)

    def test_encoding_must_be_explicit_not_replaced_or_guessed(self):
        path=odb_zip(self.root/'legacy.zip',{'odb/steps/pcb/eda/data':'NET $NONE$\nNET 电源\nSNT TOP T 0 0\nNET 地\nSNT TOP T 0 1\n'},'gb18030')
        with self.assertRaisesRegex(ValueError,'编码不匹配'):source_inventory(path)
        self.assertEqual(source_inventory(path,encoding='gb18030')['nets'],['电源','地'])

    def test_auto_encoding_records_actual_codec_and_keeps_chinese_identities(self):
        content='NET $NONE$\nNET 电源\nSNT TOP T 0 0\nNET 地\nSNT TOP T 0 1\n'
        for codec,expected in [('utf8','utf-8-sig'),('gb18030','gb18030')]:
            path=odb_zip(self.root/(codec+'.zip'),{'odb/steps/pcb/eda/data':content},codec)
            result=source_inventory(path,encoding='auto')
            self.assertEqual(result['nets'],['电源','地'])
            self.assertEqual(result['source_encoding'],expected)
            self.assertTrue(result['notes'])

    def test_auto_encoding_rejects_undecodable_text(self):
        path=odb_zip(self.root/'bad-encoding.zip')
        with zipfile.ZipFile(path,'a') as archive:
            archive.writestr('odb/steps/pcb/layers/top/attrlist',b'\xff')
        with self.assertRaisesRegex(ValueError,'未替换乱码'):source_inventory(path,encoding='auto')

    def test_copy_fingerprint_and_progress_without_native_dependency(self):
        source=odb_zip(self.root/'board.zip');info=design_info(source);events=[]
        result=read_source_inventory(dict(design=info),self.root/'job',events.append)
        self.assertEqual(info,design_info(source));self.assertEqual(result['design_sha256'],info['sha256'])
        self.assertEqual(design_info(result['source_copy'])['sha256'],info['sha256']);self.assertTrue(events)
        self.assertFalse(result['native_settings_applied'])

    def test_changed_source_missing_files_and_multiple_steps(self):
        source=odb_zip(self.root/'board.zip');info=design_info(source);info['sha256']='changed'
        with self.assertRaisesRegex(ValueError,'已变化'):read_source_inventory(dict(design=info),self.root/'job')
        with zipfile.ZipFile(source) as archive:matrix=archive.read('odb/matrix/matrix').decode()
        source=odb_zip(self.root/'multi.zip',{'odb/matrix/matrix':matrix+'STEP {\nCOL=2\nNAME=OTHER\n}\n'})
        result=source_inventory(source);self.assertEqual(result['state'],'requires_step_selection')
        self.assertEqual(source_inventory(source,step='PCB')['step'],'PCB')
        with self.assertRaisesRegex(ValueError,'不存在'):source_inventory(source,step='missing')

    def test_ambiguous_archive_and_bad_network_index_are_rejected(self):
        source=odb_zip(self.root/'duplicate.zip')
        with zipfile.ZipFile(source,'a') as archive:archive.writestr('ODB/MATRIX/MATRIX','duplicate')
        with self.assertRaisesRegex(ValueError,'冲突'):source_inventory(source)
        source=odb_zip(self.root/'invalid.zip',{'odb/steps/pcb/layers/comp_+_top/components':'CMP 0 0 0 0 N U1 Package\nTOP 0 0 0 0 N 99 0 P\n'})
        with self.assertRaisesRegex(ValueError,'索引无效'):source_inventory(source)


if __name__=='__main__':unittest.main()
