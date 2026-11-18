import copy,unittest
from review_candidates import CandidateDraft,commit,rebase
from test_layer_sequence import image,group,table


def fixture():
    data=group([image('A1',[(40,60),(100,120)]),image('A2',[(40,64)])],2)
    data['layer_matching']={'state':'passed','statistics_allowed':True,'message':'ok'}
    for im in data['images']:
        for n,it in enumerate(im['items'],1):it.update(layer_number=n,physical_layer_id='metal-'+str(n))
    return table(data)


class CandidateTests(unittest.TestCase):
    def test_order_uses_last_valid_candidate_not_the_last_empty_row(self):
        draft=CandidateDraft(fixture(),'r');ids=draft.ids();first,last=ids[0],ids[-1]
        self.assertEqual(next(r for r in draft.reduce() if r['layer']=='Metal-1')['values']['measured']['value'],12)
        draft.move(first,1);draft.move(first,1)
        self.assertEqual(next(r for r in draft.reduce() if r['layer']=='Metal-1')['values']['measured']['value'],10)
        draft.edit(last,'measured',22);draft.move(last,1)
        self.assertEqual(next(r for r in draft.reduce() if r['layer']=='Metal-1')['values']['measured']['value'],22)
        self.assertTrue(draft.state['records'][last]['locks']['measured'])

    def test_duplicates_and_layer_changes_do_not_rename_other_rows(self):
        draft=CandidateDraft(fixture(),'r');cid=draft.add('A1');other=draft.ids('A1')[1]
        draft.edit(cid,'layer','Metal-2');draft.edit(cid,'measured','1','mil')
        self.assertEqual(draft.row(other)['layer'],'Metal-2')
        self.assertEqual(next(r for r in draft.reduce() if r['layer']=='Metal-2')['values']['measured']['value'],25.4)
        before=draft.row(cid)['layer'];draft.move(cid,-1,'A1');self.assertEqual(draft.row(cid)['layer'],before)

    def test_group_manual_order_survives_photo_moves_and_discard(self):
        draft=CandidateDraft(fixture(),'r');ids=draft.ids();draft.move(ids[-1],-1)
        order=list(draft.ids());draft.move(ids[0],1,'A1');self.assertEqual(draft.ids(),order)
        self.assertTrue(draft.dirty);draft.discard();self.assertFalse(draft.dirty)

    def test_geometry_does_not_fall_back_to_another_candidate(self):
        from image_statistics import resolve_geometry_um,image_samples
        draft=CandidateDraft(fixture(),'r');last=draft.ids()[-1]
        draft.base[last]['geometry_um']=None
        row=next(r for r in draft.reduce() if r['layer']=='Metal-1')
        self.assertIsNone(resolve_geometry_um(row))
        draft.base[last]['geometry_um']=12;draft.edit(last,'measured',26)
        filters={'kind':'image_stack','group_ids':[('r',draft.table['table_id'])],'basis':'geometry'}
        def samples():
            saved={**draft.table,'rows':draft.reduce(),'review_editor':draft.state}
            return image_samples([{'row_id':'r','image_stack_tables':[saved]}],filters)[0]
        self.assertEqual(next(s for s in samples() if s['point']=='Metal-1')['provenance'],'automatic')
        draft.edit(last,'geometry_um',17)
        self.assertEqual(next(s for s in samples() if s['point']=='Metal-1')['provenance'],'manual')

    def test_all_empty_is_red_and_unconfirmed_recommendation_is_not_valid(self):
        t=fixture()
        for im in t['result']['images']:
            for it in im['items']:it.update(measured=None,geometry_um=None,method='candidate')
        draft=CandidateDraft(t,'r')
        self.assertTrue(all(r['measurement_missing'] for r in draft.reduce()))

    def test_unproven_legacy_override_becomes_visible_manual_candidate(self):
        t=fixture();row=t['rows'][0];row.pop('image_item_id',None)
        draft=CandidateDraft(t,'r',{f"r|image_stack|{row['item_id']}|image_stack.measured":{'value':77,'locked':True}})
        cid=next(cid for cid in draft.ids() if cid.startswith('override:'))
        self.assertFalse(draft.row(cid)['observations']);self.assertEqual(draft.row(cid)['values']['measured']['value'],77)

    def test_rebase_preserves_locks_manual_rows_and_group_order(self):
        t=fixture();draft=CandidateDraft(t,'r');cid=draft.ids()[0]
        draft.edit(cid,'measured',30);manual=draft.add();draft.edit(manual,'measured',55)
        draft.move(cid,1);draft.move(cid,1);draft.move(cid,1)
        saved={**t,'review_editor':copy.deepcopy(draft.state),'rows':draft.reduce()}
        fresh=fixture();fresh['result']['images'][0]['items'][0]['measured']=99
        result=rebase(saved,fresh,'r',{})
        new=CandidateDraft(result,'r')
        self.assertEqual(new.row(cid)['values']['measured']['value'],30)
        self.assertIn(manual,new.ids());self.assertEqual(new.ids()[-1],cid)

    def test_locking_an_unconfirmed_recommendation_does_not_accept_it(self):
        draft=CandidateDraft(fixture(),'r');cid=draft.ids()[0]
        draft.base[cid].update(decision={'status':'candidate','recommended_value':10,'unit':'um'})
        draft.lock(cid,True)
        chosen,_=draft.winners();self.assertNotEqual(chosen.get(('metal',1)),cid)

    def test_manual_candidates_do_not_duplicate_when_reopened(self):
        draft=CandidateDraft(fixture(),'r');cid=draft.add();draft.edit(cid,'measured',33)
        rows=draft.reduce();saved={**draft.table,'rows':rows,'review_editor':draft.state}
        new=CandidateDraft(saved,'r')
        self.assertEqual(new.ids(),draft.ids());self.assertEqual(new.row(cid)['values']['measured']['value'],33)

    def test_empty_value_is_editable_and_does_not_displace_another_valid_value(self):
        draft=CandidateDraft(fixture(),'r');cid=draft.ids()[-1]
        draft.edit(cid,'measured','');self.assertIsNone(draft.row(cid)['values']['measured']['value'])
        self.assertEqual(next(r for r in draft.reduce() if r['layer']=='Metal-1')['values']['measured']['value'],10)
        manual=draft.add();draft.base[manual]['values']={};draft.edit(manual,'measured',44)
        self.assertEqual(draft.row(manual)['values']['measured']['value'],44)

    def test_unlock_then_rebase_refreshes_automatic_value(self):
        draft=CandidateDraft(fixture(),'r');cid=draft.ids()[0];draft.edit(cid,'measured',33);draft.lock(cid,False)
        saved={**draft.table,'rows':draft.reduce(),'review_editor':draft.state}
        new=CandidateDraft(rebase(saved,fixture(),'r',{}),'r')
        self.assertEqual(new.row(cid)['values']['measured']['value'],10)
        blank=CandidateDraft(fixture(),'r');blank.base[cid]['values']['measured']['value']=None
        blank.lock(cid,True,['measured'])
        saved={**blank.table,'rows':blank.reduce(),'review_editor':blank.state}
        restored=CandidateDraft(rebase(saved,fixture(),'r',{}),'r')
        self.assertIsNone(restored.row(cid)['values']['measured']['value'])

    def test_unmatched_locked_candidate_keeps_its_value_and_source_evidence(self):
        draft=CandidateDraft(fixture(),'r');cid=draft.ids()[0];draft.edit(cid,'measured',33)
        saved={**draft.table,'rows':draft.reduce(),'review_editor':draft.state}
        fresh=fixture();fresh['result']['images'][0]['items']=[]
        restored=CandidateDraft(rebase(saved,fresh,'r',{}),'r');row=restored.row(cid)
        self.assertEqual(row['values']['measured']['value'],33)
        self.assertTrue(row['observations']);self.assertIn('未匹配',row['association_issue'])
        self.assertFalse(restored.valid(cid))

    def test_renaming_copper_marks_its_dielectric_relationship_without_remeasurement(self):
        draft=CandidateDraft(fixture(),'r');a,b=draft.ids()[:2];die=draft.add('A1')
        draft.edit(die,'layer','Dielectric-1');draft.edit(die,'measured',60)
        draft.state['records'][die]['neighbor_candidates']=[a,b]
        draft.edit(b,'layer','Metal-3')
        row=draft.row(die)
        self.assertIn('不连续',row['association_issue']);self.assertEqual(row['values']['measured']['value'],60)
        self.assertTrue(draft.reduce());self.assertTrue(draft.state['invalid_structure'])


class CommitTests(unittest.TestCase):
    def setUp(self):
        from test_image_navigation import ImageNavigationTests
        ImageNavigationTests.setUp(self)
    def tearDown(self):
        from test_image_navigation import ImageNavigationTests
        ImageNavigationTests.tearDown(self)
    def test_commit_backup_and_stale_draft_protection(self):
        from slice_library import get_table
        from library_store import LibraryStore
        t=get_table(self.app.store,self.rid,self.gid,False);draft=CandidateDraft(t,self.rid,self.app.overrides['cells'])
        stale=CandidateDraft(t,self.rid,self.app.overrides['cells']);cid=draft.add();draft.edit(cid,'measured',51)
        updated=commit(self.app.store,draft)
        self.assertEqual(next(r for r in updated['rows'] if r['layer']=='Metal-1')['values']['measured']['value'],51)
        self.assertIn('review_editor',get_table(self.app.store,self.rid,self.gid,False))
        with self.assertRaisesRegex(ValueError,'其他窗口'):commit(self.app.store,stale)
        path=self.root/'review.zip';self.app.store.export_bundle(path,'light')
        other=LibraryStore(self.root/'restored',register=False)
        try:
            other.import_bundle(path);raw=other.conn.execute("SELECT json_extract(data,'$.image_stack_tables[0].review_editor') FROM reports WHERE id=?",(self.rid,)).fetchone()
            self.assertIsNotNone(raw[0])
        finally:other.close()

    def test_main_grid_edit_and_lock_use_the_same_candidate(self):
        from slice_library import get_table
        draft=CandidateDraft(get_table(self.app.store,self.rid,self.gid,False),self.rid)
        self.app._save_candidate_table(draft)
        key=next(k for k,l,w in self.app._all_columns if k.startswith('image_stack@') and k.endswith('.measured'))
        idx=next(i for i in range(len(self.app.visual_rows)) if self.app._child(i,key))
        item=self.app._child(idx,key);cid=item['source_candidate_id']
        self.app._set_cell_value(idx,key,'2mil')
        self.assertEqual(self.app._child(idx,key)['values']['measured']['value'],50.8)
        key=self.app._cell_key(idx,key);self.assertTrue(self.app._is_locked(key))
        self.assertNotIn(key,self.app.overrides['cells'])
        self.app.selection={key};self.app._unlock_selected_cells();self.assertFalse(self.app._is_locked(key))
        saved=CandidateDraft(get_table(self.app.store,self.rid,self.gid,False),self.rid)
        self.assertEqual(saved.row(cid)['values']['measured']['value'],50.8)

    def test_transaction_failure_rolls_back_candidate_data(self):
        from unittest.mock import patch
        from slice_library import get_table
        before=get_table(self.app.store,self.rid,self.gid,False);draft=CandidateDraft(before,self.rid)
        cid=draft.add();draft.edit(cid,'measured',34)
        with patch.object(self.app.store,'write_image_md',side_effect=OSError('disk error')):
            with self.assertRaises(OSError):commit(self.app.store,draft)
        self.assertNotIn('review_editor',get_table(self.app.store,self.rid,self.gid,False))
        self.assertTrue(draft.dirty)

    def test_reprocess_uses_saved_candidates_and_clears_unlocked_edits(self):
        from unittest.mock import patch
        from slice_library import get_table,reprocess
        from test_slice_images import fixture as image_fixture
        draft=CandidateDraft(get_table(self.app.store,self.rid,self.gid,False),self.rid)
        cid=draft.ids()[0];draft.edit(cid,'measured',44);commit(self.app.store,draft)
        def fresh(paths,*args):
            data=image_fixture(paths[0]);data['images']+=image_fixture(paths[1])['images'];return data
        with patch('slice_library.process_group',side_effect=fresh):updated=reprocess(self.app.store,self.rid,self.gid,{})
        saved=CandidateDraft(updated,self.rid);self.assertEqual(saved.row(cid)['values']['measured']['value'],44)
        saved.lock(cid,False);commit(self.app.store,saved)
        with patch('slice_library.process_group',side_effect=fresh):updated=reprocess(self.app.store,self.rid,self.gid,{})
        self.assertEqual(CandidateDraft(updated,self.rid).row(cid)['values']['measured']['value'],10)
        self.assertEqual(len(get_table(self.app.store,self.rid,self.gid)['edit_history']),2)

    def test_external_main_edit_conflicts_instead_of_overwriting_draft(self):
        from slice_library import get_table
        t=get_table(self.app.store,self.rid,self.gid,False);draft=CandidateDraft(t,self.rid)
        overrides=self.app.store.get_state('overrides',{});key=f"{self.rid}|image_stack|{t['rows'][0]['item_id']}|image_stack.measured"
        overrides.setdefault('cells',{})[key]={'value':123,'locked':True};self.app.store.set_state('overrides',overrides)
        with self.assertRaisesRegex(ValueError,'主表'):commit(self.app.store,draft)

    def test_edit_history_is_preserved_without_erasing_immutable_observations(self):
        from slice_library import get_table
        table=get_table(self.app.store,self.rid,self.gid,False);raw=copy.deepcopy(table['result'])
        draft=CandidateDraft(table,self.rid);cid=draft.ids()[0]
        for n in range(12):
            draft.lock(cid,False);draft.edit(cid,'measured',30+n);commit(self.app.store,draft)
        saved=get_table(self.app.store,self.rid,self.gid)
        self.assertEqual(len(saved['edit_history']),12);self.assertEqual(saved['result'],raw)

    def test_shared_panels_draft_apply_and_reprocess_cancel(self):
        from unittest.mock import patch
        from slice_ui import SliceReview
        from review_table_ui import apply_preview
        from slice_library import get_table
        review=SliceReview(self.app,self.rid,'image_stack',get_table(self.app.store,self.rid,self.gid,False))
        from unittest.mock import Mock
        callbacks=Mock();self.app.report_callback_exception=callbacks
        overview=review.open_overview();self.app.update()
        try:
            draft=review.candidate_draft;cid=draft.ids()[0];draft.edit(cid,'measured',37)
            self.assertIs(overview.candidate_panel.model,review.candidate_panel.model)
            self.assertIn('37',overview.candidate_panel.tree.item(cid,'values'))
            panel=review.candidate_panel;panel.tree.selection_set(cid);self.app.update()
            import measurement_ui as views
            from tkinter import ttk
            self.assertEqual(ttk.Style(panel.tree).lookup(panel.selection_style,'background',('selected',)),views.G.LOCK_BG)
            self.assertTrue(all(edge.winfo_ismapped() for edge in panel.outline))
            self.assertNotIn('review_editor',get_table(self.app.store,self.rid,self.gid,False))
            with patch('slice_ui.messagebox.askyesnocancel',return_value=None),patch.object(self.app,'_run_library_task') as run:
                review.reprocess();run.assert_not_called();self.assertFalse(review._closed)
            apply_preview(review);self.app.update()
            preview=next(w for w in review.win.winfo_children() if w.winfo_class()=='Toplevel' and w.title()=='预览并应用表格修改')
            next(b for b in preview.winfo_children() if b.winfo_class()=='TButton' and b.cget('text')=='确认应用').invoke();self.app.update()
            self.assertFalse(draft.dirty);self.assertIn('review_editor',get_table(self.app.store,self.rid,self.gid,False))
            callbacks.assert_not_called();self.assertFalse(preview.winfo_exists())
        finally:review.candidate_draft.discard();review.close()
