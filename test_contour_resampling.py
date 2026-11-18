"""Bounded retries, source interfaces and review are independent of edits and storage."""
import copy,json,unittest
from unittest.mock import patch
from contour_resampling import refine,original_interfaces,review_item
from contour_metrology import analyze_pairs
from slice_vision import vision_modules,copper_mask


class ResamplingTests(unittest.TestCase):
    def test_twelve_synthetic_scenarios_use_production_path(self):
        import evaluate_resampling as experiment
        def production(image,item):
            mask,hidden=copper_mask(image,False)
            base=item['contour_measurement'];before=json.dumps(base,allow_nan=True)
            # This legacy fixture checks the former strict 60% policy explicitly.
            result=refine(image,item,base,mask,hidden,{'third_round_fraction':.6})
            self.assertEqual(json.dumps(base,allow_nan=True),before)
            attempts=result.get('resampling',{}).get('attempts')
            if attempts:return attempts
            return [dict(accepted=item.get('acquisition_eligible',True) and result['representative_px'] is not None,
                         model=result['model'],representative_px=result['representative_px'],result=result)]
        with patch.object(experiment,'resample',production):
            cases=experiment.synthetic_cases(localized_scan=True)
        self.assertEqual(len(cases),12)
        self.assertTrue(all(len(case['rounds'])<=3 for case in cases))

    def test_first_success_unchanged_and_no_image_preparation(self):
        cv,np=vision_modules();t=np.arange(200);base=analyze_pairs(t,np.full(200,20.),np.full(200,50.))
        with patch('contour_resampling.prepare_contour_image',side_effect=AssertionError('不应重采样')):
            self.assertEqual(refine(None,{},base,None,None)['representative_px'],base['representative_px'])

    def test_original_interfaces_and_review_do_not_mutate_final(self):
        first={'raw_boundaries':[[],[]]};later={'raw_boundaries':[[[1,2]],[[1,32]]]}
        final={**later,'resampling':{'selected_round':2,'attempts':[{'round':1,'result':first},{'round':2,'result':later}]}}
        item={'contour_measurement':final,'geometry_um':30,'measured':42}
        before=copy.deepcopy(item);view=review_item(item,1)
        self.assertIs(original_interfaces(final),first)
        self.assertEqual(view['contour_measurement']['raw_boundaries'],first['raw_boundaries'])
        self.assertEqual(view['measured'],42);self.assertEqual(item,before)


if __name__=='__main__':unittest.main()
