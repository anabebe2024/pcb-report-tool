"""Layout changes expose data without changing stored fields or hidden-column settings."""
import unittest
import test_image_navigation as navigation


class WorkspaceTests(unittest.TestCase):
    setUp=navigation.ImageNavigationTests.setUp
    tearDown=navigation.ImageNavigationTests.tearDown

    def test_scrollable_panel_preserves_native_configure(self):
        from ui_design_system import ScrollableFrame
        panel=ScrollableFrame(self.app)
        panel.configure(width=288,height=240)
        self.assertEqual(int(panel.cget('width')),288)
        panel.destroy()
    def test_project_attributes_are_explicitly_expandable(self):
        original=set(self.app.hidden_columns)
        self.app.presentation['hidden']=['manufacturer'];self.app.mode_var.set('compact');self.app._change_presentation()
        compact={c[0] for c in self.app._visible_columns()}
        self.assertIn('sn_code',compact);self.assertNotIn('manufacturer',compact)
        self.app.mode_var.set('detailed');self.app._change_presentation()
        self.assertIn('manufacturer',{c[0] for c in self.app._visible_columns()})
        self.assertEqual(self.app.hidden_columns,original)

    def test_diagnostics_expand_without_changing_measurement(self):
        table=navigation.get_table(self.app.store,self.rid,self.gid)
        review=navigation.SliceReview(self.app,self.rid,'image_stack',table)
        self.app.update()
        self.assertEqual(review.plots.summary_label.winfo_manager(),'')
        review.plots.toggle_details()
        self.assertEqual(review.plots.summary_label.winfo_manager(),'pack')
        review.plots.toggle_details()
        self.assertEqual(review.plots.summary_label.winfo_manager(),'')
        self.assertEqual(review.table['rows'],table['rows'])
        review.close()


if __name__=='__main__':unittest.main()
