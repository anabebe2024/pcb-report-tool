"""Analytical ground truth, independent of source annotations and OCR."""
import math
import unittest
from contour_metrology import analyze_pairs,parameters,modules


class ContourTests(unittest.TestCase):
    def test_shared_image_evidence_matches_independent_layer_extraction(self):
        from contour_metrology import prepare_contour_image,extract_contours
        from slice_vision import copper_mask
        cv,np=modules();image=np.zeros((220,300,3),np.uint8)
        image[40:65,10:290]=[90,180,220];image[130:160,10:290]=[90,180,220]
        mask,overlay=copper_mask(image);prepared=prepare_contour_image(image,overlay)
        original=prepared['score'].copy()
        for a,b in ((40,65),(130,160)):
            seed={'lines':[[x,a,x,b] for x in range(20,280,3)],'normal_limits':[a-20,b+20]}
            fresh=extract_contours(image,mask,overlay,seed,'x')
            shared=extract_contours(image,mask,overlay,seed,'x',prepared=prepared)
            self.assertEqual(fresh,shared)
        np.testing.assert_array_equal(prepared['score'],original)

    def test_parallel_normal_distance_including_rotation(self):
        cv,np=modules();t=np.arange(600,dtype=float)
        for angle in (0,5,-10,15):
            m=math.tan(math.radians(angle));a=80+m*t;b=a+35*math.sqrt(1+m*m)
            r=analyze_pairs(t,a,b)
            self.assertEqual(r['model'],'parallel');self.assertAlmostEqual(r['representative_px'],35,delta=1)
            self.assertAlmostEqual(r['statistics']['mean_px'],35,delta=1)

    def test_ten_percent_isolated_spikes_are_retained_but_do_not_drive_fit(self):
        cv,np=modules();t=np.arange(600,dtype=float);a=np.ones(600)*50;b=a+30
        a[10::20]-=18;b[20::20]+=15
        r=analyze_pairs(t,a,b)
        self.assertEqual(r['model'],'parallel');self.assertAlmostEqual(r['representative_px'],30,delta=1)
        self.assertGreater(r['quality']['low_weight_count'],40)
        self.assertGreater(r['statistics']['max_px'],40)
        self.assertEqual(r['raw_boundaries'][0][10][1],32)

    def test_real_wide_bump_is_not_erased(self):
        cv,np=modules();t=np.arange(600,dtype=float);a=np.ones(600)*50;b=a+30;b[220:380]+=12
        r=analyze_pairs(t,a,b)
        self.assertEqual(r['model'],'variable');self.assertGreater(r['representative_px'],32)
        self.assertEqual(r['processed_boundaries'][1][300][1],92)
        self.assertGreaterEqual(len(r['segments']),3)

    def test_holes_and_steps_do_not_get_bridged(self):
        cv,np=modules();t=np.arange(600,dtype=float);a=np.ones(600)*50;b=a+30
        a[200:300]=np.nan;b[200:300]=np.nan;b[400:]+=15
        r=analyze_pairs(t,a,b)
        self.assertEqual(r['model'],'variable');self.assertGreater(r['representative_px'],30)
        self.assertLess(r['representative_px'],45);self.assertFalse(r['joint_fit']['accepted'])
        for segment in r['segments']:self.assertFalse(segment['start']<200 and segment['end']>300)
        self.assertTrue(all(not 200<=s['position_px']<300 for s in r['profile']))

    def test_wedge_rejects_single_parallel_model(self):
        cv,np=modules();t=np.arange(600,dtype=float);a=np.ones(600)*50;b=70+.05*t
        r=analyze_pairs(t,a,b)
        self.assertEqual(r['model'],'variable');self.assertGreater(r['statistics']['p95_px']-r['statistics']['p5_px'],20)

    def test_curved_via_uses_local_normals(self):
        cv,np=modules();t=np.arange(600,dtype=float);m=.001*(t-300)
        a=100+.0005*(t-300)**2;b=a+30*np.sqrt(1+m*m)
        r=analyze_pairs(t,a,b,axis='y')
        self.assertEqual(r['model'],'variable');self.assertAlmostEqual(r['representative_px'],30,delta=1)
        self.assertLess(abs(r['profile'][100]['line'][1]-r['profile'][100]['position_px']),10)

    def test_low_support_and_masked_values_never_create_trusted_fit(self):
        self.assertIsNone(analyze_pairs([],[],[])['representative_px'])
        r=analyze_pairs(list(range(20)),[20]*20,[40]*20)
        self.assertIsNone(r['representative_px']);self.assertEqual(r['model'],'candidate')
        r=analyze_pairs(list(range(100)),[20]*100,[40]*100,validity=['annotation']*100)
        self.assertEqual(r['statistics'],{});self.assertIsNone(r['representative_px'])

    def test_invalid_parameters_and_order(self):
        for values in ({'window':8},{'min_coverage':2},{'mad_factor':float('nan')}):
            with self.assertRaises(ValueError):parameters(values)
        with self.assertRaises(ValueError):analyze_pairs([2,1],[1,1],[3,3])

    def test_spikes_keep_original_axis_extrema_and_config_is_recorded(self):
        cv,np=modules();t=np.arange(200,dtype=float);a=np.ones(200)*50;b=a+25;b[60]+=35
        result=analyze_pairs(t,a,b,config={'mad_factor':4})
        self.assertEqual(result['axis_statistics']['max_px'],60)
        self.assertEqual(result['parameters']['mad_factor'],4)
        self.assertTrue(any(p==[60.,60.] for p in result['raw_axis_profile']))

    def test_image_extraction_does_not_erase_narrow_physical_burr(self):
        from contour_metrology import extract_contours
        from slice_vision import copper_mask
        cv,np=modules();image=np.zeros((160,400,3),np.uint8)
        image[50:80,20:380]=[90,180,220];image[80:90,200:202]=[90,180,220]
        mask,overlay=copper_mask(image)
        seed={'lines':[[x,50,x,80] for x in range(30,370,10)]}
        result=extract_contours(image,mask,overlay,seed,'x',roi=[30,0,370,150])
        self.assertGreater(result['axis_statistics']['max_px'],37)
        self.assertAlmostEqual(result['representative_px'],30,delta=1)
        image[50:60,250:252]=0
        mask,overlay=copper_mask(image)
        result=extract_contours(image,mask,overlay,seed,'x',roi=[30,0,370,150])
        self.assertLess(result['axis_statistics']['min_px'],23)
        self.assertAlmostEqual(result['representative_px'],30,delta=1)

    def test_joint_fit_skips_gap_without_moving_coordinates(self):
        _,np=modules();t=np.arange(600,dtype=float)
        for axis in ('x','y'):
            for slope in (0,.18,-.2):
                a=80+slope*t;b=a+35*math.sqrt(1+slope*slope)
                before=analyze_pairs(t,a,b,axis)
                a[120:440]=np.nan;b[120:440]=np.nan
                result=analyze_pairs(t,a,b,axis)
                self.assertEqual(result['model'],'parallel')
                self.assertAlmostEqual(result['representative_px'],before['representative_px'],delta=.7)
                self.assertTrue(result['joint_fit']['accepted'])
                self.assertTrue(all(not 111<=p['position_px']<=448 for p in result['profile']))
                self.assertEqual(result['quality']['no_metal_count'],320)
                self.assertEqual(result['raw_boundaries'][0][500][0 if axis=='x' else 1],500)

    def test_joint_support_is_not_per_fragment_support(self):
        _,np=modules();t=np.arange(400,dtype=float);a=np.full(400,np.nan);b=a.copy()
        for start in (0,100,200,300):a[start:start+35]=50;b[start:start+35]=80
        result=analyze_pairs(t,a,b)
        self.assertEqual(result['model'],'parallel')
        self.assertGreaterEqual(result['quality']['effective_pair_count'],40)
        self.assertTrue(all(s['end']-s['start']<40 for s in result['segments']))
        self.assertAlmostEqual(result['representative_px'],30,delta=.6)

    def test_unknown_cannot_be_relabelled_as_gap_to_inflate_coverage(self):
        reasons=['valid']*60+['no_edge']*240
        result=analyze_pairs(range(300),[50]*300,[80]*300,validity=reasons)
        self.assertIsNone(result['representative_px'])
        self.assertAlmostEqual(result['quality']['joint_pair_coverage'],.2)
        self.assertEqual(result['quality']['unknown_count'],240)

    def test_disconnected_different_thickness_or_levels_reject_parallel_but_allow_profile(self):
        _,np=modules();t=np.arange(600,dtype=float)
        for shift_both in (True,False):
            a=np.ones(600)*50;b=a+30
            b[350:]+=12
            if shift_both:a[350:]+=12
            a[200:350]=np.nan;b[200:350]=np.nan
            result=analyze_pairs(t,a,b)
            self.assertFalse(result['joint_fit']['accepted'])
            self.assertEqual(result['model'],'variable')
            self.assertTrue(result['decision']['structural_evidence'] or shift_both)
            self.assertGreaterEqual(result['representative_px'],30-1)
            self.assertLessEqual(result['representative_px'],42+1)
            self.assertTrue(all(not 200<=s['position_px']<350 for s in result['profile']))

    def test_manual_exclusions_and_low_support_remain_explicit(self):
        reasons=['manual_exclusion']*70+['valid']*30
        result=analyze_pairs(range(100),[50]*100,[80]*100,validity=reasons)
        self.assertEqual(result['quality']['excluded_count'],70)
        self.assertIsNone(result['representative_px'])
        self.assertEqual(result['raw_boundaries'][0][20],[20.,50.])

    def test_image_gap_and_manual_exclusion_do_not_create_points(self):
        from contour_metrology import extract_contours
        from slice_vision import copper_mask
        _,np=modules();image=np.zeros((140,500,3),np.uint8)
        image[50:80,20:150]=[90,180,220];image[50:80,350:480]=[90,180,220]
        image[100:120,:]=[90,180,220]
        mask,overlay=copper_mask(image);seed={'lines':[[x,50,x,80] for x in (40,80,120,370,410,450)]}
        result=extract_contours(image,mask,overlay,seed,'x',roi=[30,0,470,140],exclusions=[[50,48,80,52]])
        self.assertEqual(result['model'],'parallel')
        self.assertAlmostEqual(result['representative_px'],30,delta=1)
        self.assertTrue(all(not 150<=s['position_px']<350 for s in result['profile']))
        self.assertTrue(all(not 50<=s['position_px']<=80 for s in result['profile']))
        self.assertGreater(result['quality']['no_metal_count'],100)

    def test_long_gap_endcap_transition_is_skipped_in_both_orientations(self):
        _,np=modules();t=np.arange(900,dtype=float)
        for axis in ('x','y'):
            for reverse in (False,True):
                a=np.ones(900)*50;b=a+120
                a[220:300]=np.linspace(50,155,80)+np.sin(np.arange(80))*8
                a[300:650]=np.nan;b[300:650]=np.nan
                if reverse:a=a[::-1].copy();b=b[::-1].copy()
                result=analyze_pairs(t,a,b,axis)
                self.assertEqual(result['model'],'parallel')
                self.assertAlmostEqual(result['representative_px'],120,delta=2.4)
                self.assertTrue(any(r.get('excluded_points',0)>9 for r in result['gap_recovery']))
                self.assertTrue(any(r.get('monotonic_endcap_trends') for r in result['gap_recovery']))
                self.assertIn('gap_endcap_monotonic',result['validity'])
                self.assertTrue(all(result['validity'][s['index']]=='valid' for s in result['profile']))
                self.assertGreater(result['axis_statistics']['max_px']-result['axis_statistics']['min_px'],80)

    def test_stable_thin_shelf_before_gap_is_not_discarded_as_endcap(self):
        _,np=modules();t=np.arange(900,dtype=float);a=np.ones(900)*50;b=a+120
        a[180:310]=95
        a[310:650]=np.nan;b[310:650]=np.nan
        result=analyze_pairs(t,a,b)
        self.assertFalse(result['joint_fit']['accepted'])
        self.assertTrue(all(result['effective_mask'][j] for j in range(220,270)))
        self.assertEqual(result['raw_boundaries'][0][240],[240.,95.])

    def test_unknown_regions_do_not_trigger_gap_face_recovery(self):
        _,np=modules();t=np.arange(500,dtype=float);a=np.ones(500)*50;b=a+80
        reasons=['valid']*100+['no_edge']*300+['valid']*100
        result=analyze_pairs(t,a,b,validity=reasons)
        self.assertEqual(result['gap_recovery'],[])
        self.assertIsNone(result['representative_px'])
        self.assertEqual(result['quality']['unknown_count'],300)

    def test_material_envelope_recovers_internal_grain_seeds_without_straightening_edges(self):
        from contour_metrology import extract_contours
        from slice_vision import copper_mask
        _,np=modules();image=np.zeros((220,600,3),np.uint8);image[50:150,20:580]=[90,180,220]
        for x in range(40,560,40):
            y=75+(x//40%3)*15;image[y:y+22,x:x+25]=[65,100,130]
        mask,overlay=copper_mask(image)
        seed={'lines':[[x,80,x,120] for x in range(30,570,15)],'normal_limits':[20,170]}
        result=extract_contours(image,mask,overlay,seed,'x',roi=[30,0,570,220])
        self.assertEqual(result['model'],'parallel');self.assertAlmostEqual(result['representative_px'],100,delta=2)
        self.assertGreater(result['edge_extraction']['material_envelope']['height_px'],95)
        self.assertTrue(all(abs(p[1]-50)<2 for p in result['raw_boundaries'][0] if p[1] is not None))

    def test_envelope_does_not_fill_lateral_gap_or_merge_neighboring_layer(self):
        from contour_metrology import extract_contours
        from slice_vision import copper_mask
        _,np=modules();image=np.zeros((220,600,3),np.uint8)
        image[50:100,20:160]=[90,180,220];image[50:100,440:580]=[90,180,220]
        image[130:160,:]=[90,180,220]
        seed={'lines':[[x,65,x,85] for x in (40,80,120,460,500,540)],'normal_limits':[20,115]}
        mask,overlay=copper_mask(image);result=extract_contours(image,mask,overlay,seed,'x',roi=[30,0,570,220])
        self.assertEqual(result['model'],'parallel');self.assertAlmostEqual(result['representative_px'],50,delta=1)
        self.assertTrue(all(not 160<=p['position_px']<440 for p in result['profile']))
        self.assertTrue(all(p[1]<115 for p in result['raw_boundaries'][1] if p[1] is not None))

    def test_envelope_keeps_true_wedge_as_variable_thickness(self):
        from contour_metrology import extract_contours
        from slice_vision import copper_mask
        _,np=modules();image=np.zeros((180,600,3),np.uint8)
        for x in range(20,580):image[50:int(90+x*.05),x]=[90,180,220]
        mask,overlay=copper_mask(image);seed={'lines':[[x,50,x,int(90+x*.05)] for x in range(30,570,15)]}
        result=extract_contours(image,mask,overlay,seed,'x',roi=[30,0,570,180])
        self.assertEqual(result['model'],'variable');self.assertFalse(result['joint_fit']['accepted'])
        self.assertGreater(result['statistics']['p95_px']-result['statistics']['p5_px'],20)

    def test_dark_copper_is_not_confused_with_dark_resin_or_annotations(self):
        from slice_vision import copper_mask
        _,np=modules();image=np.zeros((40,80,3),np.uint8)
        image[:,:20]=[32,52,99];image[:,20:40]=[44,63,76]
        image[:,40:60]=[220,40,20];image[:,60:]=[20,20,220]
        mask,overlay=copper_mask(image,close=False,include_dark=True)
        self.assertTrue(mask[:,:20].all());self.assertFalse(mask[:,20:].any())
        self.assertTrue(overlay[:,40:].all())

    def test_dark_outer_copper_keeps_observed_material_boundaries(self):
        from contour_metrology import extract_contours
        from slice_vision import copper_mask
        _,np=modules();image=np.zeros((220,600,3),np.uint8);image[:]=[44,63,76]
        image[50:150,20:580]=[32,52,99];image[80:120,20:580]=[90,180,220]
        mask,overlay=copper_mask(image)
        seed={'lines':[[x,80,x,120] for x in range(30,570,15)],'normal_limits':[20,170]}
        result=extract_contours(image,mask,overlay,seed,'x',roi=[30,0,570,220])
        self.assertEqual(result['model'],'parallel')
        self.assertAlmostEqual(result['representative_px'],100,delta=2)
        self.assertTrue(all(abs(p[1]-50)<2 for p in result['raw_boundaries'][0] if p[1] is not None))


    def test_complete_near_frame_interfaces_keep_even_one_pixel_outside_margin(self):
        from contour_metrology import near_frame_contrast,extract_contours
        from slice_vision import copper_mask
        _,np=modules()
        for axis in ('x','y'):
            for upper in (False,True):
                for margin in (1,2,8):
                    image=np.zeros((180,300,3),np.uint8);image[:]=[40,60,70]
                    a,b=(margin,margin+20) if upper else (160-margin,180-margin)
                    image[a:b,:]=[90,180,220]
                    lines=[[x,a,x,b] for x in range(20,280,10)]
                    if axis=='y':image=image.transpose(1,0,2).copy();lines=[[a,x,b,x] for x in range(20,280,10)]
                    mask,overlay=copper_mask(image,close=False)
                    e=near_frame_contrast(image,mask,overlay,np.asarray(lines),axis)
                    self.assertTrue(e['complete'],(axis,upper,margin,e))
                    result=extract_contours(image,mask,overlay,{'lines':lines},axis)
                    self.assertAlmostEqual(result['representative_px'],20,delta=1)
                    self.assertTrue(result['edge_extraction']['near_frame_contrast']['complete'])

    def test_actual_frame_truncation_cannot_supply_outside_contrast(self):
        from contour_metrology import near_frame_contrast
        from slice_vision import copper_mask,frame_clip_evidence
        _,np=modules()
        for upper in (False,True):
            image=np.zeros((180,300,3),np.uint8);a,b=(0,20) if upper else (160,180)
            image[a:b,:]=[90,180,220];lines=np.asarray([[x,a,x,b] for x in range(20,280,10)])
            mask,overlay=copper_mask(image,close=False)
            self.assertFalse(near_frame_contrast(image,mask,overlay,lines,'x')['complete'])
            self.assertTrue(frame_clip_evidence(mask,lines,'x',[0,0,300,180],mask)['excluded'])

    def test_missing_or_annotated_outside_colour_is_not_complete_boundary_evidence(self):
        from contour_metrology import near_frame_contrast
        from slice_vision import copper_mask
        _,np=modules();image=np.zeros((180,300,3),np.uint8);image[152:172,:]=[90,180,220]
        image[172:,:]=[220,40,20]
        mask,overlay=copper_mask(image,close=False);lines=np.asarray([[x,152,x,172] for x in range(20,280,10)])
        self.assertFalse(near_frame_contrast(image,mask,overlay,lines,'x')['complete'])


    def test_annotated_gap_background_does_not_become_missing_copper_edges(self):
        from contour_metrology import extract_contours
        from slice_vision import copper_mask
        _,np=modules();image=np.zeros((200,600,3),np.uint8);image[:]=[40,60,70]
        image[50:110,:150]=[90,180,220];image[50:110,450:]=[90,180,220]
        image[48:51,:]=[20,20,220];image[110:113,:]=[20,20,220]
        image[30:145,280:310]=[220,40,20];image[60:90:5,285:305]=[240,240,240]
        for x in range(170,440,11):image[70,x]=[220,220,240]
        mask,overlay=copper_mask(image)
        seed={'lines':[[x,50,x,110] for x in (30,70,110,470,510,550)],'normal_limits':[20,150]}
        c=extract_contours(image,mask,overlay,seed,'x',roi=[20,0,580,200])
        self.assertTrue(c['joint_fit']['accepted']);self.assertAlmostEqual(c['representative_px'],60,delta=2)
        self.assertGreater(c['quality']['no_metal_count'],200)
        self.assertTrue(all(not 150<p['position_px']<450 for p in c['profile']))
        self.assertGreater(c['quality']['unknown_count'],0)
        self.assertTrue(c['edge_extraction']['gap_background_evidence']['positions'])

    def test_dark_copper_and_opaque_annotations_are_not_declared_background_gaps(self):
        from contour_metrology import extract_contours
        from slice_vision import copper_mask
        _,np=modules()
        for opaque in (False,True):
            image=np.zeros((200,600,3),np.uint8);image[50:110,:]=[90,180,220]
            image[30:140,200:400]=[220,40,20] if opaque else [32,52,99]
            mask,overlay=copper_mask(image);seed={'lines':[[x,50,x,110] for x in (30,70,110,470,510,550)]}
            c=extract_contours(image,mask,overlay,seed,'x',roi=[20,0,580,200])
            offset=int(c['raw_boundaries'][0][0][0])
            self.assertTrue(all(s!='no_metal' for s in c['original_validity'][210-offset:390-offset]))
            if opaque:self.assertGreater(c['quality']['unknown_count'],150)


    def test_thin_blue_outline_is_not_an_opaque_label_rectangle(self):
        from contour_metrology import extract_contours
        from slice_vision import copper_mask
        cv,np=modules();image=np.zeros((200,600,3),np.uint8);image[50:110,:]=[90,180,220]
        cv.rectangle(image,(50,20),(550,150),(220,40,20),1)
        mask,overlay=copper_mask(image);seed={'lines':[[x,50,x,110] for x in range(70,530,15)]}
        c=extract_contours(image,mask,overlay,seed,'x')
        self.assertEqual(c['model'],'parallel');self.assertAlmostEqual(c['representative_px'],60,delta=1)
        self.assertGreater(c['quality']['joint_pair_coverage'],.9)


if __name__=='__main__':unittest.main()
