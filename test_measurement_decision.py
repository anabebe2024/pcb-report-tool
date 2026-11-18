"""Publication policy is based on numeric evidence, not previous error text."""
import copy,unittest
from unittest.mock import patch
from contour_metrology import analyze_pairs,parameters,modules
from contour_resampling import refine
from measurement_decision import geometry,for_item,manual_entry,pending


class DecisionTests(unittest.TestCase):
    def test_small_sample_recommends_but_does_not_publish(self):
        r=analyze_pairs(range(20),[30]*20,[60]*20)
        self.assertIsNone(r['representative_px'])
        self.assertEqual(r['decision']['status'],'candidate')
        self.assertAlmostEqual(r['decision']['recommended_value'],30)
        self.assertIn('few_pairs',[x['code'] for x in r['decision']['reasons']])

    def test_missing_and_clipped_do_not_fabricate_recommendations(self):
        r=analyze_pairs([],[],[])
        self.assertEqual(r['decision']['status'],'unavailable')
        d=for_item(dict(method='excluded',geometry_um=None,frame_clipping={'excluded':True}),{'um_per_pixel':1})
        self.assertEqual(d['status'],'excluded');self.assertIsNone(d['recommended_value'])

    def test_pixel_candidate_does_not_become_microns(self):
        r=analyze_pairs(range(100),[30]*100,[60]*100)
        d=for_item(dict(method='geometry_parallel',measured=None,contour_measurement=r),{})
        self.assertEqual((d['status'],d['unit'],d['value']),('candidate','px',None))
        self.assertAlmostEqual(d['recommended_value'],30)

    def test_this_round_ignores_previous_error_words(self):
        r=analyze_pairs(range(100),[30]*100,[60]*100)
        r['joint_fit']['reasons']=['两侧边界不平行','存在受支持的台阶、弯曲或局部厚度差异']
        d=geometry(r,parameters())
        self.assertEqual(d['status'],'accepted')

    def test_retries_can_publish_after_failed_parallel_model(self):
        _,np=modules();t=np.arange(500.);a=np.full(500,30.);b=a+40
        base=analyze_pairs(t,a,b)
        base['joint_fit']['predicted_variation_px']=9
        base['joint_fit']['reasons']=['两侧边界不平行'];base['profile_model']='candidate'
        base['decision']=geometry(base,parameters());base['representative_px']=None
        seed={'lines':[[int(x),30,int(x),70] for x in t]}
        def extract(image,mask,overlay,local,axis,config,bounds,*args):
            lo,_,hi,_=bounds
            return analyze_pairs(t[lo:hi],a[lo:hi],b[lo:hi],config=config)
        with patch('contour_resampling.extract_contours',side_effect=extract):
            r=refine(np.zeros((100,500,3)),seed,base,None,None,prepared={})
        self.assertTrue(r['resampling']['published']);self.assertEqual(r['resampling']['selected_round'],2)
        self.assertAlmostEqual(r['representative_px'],40)

    def test_confirmed_entry_is_not_pending_even_when_auto_excluded(self):
        item={'decision':{'status':'excluded'}}
        self.assertTrue(pending(item));self.assertFalse(pending(item,{'value':'25','locked':True}))
        self.assertFalse(manual_entry({'value':'NaN'}));self.assertFalse(manual_entry({'value':''}))

    def test_wedge_is_variable_not_parallel_or_silently_flattened(self):
        _,np=modules();t=np.arange(600.);a=np.full(600,50.);b=70+t*.05
        r=analyze_pairs(t,a,b)
        self.assertEqual(r['decision']['status'],'accepted');self.assertEqual(r['model'],'variable')
        self.assertFalse(r['joint_fit']['accepted']);self.assertGreater(r['statistics']['p95_px']-r['statistics']['p5_px'],20)

    def test_structural_subset_cannot_claim_whole_layer(self):
        r=analyze_pairs(range(200),[30]*200,[60]*200)
        d=geometry(r,parameters(),scan_fraction=.4,scan_required=.2,whole_shape=True)
        self.assertEqual(d['status'],'candidate');self.assertIn('shape_subset',[x['code'] for x in d['reasons']])

    def test_rejected_ocr_can_be_recommended_only_with_unique_owner_and_explicit_unit(self):
        item=dict(item_id='a',method='candidate',annotation_only=True,annotation=dict(owner_item_id='a',annotated_um=68,raw_unit='mm',validation_code='low_confidence'))
        d=for_item(item,{'um_per_pixel':1})
        self.assertEqual((d['status'],d['recommended_value']),('candidate',68))
        item['annotation']['raw_unit']='pm'
        self.assertIsNone(for_item(item,{'um_per_pixel':1})['recommended_value'])
        item['annotation'].update(raw_unit='mm',annotated_um=11376914,validation_code='outside_frame')
        self.assertIsNone(for_item(item,{'um_per_pixel':1})['recommended_value'])

    def test_qualified_observation_wins_and_candidate_prefers_supported_model(self):
        from slice_library import observation_rank
        accepted={'decision':{'status':'accepted','value':30,'unit':'um'}}
        candidate={'decision':{'status':'candidate','recommended_value':30,'unit':'um','model':'parallel','pair_count':50}}
        weak={'decision':{'status':'candidate','recommended_value':30,'unit':'um','model':'candidate','pair_count':500}}
        self.assertGreater(observation_rank(accepted),observation_rank(candidate))
        self.assertGreater(observation_rank(candidate),observation_rank(weak))


if __name__=='__main__':unittest.main()
