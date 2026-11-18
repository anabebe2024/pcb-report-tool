"""Isolated compute protocol, resource limits and unchanged error semantics."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import image_compute


class ComputeTests(unittest.TestCase):
    def test_parallel_callers_share_one_compute_slot(self):
        import threading,time
        entered=threading.Event();release=threading.Event();active=[];seen=[]
        def run(*args):
            active.append(1);seen.append(len(active));entered.set();release.wait(2);active.pop();return {}
        with patch('image_compute._compute',side_effect=run):
            a=threading.Thread(target=image_compute.compute,args=('group',[]));b=threading.Thread(target=image_compute.compute,args=('group',[]))
            try:
                a.start();self.assertTrue(entered.wait(1));b.start();time.sleep(.03);self.assertEqual(seen,[1])
            finally:release.set();a.join();b.join()
        self.assertEqual(seen,[1,1])

    def test_low_resource_and_small_cpu_limit(self):
        with patch('image_compute.os.cpu_count',return_value=64):self.assertEqual(image_compute.thread_limit('low'),1)
        with patch('image_compute.os.cpu_count',return_value=2):self.assertEqual(image_compute.thread_limit(),1)
        with patch('image_compute.os.cpu_count',return_value=None):self.assertEqual(image_compute.thread_limit(),1)

    def test_worker_unknown_task_reports_failure_not_success(self):
        with tempfile.TemporaryDirectory(dir=r'E:\AI_TempFile') as tmp:
            request=Path(tmp)/'in.json';output=Path(tmp)/'out.json'
            request.write_text(json.dumps(dict(kind='bad',threads=2)),encoding='utf8')
            self.assertEqual(image_compute.worker_main(request,output),1)
            value=json.loads(output.read_text(encoding='utf8'));self.assertEqual(value['error_type'],'ValueError');self.assertNotIn('result',value)

    def test_real_child_failure_does_not_open_gui_or_return_partial_result(self):
        with self.assertRaisesRegex(RuntimeError,'图片组为空'):
            image_compute.compute('group',[],profile='low')

    def test_compute_boundary_does_not_change_source_result(self):
        from review_candidates import CandidateDraft
        from test_review_candidates import fixture
        import copy
        original=fixture();before=copy.deepcopy(original);draft=CandidateDraft(original,'r')
        cid=draft.ids()[0];draft.edit(cid,'measured','17');rows=draft.reduce();rows[0]['values']['measured']['value']=99
        self.assertEqual(original,before)
        self.assertEqual(draft.row(cid)['values']['measured']['value'],17)

    def test_real_measurement_process_matches_existing_algorithm(self):
        from PIL import Image,ImageDraw
        from self_measurement import automatic
        with tempfile.TemporaryDirectory(dir=r'E:\AI_TempFile') as tmp:
            path=Path(tmp)/'sample.png';picture=Image.new('RGB',(400,260),(35,35,35));draw=ImageDraw.Draw(picture)
            draw.rectangle((5,45,394,69),fill=(220,180,90));draw.rectangle((5,150,394,179),fill=(220,180,90));picture.save(path)
            image=dict(image_id='test',file_name=path.name,width=400,height=260,calibration={'um_per_pixel':.5,'warnings':[]},items=[])
            params=dict(image=image,kind='image_stack',roi=[20,20,380,220],category='metal',exclusions=[],scale=.5)
            expected=automatic(path,**params);actual=image_compute.compute('measurement',[path],params,profile='low')
            self.assertEqual(expected,actual)
            self.assertEqual(len(actual),2)
            for item,truth in zip(actual,(12.5,15)):self.assertAlmostEqual(item['geometry_um'],truth,delta=.5)


if __name__=='__main__':unittest.main()
