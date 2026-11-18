"""Real controls and isolated SQLite persistence for pending candidate values."""
import copy,unittest
from pathlib import Path
from unittest.mock import patch
import test_image_navigation as fixtures
from slice_library import reprocess,get_table
from contour_metrology import analyze_pairs,attach_result
from image_statistics import image_samples
from library_store import LibraryStore


class CandidateConfirmationTests(unittest.TestCase):
    def setUp(self):
        fixtures.ImageNavigationTests.setUp(self)
        self.paths=patch.object(fixtures.gui,'dataset_path',return_value=self.root/'app'/fixtures.gui.DATASET_NAME)
        self.paths.start()
        table=get_table(self.app.store,self.rid,self.gid,False);result=copy.deepcopy(table['result'])
        result['expected_layers']=2
        result['layer_matching']={'version':2,'state':'passed','statistics_allowed':True,'message':''}
        for i,image in enumerate(result['images'],1):
            item=image['items'][0];item.update(layer_number=i,physical_layer_id='physical-'+str(i))
            attach_result(item,analyze_pairs(range(100),[50]*100,[80]*100,config={'min_points':200}),.5)
        with patch('slice_library.process_group',return_value=result):reprocess(self.app.store,self.rid,self.gid,{})
        self.app._reload_data();self.app.update()
        self.review=fixtures.SliceReview(self.app,self.rid,'image_stack',get_table(self.app.store,self.rid,self.gid,False))
        self.app.update();self.review.tree.selection_set('0');self.review.select_measurement()
        self.row=self.review.row_for_item();self.key=f'{self.rid}|image_stack|{self.row["item_id"]}|image_stack.measured'

    def tearDown(self):
        try:self.review.close();fixtures.ImageNavigationTests.tearDown(self)
        finally:self.paths.stop()

    def samples(self,basis='primary'):
        return image_samples(self.app.rows,dict(kind='image_stack',group_ids=[(self.rid,self.gid)],basis=basis),self.app.overrides)

    def test_candidate_number_display_and_explicit_confirmation(self):
        self.assertEqual(self.review.tree.item('0','values')[2],'15（仅候选）')
        self.app._switch_view('image_stack')
        headers,rows=self.app._export_rows_for_table()
        self.assertTrue(any('15（仅候选）' in str(cell) for row in rows for cell in row))
        self.assertEqual(self.samples()[0],[])
        self.review.confirm_candidate_button.invoke();self.app.update()
        entry=self.app.store.get_state('overrides')['cells'][self.key]
        self.assertTrue(entry['locked']);self.assertEqual(entry['confirmation_type'],'candidate_accept')
        self.assertEqual(float(entry['value']),15);self.assertTrue(entry['confirmed_at'])
        self.assertIn('用户确认',self.review.tree.item('0','values')[2]);self.assertIn('locked',self.review.tree.item('0','tags'))
        samples,_=self.samples();self.assertEqual(len(samples),1)
        self.assertEqual(samples[0]['value'],15);self.assertEqual(samples[0]['provenance'],'user_confirmed')
        self.assertEqual(self.samples('geometry')[0],[])
        headers,rows=self.app._export_rows_for_table()
        self.assertTrue(any('用户确认' in str(cell) for row in rows for cell in row))
        self.assertEqual(str(self.review.confirm_candidate_button.cget('state')),'disabled')
        saved=copy.deepcopy(entry);self.review.force_value(confirm=True)
        self.assertEqual(self.app.store.get_state('overrides')['cells'][self.key],saved)

    def test_manual_edit_uses_current_unit_and_cancel_changes_nothing(self):
        before=copy.deepcopy(self.app.overrides)
        with patch('slice_ui.simpledialog.askfloat',return_value=None):self.review.force_value()
        self.assertEqual(self.app.overrides,before)
        self.app._set_length_unit('mil')
        with patch('slice_ui.simpledialog.askfloat',return_value=2):self.review.force_value()
        entry=self.app.store.get_state('overrides')['cells'][self.key]
        self.assertAlmostEqual(float(entry['value']),50.8);self.assertTrue(entry['locked'])
        self.assertEqual(entry['confirmation_type'],'manual_edit')
        self.assertEqual(self.samples()[0][0]['value'],50.8)

    def test_main_grid_candidate_editor_prefills_number_and_locks_manual_input(self):
        idx,field=self.app._resolve_cell_key(self.key)
        self.app._start_edit(idx,field)
        self.assertEqual(self.app.edit_widget.get(),'15')
        self.app.edit_widget.delete(0,'end');self.app.edit_widget.insert(0,'12.25')
        self.app._set_cell_value(idx,field,self.app.edit_widget.get());self.app._finish_edit();self.app._save_overrides()
        entry=self.app.store.get_state('overrides')['cells'][self.key]
        self.assertEqual(float(entry['value']),12.25);self.assertTrue(entry['locked'])
        self.assertEqual(entry['confirmation_type'],'manual_edit')
        self.assertEqual(self.samples()[0][0]['value'],12.25)

    def test_generic_lock_does_not_save_display_badge_or_confirm_candidate(self):
        self.app.selection={self.key};self.app._lock_selected_cells()
        entry=self.app.store.get_state('overrides')['cells'][self.key]
        self.assertNotIn('仅候选',str(entry['value']));self.assertEqual(self.samples()[0],[])

    def test_opening_candidate_editor_and_leaving_unchanged_is_not_confirmation(self):
        idx,field=self.app._resolve_cell_key(self.key)
        before=copy.deepcopy(self.app.overrides)
        self.app._start_edit(idx,field);self.app.edit_widget.event_generate('<FocusOut>');self.app.update()
        self.assertEqual(self.app.overrides,before)
        self.assertEqual(self.samples()[0],[])

    def test_confirmation_survives_light_backup_and_reprocess_keeps_lock(self):
        self.review.force_value(confirm=True);before=copy.deepcopy(self.app.store.get_state('overrides')['cells'][self.key])
        self.review.close()
        result=copy.deepcopy(get_table(self.app.store,self.rid,self.gid,False)['result'])
        for im in result['images']:im['items'][0]['measured']=50
        with patch('slice_library.process_group',return_value=result):reprocess(self.app.store,self.rid,self.gid,{})
        self.assertEqual(self.app.store.get_state('overrides')['cells'][self.key],before)
        bundle=self.root/'candidate_light.zip';self.app.store.export_bundle(bundle,'light')
        other=LibraryStore(self.root/'receiver',register=False)
        try:
            other.import_bundle(bundle)
            entries=[e for e in other.get_state('overrides')['cells'].values() if e.get('confirmation_type')=='candidate_accept']
            self.assertEqual(len(entries),1);self.assertEqual(entries[0]['candidate_snapshot'],before['candidate_snapshot'])
        finally:other.close()

    def test_confirmed_metal_is_not_excluded_by_automatic_candidate_but_group_conflict_remains(self):
        self.review.force_value(confirm=True)
        row=next(r for r in self.app.rows if r['row_id']==self.rid)
        table=next(t for t in row['image_stack_tables'] if t['table_id']==self.gid)
        table['rows'][0]['acquisition_eligible']=False
        self.assertEqual(len(self.samples()[0]),1)
        table['result']['layer_matching'].update(state='conflict',statistics_allowed=False)
        self.assertEqual(self.samples()[0],[])


if __name__=='__main__':unittest.main()
