import copy,unittest
from pathlib import Path
from unittest.mock import patch
from stack_templates import dimensions,classify,annotated_group


def fixture(count=4,k=7):
    labels=[dict(text=f'length = {10+i} um',annotated_um=10+i,numeric_confidence=99,raw_unit='um',raw_value=str(10+i),
                 bbox=[20+i*15,10+i*25,10,20],dimension_line=[40+i*15,10+i*25,40+i*15,30+i*25]) for i in range(k)]
    image=dict(file_name='sample.jpg',image_id='a',width=300,height=300,roi=[0,0,300,300],calibration={'um_per_pixel':None},
               annotations=copy.deepcopy(labels),dimensions=labels,items=[],warnings=[])
    info=dict(kind='image_stack',pcb_code='test',letter='A',expected_layers=count)
    return info,dict(mode=classify(count,[image]),images=[image],count=count)


class TemplateTests(unittest.TestCase):
    def test_cropped_repeat_marker_is_not_a_new_dimension_or_global_layer_number(self):
        import tempfile
        from stack_templates import preflight
        from slice_vision import vision_modules
        _,np=vision_modules();_,check=fixture(count=2,k=3)
        labels=check['images'][0]['dimensions'];labels[0]['text']='[PL1 - 3] thickness = 10 um'
        fragment=dict(text='[PL1 - 3.',bbox=[20,0,28,67],annotated_um=None)
        with tempfile.TemporaryDirectory(dir=r'E:\AI_TempFile') as folder:
            paths=[Path(folder)/f'GC202601-1-TEST-LS-L2-A{n}.jpg' for n in (1,2)]
            for path in paths:path.write_bytes(b'fixture')
            with patch('slice_vision.read_image',return_value=np.zeros((300,300,3),dtype=np.uint8)),patch('slice_vision.annotations',side_effect=[labels,[fragment]]),patch('slice_vision.calibration',return_value={'um_per_pixel':1}):
                result=preflight(paths)
        self.assertEqual(result['mode'],'all_materials')
        self.assertEqual(len(result['images'][1]['ignored_annotation_fragments']),1)

    def test_mask_annotation_is_separate_from_template_count(self):
        from slice_library import result_table
        info,check=fixture();label=dict(text='solder thickness = 30 um',annotated_um=30,numeric_confidence=99,bbox=[1,0,10,10])
        check['images'][0]['annotations'].append(label)
        self.assertEqual(len(dimensions(check['images'][0]['annotations'])[0]),7)
        result=annotated_group(info,check,{},[Path('sample.jpg')]);table=result_table(result,'g',{'sample.jpg':{'attachment_id':'f'}})
        top=next(r for r in table['rows'] if r['layer']=='SolderMask-Top')
        self.assertEqual(top['values']['measured']['value'],30);self.assertFalse(top['replacement_applied'])

    def test_metal_only_real_faces_measure_known_dielectric_without_metal_geometry(self):
        from slice_vision import vision_modules
        _,np=vision_modules();pixels=np.full((240,300,3),(40,50,50),dtype=np.uint8)
        info,check=fixture(k=4);image=check['images'][0];image.update(height=240,roi=[0,0,300,240],calibration={'um_per_pixel':.5})
        for index,label in enumerate(image['dimensions']):
            y=20+index*50;pixels[y:y+20,:]=(20,180,230)
            label.update(bbox=[10,y,10,20],dimension_line=[30,y,30,y+20],annotated_um=10)
        with patch('slice_vision.read_image',return_value=pixels):result=annotated_group(info,check,{},[Path('sample.jpg')])
        dielectrics=[i for i in result['images'][0]['items'] if i['category']=='dielectric']
        self.assertEqual(len(dielectrics),3)
        for item in dielectrics:self.assertAlmostEqual(item['geometry_um'],15,delta=.5)
        self.assertTrue(all(i['geometry_um'] is None for i in result['images'][0]['items'] if i['category']=='metal'))

    def test_conflicting_material_labels_block_group_statistics(self):
        info,check=fixture()
        check['images'][0]['annotations'].append(dict(label_index=2,confidence=99,bbox=[1,15,5,5]))
        result=annotated_group(info,check,{},[Path('sample.jpg')])
        self.assertFalse(result['layer_matching']['statistics_allowed'])
        self.assertIsNone(next(i for i in result['images'][0]['items'] if i['category']=='metal' and i['layer_number']==1)['measured'])

    def test_explicit_geometry_supplement_is_recorded_not_an_automatic_fallback(self):
        from image_materials import placeholder
        info,check=fixture();seen=[]
        def measure(image,category,n,*args,**kwargs):
            seen.append((category,n));return placeholder(image,category,n,[0,0],'test')
        with patch('slice_vision.read_image'),patch('slice_vision.copper_mask',return_value=(None,None)),patch('image_materials.facing_boundaries',return_value={}),patch('image_materials.from_faces',side_effect=measure):
            result=annotated_group(info,check,{'sample.jpg':{'geometry_materials':['Metal-2']}},[Path('sample.jpg')])
        self.assertEqual(seen,[('metal',2)])
        self.assertEqual(next(i for i in result['images'][0]['items'] if i['category']=='metal' and i['layer_number']==2)['measured'],12)

    def test_counts_fail_closed_and_unreadable_value_still_counts(self):
        _,check=fixture();im=check['images'][0]
        im['dimensions'][2]['annotated_um']=None
        self.assertEqual(classify(4,[im]),'all_materials')
        im['dimensions'].pop()
        with self.assertRaisesRegex(ValueError,'实际检测6'):classify(4,[im])
        im['uncertain_dimensions']=[{}]
        with self.assertRaisesRegex(ValueError,'无法确定'):classify(4,[im])

    def test_deduplicate_boxes_and_exclude_tags(self):
        _,check=fixture();labels=check['images'][0]['dimensions']
        found,unknown=dimensions(labels+[copy.deepcopy(labels[0]),dict(label_index=1,text='G1-1',bbox=[2,4,20,10])])
        self.assertEqual(len(found),7);self.assertFalse(unknown)
        found,unknown=dimensions([dict(text='',annotated_um=None,bbox=[20,30,20,160])])
        self.assertEqual(len(found),1);self.assertFalse(unknown)
        self.assertEqual(dimensions([dict(text='lo1-12',bbox=[0,0,68,28],dimension_line=[0,1,100,1])]),([],[]))
        self.assertEqual(len(dimensions([dict(text='thickness ???',bbox=[0,0,100,20])])[1]),1)
        found,unknown=dimensions([dict(text='thickness = 10 um',annotated_um=10,bbox=[0,0,100,20],dimension_line=[0,1,100,1])])
        self.assertEqual(len(found),1);self.assertFalse(unknown)

    def test_fixed_order_without_any_contour_call_and_missing_value_is_empty(self):
        from image_materials import layer_name
        from slice_library import result_table
        info,check=fixture();check['images'][0]['dimensions'][2].update(annotated_um=None,text='length = ???')
        with patch('slice_vision.copper_mask',side_effect=AssertionError('no segmentation')),patch('image_materials.from_faces',side_effect=AssertionError('no geometry')):
            result=annotated_group(info,check,{},[Path('sample.jpg')])
        table=result_table(result,'group',{'sample.jpg':{'attachment_id':'f'}})
        self.assertEqual([r['layer'] for r in table['rows']],['SolderMask-Top','Metal-1','Dielectric-1','Metal-2','Dielectric-2','Metal-3','Dielectric-3','Metal-4','SolderMask-Bottom'])
        missing=next(r for r in table['rows'] if r['layer']=='Metal-2')
        self.assertTrue(missing['measurement_missing']);self.assertEqual(missing['unit'],'um')
        self.assertTrue(all(r['geometry_um'] is None for r in table['rows']))
        for item in result['images'][0]['items']:
            if item['method']=='annotation':self.assertNotIn('失败',item['acquisition_status'])

    def test_metal_only_calls_geometry_for_dielectric_only(self):
        from image_materials import placeholder
        info,check=fixture(k=4);categories=[]
        def measure(image,category,n,*args,**kwargs):
            categories.append(category);return placeholder(image,category,n,[0,0],'test')
        with patch('slice_vision.read_image'),patch('slice_vision.copper_mask',return_value=(None,None)),patch('image_materials.facing_boundaries',return_value={}),patch('image_materials.from_faces',side_effect=measure):
            result=annotated_group(info,check,{},[Path('sample.jpg')])
        self.assertEqual(categories,['dielectric']*3)
        self.assertEqual(len([i for i in result['images'][0]['items'] if i['category']=='metal']),4)

    def test_process_group_annotated_route_bypasses_legacy_pipeline(self):
        from slice_vision import process_group
        info,check=fixture();info['sequence']=1
        with patch('slice_vision.parse_name',return_value=info),patch('stack_templates.preflight',return_value=check),patch('slice_vision.measure_image',side_effect=AssertionError('legacy measurement')),patch('slice_vision.align_images',side_effect=AssertionError('registration')):
            result=process_group([Path('sample.jpg')])
        self.assertEqual(result['template_preflight']['mode'],'all_materials')


class ReviewEditingTests(unittest.TestCase):
    def setUp(self):
        from test_image_navigation import ImageNavigationTests
        ImageNavigationTests.setUp(self)
    def tearDown(self):
        from test_image_navigation import ImageNavigationTests
        ImageNavigationTests.tearDown(self)

    def test_review_layer_edit_updates_and_locks_metadata(self):
        from slice_ui import SliceReview
        review=SliceReview(self.app,self.rid,'image_stack',self.app._image_table(self.rid,self.gid));self.app.update()
        try:
            panel=review.candidate_panel;cid=panel.model.ids(review.image['image_id'])[0]
            panel.tree.selection_set(cid);panel.edit();self.app.update()
            win=next(w for w in review.win.winfo_children() if w.winfo_class()=='Toplevel')
            entry=next(w for w in win.winfo_children() if w.winfo_class()=='TEntry')
            entry.delete(0,'end');entry.insert(0,'Metal-2')
            next(w for w in win.winfo_children() if w.winfo_class()=='TButton').invoke();self.app.update()
            self.assertEqual(panel.tree.item(cid,'values')[0],'Metal-2')
            self.assertTrue(panel.model.state['records'][cid]['locks']['layer'])
            self.assertEqual(self.app.overrides.get('cells',{}),{})
        finally:review.candidate_draft.discard();review.close()
