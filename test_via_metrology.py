"""Synthetic Via truth and coordinate contracts; no image or database writes."""
import unittest
from unittest.mock import patch
from slice_vision import vision_modules
cv, np = vision_modules()
from contour_metrology import analyze_pairs, extract_contours
from slice_vision import copper_mask, frame_clip_evidence, measure_image, parse_name


class ViaMetrologyTests(unittest.TestCase):
    def close_truth(self, actual, truth):
        self.assertIsNotNone(actual)
        self.assertLessEqual(abs(actual-truth), max(1., truth*.02))

    def scene(self, slope=0., label=False, gap=False, dark=False, junction=False):
        image=np.full((360,240,3),35,np.uint8)
        for y in range(360):
            x=int(round(80+slope*(y-180)))
            image[y,x:x+20]=(20,70,145) if dark else (70,190,230)
        if gap:image[160:180]=35
        if junction:image[100:115,:100]=[70,190,230]
        if label:
            image[150:180,65:120]=[240,0,0]
            cv.putText(image,'20',(72,171),cv.FONT_HERSHEY_SIMPLEX,.5,(255,255,255),1)
        lines=[[int(round(80+slope*(y-180))),y,int(round(80+slope*(y-180)))+20,y]
               for y in range(30,330) if not (junction and 100<=y<115)]
        return image,{'lines':lines,'normal_limits':[0,180]}

    def extract(self,image,seed,axis='y'):
        mask,overlay=copper_mask(image)
        return extract_contours(image,mask,overlay,seed,axis,roi=[30,30,180,330])

    def test_straight(self):
        image,seed=self.scene()
        r=self.extract(image,seed)
        self.close_truth(r['representative_px'],20)
        self.assertEqual(r['axis'],'y')
        self.assertEqual(r['raw_boundaries'][0][0][1],30)
        for segment in r['segments']:
            self.assertEqual(segment['normal_image'],segment['normal'][::-1])
        self.close_truth(r['axis_statistics']['mean_px'],20)
        self.assertTrue(r['joint_fit']['fit_lines'])
        self.assertTrue(r['profile'])

    def test_tilted_truth(self):
        image,seed=self.scene(slope=.18)
        r=self.extract(image,seed)
        self.close_truth(r['representative_px'],20/(1+.18**2)**.5)
        for sample in r['profile']:
            x,y,xx,yy=sample['line']
            self.assertAlmostEqual(np.hypot(xx-x,yy-y),sample['thickness_px'],places=5)

    def test_dark_fragment_recovery(self):
        image,seed=self.scene(dark=True)
        image[:,88:92]=[70,190,230]
        seed['lines']=[[88,y,92,y] for y in range(30,330)]
        r=self.extract(image,seed)
        self.assertTrue(r['edge_extraction']['chromatic_support']['enabled'])
        self.close_truth(r['representative_px'],20)

    def test_curved_local_normal_truth(self):
        t=np.arange(40.,321.)
        a=500-np.sqrt(420**2-(t-180)**2)
        b=500-np.sqrt(400**2-(t-180)**2)
        r=analyze_pairs(t,a,b,'y')
        self.assertEqual(r['model'],'variable')
        self.close_truth(r['representative_px'],20)
        for sample in r['profile'][10:-10]:
            self.close_truth(sample['thickness_px'],20)

    def test_opaque_label_is_not_gap(self):
        image,seed=self.scene(label=True)
        r=self.extract(image,seed)
        states=dict(zip(range(30,330),r['original_validity']))
        self.assertTrue(all(states[y]!='no_metal' for y in range(150,180)))
        self.assertTrue(all(states[y]!='valid' for y in range(152,178)))
        self.close_truth(r['representative_px'],20)

    def test_observed_gap(self):
        image,seed=self.scene(gap=True)
        r=self.extract(image,seed)
        evidence=r['edge_extraction']['gap_background_evidence']['positions']
        self.assertTrue(any(163<=p['position_px']<=176 for p in evidence))
        for i,y in enumerate(range(30,330)):
            if 163<=y<=176:
                self.assertEqual(r['original_validity'][i],'no_metal')
                self.assertFalse(r['effective_mask'][i])
        self.close_truth(r['representative_px'],20)

    def test_connected_layer_omitted(self):
        image,seed=self.scene(junction=True)
        r=self.extract(image,seed)
        for i,y in enumerate(range(30,330)):
            if 102<=y<=112:self.assertFalse(r['effective_mask'][i])
        self.close_truth(r['representative_px'],20)

    def test_drifting_wall_envelope_does_not_widen_junction_gate(self):
        image,seed=self.scene(slope=.1)
        seed['lines']=[line for line in seed['lines'] if not 100<=line[1]<115]
        for y in range(100,115):
            x=int(round(80+.1*(y-180)))
            image[y,x-8:x+28]=[70,190,230]
        r=self.extract(image,seed)
        self.assertIsNotNone(r['edge_extraction']['material_envelope'])
        self.assertEqual(r['edge_extraction']['band_prior'],'local_seed')
        for i,y in enumerate(range(30,330)):
            if 102<=y<=112:
                self.assertEqual(r['original_validity'][i],'junction_or_clipped')
                self.assertFalse(r['effective_mask'][i])
        self.close_truth(r['representative_px'],20/(1+.1**2)**.5)

    def test_clipped_wall_no_invented_interface(self):
        image=np.full((360,240,3),35,np.uint8);image[:,:20]=[70,190,230]
        seed={'lines':[[0,y,20,y] for y in range(30,330)]}
        mask,overlay=copper_mask(image)
        clipping=frame_clip_evidence(mask,seed['lines'],'y',[0,30,180,330],mask)
        self.assertTrue(clipping['excluded'])
        r=self.extract(image,seed)
        self.assertIsNone(r['representative_px'])

    def test_transpose_restores_all_geometry(self):
        image,seed=self.scene(label=True,gap=True)
        via=self.extract(image,seed)
        transposed=np.ascontiguousarray(image.transpose(1,0,2))
        other={'lines':[[y,x,yy,xx] for x,y,xx,yy in seed['lines']], 'normal_limits':[0,180]}
        mask,overlay=copper_mask(transposed)
        ls=extract_contours(transposed,mask,overlay,other,'x',roi=[30,30,330,180])
        self.assertEqual(via['validity'],ls['validity'])
        self.assertEqual(via['axis_statistics'],ls['axis_statistics'])
        self.assertEqual(via['raw_axis_profile'],ls['raw_axis_profile'])
        self.assertAlmostEqual(via['representative_px'],ls['representative_px'])
        for key in ('raw_boundaries','processed_boundaries'):
            for wall,other_wall in zip(via[key],ls[key]):
                self.assertEqual(wall,[p[::-1] if p is not None else None for p in other_wall])
        for a,b in zip(via['profile'],ls['profile']):
            self.assertEqual(a['line'],[b['line'][1],b['line'][0],b['line'][3],b['line'][2]])

    def test_diameter_uses_inner_faces_and_annotation_priority(self):
        image,seed=self.scene()
        image[:,150:170]=[70,190,230]
        path='synthetic-Via-A1.png'
        label={'bbox':[75,60,20,15],'annotated_um':10.,'text':'10 um','label_index':None,'dimension_line':[80,100,100,100]}
        with patch('slice_vision.read_image',return_value=image), \
             patch('slice_vision.calibration',return_value={'um_per_pixel':.5,'warnings':[]}), \
             patch('slice_vision.annotations',return_value=[label]):
            result=measure_image(path,parse_name(path),{'roi':[0,20,240,340],'geometry_supplement':True})
        self.assertEqual(len(result['items']),3)
        left,right,diameter=result['items']
        self.close_truth(diameter['geometry_px'],50)
        self.close_truth(left['geometry_px'],20)
        self.assertEqual(left['measured'],10.)
        self.assertEqual(left['method'],'annotation')
        self.assertEqual(diameter['measured'],diameter['geometry_um'])
        self.assertNotEqual(right['method'],'annotation')
        self.close_truth(left['geometry_um'],10)
        cm=diameter['contour_measurement']
        for i,valid in enumerate(cm['effective_mask']):
            if valid:
                self.close_truth(cm['raw_boundaries'][1][i][0]-cm['raw_boundaries'][0][i][0],50)

    def test_wall_seeds_survive_opposite_label(self):
        image,seed=self.scene(label=True)
        image[:,150:170]=[70,190,230]
        path='synthetic-Via-A1.png'
        with patch('slice_vision.read_image',return_value=image), \
             patch('slice_vision.calibration',return_value={'um_per_pixel':.5,'warnings':[]}), \
             patch('slice_vision.annotations',return_value=[]):
            result=measure_image(path,parse_name(path),{'roi':[0,20,240,340]})
        self.assertEqual([i['category'] for i in result['items']],['left_wall','right_wall','visible_diameter'])
        left,right,diameter=result['items']
        left_y={line[1] for line in left['legacy_measurement']['lines']}
        right_y={line[1] for line in right['legacy_measurement']['lines']}
        diameter_y={line[1] for line in diameter['legacy_measurement']['lines']}
        self.assertTrue(any(152<=y<=176 for y in right_y-left_y))
        self.assertEqual(diameter_y,left_y & right_y)
        self.close_truth(right['geometry_px'],20)

    def test_missing_wall_seeds_do_not_create_wall_or_diameter(self):
        image,seed=self.scene()
        path='synthetic-Via-A1.png'
        # Localization can propose two bands even when only one has usable row runs.
        calls=0
        def observed_runs(values):
            nonlocal calls
            calls+=1
            return [(80,100),(150,170)] if calls==1 else [(80,100)]
        with patch('slice_vision.read_image',return_value=image), \
             patch('slice_vision.calibration',return_value={'um_per_pixel':.5,'warnings':[]}), \
             patch('slice_vision.annotations',return_value=[]), \
             patch('slice_vision.runs',side_effect=observed_runs):
            result=measure_image(path,parse_name(path),{'roi':[0,20,240,340]})
        self.assertEqual([i['category'] for i in result['items']],['left_wall'])
        self.assertEqual(result['items'][0]['local_index'],1)
        self.close_truth(result['items'][0]['geometry_px'],20)


if __name__=='__main__':unittest.main()
