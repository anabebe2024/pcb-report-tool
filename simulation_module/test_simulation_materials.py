"""Synthetic AMAT format tests; no proprietary material fixtures in Git."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from simulation_materials import read_amat,load_local_materials
from simulation_model import stack_issues
from simulation_frontend import sample_task,render_preview
from simulation_launcher import prepare_page


class SimulationMaterialsTests(unittest.TestCase):
    def test_escaped_quote_in_library_name_is_preserved_without_decrypting(self):
        rows,_=read_amat(self.library("$begin 'Vendor \\'49\\''\nIsEncrypted=true\nCypherText='opaque'\n$end 'Vendor \\'49\\''\n"))
        self.assertEqual(rows[0]['name'],"Vendor '49'")
        self.assertEqual(rows[0]['library_status'],'encrypted')

    def test_empty_modifier_is_scalar_but_nonempty_modifier_needs_review(self):
        template="$begin 'Mask'\n$begin 'MaterialDef'\n$begin 'Mask'\n$begin 'ModifierData'\n%s\n$end 'ModifierData'\npermittivity='3.1'\ndielectric_loss_tangent='0.035'\n$end 'Mask'\n$end 'MaterialDef'\n$end 'Mask'\n"
        for content,status in [('', 'scalar'),("modifier='temperature'",'complex')]:
            rows,_=read_amat(self.library(template%content))
            self.assertEqual(rows[0]['library_status'],status)

    def setUp(self):
        temp=tempfile.TemporaryDirectory(dir=os.environ.get('TEMP'));self.addCleanup(temp.cleanup);self.root=Path(temp.name)

    def library(self,text,name='synthetic.amat'):
        path=self.root/name;path.write_text(text,encoding='utf8');return path

    def test_legacy_scalars_missing_loss_not_filled_with_zero(self):
        path=self.library("$begin 'Synthetic conductor'\n simple('conductivity', 5.8e7)\n$end 'Synthetic conductor'\n$begin 'Synthetic dielectric'\n simple('permittivity', 4.4)\n$end 'Synthetic dielectric'\n")
        before=path.read_bytes();rows,receipt=read_amat(path,'2025.2')
        self.assertEqual(rows[0]['conductivity_s_m'],58000000)
        self.assertEqual(rows[0]['compatible_categories'],['metal'])
        self.assertEqual(rows[1]['permittivity'],4.4);self.assertNotIn('loss_tangent',rows[1]);self.assertEqual(rows[1]['library_status'],'incomplete')
        self.assertEqual(path.read_bytes(),before);self.assertEqual(receipt['sha256'],hashlib.sha256(before).hexdigest())

    def test_wrapped_material_scalar_does_not_read_appearance_as_properties(self):
        rows,_=read_amat(self.library("""$begin 'wrapped'
 $begin 'MaterialDef'
  $begin 'wrapped'
   permittivity='3.25'
   dielectric_loss_tangent='0.005'
   $begin 'AttachedData'
    permittivity='999'
   $end 'AttachedData'
  $end 'wrapped'
 $end 'MaterialDef'
$end 'wrapped'
"""))
        self.assertEqual(rows[0]['permittivity'],3.25);self.assertEqual(rows[0]['loss_tangent'],.005)
        self.assertEqual(rows[0]['library_status'],'scalar')

    def test_complex_tensor_and_expression_are_not_flattened_or_executed(self):
        rows,_=read_amat(self.library("""$begin 'tensor'
 simple('permittivity', 4)
 $begin 'permittivity'
  property_type='AnisoProperty'
  component1='7'
 $end 'permittivity'
$end 'tensor'
$begin 'expression'
 conductivity='evaluate_me(1)'
$end 'expression'
"""))
        self.assertNotIn('permittivity',rows[0]);self.assertEqual(rows[0]['library_status'],'complex')
        self.assertNotIn('conductivity_s_m',rows[1]);self.assertTrue(rows[1]['library_review_required'])
        self.assertIn('evaluate_me',rows[1]['properties_raw']['conductivity'])

    def test_encrypted_names_indexed_without_cipher_or_keys(self):
        rows,_=read_amat(self.library("""$begin 'EncryptionData'
 Key='never-export'
$end 'EncryptionData'
$begin 'protected'
 IsEncrypted=true
 CypherText='never-export-either'
$end 'protected'
"""))
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['name'],'protected')
        self.assertEqual(rows[0]['library_status'],'encrypted');self.assertEqual(rows[0]['compatible_categories'],[])
        self.assertNotIn('never-export',json.dumps(rows));self.assertNotIn('permittivity',rows[0])

    def test_continued_notes_do_not_create_fake_materials_and_indexes_are_metadata(self):
        rows,receipt=read_amat(self.library("$begin 'real'\n Notes='text\\\n$begin \'not-a-material\' continuation'\n simple('conductivity', 10)\n$end 'real'\n$begin '$index$'\n$end '$index$'\n$end '$index$'\n"))
        self.assertEqual([r['name'] for r in rows],['real']);self.assertEqual(len(receipt['warnings']),1)

    def test_bad_library_is_reported_without_discarding_good_libraries(self):
        self.library("$begin 'good'\n simple('conductivity', 12)\n$end 'good'\n",'good.amat')
        self.library("$begin 'bad'\n$end 'wrong'\n",'bad.amat')
        catalog=load_local_materials(self.root);self.assertEqual(len(catalog['materials']),1)
        self.assertEqual(catalog['status'],'partial');self.assertEqual(catalog['errors'][0]['file'],'bad.amat')
        path=self.library("$begin unknown-syntax\n$end unknown-syntax\n",'unknown.amat')
        with self.assertRaisesRegex(ValueError,'无法解析块标记'):read_amat(path)

    def test_duplicate_names_and_stable_identity_do_not_merge(self):
        self.library("$begin 'same'\n simple('conductivity', 10)\n$end 'same'\n",'one.amat')
        self.library("$begin 'same'\n simple('conductivity', 20)\n$end 'same'\n",'two.amat')
        first=load_local_materials(self.root);second=load_local_materials(self.root)
        self.assertEqual(len(first['materials']),2);self.assertEqual(first,second)
        self.library((self.root/'one.amat').read_text(encoding='utf8'),'identical-copy.amat')
        self.assertEqual(len(load_local_materials(self.root)['materials']),3)

    def test_launcher_separates_catalog_from_task_and_preserves_originals(self):
        path=self.library("$begin 'test'\n simple('conductivity', 100)\n$end 'test'\n")
        before=path.read_bytes();task=sample_task();original=json.dumps(task,sort_keys=True)
        html=render_preview(task,load_local_materials(self.root))
        self.assertIn('id="material-library"',html);self.assertEqual(json.dumps(task,sort_keys=True),original)
        page=prepare_page(self.root/'output',material_root=self.root);self.assertTrue(page.is_file());self.assertEqual(path.read_bytes(),before)
        complex_material=task['materials']['cu'];complex_material['library_review_required']=True
        self.assertTrue(any('原生解析' in issue for issue in stack_issues(task)))


if __name__=='__main__':unittest.main()
