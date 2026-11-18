import unittest
from contour_metrology import modules, parameters
from contour_noise import unreliable_spans


class NoiseTests(unittest.TestCase):
    def test_spikes_excluded_both_faces_without_changing_raw(self):
        _, np=modules(); t=np.arange(500.);a=np.full(500,50.);b=a+40
        a[110:114]+=[8,18,15,6];b[270:274]-=[8,22,13,7]
        before=a.copy();mask,evidence=unreliable_spans(t,a,b,['valid']*500,parameters())
        self.assertTrue(mask[110:114].all() and mask[270:274].all())
        self.assertFalse(mask[109] or mask[114] or mask[269] or mask[274])
        self.assertTrue(np.array_equal(a,before));self.assertEqual(len(evidence),2)

    def test_tilt_wedge_and_supported_step_not_removed(self):
        _, np=modules();t=np.arange(500.);a=50+t*.3;b=a+40+t*.04
        b[300:]+=20
        mask,_=unreliable_spans(t,a,b,['valid']*500,parameters())
        self.assertFalse(mask.any())

    def test_missing_samples_not_bridged(self):
        _, np=modules();t=np.arange(100.);a=np.full(100,20.);b=a+30;a[40:60]=np.nan
        mask,_=unreliable_spans(t,a,b,['valid']*100,parameters())
        self.assertFalse(mask.any())

    def test_geometry_with_ten_percent_isolated_bad_edges_preserves_extremes(self):
        from contour_metrology import analyze_pairs
        _,np=modules();t=np.arange(1000.);a=50+t*.15;b=a+40
        a[5::10]+=18
        result=analyze_pairs(t,a,b)
        self.assertAlmostEqual(result['representative_px'],40/(1+.15**2)**.5,delta=1)
        self.assertTrue(result['noise_exclusions'])
        self.assertLess(result['axis_statistics']['min_px'],25)
        self.assertEqual(len(result['raw_boundaries'][0]),1000)

    def test_outward_real_burr_is_not_inward_noise(self):
        _,np=modules();t=np.arange(200.);a=np.full(200,30.);b=a+40
        b[80:83]+=[8,15,8]
        mask,_=unreliable_spans(t,a,b,['valid']*200,parameters())
        self.assertFalse(mask[80:83].any())


if __name__=='__main__':unittest.main()
