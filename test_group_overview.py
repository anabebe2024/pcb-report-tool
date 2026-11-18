"""Actual Tk layout, draft isolation and group-level statistics admission."""
import copy
import unittest
from unittest.mock import patch

import test_image_navigation as fixtures
from slice_library import get_table
from slice_ui import SliceReview
from image_statistics import image_samples


class OverviewTests(unittest.TestCase):
    def test_accepted_annotation_does_not_display_stale_failure_status(self):
        from material_review_ui import GroupOverview
        self.overview.close()
        row=self.review.table['rows'][0]
        row.update(method='图中标注',decision={'status':'accepted','value':79.2},acquisition_status='尺寸标注读取失败，待人工补录')
        self.overview=GroupOverview(self.review);self.app.update()
        status=self.overview.tree.item(row['item_id'],'values')[1]
        self.assertIn('图中标注',status);self.assertNotIn('失败',status)

    def test_missing_annotation_keeps_failure_reason(self):
        from material_review_ui import GroupOverview
        self.overview.close()
        row=self.review.table['rows'][0]
        row.update(method='仅候选',decision={'status':'unavailable','value':None},acquisition_status='尺寸单位无法读取')
        self.overview=GroupOverview(self.review);self.app.update()
        self.assertIn('尺寸单位无法读取',self.overview.tree.item(row['item_id'],'values')[1])

    def setUp(self):
        fixtures.ImageNavigationTests.setUp(self)
        self.review=SliceReview(self.app,self.rid,'image_stack',get_table(self.app.store,self.rid,self.gid))
        self.overview=self.review.open_overview();self.app.update()

    def tearDown(self):
        self.review.close();fixtures.ImageNavigationTests.tearDown(self)

    def select(self,index):
        iid=list(self.overview.rows)[index];self.overview.tree.selection_set(iid);self.overview.select_row()

    def test_narrow_window_keeps_controls_and_bidirectional_scroll(self):
        view=self.overview;view.win.geometry('700x500');self.app.update();view.schedule();self.app.update()
        self.assertGreater(view.canvas.winfo_width(),150);self.assertGreater(view.canvas.winfo_height(),100)
        self.assertTrue(view.candidate_panel.tree.winfo_ismapped());self.assertTrue(view.tiles)
        import time
        for theme in ('dark','light'):
            self.app.theme_manager.set_preferences(theme=theme,reduce_motion=True,high_contrast=True)
            self.app.update();view.set_zoom(1.1);self.app.update()
            deadline=time.monotonic()+3
            while not view.photos and time.monotonic()<deadline:self.app.update();time.sleep(.005)
            self.assertTrue(view.photos)

    def test_assign_layer_edits_only_draft_until_apply(self):
        view=self.overview;self.select(0);before=copy.deepcopy(self.review.guides)
        with patch('material_review_ui.simpledialog.askinteger',return_value=1):view.assign_layer()
        self.assertNotEqual(view.draft,before);self.assertEqual(self.review.guides,before)
        stored=get_table(self.app.store,self.rid,self.gid)
        self.assertEqual(stored['result']['guides'],before)

    def test_link_and_separate_are_explicit_two_observation_drafts(self):
        view=self.overview;self.select(0);view.link_selected();self.select(1);view.link_selected()
        self.assertEqual(len(view.draft['sequence_links']),1)
        self.select(0);view.link_selected(True);self.select(1);view.link_selected(True)
        self.assertTrue(view.draft['sequence_links'][1]['separate'])
        self.assertNotIn('sequence_links',self.review.guides)

    def test_exclude_restore_does_not_delete_user_records(self):
        view=self.overview;self.select(0);key=view.observation_key();count=len(view.table['rows'])
        view.exclude_selected();self.assertIn(key[1],view.draft[key[0]]['excluded_items'])
        view.exclude_selected();self.assertNotIn(key[1],view.draft[key[0]]['excluded_items'])
        self.assertEqual(len(view.table['rows']),count)

    def test_reset_restores_zoom_and_scroll_not_data(self):
        view=self.overview;before=copy.deepcopy(view.table);view.set_zoom(2);self.app.update()
        view.canvas.xview_moveto(1);view.reset();self.app.update()
        self.assertEqual(view.zoom,1);self.assertEqual(view.table,before)

    def test_group_gate_cannot_be_bypassed_by_locked_numeric_cell(self):
        t=self.review.table;t['result']['layer_matching']={'state':'incomplete','statistics_allowed':False,'message':'缺层'}
        row=t['rows'][0];overrides={'cells':{f"r|image_stack|{row['item_id']}|image_stack.measured":{'value':30,'locked':True}}}
        samples,skipped=image_samples([dict(row_id='r',image_stack_tables=[t])],
            dict(kind='image_stack',group_ids=[('r',t['table_id'])]),overrides)
        self.assertEqual(samples,[]);self.assertGreater(skipped,0)

    def test_no_detection_mask_is_explicit_optional_nonmeasurement_sample(self):
        row=dict(item_id='mask',category='solder_mask',image_id='im',layer='SolderMask-Top',unit='um',
            values={'measured':{'value':25}},geometry_um=None,raw_measured_um=None,
            method='异常替代，非实测',acquisition_eligible=False,mask_fallback_allowed=True,observations=[])
        t=dict(table_id='g',rows=[row],result=dict(kind='image_stack',layer_matching={'statistics_allowed':True}))
        parents=[dict(row_id='r',image_stack_tables=[t])]
        filters=dict(kind='image_stack',group_ids=[('r','g')],materials=['solder_mask'])
        self.assertEqual(image_samples(parents,filters)[0],[])
        samples,_=image_samples(parents,{**filters,'include_replacements':True})
        self.assertEqual(samples[0]['value'],25);self.assertEqual(samples[0]['provenance'],'replacement')
        self.assertEqual(image_samples(parents,{**filters,'basis':'geometry','include_replacements':True})[0],[])


if __name__=='__main__':unittest.main()
