"""Stable image/table links and bounded, independently scrollable desktop views."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from PIL import Image
import pcb_report_app as gui
from library_store import LibraryStore
from slice_library import import_images,get_table
from slice_ui import SliceReview
from test_library_store import workbook
from test_slice_images import fixture,CODE
from ui_design_system import wheel_units,flow_layout
from tkinter import ttk


class ImageNavigationTests(unittest.TestCase):
    def test_missing_image_measurement_is_red_but_locked_fill_has_priority(self):
        key=self.image_key;index=self.image_idx;cell=self.app._cell_key(index,key)
        self.app._child(index,key)['measurement_missing']=True
        for mode in ('light','dark'):
            self.app.theme_manager.set_preferences(theme=mode);self.app.update()
            self.assertEqual(self.app._cell_fill(key,cell,index),gui.ANOMALY_BG)
            self.app.overrides['cells'][cell]={'value':'','locked':True}
            self.assertEqual(self.app._cell_fill(key,cell,index),gui.LOCK_BG)
            self.app.overrides['cells'].pop(cell)

    def setUp(self):
        scratch=Path(r'E:\AI_TempFile\pcb_navigation_tests');scratch.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=scratch);self.root=Path(self.temp.name)
        store=LibraryStore(self.root/'app',register=False)
        source=self.root/'report.xlsx';workbook(source);store.import_reports([source])
        paths=[]
        for n in (1,2):
            path=self.root/f'{CODE}-LS-L10-A{n}.jpg';Image.new('RGB',(200,200),(n*50,0,0)).save(path);paths.append(path)
        def process(files,guides=None):
            data=fixture(files[0]);second=fixture(files[1]);data['images']+=second['images'];return data
        with patch('slice_library.process_group',side_effect=process):summary=import_images(store,paths)
        self.rid=summary['groups'][0]['report_id'];self.gid=summary['groups'][0]['id'];store.close()
        with patch.object(gui,'dataset_path',return_value=self.root/'app'/gui.DATASET_NAME):self.app=gui.PcbReportApp()
        self.app._switch_view('image_stack');self.app.update()
        self.image_key=next(k for k,l,w in self.app._all_columns if k.startswith('image_stack@') and k.endswith('.measured'))
        self.image_idx=next(i for i in range(len(self.app.visual_rows)) if self.app._child(i,self.image_key))
    def tearDown(self):
        self.app.destroy();self.temp.cleanup()
    def test_link_navigation_preserves_edit_selection(self):
        table=get_table(self.app.store,self.rid,self.gid)
        self.app.selection={self.app._cell_key(self.image_idx,self.image_key)};old=set(self.app.selection)
        review=SliceReview(self.app,self.rid,'image_stack',table);self.app.update()
        self.assertEqual(str(review.previous_button.cget('state')),'disabled')
        review.navigate(1);self.app.update()
        self.assertEqual(self.app.image_link['image_id'],table['result']['images'][1]['image_id'])
        self.assertEqual(self.app.selection,old)
        self.assertEqual(str(review.next_button.cget('state')),'disabled')
        review.navigate(1);self.assertEqual(review.choice.current(),1)
        self.assertTrue(self.app.canvas.find_withtag('image_link'));review.close()

    def test_review_edit_lock_avoids_global_reload_and_image_decode(self):
        review=SliceReview(self.app,self.rid,'image_stack',self.app._image_table(self.rid,self.gid));self.app.update()
        try:
            with patch.object(self.app,'_reload_data',side_effect=AssertionError('must update locally')),patch.object(review.image_cache,'source',side_effect=AssertionError('must reuse image')),patch('slice_ui.simpledialog.askfloat',return_value=25.):
                review.force_value();review.force_value(unlock=True)
            row=review.row_for_item();key=f"{self.rid}|image_stack|{row['item_id']}|image_stack.measured"
            self.assertEqual(self.app.overrides['cells'][key]['value'],'25')
            self.assertFalse(self.app.overrides['cells'][key]['locked'])
        finally:review.close()

    def test_review_unlock_then_reprocess_displays_new_automatic_value(self):
        from slice_library import reprocess
        review=SliceReview(self.app,self.rid,'image_stack',self.app._image_table(self.rid,self.gid));self.app.update()
        with patch('slice_ui.simpledialog.askfloat',return_value=60.):review.force_value()
        item_id=review.row_for_item()['item_id'];review.force_value(unlock=True);review.close()
        def fresh(paths,*args):
            data=fixture(paths[0]);data['images']+=fixture(paths[1])['images'];return data
        with patch('slice_library.process_group',side_effect=fresh):reprocess(self.app.store,self.rid,self.gid,{})
        with patch.object(gui,'dataset_path',return_value=self.root/'app'/gui.DATASET_NAME):self.app._reload_data()
        row=next(r for r in self.app._image_table(self.rid,self.gid)['rows'] if r['item_id']==item_id)
        self.assertEqual(row['values']['measured']['value'],10.)
        self.assertNotIn(f'{self.rid}|image_stack|{item_id}|image_stack.measured',self.app.overrides['cells'])

    def test_multisource_rows_link_by_observations(self):
        table=get_table(self.app.store,self.rid,self.gid);first,second=table['rows']
        first['observations']+=second['observations'];table['rows']=[first]
        self.app._link_image(self.rid,'image_stack',table,table['result']['images'][1]['image_id'])
        self.assertIn(first['item_id'],self.app.image_link['rows'])

    def test_preview_reuses_loaded_group_without_database_reparse(self):
        self.app.selection={self.app._cell_key(self.image_idx,self.image_key)}
        with patch('slice_ui.get_table',side_effect=AssertionError('preview must not reparse report JSON')):
            self.app._toggle_preview();self.app.update()
            self.app.image_preview_controls['show'](1)
            self.app._update_preview(force=True);self.app.update()

    def test_background_snapshot_is_consumed_without_second_library_read(self):
        from managed_library_ui import display_snapshot
        data=display_snapshot(self.app.store)
        self.app._prepared_library_dataset=data
        try:
            with patch.object(self.app.store,'dataset',side_effect=AssertionError('snapshot already loaded')),patch.object(self.app.store,'source_fields',side_effect=AssertionError('paths already hydrated')):
                self.app._reload_data()
            self.assertIs(self.app.rows,data['rows'])
            parent=next(row for row in self.app.rows if row['row_id']==self.rid)
            self.assertTrue(parent['image_stack_tables'][0]['rows'][0]['source_file'])
        finally:del self.app._prepared_library_dataset

    def test_link_outline_does_not_repaint_the_whole_grid(self):
        table=self.app._image_table(self.rid,self.gid)
        self.app.canvas.yview_moveto(self.app._row_top(self.image_idx)/max(1,self.app._row_top(len(self.app.visual_rows))))
        with patch.object(self.app,'_draw',side_effect=AssertionError('outline only')):
            self.app._link_image(self.rid,'image_stack',table,table['result']['images'][0]['image_id'],scroll=False)
        self.assertTrue(self.app.canvas.find_withtag('image_link'))
    def test_hidden_link_does_not_clear_filters(self):
        table=get_table(self.app.store,self.rid,self.gid)
        self.app.filters={'sn_code':{'not-a-real-SN'}};self.app._apply_filters()
        hidden=self.app._link_image(self.rid,'image_stack',table,table['result']['images'][0]['image_id'])
        self.assertGreater(hidden,0);self.assertIn('sn_code',self.app.filters)
        self.app._show_linked_image_all();self.assertFalse(self.app.filters)
        self.assertTrue(self.app._linked_visual_indices())
    def test_preview_buttons_and_narrow_review_zoom(self):
        self.app.selection={self.app._cell_key(self.image_idx,self.image_key)}
        self.app._toggle_preview();self.app.update()
        controls=self.app.image_preview_controls;controls['show'](1);self.app.update()
        self.assertEqual(controls['choice'].current(),1)
        table=get_table(self.app.store,self.rid,self.gid);review=SliceReview(self.app,self.rid,'image_stack',table)
        review.win.geometry('640x500');self.app.update();review.fit();old=review.zoom
        review.wheel(SimpleNamespace(state=4,delta=1,x=20,y=20));self.assertGreater(review.zoom,old)
        review.zoom=.05;review.wheel(SimpleNamespace(state=4,delta=-1,x=20,y=20));self.assertLess(review.zoom,.05)
        old=self.app.zoom;self.app._on_mousewheel(SimpleNamespace(state=4,delta=1,x=20,y=20))
        self.assertGreater(self.app.zoom,old)
        self.assertTrue(review.details_scroll.ybar.winfo_ismapped());review.close()
    def test_small_wheel_and_sn_visible(self):
        self.assertEqual(wheel_units(SimpleNamespace(delta=1)),1)
        self.assertEqual(wheel_units(SimpleNamespace(delta=-1)),-1)
        self.assertIn('sn_code',dict((k,l) for k,l,w in self.app._all_columns))
        self.assertEqual(self.app.rows[0]['sn_code'],'GC202401-100')
        self.app._toggle_main_filters();self.app.update()
        self.assertTrue(self.app.main_filter_panel.winfo_ismapped())
        self.assertIn('sn_code',self.app.main_filter_widgets)

    def test_wrapped_controls_do_not_share_column_widths(self):
        frame=ttk.Frame(self.app,width=500,height=100)
        frame.place(x=0,y=0,width=500,height=100)
        widgets=[ttk.Frame(frame,width=w,height=28) for w in (300,170,100,350)]
        self.app.update_idletasks();flow_layout(frame,widgets);self.app.update_idletasks()
        for widget in widgets:
            self.assertLessEqual(widget.winfo_x()+widget.winfo_width(),500)
        for i,one in enumerate(widgets):
            for two in widgets[i+1:]:
                if one.winfo_y()==two.winfo_y():
                    self.assertTrue(one.winfo_x()+one.winfo_width()<=two.winfo_x() or two.winfo_x()+two.winfo_width()<=one.winfo_x())
        frame.destroy()

    def test_fit_waits_for_initial_geometry(self):
        review=SliceReview(self.app,self.rid,'image_stack',get_table(self.app.store,self.rid,self.gid))
        review.fit()
        self.assertGreater(review.zoom,.1)
        review.close()

    def test_review_default_has_visible_image_and_restores_collapsed_split(self):
        table=get_table(self.app.store,self.rid,self.gid)
        review=SliceReview(self.app,self.rid,'image_stack',table);self.app.update()
        self.assertGreater(review.canvas.winfo_width(),150)
        self.assertTrue(review.canvas.find_all())
        review.navigate(1);self.app.update()
        selection=review.tree.selection();guides=copy.deepcopy(review.guides)
        review.resize(3);review.canvas.xview_moveto(.7)
        review.panes.sashpos(0,0);review.toggle_tools();self.app.update()
        review.reset_button.invoke();self.app.update()
        self.assertGreater(review.canvas.winfo_width(),150)
        self.assertAlmostEqual(review.panes.sashpos(0)/review.panes.winfo_width(),.57,delta=.02)
        self.assertEqual(review.choice.current(),1)
        self.assertEqual(review.tree.selection(),selection)
        self.assertEqual(review.guides,guides)
        self.assertFalse(review.tools_visible)
        self.assertEqual(review.mode.get(),'inspect')
        self.assertAlmostEqual(review.canvas.xview()[0],0,delta=.01)
        review.close()

    def test_invalid_layout_preferences_and_narrow_window(self):
        for value in (None,'broken',float('nan'),float('inf'),0,1):
            view=self.app.store.get_state('view',{})
            self.app.store.set_state('view',{**view,'image_review':{'split_fraction':value,'future_setting':42}})
            review=SliceReview(self.app,self.rid,'image_stack',get_table(self.app.store,self.rid,self.gid))
            review.win.geometry('640x500');self.app.update()
            self.assertGreater(review.canvas.winfo_width(),100)
            review.panes.sashpos(0,0);review._remember_split();self.app.update()
            self.assertGreater(review.canvas.winfo_width(),100)
            review.close();self.app.update()
            self.assertEqual(self.app.store.get_state('view',{})['image_review']['future_setting'],42)

    def test_close_cancels_pending_layout_and_fit(self):
        review=SliceReview(self.app,self.rid,'image_stack',get_table(self.app.store,self.rid,self.gid))
        review.reset_layout();review._schedule_fit();review.close();review.close();self.app.update()
        self.assertIsNone(review._layout_job);self.assertIsNone(review._fit_job);self.assertIsNone(review._load_job)

    def test_contact_sheet_links_and_preserves_manual_guides(self):
        review=SliceReview(self.app,self.rid,'image_stack',get_table(self.app.store,self.rid,self.gid));self.app.update()
        overview=review.open_overview();self.app.update()
        self.assertTrue(overview.tiles);self.assertTrue(overview.photos)
        row=next(iter(overview.rows));overview.tree.selection_set(row);overview.select_row();self.app.update()
        self.assertTrue(self.app.image_link['rows']);overview.open_selected();self.app.update()
        self.assertEqual(overview.selected,row)
        overview.close();review.close()

    def test_mask_settings_entry_and_merged_persistence(self):
        self.app._open_color_settings();self.app.update()
        for w in list(self.app.winfo_children()):
            if str(w.winfo_class())=='Toplevel':w.destroy()
        state=self.app.store.get_state('view',{});self.app.store.set_state('view',{**state,'future_material_setting':99})
        win=self.app._open_mask_rule();self.app.update()
        win.mask_rule_fields['maximum_um'].set('60')
        with patch.object(gui,'dataset_path',return_value=self.root/'app'/gui.DATASET_NAME):win.save_mask_rule()
        self.assertEqual(self.app._mask_rule()['maximum_um'],60)
        self.assertEqual(self.app.store.get_state('view',{})['future_material_setting'],99)

    def test_replacement_red_and_locked_override_in_main_table(self):
        import json
        raw=json.loads(self.app.store.conn.execute('select data from reports where id=?',(self.rid,)).fetchone()[0])
        item=raw['image_stack_tables'][0]['rows'][0]
        item.update(category='solder_mask',surface='Top',layer_number=1,layer='SolderMask-Top',raw_measured_um=80,geometry_um=80)
        self.app.store.conn.execute('update reports set data=? where id=?',(json.dumps(raw),self.rid));self.app.store.conn.commit()
        with patch.object(gui,'dataset_path',return_value=self.root/'app'/gui.DATASET_NAME):self.app._reload_data()
        index=next(i for i,v in enumerate(self.app.visual_rows) if any((value or {}).get('item_id')==item['item_id'] for value in v['children'].values()))
        key=self.image_key;cell=self.app._cell_key(index,key)
        self.assertEqual(self.app._cell_value(index,key),'25')
        self.assertEqual(self.app._cell_foreground(index,key,self.app._cell_fill(key,cell,index)),gui.DANGER)
        self.app.overrides['cells'][cell]={'value':'42','locked':True,'source_unit':'um'};self.app._save_overrides()
        with patch.object(gui,'dataset_path',return_value=self.root/'app'/gui.DATASET_NAME):self.app._reload_data()
        self.assertEqual(self.app._cell_value(index,key),'42')
        self.assertFalse(self.app._child(index,key).get('replacement_applied'))

    def test_reload_does_not_decode_the_entire_dataset_twice_for_paths(self):
        original=self.app.store.dataset
        with patch.object(self.app.store,'dataset',wraps=original) as calls:
            with patch.object(gui,'dataset_path',return_value=self.root/'app'/gui.DATASET_NAME):self.app._reload_data()
            self.assertEqual(calls.call_count,1)
        metadata=self.app.store.source_fields(self.rid)
        row=next(r for r in self.app.rows if r['row_id']==self.rid)
        for key,value in metadata.items():self.assertEqual(row[key],value)

    def test_existing_manual_position_names_are_not_rewritten(self):
        import json
        record=json.loads(self.app.store.conn.execute('select data from reports where id=?',(self.rid,)).fetchone()[0])
        item=record['image_stack_tables'][0]['rows'][0];item.update(manual=True,layer='User-position-A')
        self.app.store.conn.execute('update reports set data=? where id=?',(json.dumps(record),self.rid));self.app.store.conn.commit()
        with patch.object(gui,'dataset_path',return_value=self.root/'app'/gui.DATASET_NAME):self.app._reload_data()
        row=next(r for r in self.app.rows if r['row_id']==self.rid)
        self.assertEqual(row['image_stack_tables'][0]['rows'][0]['layer'],'User-position-A')

    def test_open_save_mask_rule_in_mil_does_not_round_reference_limit(self):
        self.app._set_length_unit('mil')
        win=self.app._open_mask_rule();self.app.update()
        with patch.object(gui,'dataset_path',return_value=self.root/'app'/gui.DATASET_NAME):win.save_mask_rule()
        self.assertEqual(self.app._mask_rule()['maximum_um'],50.)
        state=self.app.store.get_state('view',{});self.app.store.set_state('view',{**state,'image_mask_rule':{'maximum_um':80}})
        win=self.app._open_mask_rule();win.restore_mask_reference()
        with patch.object(gui,'dataset_path',return_value=self.root/'app'/gui.DATASET_NAME):win.save_mask_rule()
        self.assertEqual(self.app._mask_rule()['maximum_um'],50.)


if __name__=='__main__':unittest.main()
