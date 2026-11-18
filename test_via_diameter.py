import math
import unittest
from slice_vision import vision_modules
from via_diameter import measure_inner_faces
cv,np=vision_modules()


class DiameterTests(unittest.TestCase):
    def scene(self,slope=0.,curve=False,taper=False):
        image=np.full((360,360,3),35,np.uint8);left=[];right=[]
        for y in range(360):
            a=80+slope*(y-180)+(35*math.sin(y/45) if curve else 0)
            b=a+100+(y*.1 if taper else 0)
            a,b=int(round(a)),int(round(b));image[y,a-20:a]=[70,190,230];image[y,b:b+20]=[70,190,230]
            if 30<=y<330:left.append([a-20,y,a,y]);right.append([b,y,b+20,y])
        return image,{'lines':left},{'lines':right}

    def result(self,image,left,right):return measure_inner_faces(image,left,right,[20,30,340,330])

    def test_straight_and_tilted(self):
        for slope in (0,.18):
            result=self.result(*self.scene(slope));truth=100/math.sqrt(1+slope*slope)
            self.assertIsNotNone(result['representative_px'])
            self.assertLessEqual(abs(result['representative_px']-truth),max(1,truth*.02))
            self.assertTrue(result['inner_face_evidence']);self.assertGreaterEqual(result['quality']['joint_pair_coverage'],.6)

    def test_outer_face_can_be_missing_without_losing_diameter(self):
        image,left,right=self.scene();image[:,:70]=[70,190,230]
        result=self.result(image,left,right)
        self.assertAlmostEqual(result['representative_px'],100,delta=1)

    def test_dark_copper_has_observed_cavity_faces(self):
        image,left,right=self.scene();image[np.all(image==[70,190,230],axis=2)]=[20,70,145]
        result=self.result(image,left,right)
        self.assertAlmostEqual(result['representative_px'],100,delta=1)

    def test_truncated_outer_face_does_not_exclude_observed_diameter(self):
        from unittest.mock import patch
        from slice_vision import measure_image,parse_name
        image,left,right=self.scene();image[:,:80]=[70,190,230]
        path='synthetic-Via-A1.png'
        with patch('slice_vision.read_image',return_value=image),patch('slice_vision.calibration',return_value={'um_per_pixel':1,'warnings':[]}),patch('slice_vision.annotations',return_value=[]):
            result=measure_image(path,parse_name(path))
        diameter=next(i for i in result['items'] if i['category']=='visible_diameter')
        self.assertAlmostEqual(diameter['geometry_um'],100,delta=1)

    def test_missing_inner_face_is_unknown_not_zero_or_excluded(self):
        image,left,right=self.scene();image[:,130:220]=[70,190,230]
        result=self.result(image,left,right)
        self.assertIsNone(result['representative_px']);self.assertGreater(result['quality']['unknown_count'],200)

    def test_annotation_block_has_no_measurements_underneath(self):
        image,left,right=self.scene();image[140:180,65:105]=[230,0,0]
        result=self.result(image,left,right)
        self.assertAlmostEqual(result['representative_px'],100,delta=1)
        for i,y in enumerate(range(30,330)):
            if 142<=y<178:self.assertFalse(result['effective_mask'][i])

    def test_curved_and_tapered_are_not_forced_parallel(self):
        for kw in ({'curve':True},{'taper':True}):
            result=self.result(*self.scene(**kw))
            self.assertFalse(result['joint_fit']['accepted'])
            self.assertIn(result['model'],('variable','candidate'))


if __name__=='__main__':unittest.main()
