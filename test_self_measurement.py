import copy,math,unittest
from unittest.mock import patch,Mock
from types import SimpleNamespace
from pathlib import Path
from self_measurement import distance,parallel,save_measurement,automatic,draw_evidence
from review_candidates import CandidateDraft
from test_review_candidates import fixture


class MeasurementTests(unittest.TestCase):
    def test_parallel_is_normal_distance(self):
        self.assertEqual(distance([[0,0],[3,4]]),5)
        self.assertAlmostEqual(parallel([[0,0],[10,10],[0,10]])[0],math.sqrt(50))
        with self.assertRaises(ValueError):distance([[1,1],[1,1]])

    def test_save_and_remeasure_keep_identity_order_and_history(self):
        model=CandidateDraft(fixture(),'r');im=model.table['result']['images'][0]
        payload=dict(target='Metal-1',category='metal',mode='points',pixels=50,scale=.5,roi=[0,0,100,100],points=[[0,0],[30,40]],lines=[[[0,0],[30,40]]])
        cid=save_measurement(model,im,payload);order=list(model.ids())
        self.assertEqual(model.row(cid)['values']['measured']['value'],25)
        self.assertEqual(model.row(cid)['method'],'用户两点自测')
        with self.assertRaisesRegex(ValueError,'解锁'):save_measurement(model,im,payload,cid)
        model.lock(cid,False);payload['pixels']=60;save_measurement(model,im,payload,cid)
        self.assertEqual(model.ids(),order);self.assertEqual(len(model.state['records'][cid]['measurement_history']),2)
        self.assertEqual(model.row(cid)['values']['measured']['value'],30)
        model.lock(cid,False);payload['scale']=None;save_measurement(model,im,payload,cid)
        self.assertEqual(model.row(cid)['unit'],'px');self.assertFalse(model.valid(cid))

    def test_auto_geometry_explicitly_disables_annotation_path(self):
        im=fixture()['result']['images'][0];im.update(width=200,height=200,file_name='sample.jpg')
        result=dict(items=[],roi=[0,0,200,200],calibration=im['calibration'],annotation_only=False)
        with patch('slice_vision.measure_image',return_value=result) as run,patch('image_materials.extend_group'):
            automatic(Path('sample.jpg'),im,'image_stack',[0,0,200,200],'metal',[],scale=.5)
            self.assertEqual(run.call_args.kwargs['prepared']['annotations'],[])
            self.assertTrue(run.call_args.args[2]['geometry_supplement'])

    def test_automatic_synthetic_metal_and_dielectric(self):
        from slice_vision import vision_modules
        cv,np=vision_modules();pixels=np.full((260,400,3),35,np.uint8)
        pixels[45:70,5:395]=[90,180,220];pixels[150:180,5:395]=[90,180,220]
        im=dict(image_id='im',width=400,height=260,file_name='sample.jpg',calibration={'um_per_pixel':.5,'warnings':[]},items=[])
        with patch('slice_vision.read_image',return_value=pixels),patch('image_materials.read_image',return_value=pixels):
            metals=automatic(Path('sample.jpg'),im,'image_stack',[20,20,380,220],'metal',[],scale=.5)
            die=automatic(Path('sample.jpg'),im,'image_stack',[20,20,380,220],'dielectric',[],scale=.5)
        self.assertEqual(len(metals),2);self.assertTrue(any(m.get('geometry_um') for m in metals))
        for item,truth in zip(metals,(12.5,15.)):self.assertAlmostEqual(item['geometry_um'],truth,delta=.5)
        self.assertEqual(len(die),1);self.assertAlmostEqual(die[0]['geometry_um'],40,delta=1)


    def test_via_automatic_walls_and_diameter(self):
        from slice_vision import vision_modules
        cv,np=vision_modules();pixels=np.full((360,300,3),35,np.uint8)
        pixels[:,70:90]=[70,190,230];pixels[:,200:220]=[70,190,230]
        im=dict(image_id='v',width=300,height=360,items=[],calibration={'um_per_pixel':1,'warnings':[]},file_name='sample.jpg')
        with patch('slice_vision.read_image',return_value=pixels):
            for category in ('left_wall','right_wall','visible_diameter'):
                items=automatic(Path('sample.jpg'),im,'image_via',[30,20,260,340],category,[],scale=1)
                self.assertEqual(len(items),1,category)
                self.assertIsNotNone(items[0].get('geometry_um'),category)
                truth=110 if category=='visible_diameter' else 20
                self.assertAlmostEqual(items[0]['geometry_um'],truth,delta=max(1,truth*.02))


class WorkbenchTests(unittest.TestCase):
    def test_via_candidate_roundtrip_and_main_edit(self):
        from slice_library import import_images,get_table
        from test_slice_images import fixture as image_fixture,CODE
        from PIL import Image
        path=self.root/(CODE+'-Via-A1.jpg');Image.new('RGB',(200,200)).save(path)
        with patch('slice_library.process_group',side_effect=lambda paths,guides=None:image_fixture(paths[0],'image_via')):report=import_images(self.app.store,[path])
        identity=report['groups'][0];rid,gid=identity['report_id'],identity['id']
        draft=CandidateDraft(get_table(self.app.store,rid,gid,False),rid)
        image=draft.table['result']['images'][0]
        payload=dict(target='left_wall',category='left_wall',mode='parallel',pixels=50,scale=.5,roi=[10,10,150,150],lines=[[[20,20],[20,80]],[[70,20],[70,80]]])
        cid=save_measurement(draft,image,payload);self.app._reload_data();self.app._switch_view('image_via');self.app._save_candidate_table(draft)
        idx=next(i for i,v in enumerate(self.app.visual_rows) if (self.app._child(i,'image_via.measured') or {}).get('source_candidate_id')==cid)
        key=self.app._cell_key(idx,'image_via.measured');self.assertTrue(self.app._is_locked(key))
        self.app.selection={key};self.app._unlock_selected_cells();self.app._set_cell_value(idx,'image_via.measured','1mil')
        self.assertEqual(CandidateDraft(get_table(self.app.store,rid,gid,False),rid).row(cid)['values']['measured']['value'],25.4)

    def setUp(self):
        from test_image_navigation import ImageNavigationTests
        ImageNavigationTests.setUp(self)
    def tearDown(self):
        from test_image_navigation import ImageNavigationTests
        ImageNavigationTests.tearDown(self)

    def test_background_auto_result_reaches_workbench(self):
        import time
        from slice_ui import SliceReview
        from slice_library import get_table
        from self_measurement_ui import MeasurementWorkbench
        review=SliceReview(self.app,self.rid,'image_stack',get_table(self.app.store,self.rid,self.gid,False));self.app.update()
        bench=MeasurementWorkbench(review,[5,5,150,150]);errors=Mock();self.app.report_callback_exception=errors
        try:
            item=copy.deepcopy(review.image['items'][0])
            with patch('self_measurement_ui.automatic',return_value=[item]):
                bench.run();deadline=time.monotonic()+3
                while bench.busy and time.monotonic()<deadline:self.app.update();time.sleep(.02)
            self.assertFalse(bench.busy);self.assertIsNotNone(bench.result);errors.assert_not_called()
        finally:bench.close();review.close()
    def test_draft_save_highlight_cancel_and_reopen(self):
        from slice_ui import SliceReview
        from slice_library import get_table
        from self_measurement_ui import MeasurementWorkbench
        review=SliceReview(self.app,self.rid,'image_stack',get_table(self.app.store,self.rid,self.gid,False));self.app.update()
        errors=Mock();self.app.report_callback_exception=errors
        try:
            bench=MeasurementWorkbench(review,[10,10,150,150]);self.app.update()
            bench.fit();self.assertGreater(bench.zoom,.1)
            import time
            item=copy.deepcopy(review.image['items'][0])
            with patch('self_measurement_ui.automatic',return_value=[item]),patch('gc.collect') as collect:
                bench.run();collect.assert_called_once();end=time.perf_counter()+3
                while bench.busy and time.perf_counter()<end:self.app.update();time.sleep(.01)
                self.assertFalse(bench.busy);self.assertIsNotNone(bench.result)
            bench.target.set('Dielectric-1')
            with patch('self_measurement_ui.messagebox.showwarning') as warning:
                bench.save();warning.assert_called_once();self.assertFalse(bench.closed)
            bench.target.set('Metal-1')
            bench.mode.set('points');bench.points=[[20,20],[50,60]];bench.finish(50,[bench.points])
            self.app._set_length_unit('mil');self.assertIn('mil',bench.status.get());self.app._set_length_unit('um')
            bench.save();self.app.update()
            cid=review.active_candidate;self.assertTrue(review.candidate_draft.dirty)
            self.assertNotIn('review_editor',get_table(self.app.store,self.rid,self.gid,False))
            review.paint();marked=len(review.canvas.find_all());review.overlay.set(False);review.paint()
            self.assertLess(len(review.canvas.find_all()),marked)
            review.overlay.set(True);review.paint()
            with patch('slice_ui.messagebox.askyesno',return_value=True):review.remeasure_candidate_row(cid)
            self.assertEqual(review.workbench.cid,cid);self.assertEqual(review.workbench.roi,[10,10,150,150])
            review.workbench.close();errors.assert_not_called()
            from review_candidates import commit
            draft=review.candidate_draft;order=list(draft.ids());commit(self.app.store,draft)
            restored=CandidateDraft(get_table(self.app.store,self.rid,self.gid,False),self.rid)
            self.assertEqual(restored.ids(),order);self.assertEqual(restored.row(cid)['custom_measurement']['pixels'],50)
            from library_store import LibraryStore
            bundle=self.root/'custom_light.zip';self.app.store.export_bundle(bundle,'light')
            backup=LibraryStore(self.root/'custom_restore',register=False)
            try:
                backup.import_bundle(bundle)
                self.assertEqual(CandidateDraft(get_table(backup,self.rid,self.gid,False),self.rid).row(cid)['custom_measurement']['roi'],[10,10,150,150])
            finally:backup.close()
            review.original=None;review.custom_roi=[10,10,150,150]
            with patch('slice_ui.messagebox.showwarning') as warning:
                review.confirm_custom();warning.assert_called_once()
        finally:review.candidate_draft.discard();review.close()
