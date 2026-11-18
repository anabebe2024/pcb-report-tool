import copy,unittest
from types import SimpleNamespace
from unittest.mock import patch
import test_image_navigation as fixtures
from library_store import LibraryStore


class GridTests(unittest.TestCase):
    def test_whole_columns_ctrl_and_shift_hide_exact_columns(self):
        keys=[c[0] for c in self.app._visible_columns()]
        self.app._select_axis('column',keys[0],SimpleNamespace(state=0))
        self.app._select_axis('column',keys[2],SimpleNamespace(state=4))
        self.assertEqual({cell.split('|')[-1] for cell in self.app.selection},{keys[0],keys[2]})
        self.app._hide_selected_columns();self.assertEqual(self.app.hidden_columns,{keys[0],keys[2]})
        self.app._restore_hidden_columns()
        self.app._select_axis('column',keys[0],SimpleNamespace(state=0))
        self.app._select_axis('column',keys[2],SimpleNamespace(state=1))
        self.assertEqual(self.app.axis_items,set(keys[:3]))

    def test_whole_rows_hide_restore_and_persist_without_deletion(self):
        count=len(self.app.visual_rows);before=copy.deepcopy(self.app.rows)
        first=tuple(self.app._row_tokens(0));second=tuple(self.app._row_tokens(1))
        self.app._select_axis('row',first,SimpleNamespace(state=0))
        self.app._select_axis('row',second,SimpleNamespace(state=4))
        self.app._hide_selected_columns();self.assertEqual(len(self.app.visual_rows),count-2)
        self.assertEqual(self.app.rows,before)
        self.app._reload_data();self.assertEqual(len(self.app.visual_rows),count-2)
        self.app._restore_hidden_columns();self.assertEqual(len(self.app.visual_rows),count)

    def test_cell_click_clears_whole_column_target(self):
        keys=[c[0] for c in self.app._visible_columns()]
        self.app._select_axis('column',keys[0],SimpleNamespace(state=0))
        pos=self.app._column_positions()[1]
        self.app._cell_click(SimpleNamespace(x=pos[2]+10,y=10,state=0))
        self.app._hide_selected_columns();self.assertEqual(self.app.hidden_columns,{keys[1]})

    def setUp(self):fixtures.ImageNavigationTests.setUp(self)
    def tearDown(self):fixtures.ImageNavigationTests.tearDown(self)
    def blank(self,kind='mask'):
        self.app._switch_view('all');self.app.rows[0][{'mask':'solder_mask_tables','image_via':'image_via_tables'}[kind]]=[]
        self.app._apply_filters();self.app.update();return 0,kind+'.measured'

    def test_blank_cancel_and_commit_create_exactly_one_manual_row(self):
        idx,key=self.blank();before=copy.deepcopy(self.app.overrides['manual_rows'])
        self.app._start_edit(idx,key);self.app.edit_widget.event_generate('<Escape>');self.app.update()
        self.assertEqual(self.app.overrides['manual_rows'],before)
        self.app._set_length_unit('mil');self.app._start_edit(idx,key)
        self.app.edit_widget.insert(0,'2');self.app.update();self.app.edit_widget.focus_force();self.app.edit_widget.event_generate('<Return>');self.app.update()
        entries=self.app.overrides['manual_rows'][self.rid+'|mask'];self.assertEqual(len(entries),1)
        row=self.app._items(self.app.rows[0],'mask')[0]
        self.assertAlmostEqual(float(row['values']['measured']['value']),50.8)
        self.assertFalse(any('|blank' in k for k in self.app.overrides['cells']))
        self.app._reload_data();self.assertEqual(sum(bool(i.get('manual')) for i in self.app._items(self.app.rows[0],'mask')),1)

    def test_empty_image_region_can_be_manually_entered_and_restored(self):
        idx,key=self.blank('image_via');self.app._set_cell_value(idx,key,'125');self.app._save_overrides();self.app._reload_data()
        item=self.app._items(self.app.rows[0],'image_via')[0]
        self.assertTrue(item['manual']);self.assertEqual(float(item['values']['measured']['value']),125)
        with patch('grid_editing.messagebox.showinfo'):
            self.app._toggle_preview();self.app.selection={self.app._cell_key(0,key)};self.app._update_preview(force=True)

    def test_column_and_row_drag_use_same_hit_coordinates_and_persist(self):
        key,_,x,w=self.app._column_positions()[0]
        self.app._grid_header_press(SimpleNamespace(x=x+w));self.app._grid_motion(SimpleNamespace(x=x+w+80));self.app._grid_release(SimpleNamespace(x=x+w+80))
        self.assertEqual(self.app._column_positions()[0][3],w+80)
        height=self.app._row_top(1)
        self.app._cell_click(SimpleNamespace(x=4,y=height));self.app._grid_motion(SimpleNamespace(y=height+40));self.app._grid_release(SimpleNamespace(y=height+40))
        self.assertEqual(self.app._row_top(1),height+40)
        self.assertEqual(self.app._row_at(height+20),0)
        hit=self.app._hit_cell(SimpleNamespace(x=self.app._column_positions()[-1][2]+3,y=height+20))
        self.assertEqual(hit[0],0)
        self.app._save_grid();self.app._reload_data();self.assertEqual(self.app._row_top(1),height+40)
        self.app._set_zoom(.6);self.assertEqual(self.app._row_top(1),int((height+40)*.6))

    def test_locked_editor_and_source_alias_preserve_source_locator(self):
        cell=self.app._cell_key(self.image_idx,self.image_key);self.app.selection={cell};self.app._lock_selected_cells()
        with patch('grid_editing.messagebox.showinfo'):self.app._start_edit(self.image_idx,self.image_key)
        self.assertIsNone(self.app.edit_widget)
        self.app._switch_view('all');self.app.selection={self.app._cell_key(0,'source_pdf')};original=self.app._selected_source()
        self.app._set_cell_value(0,'source_pdf','来源说明');self.app._save_overrides();self.app._reload_data()
        self.app.selection={self.app._cell_key(0,'source_pdf')}
        self.assertEqual(self.app._cell_value(0,'source_pdf'),'来源说明');self.assertEqual(self.app._selected_source(),original)

    def test_sizes_survive_light_backup(self):
        self.app._grid_state()['columns']['image_stack.measured']=222;self.app._save_grid()
        path=self.root/'layout.zip';self.app.store.export_bundle(path,'light')
        other=LibraryStore(self.root/'receiver',register=False)
        try:
            other.import_bundle(path)
            self.assertEqual(other.get_state('view')['grid_dimensions']['image_stack']['columns']['image_stack.measured'],222)
        finally:other.close()

    def test_locking_padding_creates_one_stable_empty_manual_record(self):
        idx,key=self.blank();self.app.selection={self.app._cell_key(idx,key),self.app._cell_key(idx,'mask.remark')}
        self.app._lock_selected_cells()
        self.assertEqual(len(self.app.overrides['manual_rows'][self.rid+'|mask']),1)
        self.assertTrue(all(not '|blank' in k and self.app._is_locked(k) for k in self.app.selection))

    def test_invalid_blank_numeric_or_unit_does_not_create_record(self):
        idx,key=self.blank();before=copy.deepcopy(self.app.overrides['manual_rows'])
        with patch('grid_editing.messagebox.showwarning'):
            self.app._set_cell_value(idx,key,'not a number');self.app._set_cell_value(idx,'mask.unit','unknown')
        self.assertEqual(self.app.overrides['manual_rows'],before)

    def test_layer_edit_updates_metadata_and_rejects_locked_related_fields(self):
        field=self.image_key.rsplit('.',1)[0]+'.layer'
        item=self.app._child(self.image_idx,field);iid=item['item_id']
        self.app._set_cell_value(self.image_idx,field,'Metal-2')
        self.assertEqual((item['layer'],item['layer_number'],item['category']),('Metal-2',2,'metal'))
        self.app.overrides['cells'][self.app._cell_key(self.image_idx,field.rsplit('.',1)[0]+'.category')]={'value':'metal','locked':True}
        with patch('grid_editing.messagebox.showwarning') as warning:
            self.app._set_cell_value(self.image_idx,field,'Dielectric-2')
        warning.assert_called_once();self.assertEqual(item['layer'],'Metal-2')

    def test_multiline_display_stays_inside_resized_row(self):
        font_height=self.app._clip_font.metrics('linespace') if hasattr(self.app,'_clip_font') else 20
        self.assertEqual(len(self.app._grid_cell_text('第一行\n第二行\n第三行',200,font_height+8).splitlines()),1)
        self.assertEqual(len(self.app._grid_cell_text('第一行\n第二行',200,150).splitlines()),2)
