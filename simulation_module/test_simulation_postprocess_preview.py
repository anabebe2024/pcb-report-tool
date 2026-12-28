"""Real loopback review service: scoped writes and selection validation."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from simulation_postprocess import default_config
from simulation_postprocess_preview import render_review


class PostprocessPreviewTests(unittest.TestCase):
    def test_review_is_explicit_about_simulation(self):
        page=render_review(dict(name='<task>',networks=['GND'],layers=['L1']))
        self.assertIn('不会调用SIwave或更改工程',page)
        self.assertIn('setBusy(true)',page)
        self.assertIn('scale-item',page)
        self.assertNotIn('>立即求解<',page)

    def test_real_server_validates_origin_and_preserves_preset(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);context=root/'context.json'
            context.write_text(json.dumps(dict(name='fixture',networks=['GND'],layers=['L1'])),'utf8')
            child=subprocess.Popen([sys.executable,'-B','simulation_postprocess_preview.py','--context',str(context),'--output',str(root)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            lines=queue.Queue()
            threading.Thread(target=lambda:lines.put(child.stdout.readline()),daemon=True).start()
            try:
                url=lines.get(timeout=10).strip()
                self.assertTrue(url.startswith('http://127.0.0.1:'))
                self.assertIn('独立交互审核'.encode(),urlopen(url,timeout=3).read())
                config=default_config();config['future_metadata']={'preserve':True}
                request=lambda origin:Request(url+'review/save',data=json.dumps(config).encode(),headers={'Origin':origin,'Content-Type':'application/json'})
                with self.assertRaises(HTTPError) as wrong:urlopen(request('http://foreign.invalid'),timeout=3)
                self.assertEqual(wrong.exception.code,403)
                response=json.load(urlopen(request(url[:-1]),timeout=3))
                saved=json.loads(Path(response['path']).read_text('utf8'))
                self.assertEqual(saved,config)
                self.assertNotIn('directory',saved)
                legacy=dict(config,schema_version=1,items=['voltage'])
                normalize=Request(url+'review/normalize',data=json.dumps(legacy).encode(),headers={'Origin':url[:-1],'Content-Type':'application/json'})
                normalized=json.load(urlopen(normalize,timeout=3))['config']
                self.assertEqual(normalized['schema_version'],2)
                self.assertEqual(normalized['items'],['voltage'])
                with self.assertRaises(HTTPError):urlopen(url+'context.json',timeout=3)
                config['networks']=dict(mode='selected',selected=['OTHER'])
                with self.assertRaises(HTTPError) as invalid:urlopen(request(url[:-1]),timeout=3)
                self.assertEqual(invalid.exception.code,400)
            finally:
                child.terminate();child.wait(timeout=10)
                child.stdout.close();child.stderr.close()


if __name__=='__main__':unittest.main()
