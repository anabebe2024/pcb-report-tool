"""Pure effective-row comparisons; no working database, OCR or source reads."""
from copy import deepcopy
import unittest
from report_comparison import build_comparison, expand_sources, KINDS, SECTIONS


def parent(rid, **fields):
    return dict(row_id=rid, sn_code='GC202508-2690', **fields)


def layer(value, unit='um', **fields):
    return dict(row_label='L1', layer_type='copper', measured=value, unit=unit, **fields)


class ReportComparisonTests(unittest.TestCase):
    def test_all_categories_and_missing_zero(self):
        rows = [parent('a', stackup_table=[layer(0)]), parent('b')]
        result = build_comparison(rows)
        self.assertEqual(tuple(result), SECTIONS)
        rec = next(r for r in result['stackup_table'] if r['field'] == 'measured')
        self.assertEqual(rec['status'], 'missing')
        self.assertTrue(rec['values']['a']['present'])
        self.assertEqual(rec['values']['a']['raw'], 0)
        self.assertFalse(rec['values']['b']['present'])
        for kind in KINDS[1:]:
            self.assertEqual(result[kind][0]['status'], 'missing')

    def test_lengths_units_and_tolerance(self):
        rows = [parent('a', stackup_table=[layer('1', 'mm', requirement='>=0.5 mm')]),
                parent('b', stackup_table=[layer('1000', 'um', requirement='>=500 um')])]
        result = build_comparison(rows)['stackup_table']
        self.assertTrue(all(r['status'] == 'same' for r in result))
        self.assertEqual(next(r for r in result if r['field'] == 'measured')['values']['a']['raw'], '1')
        rows[1]['stackup_table'][0]['measured'] = 1000.0000005
        self.assertEqual(next(r for r in build_comparison(rows)['stackup_table'] if r['field'] == 'measured')['status'], 'same')
        rows[1]['stackup_table'][0]['measured'] = 1000.01
        self.assertEqual(next(r for r in build_comparison(rows)['stackup_table'] if r['field'] == 'measured')['status'], 'different')

    def test_effective_image_geometry_notes_and_no_mutation(self):
        image = dict(group='A', layer='L1', category='metal', unit='um', geometry_um=20,
                     values={'measured': {'value': 21}}, status='manual', remark='locked', batch_id='batch1')
        a = parent('a', image_stack_tables=[dict(rows=[image])])
        b = deepcopy(a)
        b['row_id'] = 'b'
        b['image_stack_tables'][0]['rows'][0].update(geometry_um=23, remark='changed')
        b['image_stack_tables'][0]['rows'][0]['values']['measured']['value'] = 25
        rows = [a, b]
        before = deepcopy(rows)
        records = build_comparison(rows)['image_stack_tables']
        for field in ('geometry_um', 'remark', 'value'):
            self.assertEqual(next(r for r in records if r['field'] == field)['status'], 'different')
        self.assertEqual(rows, before)
        records[0]['values']['a']['source']['batch_id'] = 'other'
        self.assertEqual(rows, before)

    def test_semantic_alignment_reordered_layers_and_hole_columns(self):
        a = parent('a', stackup_table=[layer(1), dict(layer(2), row_label='L2')],
                   hole_copper_tables=[dict(columns=[dict(key='c1', label='Hole A')], rows=[dict(point='P1', unit='um', values={'c1': {'value': 10, 'requirement': '>=5'}})])])
        b = deepcopy(a)
        b['row_id'] = 'b'
        b['stackup_table'].reverse()
        table = b['hole_copper_tables'][0]
        table['columns'][0]['key'] = 'c9'
        table['rows'][0]['values']['c9'] = table['rows'][0]['values'].pop('c1')
        result = build_comparison([a, b])
        self.assertTrue(all(r['status'] == 'same' for k in ('stackup_table', 'hole_copper_tables') for r in result[k]))

    def test_legacy_virtual_sources_and_shared_only(self):
        row = parent('real', source_ids=['s1', 's2'], source_files=[r'E:\reports\first.xlsx', r'E:\reports\second.xlsx'],
                     stackup_table=[layer(10, source_id='s1'), layer(20, source_id='s2'), layer(30)],
                     hole_copper_tables=[dict(source_id='s1', rows=[dict(point='A', values={'c1': {'value': 5}})])],
                     image_stack_tables=[dict(rows=[dict(group='A', layer='L1', category='metal', geometry_um=40)])])
        before = deepcopy(row)
        columns = expand_sources([row])
        self.assertEqual([c['row_id'] for c in columns], ['real@s1', 'real@s2', 'real@shared'])
        self.assertTrue(all(c['_parent_id'] == 'real' for c in columns))
        self.assertIn('first.xlsx', columns[0]['_label'])
        self.assertEqual([len(c['image_stack_tables']) for c in columns], [0, 0, 1])
        self.assertEqual([c['stackup_table'][0]['measured'] for c in columns], [10, 20, 30])
        build_comparison(columns)
        self.assertEqual(row, before)
        self.assertEqual(len(expand_sources([row], False)), 1)

    def test_repeated_layers_and_image_occurrences_retained(self):
        a = parent('a', stackup_table=[layer(1), layer(2)])
        b = parent('b', stackup_table=[layer(1), layer(3)])
        measured = [r for r in build_comparison([a,b])['stackup_table'] if r['field'] == 'measured']
        self.assertEqual([r['status'] for r in measured], ['same', 'different'])

    def test_reject_mixed_sn_and_duplicate_columns(self):
        with self.assertRaises(ValueError):
            build_comparison([parent('a'), dict(parent('b'), sn_code='other')])
        with self.assertRaises(ValueError):
            build_comparison([parent('a'), parent('a')])
        with self.assertRaises(ValueError):
            build_comparison([parent('a')])

    def test_dense_contours_not_visited(self):
        class Dense:
            def __deepcopy__(self, memo):
                raise AssertionError('dense contours must not be copied')
        rows = [parent('a', image_stack_tables=[dict(result=Dense(), rows=[dict(group='A', layer='L1', category='metal', geometry_um=1, contours=Dense())])]),
                parent('b', image_stack_tables=[dict(rows=[dict(group='A', layer='L1', category='metal', geometry_um=1)])])]
        self.assertTrue(all(r['status'] == 'same' for r in build_comparison(rows)['image_stack_tables']))


if __name__ == '__main__':
    unittest.main()
