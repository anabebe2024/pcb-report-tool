"""New template regressions without filenames, SN special cases or OCR ground truth."""
import unittest
from unittest.mock import patch
from slice_vision import vision_modules,calibration,copper_mask,measure_image,parse_name
from slice_text import dimension,read_label,annotations,annotation_usable,measurement_value
from contour_metrology import extract_contours,fit_extracted
from layer_sequence import resolve_group_labels,match_layers
from test_layer_sequence import image,group


class TemplateTests(unittest.TestCase):
    def test_annotation_without_scale_is_still_physical_not_pixels(self):
        self.assertEqual(measurement_value({'measured':25,'geometry_px':80},{}),(25,'um'))
        self.assertEqual(measurement_value({'measured':None,'geometry_px':80,'contour_measurement':{}},{}),(80,'px'))
        self.assertEqual(measurement_value({'measured':None,'mean_px':80},{'um_per_pixel':.5}),(40,'um'))

    def test_failed_scale_keeps_ocr_evidence(self):
        _,np=vision_modules();im=np.zeros((400,600,3),np.uint8);im[374:377,390:591]=[0,0,255]
        with patch('slice_vision.ocr',side_effect=[('FOV(H) 600.00 um',[]),('unreadable',[]),('unreadable',[]),('unreadable',[])]):
            result=calibration(im)
        self.assertIsNone(result['um_per_pixel'])
        self.assertEqual(result['status'],'uncalibrated')
        self.assertEqual(len(result['attempts']),3)
        self.assertIn('unreadable',result['raw_text'])

    def test_explicit_units_and_bad_text(self):
        for text,expected in [('length=0.03469 mm',34.69),('2 mil',50.8),('25 μm',25),('0,2 cm',2000),('0.001 inch',25.4)]:
            self.assertAlmostEqual(dimension(text)['annotated_um'],expected)
        for text in ('G1-3','20','25 px','NaN mm','0 mm','-0.2 mm','−5 mm'):
            self.assertIsNone(dimension(text))

    def test_vertical_rotation_chooses_parsed_dimension(self):
        cv,np=vision_modules();crop=np.zeros((120,25,3),np.uint8)
        original=cv.rotate;orientation={}
        def rotated(image,direction):
            orientation['value']=direction
            return original(image,direction)
        def read(*args):
            return ('length = 0.05 mm',[{'conf':80,'text':'0.05'}]) if orientation['value']==cv.ROTATE_90_COUNTERCLOCKWISE else ('backwards',[])
        with patch.object(cv,'rotate',side_effect=rotated),patch('slice_vision.ocr',side_effect=read):
            label=read_label(crop,True)
        self.assertEqual(label['annotated_um'],50)
        self.assertEqual(label['rotation'],2)

    def test_detected_label_keeps_parsed_dimension(self):
        _,np=vision_modules();im=np.zeros((300,500,3),np.uint8);im[80:110,100:340]=[255,0,0]
        with patch('slice_text.read_label',return_value=dict(text='0.035 mm',annotated_um=35,confidence=80,rotation=None)):
            labels=annotations(im)
        self.assertEqual(labels[0]['annotated_um'],35)

    def test_impossible_ocr_length_is_not_an_automatic_measurement(self):
        label={'annotated_um':62884000.,'numeric_confidence':95}
        self.assertFalse(annotation_usable(label,1.28,1632))
        self.assertIn('画幅',label['validation_reason'])
        self.assertEqual(label['annotated_um'],62884000.)

    def test_scale_is_not_joined_to_white_dimension_line(self):
        cv,np=vision_modules();im=np.zeros((400,600,3),np.uint8)
        im[374:377,390:591]=[0,0,255];im[374:377,320:390]=255
        with patch('slice_vision.ocr',side_effect=[('FOV(H) 600.00 um',[]),('200 um',[])]):
            result=calibration(im)
        self.assertEqual(result['um_per_pixel'],1)
        self.assertEqual(result['line'][0],390)

    def test_conflicting_scale_keeps_pixels(self):
        _,np=vision_modules();im=np.zeros((400,600,3),np.uint8);im[374:377,390:591]=[0,0,255]
        with patch('slice_vision.ocr',side_effect=[('FOV(H) 600.00 um',[]),('1200 um',[]),('1200 um',[]),('1200 um',[])]):
            result=calibration(im)
        self.assertIsNone(result['um_per_pixel'])
        self.assertIn('比例尺与FOV不一致，不输出微米值，请校准',result['warnings'])

    def test_tinted_substrate_does_not_become_copper(self):
        _,np=vision_modules();im=np.full((300,500,3),[140,178,185],np.uint8)
        im[100:125,40:460]=[70,190,230]
        mask,_=copper_mask(im,close=False)
        self.assertLess(mask[:80].mean(),.01);self.assertGreater(mask[103:122,50:450].mean(),.95)

    def test_narrow_right_copper_is_not_cropped(self):
        _,np=vision_modules();im=np.zeros((300,600,3),np.uint8);im[90:112,500:585]=[70,190,230]
        with patch('slice_vision.read_image',return_value=im),patch('slice_vision.annotations',return_value=[]):
            result=measure_image('GC202501-01-X-LS-L2-A1.jpg',parse_name('GC202501-01-X-LS-L2-A1.jpg'),{'calibration':[0,0,100,0,100]})
        self.assertEqual(len(result['items']),1)
        self.assertAlmostEqual(result['items'][0]['geometry_um'],22,delta=1)

    def test_cached_precision_is_the_same_measurement(self):
        _,np=vision_modules();im=np.zeros((160,300,3),np.uint8);im[50:75,20:280]=[70,190,230]
        mask,hidden=copper_mask(im);seed={'lines':[[x,50,x,75] for x in range(20,280,3)]}
        cached=extract_contours(im,mask,hidden,seed,'x',defer_fit=True)
        self.assertNotIn('representative_px',cached)
        self.assertEqual(fit_extracted(cached,'x'),extract_contours(im,mask,hidden,seed,'x'))

    def test_group_alternating_labels_do_not_use_outlier_number(self):
        a=image('A1',[(40,60),(180,200)])
        a['annotations']=[dict(bbox=[20,y,30,10],label_index=n,confidence=90) for y,n in [(45,1),(115,2),(185,3),(260,4),(300,47)]]
        data=group([a],6);resolve_group_labels(data)
        self.assertEqual(data['label_interpretation']['mode'],'all_materials')
        self.assertEqual([i['layer_number'] for i in a['items']],[1,2])

    def test_registered_consensus_keeps_one_bad_ocr_label_soft(self):
        im=image('A1',[(20,40),(100,120),(200,220),(300,320)])
        for it,n in zip(im['items'],(1,2,2,4)):it.update(layer_number=n,layer_source='group_image_label')
        data=group([im],4);match_layers(data)
        self.assertTrue(data['layer_matching']['statistics_allowed'])
        self.assertEqual(len(data['layer_matching']['ignored_ocr_labels']),1)

    def test_right_wall_and_neutral_plug_are_separate(self):
        _,np=vision_modules();im=np.full((300,400,3),35,np.uint8)
        im[:,90:110]=[70,190,230];im[:,110:330]=210;im[:,330:350]=[70,190,230]
        with patch('slice_vision.read_image',return_value=im),patch('slice_vision.annotations',return_value=[]):
            result=measure_image('test-Via-A1.jpg',parse_name('test-Via-A1.jpg'),{'calibration':[0,0,100,0,100]})
        self.assertEqual([i['category'] for i in result['items']],['left_wall','right_wall','visible_diameter'])
        for item,truth in zip(result['items'],(20,20,220)):self.assertAlmostEqual(item['geometry_um'],truth,delta=1)

    def test_single_wall_is_visible_without_guessing_hole_or_side(self):
        _,np=vision_modules();im=np.full((300,400,3),35,np.uint8);im[:,90:110]=[70,190,230]
        with patch('slice_vision.read_image',return_value=im),patch('slice_vision.annotations',return_value=[]):
            result=measure_image('test-Via-A1.jpg',parse_name('test-Via-A1.jpg'),{'calibration':[0,0,100,0,100]})
        self.assertEqual([i['category'] for i in result['items']],['wall_unlocated'])
        self.assertAlmostEqual(result['items'][0]['geometry_um'],20,delta=1)

    def test_white_text_inside_opaque_label_is_not_copper(self):
        _,np=vision_modules();im=np.zeros((200,400,3),np.uint8);im[50:80,80:330]=[255,0,0]
        im[50:52,80:330]=255;im[58:69,120:250]=255
        mask,hidden=copper_mask(im)
        self.assertFalse(mask[50:80,80:330].any())
        self.assertTrue(hidden[50:80,80:330].all())

if __name__=='__main__':unittest.main()
