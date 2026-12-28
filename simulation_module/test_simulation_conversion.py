import unittest
import tempfile
from pathlib import Path
import tarfile
import io
import hashlib
from simulation_conversion import verify_inventory,render,stage_net_names,repair_surface_pins


class ConversionTests(unittest.TestCase):
    def test_staged_subnets_are_canonical_without_modifying_source(self):
        from test_simulation_odb import odb_zip
        from simulation_odb import source_inventory
        from simulation_adapter import stage_design
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            source=odb_zip(root/'source.zip',{
                'odb/steps/pcb/eda/data':'LYR Top\nNET $NONE$\nNET V\nSNT TOP T 0 0\nFID C 0 0\nSNT TOP T 0 0\nFID C 0 1\nNET G\n',
                'odb/steps/pcb/layers/comp_+_top/components':'UNITS=MM\nCMP 0 0 0 0 N U1 Package\nTOP 0 0 0 0 N 1 99 A\nTOP 1 1 0 0 N 1 20 A\n',
                'odb/steps/pcb/layers/top/features':'UNITS=MM\nP 0 0 0 P 0\nP 1 0 0 P 0\n',
                'odb/steps/pcb/netlists/cadnet/netlist':'UNITS=MM\n$1 V\n1 .5 1 0 B e e\n'})
            original=source.read_bytes();inv=source_inventory(source)
            staged=stage_design(source,root/'stage')
            target,_=stage_net_names(staged,'utf-8-sig','pcb',inventory=inv)
            result=source_inventory(target)
            self.assertEqual(result['components'],inv['components'])
            self.assertFalse(result['source_validation']['reconciled'])
            self.assertFalse(result['source_validation']['conflicts'])
            self.assertEqual(source.read_bytes(),original)
            with tarfile.open(staged) as archive:
                files={m.name:archive.extractfile(m).read() for m in archive.getmembers()}
            files['steps/pcb/eda/data']=files['steps/pcb/eda/data'].replace(b'FID C 0 1\n',b'')
            no_geometry=root/'missing-geometry.tgz'
            with tarfile.open(no_geometry,'w:gz') as archive:
                for name,data in files.items():
                    member=tarfile.TarInfo(name);member.size=len(data);archive.addfile(member,io.BytesIO(data))
            with self.assertRaisesRegex(ValueError,'几何关联'):
                stage_net_names(no_geometry,'utf-8-sig','pcb',inventory=inv)

    def test_native_coordinate_rounding_does_not_resolve_ambiguous_pads(self):
        from simulation_siwave import match_position
        row=dict(ref='U1',pin='P',x_mm=1.,y_mm=2.,net_id=1)
        self.assertEqual(match_position([row],'U1',1.,2.000014,'P')['pin'],'P')
        with self.assertRaises(ValueError):match_position([row],'U1',1.,2.001,'P')
        with self.assertRaises(ValueError):match_position([row,row],'U1',1.,2.,'P')

    def test_surface_span_repair_requires_unique_zero_drill_source_evidence(self):
        text='UNITS 0.001 mm\nB_LAYERS\n  2 `top` METAL x\nE_LAYERS\nB_PADSTACKS\n  7 `unknown` "copper" 0.2\n    B_PADSTACK_GEOM\n      2 E 0.45 0.45 0 REGULAR 0 0\n    E_PADSTACK_GEOM\nE_PADSTACKS\n  X 8 2 20 7 4 5 0 part U9 3 \\ 0\n'
        evidence=[dict(layer='top',x=4,y=5,diameter=.45,file='source',line=1)]
        fixed,changes=repair_surface_pins(text,evidence)
        self.assertEqual(len(changes),1);self.assertIn('X 8 2 2 7',fixed)
        self.assertEqual(repair_surface_pins(fixed,evidence)[1],[])
        for records in ([],evidence+evidence,[dict(evidence[0],diameter=.5)]):self.assertEqual(repair_surface_pins(text,records)[1],[])
        self.assertEqual(repair_surface_pins(text.replace('0 REGULAR','0.1 REGULAR'),evidence)[1],[])
        empty=text.replace('0.45 0.45 0 REGULAR','0 0 0 REGULAR')
        restored,changes=repair_surface_pins(empty,evidence)
        self.assertEqual(len(changes),1);self.assertIn('SIM_SOURCE_PAD_',restored)
        self.assertNotEqual(changes[0]['padstack'],'7')
        self.assertEqual(repair_surface_pins(restored,evidence)[1],[])
    def test_selected_step_isolated_without_modifying_layer_matrix(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'input.tgz'
            files={'matrix/matrix':b'STEP {\nCOL=1\nNAME=A\n}\nSTEP {\nCOL=2\nNAME=B\n}\nLAYER {\nROW=1\nNAME=TOP\n}\n','steps/a/eda/data':b'NET OLD\n','steps/b/eda/data':b'NET GND\n'}
            with tarfile.open(source,'w:gz') as archive:
                for name,data in files.items():
                    member=tarfile.TarInfo(name);member.size=len(data);archive.addfile(member,io.BytesIO(data))
            result,_=stage_net_names(source,'utf8','B')
            with tarfile.open(result) as archive:
                matrix=archive.extractfile('matrix/matrix').read()
                self.assertNotIn(b'NAME=A',matrix);self.assertIn(b'COL=1\nNAME=B',matrix);self.assertIn(b'NAME=TOP',matrix)
                self.assertNotIn('steps/a/eda/data',archive.getnames());self.assertIn('steps/b/eda/data',archive.getnames())

    def test_unicode_net_alias_preserves_source_and_indices(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'input.tgz';data='NET "电源_备用"\nSNT TOP T 0 1\nNET GND\n'.encode('gb18030')
            with tarfile.open(source,'w:gz') as archive:
                member=tarfile.TarInfo('board/steps/main/eda/data');member.size=len(data);archive.addfile(member,io.BytesIO(data))
            before=hashlib.sha256(source.read_bytes()).digest();result,mapping=stage_net_names(source,'gb18030')
            self.assertEqual(hashlib.sha256(source.read_bytes()).digest(),before)
            self.assertEqual(list(mapping),['电源_备用'])
            with tarfile.open(result) as archive:text=archive.extractfile(archive.getmembers()[0]).read().decode('gb18030')
            self.assertIn('SNT TOP T 0 1\nNET GND',text);self.assertIn(mapping['电源_备用'],text)
    def test_complete_reference_with_spaces_is_not_last_word(self):
        source=dict(layers=[],components={'VIN_用 空格':{},'U1':{}})
        native=dict(components=['POWER VIN_用 空格','PART U1'])
        self.assertEqual(verify_inventory(source,native,''),[])
        with self.assertRaises(ValueError):
            verify_inventory(source,dict(components=['POWER 空格','PART U1']),'')

    def test_changed_component_name_requires_unique_complete_physical_evidence(self):
        source=dict(layers=[],components={'VIN_用':{'T:0':'V'}})
        points={('VIN_用','T:0'):dict(x_mm=10,y_mm=20,label='1')}
        native=dict(components=['PART TRANSLATED'])
        cmp='LENGTH_UNITS 0.001\nX 1 2 3 4 10 20 0 part TRANSLATED 1\n'
        verify_inventory(source,native,'',cmp,points)
        self.assertEqual(native['component_mapping'],{'VIN_用':'TRANSLATED'})
        duplicate=cmp+'X 1 2 3 4 10 20 0 part OTHER 1\n'
        with self.assertRaisesRegex(ValueError,'无法对应'):verify_inventory(source,dict(components=[]),'',duplicate,points)

    def test_layer_bindings_are_evidence_not_list_order(self):
        source=dict(layers=[dict(id='a',name='TOP',category='metal')],components={'U1':{}})
        self.assertEqual(verify_inventory(source,dict(components=['U1']),"LayerName='top'"),[dict(source_id='a',native_name='top',category='metal')])
        self.assertEqual(verify_inventory(source,dict(components=['AD9361 U1']),"LayerName='top'")[0]['source_id'],'a')
        for stack in ("LayerName='other'","LayerName='top' LayerName='TOP'"):
            with self.assertRaises(ValueError):verify_inventory(source,dict(components=['U1']),stack)
        with self.assertRaises(ValueError):verify_inventory(source,dict(components=[]),"LayerName='top'")

    def test_native_receipt_serializes_before_opening_output(self):
        code=render('request.json')
        self.assertLess(code.index('text=unicode(json.dumps'),code.index("'response.json.tmp'"))
        self.assertIn('Reopened networks differ',code)
