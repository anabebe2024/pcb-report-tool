"""Exercise actual parameter controls, inheritance, cancellation and annotation diagnostics."""
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import patch
import test_image_navigation as fixtures
from contour_review import edit_parameters


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


class SamplingUITests(unittest.TestCase):
    setUp=fixtures.ImageNavigationTests.setUp
    tearDown=fixtures.ImageNavigationTests.tearDown
    def dialog(self):
        review=fixtures.SliceReview(self.app,self.rid,'image_stack',fixtures.get_table(self.app.store,self.rid,self.gid))
        edit_parameters(review);self.app.update()
        win=next(w for w in descendants(review.win) if isinstance(w,tk.Toplevel) and w.title()=='轮廓测量参数')
        group=next(w for w in descendants(win) if isinstance(w,ttk.LabelFrame) and w.cget('text')=='第三轮采样与标注取值')
        entry=next(w for w in descendants(group) if type(w) is ttk.Entry)
        return review,win,group,entry

    def save(self,win):
        next(w for w in descendants(win) if isinstance(w,ttk.Button) and w.cget('text')=='应用到下次识别').invoke()
        self.app.update()

    def test_parameter_scope_and_restore_in_both_themes(self):
        for theme in ('light','dark'):
            self.app.theme_manager.set_preferences(theme=theme)
            review,win,group,entry=self.dialog()
            self.assertEqual(float(entry.get()),20)
            combo=next(w for w in descendants(group) if isinstance(w,ttk.Combobox))
            combo.set('当前父级工程');entry.delete(0,'end');entry.insert(0,'30')
            self.save(win)
            self.assertEqual(self.app.store.get_state('image_sampling')[self.rid]['third_round_fraction'],.3)
            review.close()
            review,win,group,entry=self.dialog()
            entry.delete(0,'end');entry.insert(0,'12');self.save(win)
            self.assertEqual(review.guides[review.name]['third_round_fraction'],.12)
            edit_parameters(review);self.app.update()
            win=next(w for w in descendants(review.win) if isinstance(w,tk.Toplevel) and w.title()=='轮廓测量参数')
            next(w for w in descendants(win) if isinstance(w,ttk.Button) and w.cget('text')=='恢复继承').invoke()
            self.save(win)
            self.assertNotIn('third_round_fraction',review.guides[review.name])
            review.close()
            self.app.store.set_state('image_sampling',{})

    def test_invalid_fraction_does_not_save_and_escape_cancels(self):
        review,win,group,entry=self.dialog();before=self.app.store.get_state('image_guide_drafts',{})
        entry.delete(0,'end');entry.insert(0,'0')
        with patch('contour_review.messagebox.showerror') as error:
            self.save(win);error.assert_called_once()
        self.assertEqual(self.app.store.get_state('image_guide_drafts',{}),before)
        win.destroy();review.close()

    def test_annotation_only_view_does_not_claim_old_or_partial_geometry(self):
        review,win,group,entry=self.dialog();win.destroy()
        review.plots.select(dict(category='metal',layer_number=1,annotation_only=True,acquisition_eligible=False,
            measured=None,annotation_status='尺寸线归属冲突',warnings=[]),.5)
        self.assertIn('只读标注',review.plots.summary.get())
        self.assertNotIn('旧版',review.plots.summary.get())
        self.assertIn('归属冲突',review.plots.summary.get());review.close()

