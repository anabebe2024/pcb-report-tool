import copy,unittest,zipfile
from types import SimpleNamespace
from stack_projection import aligned_rows,group_channels,layer_key
import test_image_navigation as fixtures


def first_image_cell(app,field='measured'):
    key=next(k for k,_,_ in app._all_columns if k.startswith('image_stack@') and k.endswith('.'+field))
    idx=next(i for i in range(len(app.visual_rows)) if app._child(i,key))
    return idx,key


class ProjectionTests(unittest.TestCase):
    def test_report_aliases_gaps_duplicates_and_placeholders(self):
        report=[{'item_id':'a','row_label':'top','layer_type':'metal'},{'item_id':'d','row_label':'A','layer_type':'dielectric'},
                {'item_id':'b','row_label':'L2','layer_type':'metal'},{'item_id':'c','row_label':'L2','layer_type':'metal'},
                {'item_id':'u','row_label':'unknown'},{'item_id':'z','row_label':'bom','layer_type':'metal'}]
        rows,conflict=aligned_rows({'layer_count_category':'四层板'},report,{})
        self.assertEqual(layer_key(report[0],4),'Metal-1')
        self.assertEqual(next(c['stack']['item_id'] for k,_,c in rows if k=='Dielectric-1'),'d')
        self.assertEqual(sum(k=='Metal-2' for k,_,c in rows),2)
        self.assertIsNone(next(c['stack'] for k,_,c in rows if k=='SolderMask-Top'))
        self.assertEqual(rows[-1][0],'未定位记录');self.assertFalse(conflict)

    def test_channels_shared_across_projects_but_not_batches(self):
        rows=[{'row_id':str(i),'image_stack_tables':[dict(table_id=f'{i}a',title='A',batch_id='1'),dict(table_id=f'{i}b',title='A',batch_id='2'),dict(table_id=f'{i}c',title='B',batch_id='1')]} for i in range(3)]
        channels,labels,bindings=group_channels(rows)
        self.assertEqual(channels,['A:1','A:2','B:1']);self.assertEqual(len(bindings),3)
        self.assertNotEqual(bindings['0']['A:1']['table_id'],bindings['1']['A:1']['table_id'])


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        fixtures.ImageNavigationTests.setUp(self)
        row=self.app.rows[0];table=row['image_stack_tables'][0]
        for item in table['rows']:item.update(layer='Metal-1',layer_number=1,category='metal')
        self.a=table;self.b=copy.deepcopy(table);self.b.update(table_id='B-group',title='B',batch_id='second')
        for i,item in enumerate(self.b['rows']):item['item_id']='B-'+str(i);item['values']['measured']['value']=123
        row['image_stack_tables'].append(self.b);self.app._build_columns();self.app._apply_filters();self.app.update()

    def tearDown(self):fixtures.ImageNavigationTests.tearDown(self)
    def column(self,group,field='measured'):return next(k for k,l,w in self.app._all_columns if k.startswith('image_stack@'+group+':') and k.endswith('.'+field))
    def location(self,key):return next(i for i in range(len(self.app.visual_rows)) if self.app._child(i,key))

    def test_binding_edit_lock_and_hide_do_not_cross_groups(self):
        a=self.column('A');b=self.column('B');i=self.location(a)
        before=self.app._cell_value(i,a);self.app._set_cell_value(i,b,'150')
        self.assertEqual(self.app._cell_value(i,a),before);self.assertEqual(float(self.app._cell_value(i,b)),150)
        cell=self.app._cell_key(i,b);self.assertEqual(cell.split('|')[-1],'image_stack.measured')
        self.assertEqual(self.app._resolve_cell_key(cell),(i,b));self.app.selection={cell};self.app._lock_selected_cells()
        self.assertTrue(self.app._is_locked(cell));self.assertFalse(self.app._is_locked(self.app._cell_key(i,a)))
        self.app._select_axis('column',b,SimpleNamespace(state=0));self.app._hide_selected_columns()
        keys={k for k,l,w in self.app._visible_columns()};self.assertIn(a,keys);self.assertNotIn(b,keys)

    def test_compact_all_groups_filters_and_restore(self):
        self.app.filters={self.column('A','method'):{self.app._get_value(self.a['rows'][0],'image_stack','image_stack.method')}}
        self.app.presentation['hidden']=['image_stack.method'];self.app.mode_var.set('compact');self.app._change_presentation()
        keys={k for k,l,w in self.app._visible_columns()}
        self.assertNotIn(self.column('A','method'),keys);self.assertNotIn(self.column('B','method'),keys)
        self.assertEqual(len(self.app._hidden_filters()),1)
        self.app._restore_hidden_columns();self.assertEqual(self.app.presentation['mode'],'compact')
        self.app._reset_view();self.assertEqual(self.app.presentation['mode'],'detailed');self.assertEqual(self.app.presentation['hidden'],['image_stack.method'])

    def test_report_mask_placeholder_only_becomes_data_after_edit(self):
        self.app._switch_view('all');i=next(i for i,v in enumerate(self.app.visual_rows) if v.get('layer_key')=='SolderMask-Top')
        before=len(self.app.rows[0]['stackup_table']);self.assertIsNone(self.app._child(i,'measured'))
        self.assertEqual(self.app._cell_value(i,'unit'),'');self.assertEqual(len(self.app.rows[0]['stackup_table']),before)
        self.app._set_cell_value(i,'measured','12');self.app._save_overrides()
        item=self.app._child(i,'measured');self.assertEqual(item['layer_type'],'solder_mask');self.assertTrue(item['manual'])
        self.assertEqual(item['row_label'],'SolderMask-Top');self.assertEqual(len(self.app.rows[0]['stackup_table']),before+1)
        self.assertEqual(item['ounce_category'],'');self.assertEqual(item['measured'],'12')

    def test_visible_exports_have_group_headers_and_merged_xlsx(self):
        headers,rows=self.app._export_rows_for_table();self.assertTrue(any('B组' in h for h in headers))
        target=self.root/'visible.xlsx';self.app._write_xlsx(target,headers,rows)
        with zipfile.ZipFile(target) as z:self.assertIn(b'mergeCells',z.read('xl/worksheets/sheet1.xml'))
        self.app._write_word_doc(self.root/'visible.doc',headers,rows)
        self.app._write_pdf_table(self.root/'visible.pdf',headers,rows)
        self.assertIn('栏目分组',(self.root/'visible.doc').read_text(encoding='utf-8'))

    def test_horizontal_groups_have_equal_layer_positions(self):
        a=self.column('A');b=self.column('B');self.assertEqual(self.location(a),self.location(b))
        before=copy.deepcopy(self.app.rows);self.app.mode_var.set('compact');self.app._change_presentation()
        self.assertEqual(self.app.rows,before)

    def test_full_export_restores_hidden_fields_without_changing_mode(self):
        self.app.presentation['hidden']=['image_stack.method'];self.app.mode_var.set('compact');self.app._change_presentation()
        compact,_=self.app._export_rows_for_table();self.app._export_full_columns=True
        try:complete,_=self.app._export_rows_for_table()
        finally:self.app._export_full_columns=False
        self.assertGreater(len(complete),len(compact));self.assertEqual(self.app.presentation['mode'],'compact')

    def test_template_and_channel_width_survive_reload_and_keep_unknown_settings(self):
        key=self.column('A');view=self.app.store.get_state('view',{});self.app.store.set_state('view',{**view,'other_extension':{'x':3}})
        self.app.presentation['hidden']=['image_stack.source'];self.app.mode_var.set('compact');self.app._change_presentation()
        self.app._grid_state()['columns'][key]=210;self.app._save_grid();self.app._reload_data()
        self.assertEqual(self.app.presentation['mode'],'compact');self.assertEqual(self.app._grid_state()['columns'][key],210)
        self.assertEqual(self.app.store.get_state('view')['other_extension'],{'x':3})

    def test_locking_report_mask_placeholder_does_not_create_measurement(self):
        self.app._switch_view('all');i=next(i for i,v in enumerate(self.app.visual_rows) if v.get('layer_key')=='SolderMask-Top')
        count=len(self.app.rows[0]['stackup_table']);self.app.selection={self.app._cell_key(i,'measured')};self.app._lock_selected_cells()
        self.assertEqual(len(self.app.rows[0]['stackup_table']),count);self.assertIsNone(self.app._child(i,'measured'))

    def test_filter_and_resize_target_only_one_display_group(self):
        a=self.column('A');b=self.column('B');self.app.filters={b:{'123'}};self.app._apply_filters()
        self.assertEqual(len(self.app.filtered_rows),1)
        self.app._grid_state()['columns'][a]=200;self.app._column_cache_key=None
        widths={k:w for k,l,x,w in self.app._column_positions()};self.assertEqual(widths[a],200);self.assertNotEqual(widths[b],200)

    def test_missing_group_blank_creates_in_selected_channel(self):
        self.app.rows[0]['image_stack_tables'].remove(self.b)
        # A second parent supplies the shared B channel, while the first has no B measurements.
        other=copy.deepcopy(self.app.rows[0]);other['row_id']='other';other['image_stack_tables']=[self.b]
        self.app.rows.append(other);self.app._build_columns();self.app._apply_filters()
        key=self.column('B');idx=next(i for i,v in enumerate(self.app.visual_rows) if v['row']['row_id']==self.rid and v.get('layer_key')=='Metal-1')
        self.assertIsNone(self.app._child(idx,key));self.app._set_cell_value(idx,key,'72')
        tables=self.app.rows[0]['image_stack_tables'];self.assertEqual(len(tables),2)
        self.assertEqual(tables[-1]['title'],'B');self.assertEqual(self.app._cell_value(idx,key),'72')
        self.assertEqual(self.a['rows'][0]['values']['measured']['value'],10.0)
        self.app._save_overrides();self.app._reload_data()
        key=self.column('B');idx=next(i for i,v in enumerate(self.app.visual_rows) if v['row']['row_id']==self.rid and v.get('layer_key')=='Metal-1')
        self.assertEqual(self.app._cell_value(idx,key),'72')

    def test_compact_keyboard_preview_cancel_keeps_saved_settings(self):
        before=copy.deepcopy(self.app.presentation);saved=self.app.store.get_state('view',{})
        win=self.app._open_compact_settings();self.app.update();tree=win.compact_tree
        tree.selection_set('image_stack.method');tree.focus('image_stack.method');tree.focus_force()
        self.app.update();tree.event_generate('<KeyPress-space>');self.app.update()
        def descendants(widget):
            for child in widget.winfo_children():yield child;yield from descendants(child)
        preview=next(w for w in descendants(win) if hasattr(w,'invoke') and w.cget('text')=='预览');preview.invoke();self.app.update()
        self.assertEqual(self.app.presentation['mode'],'compact');self.assertNotIn('image_stack.method',self.app.presentation['hidden'])
        win.event_generate('<Escape>');self.app.update()
        self.assertEqual(self.app.presentation,before);self.assertEqual(self.app.store.get_state('view',{}),saved)

    def test_repaint_reuses_projection_but_layer_edit_invalidates_it(self):
        from unittest.mock import patch
        self.app._draw();original=self.app._projection_rows
        with patch('comparison_ui.aligned_rows',side_effect=AssertionError('scroll must reuse projection')):
            self.app._draw();self.app._draw()
        self.assertIs(self.app._projection_rows,original)
        key=self.column('A','layer');idx=self.location(key)
        self.app._set_cell_value(idx,key,'Metal-2');self.app._draw()
        self.assertIsNot(self.app._projection_rows,original)

    def test_sparse_index_resolves_missing_group_cells_without_allocating_them(self):
        key=self.column('B');idx=next(i for i,v in enumerate(self.app.visual_rows) if v.get('layer_key')=='Dielectric-1')
        cell=self.app._cell_key(idx,key)
        self.assertNotIn(cell,self.app._display_cell_index)
        self.assertEqual(self.app._resolve_cell_key(cell),(idx,key))
        self.assertLess(len(self.app._display_cell_index),len(self.app.visual_rows)*len(self.app._all_columns))
