"""Standalone boundary and safe offline rendering; no browser or solver is launched."""
import copy
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from simulation_frontend import sample_task,render_preview
from simulation_launcher import prepare_page,main


class Payload(HTMLParser):
    def __init__(self):super().__init__();self.active=False;self.data=[]
    def handle_starttag(self,tag,attrs):
        if tag=='script' and dict(attrs).get('id')=='initial-task':self.active=True
    def handle_endtag(self,tag):
        if tag=='script':self.active=False
    def handle_data(self,data):
        if self.active:self.data.append(data)


class SimulationLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='standalone_sim_',dir=os.environ.get('TEMP'))
        self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)

    def test_render_untrusted_names_as_data_and_preserve_source(self):
        task=sample_task();task['layers'][0]['name']='</script><script>attack()</script>'
        task['future']={'preserve':True};before=copy.deepcopy(task);html=render_preview(task)
        self.assertNotIn(task['layers'][0]['name'],html)
        parser=Payload();parser.feed(html);self.assertEqual(json.loads(''.join(parser.data)),task)
        self.assertEqual(task,before)

    def test_task_copy_does_not_write_source(self):
        source=self.root/'task.json';task=sample_task();source.write_text(json.dumps(task),encoding='utf8');before=source.read_bytes()
        page=prepare_page(self.root/'preview',source)
        parser=Payload();parser.feed(page.read_text(encoding='utf8'))
        self.assertEqual(json.loads(''.join(parser.data)),task);self.assertEqual(source.read_bytes(),before)

    def test_invalid_input_preserves_previous_page(self):
        page=prepare_page(self.root/'preview');before=page.read_bytes()
        source=self.root/'invalid.json';source.write_text('{"schema_version":99}',encoding='utf8')
        with self.assertRaises(ValueError):prepare_page(page.parent,source)
        self.assertEqual(page.read_bytes(),before)

    def test_launcher_no_open_and_explicit_open_are_separate(self):
        with patch('simulation_launcher.webbrowser.open',return_value=True) as opened:
            self.assertEqual(main(['--output',str(self.root),'--no-open']),0);opened.assert_not_called()
            self.assertEqual(main(['--output',str(self.root)]),0);opened.assert_called_once_with((self.root/'index.html').as_uri())

    def test_c_drive_is_rejected_without_writing(self):
        with self.assertRaises(ValueError):prepare_page('C:/simulation-do-not-write')

    def test_import_does_not_load_host_tk_or_business_store(self):
        process=subprocess.run([sys.executable,'-B','-c',
            "import simulation_launcher,sys; assert not {'pcb_report_app','managed_library_ui','tkinter','library_store'} & set(sys.modules)"],
            cwd=Path(__file__).parent,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),capture_output=True,text=True)
        self.assertEqual(process.returncode,0,process.stderr)

    def test_preview_is_self_contained_and_synthetic(self):
        task=sample_task();html=render_preview(task)
        self.assertTrue(all(r['source']['kind']=='synthetic' for r in task['layers']))
        self.assertEqual(task['confirmations'],{});self.assertEqual(task['design'],{})
        self.assertIn("connect-src 'none'",html);self.assertIn('CC BY 4.0',html)
        for forbidden in ('localStorage','sessionStorage','fetch(', 'XMLHttpRequest', '<script src=', '<link href='):
            self.assertNotIn(forbidden,html)


if __name__=='__main__':unittest.main()
