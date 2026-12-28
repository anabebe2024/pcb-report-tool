import sys
import unittest
import os
import tempfile
import json
from pathlib import Path
from unittest.mock import MagicMock
from unittest.mock import patch
from simulation_runtime import command
from simulation_picker import design_candidates,browse_designs,main as pick


class RuntimeTests(unittest.TestCase):
    def test_worker_error_has_traceback_and_diagnostics_excludes_private_payload(self):
        from simulation_worker import main
        from simulation_service import WorkerFailure,export_diagnostics
        import zipfile
        with tempfile.TemporaryDirectory(dir=os.environ.get('TEMP')) as folder:
            root=Path(folder);request=root/'request.json';response=root/'response.json'
            request.write_text('{"action":"unsupported"}','utf8')
            with patch.object(sys,'argv',['worker',str(request),str(response)]):self.assertEqual(main(),1)
            result=json.loads(response.read_text('utf8'))
            self.assertEqual(result['error_type'],'ValueError')
            self.assertIn('Traceback',(root/'exception.log').read_text('utf8'))
            (root/'worker.log').write_text('','utf8')
            error=WorkerFailure(result,root)
            self.assertNotIn(str(root/'worker.log'),error.details['diagnostic_files'])
            archive=export_diagnostics(dict(id='test',error=error.details),root/'diagnostics')
            with zipfile.ZipFile(archive) as z:
                self.assertIn('worker/response.json',z.namelist());self.assertIn('worker/exception.log',z.namelist())
                self.assertFalse(any('request.json' in n for n in z.namelist()))

    def test_service_prefers_error_receipt_and_reports_missing_or_invalid_receipt(self):
        from simulation_service import run_worker,WorkerFailure
        for payload in ('{"ok":false,"error":"完整位号 VIN_用","error_code":"IDENTITY","phase":"对象核对"}', 'broken', None):
            with self.subTest(payload=payload),tempfile.TemporaryDirectory(dir=os.environ.get('TEMP')) as folder:
                def launch(argv,**kwargs):
                    if payload is not None:Path(argv[-1]).write_text(payload,'utf8')
                    child=MagicMock();child.poll.return_value=1;child.returncode=1;return child
                with patch('simulation_service.subprocess.Popen',side_effect=launch):
                    with self.assertRaises(WorkerFailure) as raised:run_worker(sys.executable,{'action':'dcir_preview'},workspace=folder)
                details=raised.exception.details
                if payload and payload.startswith('{'):
                    self.assertEqual(details['message'],'完整位号 VIN_用');self.assertEqual(details['phase'],'对象核对')
                elif payload:self.assertEqual(details['code'],'WORKER_RECEIPT_INVALID')
                else:self.assertIn('没有有效回执',details['message'])

    def test_explicit_network_probe_keeps_loopback_and_external_status_separate(self):
        from simulation_runtime import network_check
        connection=MagicMock()
        with patch('socket.create_connection',side_effect=[connection,OSError('blocked')]) as connect:
            result=network_check(1234)
        self.assertTrue(result['loopback']);self.assertFalse(result['external_tcp'])
        self.assertEqual(connect.call_args_list[0].args[0],('127.0.0.1',1234))

    def test_later_progress_preserves_conversion_directory_but_updates_phase(self):
        from simulation_worker import record_progress
        with tempfile.TemporaryDirectory(dir=os.environ.get('TEMP')) as folder:
            root=Path(folder)
            record_progress(root,dict(phase='转换',native_directory='E:/conversion'))
            record_progress(root,dict(phase='参数检查'))
            value=json.loads((root/'progress.json').read_text('utf8'))
            self.assertEqual(value,dict(phase='参数检查',native_directory='E:/conversion'))

    def test_directory_discovery_lists_all_designs_without_merging(self):
        from test_simulation_odb import odb_zip
        import zipfile
        with tempfile.TemporaryDirectory(dir=os.environ.get('TEMP')) as folder:
            root=Path(folder);archive=odb_zip(root/'first.zip')
            with zipfile.ZipFile(archive) as z:z.extractall(root/'expanded')
            (root/'notes.txt').write_text('not a design','utf8')
            expected=[str((root/'expanded/odb').resolve()),str(archive.resolve())]
            self.assertEqual(design_candidates(root),expected)
            self.assertEqual(design_candidates(root/'expanded'),expected[:1])
            self.assertEqual(design_candidates(archive),expected[1:])
            with self.assertRaisesRegex(ValueError,'ZIP'):design_candidates(root/'notes.txt')
            with self.assertRaisesRegex(ValueError,'不存在'):design_candidates(root/'absent')

    def test_in_page_browser_lists_folders_and_supported_archives_only(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('TEMP')) as folder:
            root=Path(folder);(root/'子目录').mkdir()
            for name in ('one.zip','two.tgz','three.tar.gz','notes.txt'):(root/name).write_bytes(b'placeholder')
            result=browse_designs(root)
            self.assertEqual(result['entries'][0]['name'],'子目录')
            self.assertEqual(len(result['entries']),4)
            self.assertEqual(result['parent'],str(root.parent))
            with self.assertRaisesRegex(ValueError,'D/E'):browse_designs('C:/')
            with self.assertRaisesRegex(ValueError,'目录不存在'):browse_designs(root/'absent')

    def test_picker_file_directory_cancel_and_visible_parent(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('TEMP')) as folder:
            response=Path(folder)/'response.json'
            for mode,method in [('file','askopenfilename'),('directory','askdirectory')]:
                root=MagicMock()
                with patch('tkinter.Tk',return_value=root),patch('tkinter.filedialog.'+method,return_value='') as dialog,patch.object(sys,'argv',['picker',str(response),mode]):
                    pick()
                dialog.assert_called_once();root.attributes.assert_called_once_with('-topmost',True)
                root.update.assert_called_once();root.destroy.assert_called_once()
                self.assertEqual(json.loads(response.read_text('utf8')),{'path':None})

    def test_picker_failure_is_structured_not_silent(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('TEMP')) as folder:
            response=Path(folder)/'response.json'
            with patch('tkinter.Tk'),patch('tkinter.filedialog.askopenfilename',side_effect=RuntimeError('dialog failed')),patch.object(sys,'argv',['picker',str(response),'file']):pick()
            self.assertIn('dialog failed',json.loads(response.read_text('utf8'))['error'])

    def test_frozen_worker_uses_explicit_role_not_python_script_arguments(self):
        with patch.object(sys,'frozen',True,create=True):
            self.assertEqual(command('worker','request.json','response.json'),[sys.executable,'--worker','request.json','response.json'])

    def test_source_worker_keeps_interpreter_protocol(self):
        with patch.object(sys,'frozen',False,create=True):
            result=command('worker','request.json','response.json')
        self.assertEqual(result[0:2],[sys.executable,'-B'])
        self.assertTrue(result[2].endswith('simulation_worker.py'))
