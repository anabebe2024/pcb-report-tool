"""Known pixel geometry and material policy; no OCR self-validation."""
import copy
import tempfile
from pathlib import Path
import unittest
from PIL import Image
from slice_vision import make_measurement,vision_modules
from image_materials import extend_group,from_faces,mask_rule,effective_mask,layer_name,RETAKE
from slice_library import result_table
from image_statistics import image_samples


class MaterialTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=r'E:\AI_TempFile');self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def fixture(self,name='one.png',bands=((30,50,1),(130,150,2)),mask=False):
        cv,np=vision_modules();pixels=np.full((200,240,3),(45,55,65),dtype='uint8');items=[]
        for local,(top,bottom,number) in enumerate(bands,1):
            pixels[top:bottom,:]=(40,170,220)
            lines=[[x,top,x,bottom] for x in range(20,220,2)]
            item=make_measurement(name,local,'metal',lines,1.,False);item['layer_number']=number;items.append(item)
        if mask:
            pixels[20:30,:]=(30,140,40);pixels[150:165,:]=(30,140,40)
        path=self.root/name;Image.fromarray(pixels[:,:,::-1]).save(path)
        return path,dict(image_id=name,file_name=name,width=240,height=200,roi=[20,1,220,199],
                          calibration={'um_per_pixel':1.},items=items,warnings=[])
    def run_group(self,fixtures):
        return extend_group(dict(kind='image_stack',pcb_code='GC202508-2690-X',letter='A',expected_layers=2,guides={},
                                 images=[im for _,im in fixtures]),[p for p,_ in fixtures])
    def test_known_gap_and_facing_face_of_clipped_metal(self):
        for bands in (((30,50,1),(130,150,2)),((0,20,1),(100,120,2))):
            path,image=self.fixture(bands=bands)
            if bands[0][0]==0:image['items'][0]['acquisition_eligible']=False
            data=self.run_group([(path,image)]);item=next(i for i in data['images'][0]['items'] if i['category']=='dielectric')
            self.assertAlmostEqual(item['geometry_um'],80.,delta=1.)
            self.assertEqual(layer_name(item),'Dielectric-1')
    def test_half_visible_images_are_not_stitched_and_complete_wins(self):
        first=self.fixture('first.png',((30,50,1),));second=self.fixture('second.png',((130,150,2),))
        data=self.run_group([first,second]);files={p.name:{'attachment_id':p.name} for p,_ in (first,second)}
        table=result_table(data,'g',files);dielectric=next(r for r in table['rows'] if r['category']=='dielectric')
        self.assertIsNone(dielectric['geometry_um']);self.assertIn(RETAKE,dielectric['remark'])
        complete=self.fixture('complete.png');files['complete.png']={'attachment_id':'complete.png'}
        # Build fresh copies: extend_group appends observations by design.
        first=self.fixture('first.png',((30,50,1),));second=self.fixture('second.png',((130,150,2),))
        data=self.run_group([first,second,complete]);table=result_table(data,'g',files)
        rows=[r for r in table['rows'] if r['category']=='dielectric']
        self.assertEqual(len(rows),1);self.assertAlmostEqual(rows[0]['geometry_um'],80,delta=1)
        self.assertEqual(len(rows[0]['observations']),3)
    def test_observed_green_surface_masks(self):
        data=self.run_group([self.fixture(mask=True)])
        masks=[i for i in data['images'][0]['items'] if i['category']=='solder_mask']
        self.assertEqual({layer_name(i) for i in masks},{'SolderMask-Top','SolderMask-Bottom'})
        self.assertTrue(all(i['geometry_um'] is not None for i in masks))
        self.assertAlmostEqual(masks[0]['geometry_um'],10,delta=1)
        self.assertAlmostEqual(masks[1]['geometry_um'],15,delta=1)
    def test_resin_is_not_default_25_and_reference_limits(self):
        data=self.run_group([self.fixture()])
        self.assertTrue(all(i['geometry_um'] is None for i in data['images'][0]['items'] if i['category']=='solder_mask'))
        self.assertEqual(effective_mask(None),(None,False));self.assertEqual(effective_mask(50),(50,False))
        self.assertEqual(effective_mask(50.01),(25,True));self.assertEqual(effective_mask(80,{'maximum_um':100}),(80,False))
        for bad in ({'minimum_um':50,'maximum_um':50},{'maximum_um':float('nan')}):
            with self.assertRaises(ValueError):mask_rule(bad)
    def test_tilted_faces_gaps_and_wedge_rejection(self):
        _,image=self.fixture();upper={x:30+x*.1 for x in range(20,220)}
        lower={x:u+40*(1.01**.5) for x,u in upper.items()}
        item=from_faces(image,'dielectric',1,upper,lower)
        self.assertAlmostEqual(item['geometry_um'],40,delta=1)
        reasons={x:'no_metal' for x in range(80,140)}
        a={x:v for x,v in upper.items() if x not in reasons};b={x:v for x,v in lower.items() if x not in reasons}
        item=from_faces(image,'dielectric',1,a,b,reasons)
        self.assertAlmostEqual(item['geometry_um'],40,delta=1)
        item=from_faces(image,'dielectric',1,upper,{x:v+10+x*.4 for x,v in upper.items()})
        self.assertFalse(item['contour_measurement']['joint_fit']['accepted'])
    def test_statistics_materials_substitution_and_override(self):
        item=dict(item_id='i',image_id='im',category='solder_mask',layer='SolderMask-Top',unit='um',method='平行拟合',
                  geometry_um=80,values={'measured':{'value':80}},observations=[])
        rows=[dict(row_id='r',pcb_code='GC202508-2690',image_stack_tables=[dict(table_id='g',title='A',rows=[item])])]
        filters=dict(kind='image_stack',group_ids=[('r','g')],materials=['solder_mask'])
        self.assertEqual(image_samples(rows,dict(kind='image_stack',group_ids=[('r','g')]))[0],[])
        self.assertEqual(image_samples(rows,filters)[0],[])
        sample=image_samples(rows,{**filters,'include_replacements':True})[0][0]
        self.assertEqual(sample['value'],25);self.assertEqual(sample['provenance'],'replacement');self.assertEqual(sample['ounce_category'],'')
        sample=image_samples(rows,{**filters,'include_replacements':True,'basis':'geometry'})[0][0]
        self.assertEqual(sample['value'],80)
        overrides={'cells':{'r|image_stack|i|image_stack.measured':{'value':42,'locked':True,'source_unit':'um'}}}
        self.assertEqual(image_samples(rows,filters,overrides)[0][0]['value'],42)
        item['acquisition_eligible']=False
        self.assertEqual(image_samples(rows,filters,overrides)[0][0]['value'],42)
        self.assertEqual(image_samples(rows,filters)[0],[])

    def test_annotation_mode_missing_mask_uses_fallback_after_group_passes(self):
        from image_materials import mask_display
        item=dict(item_id='i',image_id='im',category='solder_mask',layer='SolderMask-Top',unit='um',
                  annotation_only=True,mask_fallback_allowed=False,raw_measured_um=None,geometry_um=None,
                  method='仅候选',acquisition_eligible=False,values={'measured':{'value':None}},observations=[])
        result=dict(kind='image_stack',layer_matching=dict(state='passed',statistics_allowed=True))
        self.assertEqual(mask_display(item,result=result),(25,True))
        self.assertFalse(item['mask_fallback_allowed'])
        table=dict(table_id='g',title='E',result=result,rows=[item])
        rows=[dict(row_id='r',image_stack_tables=[table])]
        filters=dict(kind='image_stack',group_ids=[('r','g')],materials=['solder_mask'])
        self.assertEqual(image_samples(rows,filters)[0],[])
        sample=image_samples(rows,{**filters,'include_replacements':True})[0][0]
        self.assertEqual((sample['value'],sample['provenance']),(25,'replacement'))
        self.assertEqual(image_samples(rows,{**filters,'include_replacements':True,'basis':'geometry'})[0],[])
        override={'cells':{'r|image_stack|i|image_stack.measured':dict(value=32,locked=True,source_unit='um')}}
        self.assertEqual(image_samples(rows,filters,override)[0][0]['value'],32)
        result['layer_matching'].update(state='incomplete',statistics_allowed=False)
        self.assertEqual(mask_display(item,result=result),(None,False))
        self.assertEqual(image_samples(rows,{**filters,'include_replacements':True})[0],[])

    def test_manual_exclusion_inside_dielectric_not_touching_copper(self):
        _,image=self.fixture();u={x:50. for x in range(20,220)};v={x:130. for x in range(20,220)}
        item=from_faces(image,'dielectric',1,u,v,exclusions=[[70,70,100,100]])
        contour=item['contour_measurement']
        self.assertEqual(sum(s=='manual_exclusion' for s in contour['validity']),31)
        self.assertTrue(all(not 70<=sample['position_px']<=100 for sample in contour['profile']))

    def test_missed_visible_copper_is_not_reported_as_bad_photography(self):
        path,image=self.fixture(bands=((30,50,1),))
        photo=Image.open(path).copy();photo.paste((220,170,40),(0,180,240,195));photo.save(path);photo.close()
        result=self.run_group([(path,image)])
        partial=next(i for i in result['images'][0]['items'] if i['category']=='dielectric')
        self.assertNotIn(RETAKE,partial['warnings'])


if __name__=='__main__':unittest.main()
