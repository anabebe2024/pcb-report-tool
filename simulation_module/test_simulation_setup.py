import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from simulation_setup import checked_resource,deploy,configure_ansys
from simulation_native import test_capacitors


class SetupTests(unittest.TestCase):
    def test_real_configuration_window_can_build_and_close(self):
        import tkinter as tk
        from simulation_setup import main
        with tempfile.TemporaryDirectory(dir='E:/AI_TempFile') as temp:
            def close(window):
                window.update();self.assertTrue(window.winfo_children());window.event_generate('<Tab>');window.update();window.destroy()
            for theme in ('light','dark'):
                (Path(temp)/'pcb_view_settings.json').write_text(json.dumps(dict(ui=dict(theme=theme,reduce_motion=True,high_contrast=True))))
                with patch.object(tk.Tk,'mainloop',close):self.assertEqual(main(Path(temp)),0)
    def test_configured_install_preserves_unknown_preferences(self):
        with tempfile.TemporaryDirectory(dir='E:/AI_TempFile') as temp:
            root=Path(temp);app=root/'app';app.mkdir();(app/'settings.json').write_text('{"keep":17}')
            (root/'ansysedt.exe').touch();(root/'siwave.exe').touch()
            with patch('simulation_environment.executable_version',return_value='2025.2'):
                configure_ansys(app,root/'ansysedt.exe')
            self.assertEqual(json.loads((app/'settings.json').read_text())['keep'],17)
            with patch('simulation_environment.executable_version',return_value='2019.2'):
                with self.assertRaises(ValueError):configure_ansys(app,root/'ansysedt.exe')
            for version in ('2020.1','2020.2','2024.2','2026.1'):
                with patch('simulation_environment.executable_version',return_value=version):configure_ansys(app,root/'ansysedt.exe')
    def test_resource_hash_is_required(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'x';p.write_bytes(b'ok');row=dict(path='x',sha256=hashlib.sha256(b'ok').hexdigest())
            self.assertEqual(checked_resource(temp,row),p)
            p.write_bytes(b'bad')
            with self.assertRaises(ValueError):checked_resource(temp,row)
            with self.assertRaises(ValueError):checked_resource(temp,dict(path='../elsewhere',sha256=''))

    def test_one_broken_resource_does_not_block_other_selected_components(self):
        with tempfile.TemporaryDirectory(dir='E:/AI_TempFile') as temp:
            root=Path(temp);app=root/'app';app.mkdir()
            (root/'resources.json').write_text(json.dumps({k:dict(title=k,path='missing',sha256='bad') for k in ('repair','vc')}))
            with patch('simulation_setup.inspect',return_value={}),patch('simulation_setup.machine_info',return_value=dict(runtimes=dict(vc_x64=1))):result=deploy(root,app,['repair','vc'])
            self.assertEqual([r['state'] for r in result],['failed','already_installed'])

    def test_repair_preserves_user_settings_and_original_backup(self):
        with tempfile.TemporaryDirectory(dir='E:/AI_TempFile') as temp:
            root=Path(temp);app=root/'app';app.mkdir();(app/'settings.json').write_text('{"user":1}');(app/'engine.txt').write_text('old')
            with zipfile.ZipFile(root/'repair.zip','w') as z:z.writestr('engine.txt','new')
            row=dict(path='repair.zip',sha256=hashlib.sha256((root/'repair.zip').read_bytes()).hexdigest(),title='repair')
            (root/'resources.json').write_text(json.dumps(dict(repair=row)))
            with patch('simulation_setup.inspect',return_value={}):result=deploy(root,app,['repair'])
            self.assertEqual(result[0]['state'],'completed');self.assertEqual((app/'engine.txt').read_text(),'new')
            self.assertEqual((app/'settings.json').read_text(),'{"user":1}')
            self.assertEqual((Path(result[0]['backup'])/'engine.txt').read_text(),'old')

    def test_repair_rejects_user_file_payload(self):
        with tempfile.TemporaryDirectory(dir='E:/AI_TempFile') as temp:
            root=Path(temp);app=root/'app';app.mkdir()
            with zipfile.ZipFile(root/'repair.zip','w') as z:z.writestr('settings.json','bad')
            (root/'resources.json').write_text(json.dumps(dict(repair=dict(path='repair.zip',sha256=hashlib.sha256((root/'repair.zip').read_bytes()).hexdigest(),title='repair'))))
            with patch('simulation_setup.inspect',return_value={}):result=deploy(root,app,['repair'])
            self.assertEqual(result[0]['state'],'failed');self.assertFalse((app/'settings.json').exists())

    def test_test_capacitors_only_after_explicit_permission(self):
        text='B_CAP "C1" "part" 0\nX 1\n"???" "???"\nE_CAP\n'
        with self.assertRaises(ValueError):test_capacitors(text,'preserve')
        self.assertEqual(test_capacitors(text,'test_100nf'),[dict(ref='C1',part='part')])
        self.assertEqual(test_capacitors(text.replace('???','0'),'preserve'),[])


if __name__=='__main__':unittest.main()
