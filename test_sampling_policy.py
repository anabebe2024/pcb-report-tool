import copy, unittest
from unittest.mock import patch
from sampling_policy import image_guides,with_parent,final_fraction
from contour_resampling import refine
from contour_metrology import analyze_pairs,modules


class SamplingPolicyTests(unittest.TestCase):
    def test_light_backup_merges_settings_without_replacing_local_threshold(self):
        import tempfile
        from pathlib import Path
        from library_store import LibraryStore
        with tempfile.TemporaryDirectory(dir='E:/AI_TempFile') as root:
            path=Path(root);a=LibraryStore(path/'a',register=False);b=LibraryStore(path/'b',register=False)
            try:
                a.set_state('image_sampling',{'r':{'third_round_fraction':.2,'future':True}})
                a.set_state('image_guide_drafts',{'g':{'photo.jpg':{'third_round_fraction':.12,'future':17}}})
                bundle=path/'light.zip';a.export_bundle(bundle,'light')
                b.set_state('image_sampling',{'r':{'third_round_fraction':.4}})
                b.import_bundle(bundle)
                self.assertEqual(b.get_state('image_sampling')['r'],{'third_round_fraction':.4,'future':True})
                self.assertEqual(b.get_state('image_guide_drafts')['g']['photo.jpg']['third_round_fraction'],.12)
            finally:a.close();b.close()

    def test_precedence_and_validation(self):
        guides={'parent_sampling':{'third_round_fraction':.3},'measurement_parameters':{'window':9},'x':{'third_round_fraction':.1,'measurement_parameters':{'window':11}}}
        before=copy.deepcopy(guides)
        self.assertEqual(image_guides(guides,'x')['measurement_parameters'],{'window':11,'third_round_fraction':.1})
        self.assertEqual(image_guides(guides,'other')['measurement_parameters']['third_round_fraction'],.3)
        self.assertEqual(image_guides({},'x')['measurement_parameters']['third_round_fraction'],.2)
        self.assertEqual(guides,before)
        for bad in (0,1.01,float('nan'),float('inf')):
            with self.assertRaises(ValueError):final_fraction(bad)

    def test_same_sn_parent_ids_do_not_share_settings(self):
        class Store:
            def get_state(self,*args):return {'parent1':{'third_round_fraction':.4,'future':True}}
        self.assertEqual(with_parent(Store(),'parent1')['parent_sampling']['third_round_fraction'],.4)
        self.assertEqual(with_parent(Store(),'parent2')['parent_sampling'],{})

    def sample(self,fraction):
        _,np=modules();t=np.arange(1000.);a=np.full(1000,20.);b=a+30
        states=['unknown']*1000;states[300:550]=['valid']*250
        base=analyze_pairs(t,a,b,validity=states)
        seed={'lines':[[int(x),20,int(x),50] for x in t], 'acquisition_eligible':True}
        def extracted(image,mask,overlay,local,axis,config,bounds,*args):
            lo,_,hi,_=bounds;xx=t[lo:hi]
            return analyze_pairs(xx,a[lo:hi],b[lo:hi],config=config)
        with patch('contour_resampling.extract_contours',side_effect=extracted):
            result=refine(np.zeros((100,1000,3)),seed,base,None,None,{'third_round_fraction':fraction},prepared={})
        return result

    def test_third_pass_accepts_twenty_percent_but_not_thirty(self):
        result=self.sample(.2);sampling=result['resampling']
        self.assertTrue(sampling['published']);self.assertEqual(sampling['selected_round'],3)
        self.assertEqual(len(sampling['attempts']),3)
        third=sampling['attempts'][2]
        self.assertLess(third['original_scan_coverage'],.3);self.assertGreaterEqual(third['original_scan_coverage'],.2)
        self.assertEqual(sampling['original_scan_points'],1000)
        self.assertAlmostEqual(result['representative_px'],30,delta=.01)
        self.assertFalse(self.sample(.3)['resampling']['published'])

    def test_first_pass_cannot_publish_low_full_scan_fraction(self):
        _,np=modules();t=np.arange(500.);a=np.full(500,20.);b=a+40
        states=['no_metal']*500;states[150:350]=['valid']*200
        base=analyze_pairs(t,a,b,validity=states)
        self.assertIsNotNone(base['representative_px'])
        seed={'lines':[[int(x),20,int(x),60] for x in t]}
        def extracted(image,mask,overlay,local,axis,config,bounds,*args):
            lo,_,hi,_=bounds
            return analyze_pairs(t[lo:hi],a[lo:hi],b[lo:hi],config=config)
        with patch('contour_resampling.extract_contours',side_effect=extracted):
            result=refine(np.zeros((100,500,3)),seed,base,None,None,prepared={})
        self.assertFalse(result['resampling']['attempts'][0]['accepted'])
        self.assertEqual(result['resampling']['selected_round'],3)


if __name__=='__main__':unittest.main()
