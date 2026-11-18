"""Layer admission, overlap identity and source preference without OCR ground truth."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from layer_sequence import admission,match_layers,validate_guides
from slice_library import result_table
from image_statistics import image_samples,resolve_geometry_source
from image_materials import mask_display
from material_review_ui import overview_positions


def item(index,top,bottom,number=None,clipped=False):
    return dict(item_id=str(index),category='metal',local_index=index,layer_number=number,
        layer_source='manual' if number else 'local_only',center=[50.,(top+bottom)/2],
        lines=[[x,top,x,bottom] for x in range(20,80)],mean_px=bottom-top,
        min_px=bottom-top,max_px=bottom-top,geometry_um=None if clipped else (bottom-top)/2,
        min_um=None,max_um=None,measured=None if clipped else (bottom-top)/2,
        method='excluded' if clipped else 'geometry',acquisition_eligible=not clipped,
        frame_clipping={'evidence':[{'side':'upper'}] if clipped else []},warnings=[])


def image(name,bands,offset=0,component=0):
    return dict(file_name=name,image_id=name,width=200,height=500,roi=[20,0,180,500],
        items=[item(i+1,*band) for i,band in enumerate(bands)],
        calibration={'um_per_pixel':.5},registration_component=component,
        to_component_image=[[1,0,0],[0,1,offset],[0,0,1]],
        to_first_image=[[1,0,0],[0,1,offset],[0,0,1]] if not component else None)


def group(images,expected):
    return dict(kind='image_stack',pcb_code='GC202508-2690-X',letter='A',expected_layers=expected,
                guides={},images=images,warnings=[])


def table(data):
    return result_table(data,'g',{im['file_name']:{'attachment_id':im['image_id']} for im in data['images']})


class SequenceTests(unittest.TestCase):
    def test_overlap_counts_unique_layers_and_first_anchor(self):
        data=group([image('A1',[(40,60),(180,200),(380,400)]),image('A2',[(180,200),(350,370)],200)],4)
        match_layers(data)
        self.assertEqual(data['physical_layers_found'],4);self.assertTrue(admission(data)['statistics_allowed'])
        self.assertEqual([i['layer_number'] for i in data['images'][1]['items']],[3,4])

    def test_cropped_duplicate_uses_surviving_face_not_centroid(self):
        a=image('A1',[(400,490)]);b=image('A2',[(0,30)],460)
        b['items'][0].update(frame_clipping={'evidence':[{'side':'upper'}]},acquisition_eligible=False)
        data=group([a,b],1);match_layers(data)
        self.assertEqual(data['physical_layers_found'],1)
        self.assertEqual(a['items'][0]['physical_layer_id'],b['items'][0]['physical_layer_id'])

    def test_disjoint_reliable_layers_are_output_without_review(self):
        data=group([image('A1',[(40,60),(180,200)])],4);match_layers(data)
        t=table(data)
        self.assertEqual([r['values']['measured']['value'] for r in t['rows']],[10,10])
        self.assertEqual(admission(data)['state'],'incomplete')
        rows=[dict(row_id='r',image_stack_tables=[t])]
        self.assertEqual(image_samples(rows,dict(kind='image_stack',group_ids=[('r','g')]))[0],[])

    def test_different_layers_are_not_merged_for_equal_thickness(self):
        data=group([image('A1',[(40,60),(180,200),(380,400)])],2);match_layers(data)
        self.assertEqual(data['physical_layers_found'],3);self.assertFalse(admission(data)['statistics_allowed'])

    def test_registration_failure_does_not_guess_duplicate_layer(self):
        data=group([image('A1',[(40,60)]),image('A2',[(40,60)],component=1)],1);match_layers(data)
        self.assertEqual(data['physical_layers_found'],2);self.assertFalse(admission(data)['statistics_allowed'])

    def test_manual_first_layer_conflict_is_rejected(self):
        data=group([image('A1',[(40,60,2)])],2)
        with self.assertRaises(ValueError):match_layers(data)

    def test_manual_order_is_checked_before_applying(self):
        images=[image('A1',[(40,60),(180,200)])]
        with self.assertRaises(ValueError):validate_guides(images,{'A1':{'layers':{'1':2,'2':1}}},2)

    def test_exclusion_is_explicit_and_does_not_create_thickness(self):
        data=group([image('A1',[(40,60),(180,200)])],1)
        data['guides']={'A1':{'excluded_items':['2']}};match_layers(data)
        self.assertEqual(data['physical_layers_found'],1);self.assertTrue(data['images'][0]['items'][1]['sequence_excluded'])
        self.assertEqual(len(table(data)['rows']),1)

    def test_manual_link_cannot_merge_distinct_layers_in_same_photo(self):
        data=group([image('A1',[(40,60),(180,200)])],2)
        data['guides']={'sequence_links':[{'a':['A1','1'],'b':['A1','2']}]}
        with self.assertRaises(ValueError):match_layers(data)

    def test_later_qualified_preferred_without_averaging(self):
        data=group([image('A1',[(40,60)]),image('A2',[(40,60)])],1);match_layers(data)
        data['images'][1]['items'][0].update(measured=11,geometry_um=11)
        r=table(data)['rows'][0]
        self.assertEqual(r['image_id'],'A2');self.assertEqual(r['values']['measured']['value'],11)
        self.assertEqual(len(r['observations']),2)

    def test_later_bad_observation_falls_back_with_evidence_retained(self):
        data=group([image('A1',[(40,60)]),image('A2',[(40,60)])],1);match_layers(data)
        data['images'][1]['items'][0].update(measured=None,geometry_um=None,method='excluded',acquisition_eligible=False)
        r=table(data)['rows'][0]
        self.assertEqual(r['image_id'],'A1');self.assertEqual(len(r['observations']),2)

    def test_statistical_count_is_one_physical_layer_not_observations(self):
        data=group([image('A1',[(40,60)]),image('A2',[(40,60)])],1);match_layers(data)
        samples,_=image_samples([dict(row_id='r',image_stack_tables=[table(data)])],dict(kind='image_stack',group_ids=[('r','g')]))
        self.assertEqual(len(samples),1)

    def test_legacy_admission_is_explicit_and_nonmutating(self):
        data=group([image('A1',[(40,60)])],1);before=copy.deepcopy(data)
        self.assertEqual(admission(data)['state'],'legacy');self.assertEqual(data,before)

    def test_mask_missing_fallback_requires_passed_group(self):
        self.assertEqual(mask_display({'raw_measured_um':None,'mask_fallback_allowed':True}),(25,True))
        self.assertEqual(mask_display({'raw_measured_um':None,'mask_fallback_allowed':False}),(None,False))

    def test_fallback_rows_always_surround_unlocated_material_rows(self):
        data=group([image('A1',[(40,60),(180,200)])],4);match_layers(data)
        for surface in ('Bottom','Top'):
            mask=item(100,0,1);mask.update(category='solder_mask',surface=surface,physical_layer_id=surface,
                layer_number=None,raw_measured_um=None,measured=None,geometry_um=None)
            data['images'][0]['items'].append(mask)
        rows=table(data)['rows']
        self.assertEqual(rows[0]['layer'],'SolderMask-Top');self.assertEqual(rows[-1]['layer'],'SolderMask-Bottom')

    def test_overview_common_vertical_reference_and_uniform_scale(self):
        images=[image('A1',[(400,420)]),image('A2',[(100,120)],300)]
        positions=overview_positions(images)
        self.assertAlmostEqual(positions[0][1]+400*positions[0][3],positions[1][1]+100*positions[1][3])
        self.assertGreater(positions[1][0],positions[0][0]);self.assertEqual(positions[0][3],positions[1][3])

    def test_display_offset_does_not_change_original_mapping(self):
        images=[image('A1',[(40,60)])];before=copy.deepcopy(images)
        a=overview_positions(images);b=overview_positions(images,guides={'A1':{'display_offset_y':100}})
        self.assertEqual(images,before);self.assertEqual(a[0][3],b[0][3])

    def test_new_geometry_fallback_is_latest_and_exact_source(self):
        row=dict(item_id='summary',geometry_um=None,source_selection={},observations=[])
        row['source_selection']={'policy':'latest_qualified_observation'}
        row['observations']=[dict(image_id='A1',item_id='one',geometry_um=10),dict(image_id='A2',item_id='two',geometry_um=11)]
        source=resolve_geometry_source(row)
        self.assertEqual((source['raw_value'],source['image_id'],source['image_item_id']),(11,'A2','two'))

    def test_match_precedes_final_fitting_and_filename_order_is_natural(self):
        from slice_vision import process_group
        with tempfile.TemporaryDirectory(dir=r'E:\AI_TempFile') as folder:
            paths=[Path(folder)/f'GC202508-2690-X-LS-L2-A{n}.jpg' for n in (10,2)]
            for p in paths:p.write_bytes(p.name.encode())
            events=[]
            def measure(path,info,guides,candidate_only=False,prepared=None):
                events.append((info['sequence'],candidate_only));return image(path.name,[(40,60)])
            with patch('stack_templates.preflight',return_value={'mode':'geometry','images':[]}),patch('slice_vision.measure_image',side_effect=measure),patch('slice_vision.align_images',return_value=None),patch('image_materials.extend_group',side_effect=lambda result,paths:result):
                result=process_group(paths)
            self.assertEqual(events,[(2,True),(10,True),(2,False),(10,False)])
            self.assertIn('layer_matching',result)


if __name__=='__main__':unittest.main()
