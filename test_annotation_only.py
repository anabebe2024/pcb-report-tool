"""Whole-image annotation routing and conservative dimension ownership."""
import unittest
from unittest.mock import patch
from pathlib import Path
from slice_text import dimension,assign_annotations,measurement_value
from measurement_units import convert,scalar_um,LABELS
from slice_vision import measure_image,vision_modules
from image_materials import extend_group


class AnnotationOnlyTests(unittest.TestCase):
    def test_units_and_ambiguous_units(self):
        self.assertEqual(dimension('203 um Ne')['annotated_um'],203)
        self.assertEqual(dimension('4@f 203 um a?')['annotated_um'],203)

        for text,value in [('500 nm',.5),('0.001 m',1000),('2 纳米',.002),('2 米',2000000),('2 微米',2),('2 毫米',2000),('2 公厘',2000)]:
            self.assertAlmostEqual(dimension(text)['annotated_um'],value)
            self.assertAlmostEqual(scalar_um(text),value)
        for text in ['20 mx','20 mm um','20 mm 微米','20 mm / 30 um','-2 mm','20 px','0.858/5mm','0.069T6mm','2+5mm']:
            self.assertIsNone(dimension(text))
        self.assertEqual(set(LABELS),{'um','mm','cm','mil','inch'})
        self.assertEqual(float(convert(1,'m','nm')),1e9)

    def test_numeric_label_prefix_does_not_hide_dimension_after_equals(self):
        self.assertAlmostEqual(dimension('[PL1-4] 4 BE = 4.47910 mil')['annotated_um'],113.76914)
        self.assertIsNone(dimension('[PL1-4] = 20 pm'))
        self.assertIsNone(dimension('[PL1-4] = -2 mm'))

    def test_arrow_wings_use_witness_endpoints_in_both_axes(self):
        from slice_text import dimension_endpoints
        guides=[(False,[0,100,200,102]),(False,[0,123,200,125])]
        line=dimension_endpoints([50,92,50,126],True,guides)
        self.assertEqual(line,[50,100.5,50,123.5])
        turned=[(True,[b,a,d,c]) for _,(a,b,c,d) in guides]
        self.assertEqual(dimension_endpoints([92,50,126,50],False,turned),[100.5,50,123.5,50])
        self.assertEqual(dimension_endpoints([50,20,50,40],True,guides),[50,20,50,40])

    def test_unread_annotation_is_not_reported_as_photo_clipping(self):
        image=self.run_image(unknown=True);item=image['items'][0]
        self.assertIn('标注',item['acquisition_status'])
        self.assertNotIn('拍摄不全',item['acquisition_status'])

    def test_real_repeated_annotations_rejected_under_fixed_template_contract(self):
        import sqlite3,json
        from slice_vision import process_group
        root=Path(__file__).parent/'数据处理工具/样本评估/20261109_统一发布判定与候选确认/交付审核/审核库'
        db=root/'data/pcb_library.sqlite'
        if not db.is_file():self.skipTest('Local E annotation sample library is unavailable')
        with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as conn:
            table=next(t for raw, in conn.execute('SELECT data FROM reports') for t in json.loads(raw).get('image_stack_tables',[]) if t['title']=='E')
        paths=[root/t['path'] for t in table['files'].values()]
        with patch('slice_vision.make_measurement',side_effect=AssertionError('geometry')),self.assertRaisesRegex(ValueError,'标注数量不合格'):
            process_group(paths)

    def test_real_2690_via_reads_walls_and_diameter_without_geometry(self):
        import sqlite3,json
        root=Path(__file__).parent/'数据处理工具/样本评估/20261109_统一发布判定与候选确认/交付审核/审核库'
        db=root/'data/pcb_library.sqlite'
        if not db.is_file():self.skipTest('Local Via annotation sample library is unavailable')
        with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as conn:
            table=next(t for raw, in conn.execute('SELECT data FROM reports') for t in json.loads(raw).get('image_via_tables',[]) if t['title']=='B')
        path=root/next(iter(table['files'].values()))['path']
        from slice_vision import parse_name
        with patch('slice_vision.make_measurement',side_effect=AssertionError('geometry')),patch('contour_metrology.extract_contours',side_effect=AssertionError('geometry')):
            result=measure_image(path,parse_name(path))
        self.assertTrue(result['annotation_only'])
        self.assertTrue(all(a['assignment_status']=='accepted' for a in result['annotations']))
        expected={'left_wall':35.880548,'right_wall':38.727888,'visible_diameter':135.070596}
        for item in result['items']:
            self.assertAlmostEqual(item['measured'],expected[item['category']])
            self.assertIsNone(item.get('geometry_um'))

    def test_layer_label_next_to_horizontal_layer_line_does_not_enable_annotation_mode(self):
        from slice_text import dimension_evidence
        label=dict(text='lat -2',annotated_um=None,dimension_line=[205,422,393,422])
        self.assertFalse(dimension_evidence(label,'x'))
        label.update(text='20 ???',dimension_line=[205,400,205,422])
        self.assertTrue(dimension_evidence(label,'x'))

    def test_endpoint_unique_ownership_not_text_center(self):
        items=[dict(item_id='a',material_extent=[10,20],center=[0,15]),dict(item_id='b',material_extent=[30,40],center=[0,35])]
        label=dict(text='5 um',annotated_um=5,bbox=[0,30,20,10],dimension_line=[50,10,50,20])
        assign_annotations(items,[label])
        self.assertEqual(items[0]['measured'],5)
        self.assertNotIn('measured',items[1])
        items[1]['material_extent']=[10,20]
        for item in items:item.pop('measured',None)
        assign_annotations(items,[label])
        self.assertTrue(all(item.get('measured') is None for item in items))

    def test_duplicate_and_unlined_labels_are_not_guessed(self):
        item=dict(item_id='a',material_extent=[10,20])
        label=dict(text='5 um',annotated_um=5,dimension_line=[50,10,50,20])
        assign_annotations([item],[label,dict(label)])
        self.assertNotIn('measured',item)
        label.pop('dimension_line')
        assign_annotations([item],[label])
        self.assertNotIn('measured',item)

    def test_unknown_unit_retains_raw_evidence(self):
        item=dict(item_id='a',material_extent=[10,20])
        label=dict(text='5 ???',raw_unit='???',annotated_um=None,dimension_line=[50,10,50,20])
        assign_annotations([item],[label])
        self.assertEqual(item['annotation']['text'],'5 ???')
        self.assertNotIn('measured',item)
        self.assertEqual(measurement_value(dict(annotation_only=True,mean_px=30),{}),(None,'px'))

    def test_scale_mismatch_and_low_confidence_explain_rejection(self):
        for value,confidence in ((100,90),(10,20),(None,90)):
            item=dict(item_id='a',material_extent=[10,20])
            label=dict(text='20 ???',annotated_um=value,numeric_confidence=confidence,dimension_line=[50,10,50,20])
            assign_annotations([item],[label],scale=1,extent_px=200)
            self.assertNotIn('measured',item)
            self.assertEqual(label['assignment_status'],'rejected')
            self.assertTrue(label['validation_reason'])
            self.assertTrue(item['annotation_diagnostics'])

    def test_raw_unknown_unit_from_ocr(self):
        from slice_text import read_label
        _,np=vision_modules()
        with patch('slice_vision.ocr',return_value=('length = 20 qu',[{'conf':90}])):
            label=read_label(np.zeros((30,80,3),np.uint8))
        self.assertEqual(label['raw_value'],'20');self.assertEqual(label['raw_unit'],'qu')
        self.assertEqual(label['text'],'length = 20 qu')
        self.assertIsNone(label.get('annotated_um'))

    def test_sloping_material_uses_dimension_endpoint_location(self):
        item=dict(item_id='a',material_extent=[10,20],localization_lines=[[0,10,0,20],[100,30,100,40]])
        label=dict(text='10 um',annotated_um=10,dimension_line=[100,30,100,40])
        assign_annotations([item],[label],scale=1)
        self.assertEqual(item['measured'],10)

    def test_clipped_annotation_has_no_fake_contour(self):
        image=self.run_image()
        self.assertTrue(all('contour_measurement' not in i for i in image['items']))

    def test_real_2718_b1_samples_annotation_only(self):
        from slice_vision import parse_name
        root=Path(__file__).parent/'数据处理工具/样本评估/20261108_v15.8.1验证/审核库/library/projects/GC202508-2718_AD4696'
        paths=sorted(root.rglob('*B1.jpg')) if root.exists() else []
        if not paths:self.skipTest('Local 2718B1 sample library is unavailable')
        self.assertEqual(len(paths),2)
        for path in paths:
            with patch('slice_vision.make_measurement',side_effect=AssertionError('geometry')),patch('contour_metrology.extract_contours',side_effect=AssertionError('geometry')),patch('contour_metrology.prepare_contour_image',side_effect=AssertionError('geometry')),patch('contour_metrology.fit_extracted',side_effect=AssertionError('geometry')),patch('contour_resampling.refine',side_effect=AssertionError('geometry retry')):
                result=measure_image(path,parse_name(path))
            self.assertTrue(result['annotation_only'])
            if parse_name(path)['kind']=='image_stack':self.assertTrue(any(i.get('measured') is not None for i in result['items']))
            self.assertTrue(all(i.get('geometry_um') is None and 'contour_measurement' not in i for i in result['items']))
            labels=[a for a in result['annotations'] if a['assignment_status']!='not_dimension']
            self.assertTrue(labels)
            self.assertTrue(all(a['assignment_status']=='accepted' or a.get('validation_reason') for a in labels))
            owners=[a['owner_item_id'] for a in labels if a['assignment_status']=='accepted']
            self.assertEqual(len(owners),len(set(owners)))
            if parse_name(path)['kind']=='image_stack':
                self.assertGreater(max(abs(a['dimension_line'][3]-a['dimension_line'][1]) for a in labels if a.get('dimension_line')),600)

    def test_real_four_annotated_stack_photos_close_sequence(self):
        from slice_vision import process_group,parse_name
        root=Path(__file__).parent/'数据处理工具/样本评估/20261109_轮廓过滤与标注直读/审核库/library/projects'
        if not root.exists():self.skipTest('Local actual-import experiment is unavailable')
        projects=[p for p in root.iterdir() if any(code in p.name for code in ('2718','2936'))]
        self.assertEqual(len(projects),2)
        for project in projects:
            paths=sorted(p for p in project.rglob('*.jpg') if '-LS-' in p.name and parse_name(p)['letter']=='B')
            self.assertEqual(len(paths),2)
            with patch('slice_vision.make_measurement',side_effect=AssertionError('geometry')),patch('contour_metrology.extract_contours',side_effect=AssertionError('geometry')),patch('contour_metrology.fit_extracted',side_effect=AssertionError('geometry')),patch('image_materials.analyze_pairs',side_effect=AssertionError('dielectric geometry')),patch('contour_resampling.refine',side_effect=AssertionError('geometry retry')):
                result=process_group(paths)
            self.assertEqual(result['layer_matching']['state'],'passed')
            self.assertEqual(result['physical_layers_found'],4)
            for image in result['images']:
                self.assertTrue(image['annotation_only'])
                self.assertTrue(any(i.get('measured') is not None for i in image['items']))
                self.assertTrue(all(i.get('geometry_um') is None and i.get('mean_px') is None and 'contour_measurement' not in i for i in image['items']))
            metals=[i for im in result['images'] for i in im['items'] if i['category']=='metal']
            self.assertEqual({i['layer_number'] for i in metals},{1,2,3,4})
            self.assertTrue(all(i['localization_width']>0 for i in metals))
            expected=[75.02,60.69,59.77,69.66] if '2718' in project.name else [92.05,71.03,86.52]
            observed=[i['measured'] for i in metals if i.get('measured') is not None]
            for value in expected:self.assertIn(value,observed)
            dielectric_values=[i['measured'] for im in result['images'] for i in im['items'] if i['category']=='dielectric' and i.get('measured') is not None]
            expected_dielectrics=[214.16,858.75,226.83] if '2718' in project.name else [213.45,806.98]
            for value in expected_dielectrics:self.assertIn(value,dielectric_values)

    def test_unreadable_caption_without_line_still_enables_annotation_mode(self):
        from slice_text import dimension_evidence
        label=dict(text='length = 20 ???',annotated_um=None)
        self.assertTrue(dimension_evidence(label))
        assign_annotations([], [label],scale=1)
        self.assertEqual(label['assignment_status'],'no_line')
        self.assertTrue(label['validation_reason'])
        self.assertFalse(dimension_evidence(dict(text='G1-3')))

    def test_conflict_on_reassignment_clears_old_annotation(self):
        item=dict(item_id='a',annotation_only=True,material_extent=[10,20])
        label=dict(text='5 um',annotated_um=5,dimension_line=[50,10,50,20])
        assign_annotations([item],[label])
        self.assertEqual(item['measured'],5)
        assign_annotations([item],[label,dict(label)])
        self.assertIsNone(item['measured']);self.assertFalse(item['acquisition_eligible'])
        self.assertEqual(label['assignment_status'],'label_conflict')

    def run_image(self,unknown=False,candidate=False,supplement=False):
        _,np=vision_modules();pixels=np.zeros((180,300,3),np.uint8)
        mask=np.zeros((180,300),np.uint8);mask[40:60,6:294]=True;mask[100:120,6:294]=True
        label=dict(text='20 ???' if unknown else '20 um',annotated_um=None if unknown else 20,
                   bbox=[140,40,20,20],dimension_line=[150,40,150,60],label_index=None)
        info=dict(kind='image_stack',expected_layers=2)
        with patch('slice_vision.read_image',return_value=pixels),patch('slice_vision.copper_mask',return_value=(mask,np.zeros_like(mask))),patch('slice_vision.calibration',return_value=dict(um_per_pixel=1,warnings=[])),patch('slice_vision.annotations',return_value=[label]),patch('slice_candidates.horizontal_support',return_value=1),patch('contour_metrology.extract_contours',side_effect=AssertionError('geometry called')),patch('contour_metrology.prepare_contour_image',side_effect=AssertionError('prepare geometry')),patch('contour_metrology.fit_extracted',side_effect=AssertionError('fit geometry')),patch('contour_resampling.refine',side_effect=AssertionError('retry geometry')),patch('slice_vision.make_measurement',side_effect=AssertionError('geometry summary called')):
            return measure_image('sample.png',info,dict(geometry_supplement=supplement),candidate_only=candidate)

    def test_both_stages_skip_geometry_including_unknown_unit(self):
        for unknown in (False,True):
            for candidate in (False,True):
                result=self.run_image(unknown,candidate)
                self.assertTrue(result['annotation_only']);self.assertEqual(len(result['items']),2)
                for item in result['items']:
                    self.assertIsNone(item['geometry_um']);self.assertIsNone(item['mean_px']);self.assertEqual(item['lines'],[])
                self.assertEqual(result['items'][0]['measured'],None if unknown else 20)

    def test_manual_supplement_enables_geometry(self):
        with self.assertRaisesRegex(AssertionError,'geometry summary called'):self.run_image(supplement=True)

    def test_dielectric_extends_without_geometry(self):
        image=self.run_image();image['image_id']='im'
        for n,item in enumerate(image['items'],1):item['layer_number']=n
        image['annotations'].append(dict(text='40 um',annotated_um=40,dimension_line=[150,60,150,100]))
        result=dict(kind='image_stack',expected_layers=2,images=[image],pcb_code='pcb',letter='A')
        with patch('image_materials.read_image',side_effect=AssertionError('read geometry')),patch('image_materials.analyze_pairs',side_effect=AssertionError('geometry')):
            extend_group(result,[Path('sample.png')])
        dielectric=next(i for i in image['items'] if i['category']=='dielectric')
        self.assertEqual(dielectric['measured'],40);self.assertIsNone(dielectric['geometry_um'])
        self.assertEqual(dielectric['layer_number'],1)


if __name__=='__main__':unittest.main()
