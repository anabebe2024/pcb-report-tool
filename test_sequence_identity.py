"""One physical layer across noisy boundaries, registration gaps and invalid observations."""
import copy
import unittest
from test_layer_sequence import image,group,table
from layer_sequence import match_layers


class IdentityTests(unittest.TestCase):
    def test_material_faces_repair_grain_biased_overlap_without_adding_layer(self):
        a=image('A1',[(40,60),(180,200),(380,430)])
        b=image('A2',[(180,200),(350,370)],200)
        a['items'][-1]['localization_faces']={side:[[x,y] for x in range(20,80)] for side,y in [('upper',380),('lower',400)]}
        data=group([a,b],4);match_layers(data)
        self.assertTrue(data['layer_matching']['statistics_allowed'])
        self.assertEqual([i['layer_number'] for i in a['items']],[1,2,3])
        self.assertEqual([i['layer_number'] for i in b['items']],[3,4])
        self.assertEqual(a['items'][-1]['physical_layer_id'],b['items'][0]['physical_layer_id'])

    def test_unresolved_excess_does_not_shift_first_photo_layer_three_to_four(self):
        a=image('A1',[(40,60),(180,200),(380,400)])
        b=image('A2',[(210,230),(350,370)],200)
        data=group([a,b],4);match_layers(data)
        self.assertFalse(data['layer_matching']['statistics_allowed'])
        self.assertEqual([i['layer_number'] for i in a['items']],[1,2,3])
        self.assertTrue(all(i['layer_number'] is None for i in b['items']))

    def test_corroborated_labels_link_cropped_observation_when_texture_match_fails(self):
        a=image('B1',[(40,60),(180,200)])
        b=image('B2',[(0,20),(300,320),(420,440)],component=1)
        b['items'][0].update(acquisition_eligible=False,measured=None,geometry_um=None,method='excluded',frame_clipping={'evidence':[{'side':'upper'}]})
        def labels(values):return [dict(label_index=n,bbox=[20,y-5,30,10],confidence=c) for n,y,c in values]
        a['annotations']=labels([(1,50,35),(2,120,85),(3,190,85)])
        b['annotations']=labels([(3,10,85),(4,160,85),(5,310,85),(7,430,85)])
        data=group([a,b],4);match_layers(data)
        self.assertTrue(data['layer_matching']['statistics_allowed'])
        rows=[r for r in table(data)['rows'] if r['layer']=='Metal-2']
        self.assertEqual(len(rows),1);self.assertEqual(len(rows[0]['observations']),2)
        self.assertEqual(rows[0]['image_id'],'B1');self.assertEqual(rows[0]['values']['measured']['value'],10.)

    def test_one_weak_label_is_not_sufficient_to_merge_unregistered_physical_regions(self):
        a=image('B1',[(40,60),(180,200)]);b=image('B2',[(0,20),(300,320),(420,440)],component=1)
        b['items'][0].update(layer_number=2,layer_source='group_image_label',layer_label_confidence=20)
        data=group([a,b],4);match_layers(data)
        self.assertFalse(data['layer_matching']['statistics_allowed'])
        self.assertEqual(data['physical_layers_found'],5)
        names=[r['layer'] for r in table(data)['rows']]
        self.assertLessEqual(names.count('Metal-2'),1)

    def test_both_empty_observations_produce_one_missing_row(self):
        data=group([image('A1',[(40,60)]),image('A2',[(40,60)])],1);match_layers(data)
        for im in data['images']:im['items'][0].update(measured=None,geometry_um=None,method='candidate')
        rows=table(data)['rows'];self.assertEqual(len(rows),1)
        self.assertTrue(rows[0]['measurement_missing']);self.assertEqual(rows[0]['image_id'],'A2')

    def test_nonfinite_later_value_never_replaces_valid_earlier_measurement(self):
        data=group([image('A1',[(40,60)]),image('A2',[(40,60)])],1);match_layers(data)
        data['images'][1]['items'][0]['measured']=float('nan')
        row=table(data)['rows'][0]
        self.assertEqual(row['image_id'],'A1');self.assertEqual(row['values']['measured']['value'],10.)
