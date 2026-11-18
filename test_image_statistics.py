"""Synthetic summary sampling; no store, database, or image acquisition required."""
import copy
import unittest
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import patch

from excel_dataset_builder import extract_sn_code, ounce_category
from image_statistics import image_samples, resolve_geometry_um, resolve_geometry_source, default_group_ids, group_options
from statistics_filters import describe_filters
from statistics_filters import MultiSelectDropdown
from measurement_ui import MeasurementViewsMixin
import measurement_ui
import ui_design_system as design


class ImageStatisticsTests(unittest.TestCase):
    def setUp(self):
        item = dict(item_id='a', image_id='img', category='metal', layer='L1', unit='um',
                    method='图中标注', values={'measured': {'value': 31.123456789}},
                    geometry_um=None, observations=[{'geometry_um': 19.987654321}])
        self.rows = [dict(row_id='r', pcb_code='GC202401-00123-X', metal_layer_count=4,
                         production_batch='batch', date_yyyymm='202610', manufacturer='M',
                         image_stack_tables=[dict(table_id='g', title='A', rows=[item])])]
        self.filters = dict(kind='image_stack', group_ids=[('r', 'g')])

    def test_sn_and_group_defaults(self):
        self.assertEqual(extract_sn_code('GC202401-00123-X'), 'GC202401-00123')
        self.assertEqual(extract_sn_code('', 'gc202402-0042'), 'GC202402-0042')
        self.assertEqual(extract_sn_code('unknown'), '')
        self.assertEqual(default_group_ids(None), [])
        self.assertEqual(default_group_ids(('r','image_stack',{'_table':{'table_id':'g'}})), [('r','g')])
        self.assertIn(' / A / batch / g', group_options(self.rows,'image_stack')[('r','g')])
        self.assertEqual(image_samples(self.rows, {'kind':'image_stack'})[0], [])

    def test_sn_priority_and_fallback_ambiguity(self):
        self.assertEqual(extract_sn_code('GC202401-00123-X', 'GC202402-999', 'GC202403-888'), 'GC202401-00123')
        self.assertEqual(extract_sn_code('', 'GC202401-00123', 'gc202401-00123'), 'GC202401-00123')
        self.assertEqual(extract_sn_code('invalid', 'nothing', 'file-GC202401-00123-A'), 'GC202401-00123')
        self.assertEqual(extract_sn_code('', 'GC202401-00123', 'GC202402-999'), '')
        self.assertEqual(extract_sn_code('invalid', 'GC202401-00123-GC202402-999'), '')
        self.assertEqual(extract_sn_code('GC202401-00123-GC202402-999', 'GC202401-00123'), '')
        self.assertEqual(extract_sn_code('', 'nothing'), '')

    def test_group_labels_preserve_full_canonical_sn(self):
        self.rows[0]['pcb_code']='GC202508-2690'
        label=group_options(self.rows,'image_stack')[('r','g')]
        self.assertTrue(label.startswith('GC202508-2690 / A / '))
        sample=image_samples(self.rows,self.filters)[0][0]
        self.assertEqual(sample['group_label'],label)
        self.assertEqual(sample['sn_code'],'GC202508-2690')
        self.assertIn(label,describe_filters({**self.filters,'group_labels':[label]}))

    def test_gc_sn_calendar_hyphens_and_no_manufacturing_guesses(self):
        self.assertEqual(extract_sn_code('GC202508-2690'), 'GC202508-2690')
        for hyphen in ('-', '\u2010', '\u2011', '\u2012', '\u2013', '\u2014', '\u2212', '\uff0d'):
            self.assertEqual(extract_sn_code(f'gc202401{hyphen}00123'), 'GC202401-00123')
        for invalid in ('SN00123', '6C202401-00123', 'GC202400-123', 'GC202413-123',
                        'GC000001-123', 'GC20241-123', 'GC202401-', 'GC202401-123A',
                        'MFGGC202401-123', 'production-SN20240100123'):
            self.assertEqual(extract_sn_code(invalid), '', invalid)
        self.assertEqual(extract_sn_code('GC202413-123', 'GC202401-00123'), 'GC202401-00123')

    def test_geometry_matches_display_fallback(self):
        for item, expected in [({}, None), ({'geometry_um': 0}, 0),
                ({'geometry_um': '', 'observations': [{'geometry_um': 12}]}, ''),
                ({'geometry_um': 7.123456789, 'observations': [{'geometry_um': 12}]}, 7.123456789),
                ({'geometry_um': None, 'observations': [{}, {'geometry_um': None}, {'geometry_um': 9.123456789}, {'geometry_um': 12}]}, 9.123456789)]:
            self.assertEqual(resolve_geometry_um(item), expected)

    def test_basis_precision_and_override_locks(self):
        primary = image_samples(self.rows,self.filters)[0][0]
        self.assertEqual(primary['value'],31.123456789)
        self.assertEqual(primary['provenance'],'annotation')
        geometry = image_samples(self.rows,{**self.filters,'basis':'geometry'})[0][0]
        self.assertEqual(geometry['value'],19.987654321)
        self.assertEqual(geometry['provenance'],'automatic')
        for locked in (True,False):
            overrides={'cells':{'r|image_stack|a|image_stack.geometry_um':{'value':'42.123456789','locked':locked}}}
            sample=image_samples(self.rows,{**self.filters,'basis':'geometry'},overrides)[0][0]
            self.assertEqual(sample['value'],42.123456789)
            self.assertEqual(sample['provenance'],'manual_override')
            overrides={'cells':{'r|image_stack|a|image_stack.measured':{'value':'55.987654321','locked':locked}}}
            primary=image_samples(self.rows,self.filters,overrides)[0][0]
            self.assertEqual(primary['value'],55.987654321)
            self.assertEqual(primary['provenance'],'manual_override')
        item=self.rows[0]['image_stack_tables'][0]['rows'][0]
        item['geometry_um']=''
        self.assertEqual(resolve_geometry_um(item),'')
        self.assertEqual(image_samples(self.rows,{**self.filters,'basis':'geometry'})[0],[])

    def test_invalid_excluded_and_single_summary(self):
        table=self.rows[0]['image_stack_tables'][0]
        original=table['rows'][0]
        for change in ({'unit':'px'}, {'is_placeholder':True}, {'auto_acquisition_excluded':True},
                       {'method':'仅候选'}, {'values':{'measured':{'value':'NaN'}}}):
            table['rows']=[{**original,**change}]
            self.assertEqual(image_samples(self.rows,self.filters),([],1))
        table['rows']=[original]
        original['observations']*=20
        self.assertEqual(len(image_samples(self.rows,self.filters)[0]),1)

    def test_position_and_per_basis_thresholds(self):
        config=[{'label':'thin','min_um':0,'max_um':25},{'label':'thick','min_um':25,'max_um':None}]
        for basis,expected in [('primary','thick'),('geometry','thin')]:
            sample=image_samples(self.rows,{**self.filters,'basis':basis},thresholds=config)[0][0]
            self.assertEqual(sample['ounce_category'],expected)
            self.assertEqual(sample['metal_position'],'外层')
        item=self.rows[0]['image_stack_tables'][0]['rows'][0]
        item['layer']='局部金属1'
        self.assertEqual(image_samples(self.rows,self.filters)[0][0]['metal_position'],'未定位')

    def test_raw_dataset_deletions_and_dense_observations(self):
        table=self.rows[0]['image_stack_tables'][0]
        deleted=copy.deepcopy(table['rows'][0]);deleted['item_id']='deleted'
        table['rows'].append(deleted)
        table['rows'][0]['observations']=[{'image_id':'img','item_id':str(i),
            'geometry_um':19.987654321,'profile_um':[1,2,3]*100} for i in range(300)]
        overrides={'deleted_rows':{'r|image_stack':['deleted']}}
        original=copy.deepcopy(self.rows)
        for basis in ('primary','geometry'):
            samples,skipped=image_samples(self.rows,{**self.filters,'basis':basis},overrides)
            self.assertEqual([s['item_id'] for s in samples],['a'])
            self.assertEqual(skipped,0)
        self.assertEqual(self.rows,original)
        overrides['deleted_rows']['r|image_stack'].append('a')
        self.assertEqual(image_samples(self.rows,self.filters,overrides),([],0))

    def test_multigroup_and_common_filters(self):
        second=copy.deepcopy(self.rows[0]['image_stack_tables'][0]);second['table_id']='h'
        self.rows[0]['image_stack_tables'].append(second)
        filters={**self.filters,'group_ids':[('r','g'),('r','h')],'sn_code':['GC202401-00123'],'date':['202610']}
        self.assertEqual(len(image_samples(self.rows,filters)[0]),2)
        self.assertIn('警告',describe_filters(filters))
        self.assertEqual(image_samples(self.rows,{**filters,'sn_code':[]})[0],[])
        self.assertEqual(image_samples(self.rows,{**filters,'manufacturer':['other']})[0],[])

    def test_manual_candidates_and_manual_rows(self):
        item=self.rows[0]['image_stack_tables'][0]['rows'][0]
        item['method']='candidate'
        for basis,field in [('primary','measured'),('geometry','geometry_um')]:
            overrides={'cells':{f'r|image_stack|a|image_stack.{field}':{'value':'22.123456789','locked':True}}}
            sample=image_samples(self.rows,{**self.filters,'basis':basis},overrides)[0][0]
            self.assertEqual(sample['value'],22.123456789)
            self.assertEqual(sample['provenance'],'manual_override')
            item['unit']='px'
            self.assertEqual(image_samples(self.rows,{**self.filters,'basis':basis},overrides)[0],[])
            item['unit']='um'
        item['manual']=True;item['geometry_um']=12.123456789
        for basis in ('primary','geometry'):
            self.assertEqual(image_samples(self.rows,{**self.filters,'basis':basis})[0][0]['provenance'],'manual')

    def test_geometry_trace_uses_chosen_observation(self):
        table=self.rows[0]['image_stack_tables'][0]
        item=table['rows'][0]
        item['observations']=[{'image_id':'skip','item_id':'no'},
            {'image_id':'actual','item_id':'engine2','geometry_um':11.234567891},
            {'image_id':'later','item_id':'engine3','geometry_um':88}]
        table['result']={'images':[{'image_id':'actual','file_name':'actual.png'}]}
        table['files']={'actual.png':{'path':'reports/attachments/actual.png','name':'actual.png'}}
        resolved=resolve_geometry_source(item)
        self.assertIs(resolved['source'],item['observations'][1])
        sample=image_samples(self.rows,{**self.filters,'basis':'geometry'})[0][0]
        self.assertEqual((sample['image_id'],sample['image_item_id'],sample['item_id']),('actual','engine2','a'))
        self.assertEqual(sample['sheet'],'actual.png')
        self.assertEqual(sample['source_pdf'],'reports/attachments/actual.png')
        table['files']['actual.png'].pop('path')
        self.assertEqual(image_samples(self.rows,{**self.filters,'basis':'geometry'})[0][0]['source_pdf'],'actual.png')
        overrides={'cells':{'r|image_stack|a|image_stack.geometry_um':{'value':17}}}
        sample=image_samples(self.rows,{**self.filters,'basis':'geometry'},overrides)[0][0]
        self.assertEqual(sample['image_id'],'img')

    def test_explicit_blank_sn_and_date_are_not_replaced(self):
        self.rows[0]['sn_code']=''
        self.assertEqual(image_samples(self.rows,{**self.filters,'sn_code':['GC202401-00123']})[0],[])
        self.assertEqual(image_samples(self.rows,self.filters)[0][0]['sn_code'],'')
        self.rows[0]['sn_code']='manual-SN00123'
        self.assertEqual(image_samples(self.rows,{**self.filters,'sn_code':['manual-SN00123']})[0][0]['sn_code'],'manual-SN00123')
        self.rows[0]['date_yyyymm']=''
        self.assertEqual(image_samples(self.rows,{**self.filters,'date':['202610']})[0],[])
        self.assertEqual(len(image_samples(self.rows,self.filters)[0]),1)

    def test_filename_layers_priority_and_layer_filter(self):
        table=self.rows[0]['image_stack_tables'][0]
        item=table['rows'][0];item['layer']='L6'
        table['result']={'expected_layers':6}
        sample=image_samples(self.rows,{**self.filters,'point':['L6']})[0][0]
        self.assertEqual(sample['metal_position'],'外层')
        self.assertEqual(image_samples(self.rows,{**self.filters,'point':['L1']})[0],[])
        item['layer']='局部金属1'
        sample=image_samples(self.rows,self.filters)[0][0]
        self.assertEqual(sample['ounce_category'],'未判定')

    def test_via_metrics_never_pool(self):
        row=self.rows[0];template=row['image_stack_tables'][0]['rows'][0]
        row['image_via_tables']=[dict(table_id='v',rows=[{**template,'item_id':side,'category':side} for side in ('left_wall','right_wall','visible_diameter')])]
        filters=dict(kind='image_via',group_ids=[('r','v')])
        self.assertEqual(len(image_samples(self.rows,filters)[0]),2)
        self.assertEqual(len(image_samples(self.rows,{**filters,'wall_side':['left_wall']})[0]),1)
        samples=image_samples(self.rows,{**filters,'via_metric':'visible_diameter','wall_side':[]})[0]
        self.assertEqual([s['item_id'] for s in samples],['visible_diameter'])

    def test_skipped_counts_only_selected_category_side_and_layer(self):
        row=self.rows[0];template=row['image_stack_tables'][0]['rows'][0]
        invalid={'unit':'px','values':{'measured':{'value':''}},'is_placeholder':True}
        row['image_via_tables']=[dict(table_id='v',rows=[
            {**template,'item_id':'left','category':'left_wall'},
            {**template,**invalid,'item_id':'right','category':'right_wall'},
            {**template,**invalid,'item_id':'diameter','category':'visible_diameter'}])]
        filters=dict(kind='image_via',group_ids=[('r','v')],wall_side=['left_wall'])
        samples,skipped=image_samples(self.rows,filters)
        self.assertEqual((len(samples),skipped),(1,0))
        self.assertEqual(image_samples(self.rows,{**filters,'wall_side':None})[1],1)
        self.assertEqual(image_samples(self.rows,{**filters,'via_metric':'visible_diameter'})[1],1)
        row['image_stack_tables'][0]['rows'].append({**template,**invalid,'item_id':'other','layer':'L2'})
        samples,skipped=image_samples(self.rows,{**self.filters,'point':['L1']})
        self.assertEqual((len(samples),skipped),(1,0))

    def test_excel_sampling_stays_scalar_and_sn_filterable(self):
        class App(MeasurementViewsMixin):
            def __init__(self,rows):self.rows=rows
            def _items(self,row,kind):return row['stackup_table']
        row={**self.rows[0],'stackup_table':[dict(item_id='s',layer_type='metal',measured='35.125',unit='um')]}
        app=App([row])
        self.assertEqual(app._statistics_samples({'kind':'stack','sn_code':['GC202401-00123']})[0][0]['value'],35.125)
        self.assertEqual(app._statistics_samples({'kind':'stack','sn_code':['GC202401-9']})[0],[])
        row['sn_code']=''
        self.assertEqual(app._statistics_samples({'kind':'stack','sn_code':['GC202401-00123']})[0],[])
        self.assertEqual(app._statistics_samples({'kind':'stack'})[0][0]['sn_code'],'')

    def test_live_window_groups_basis_and_trace(self):
        self.rows[0]['pcb_code']='GC202508-2690'
        class App(MeasurementViewsMixin, tk.Tk):
            def __init__(self, rows):
                tk.Tk.__init__(self)
                self.rows=rows;self.active_view='image_stack';self.overrides={};self.opened=[]
            def _items(self,row,kind):
                return [i for t in row.get(kind+'_tables',[]) for i in t['rows']]
            def _selected_slice(self):return None
            def _statistics_ounce_config(self):return None
            def _draw_statistics_chart(self,*args,**kwargs):pass
            def _open_image_sample(self,sample):self.opened.append(sample)
        app=App(self.rows);app.withdraw()
        try:
            with patch.object(measurement_ui,'G',SimpleNamespace(**design.LIGHT)):
                app._open_statistics_window();app.update()
                win=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel))
                self.assertEqual(win.statistics_snapshot['samples'],[])
                controls=win.statistics_controls
                self.assertEqual(controls['sn_code'].values,['GC202508-2690'])
                self.assertNotIn('未识别',controls['sn_code'].values)
                controls['group_labels'].selected=set(controls['group_labels'].values)
                win.run_statistics();app.update()
                self.assertEqual(len(win.statistics_snapshot['samples']),1)
                win.statistics_variables['basis'].set('几何代表厚度');win.run_statistics()
                self.assertEqual(win.statistics_snapshot['samples'][0]['value'],19.987654321)
                self.assertEqual(win.statistics_snapshot['filters']['basis'],'geometry')
                self.assertEqual(tuple(controls['basis']['values']),('主测量值','几何代表厚度'))
                self.assertEqual(tuple(controls['via_metric']['values']),('孔壁厚度','截面可见孔径'))
                controls['manufacturer'].selected=set()
                win.clear_statistics_condition('manufacturer')
                self.assertEqual(len(win.statistics_snapshot['samples']),1)
                win.reset_statistics_filters()
                self.assertEqual(win.statistics_snapshot['samples'],[])
                self.assertEqual(win.statistics_snapshot['filters']['basis'],'primary')
                for width in (640,1000,1480):
                    win.geometry(f'{width}x750');app.update()
                    self.assertFalse(controls['hole_type'].winfo_ismapped())
                    self.assertFalse(controls['measurement_column'].winfo_ismapped())
                    self.assertTrue(controls['group_labels'].winfo_ismapped())
                    self.assertTrue(controls['basis'].winfo_ismapped())
                    pairs=[widget.master for widget in controls.values() if widget.winfo_ismapped()]
                    for index,a in enumerate(pairs):
                        for b in pairs[index+1:]:
                            self.assertTrue(a.winfo_x()+a.winfo_width()<=b.winfo_x() or
                                b.winfo_x()+b.winfo_width()<=a.winfo_x() or
                                a.winfo_y()+a.winfo_height()<=b.winfo_y() or
                                b.winfo_y()+b.winfo_height()<=a.winfo_y())
                    for widget in controls.values():
                        self.assertLessEqual(widget.winfo_rootx()+widget.winfo_width(),win.winfo_rootx()+win.winfo_width()+2)
                    for widget in win.statistics_actions:
                        self.assertLessEqual(widget.winfo_rootx()+widget.winfo_width(),win.winfo_rootx()+win.winfo_width()+2)
                win.destroy()
                second=copy.deepcopy(self.rows[0]['image_stack_tables'][0]);second['table_id']='h'
                self.rows[0]['image_stack_tables'].append(second)
                blank=copy.deepcopy(self.rows[0]);blank['row_id']='blank';blank['sn_code']=''
                blank['image_stack_tables']=blank['image_stack_tables'][:1]
                self.rows.append(blank)
                app._selected_slice=lambda:('r','image_stack',{'_table':{'table_id':'g'}})
                app._open_statistics_window();app.update()
                win=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel))
                self.assertEqual(win.statistics_snapshot['filters']['group_ids'],[('r','g')])
                group=win.statistics_controls['group_labels'];group.selected=set(group.values)
                win.run_statistics()
                self.assertIn('警告',win.statistics_snapshot['description'])
                sn_control=win.statistics_controls['sn_code']
                self.assertEqual(set(sn_control.values),{'GC202508-2690','未识别'})
                sn_control.selected={'未识别'};win.run_statistics()
                self.assertEqual(win.statistics_snapshot['filters']['sn_code'],[''])
                self.assertEqual([s['row_id'] for s in win.statistics_snapshot['samples']],['blank'])
                self.assertIn('SN：未识别',win.statistics_snapshot['description'])
                sn_control.selected={'GC202508-2690'};win.run_statistics()
                self.assertEqual({s['sn_code'] for s in win.statistics_snapshot['samples']},{'GC202508-2690'})
                sn_control.selected=set();win.run_statistics()
                self.assertEqual(win.statistics_snapshot['samples'],[])
                win.reset_statistics_filters()
                self.assertEqual(win.statistics_snapshot['filters']['group_ids'],[('r','g')])
                self.assertIsNone(win.statistics_snapshot['filters']['sn_code'])
                win.statistics_variables['kind'].set('图片过孔')
                win.statistics_controls['kind'].event_generate('<<ComboboxSelected>>');app.update()
                win.statistics_variables['via_metric'].set('截面可见孔径')
                win.run_statistics()
                self.assertEqual(win.statistics_snapshot['filters']['via_metric'],'visible_diameter')
                self.assertEqual(win.statistics_controls['wall_side'].display_labels['left_wall'],'左孔壁')
                win.destroy()
                app.image_link={'rid':'r','kind':'image_stack','table_id':'h','image_id':'img'}
                for active,expected in [('all','image_stack'),('image_stack','image_stack'),('image_via','image_via')]:
                    app.active_view=active
                    app._open_statistics_window();app.update()
                    win=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel))
                    self.assertEqual(win.statistics_snapshot['filters']['kind'],expected)
                    self.assertEqual(win.statistics_snapshot['filters']['group_ids'],[('r','h')] if expected=='image_stack' else [])
                    win.reset_statistics_filters()
                    self.assertEqual(win.statistics_snapshot['filters']['group_ids'],[('r','h')] if expected=='image_stack' else [])
                    win.destroy()
                app.image_link=None;app.active_view='image_stack'
                app._open_statistics_window();app.update()
                win=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel))
                self.assertEqual(win.statistics_snapshot['filters']['group_ids'],[('r','g')])
                win.destroy()
                class MemoryStore:
                    def __init__(self):
                        self.view={'statistics_layout':{'filters_expanded':False,'split_fraction':0.7,'future':{'x':1}},'image_review':{'future':2}}
                    def get_state(self,key,default):return copy.deepcopy(self.view)
                    def set_state(self,key,value):self.view=copy.deepcopy(value)
                app.store=MemoryStore()
                app._open_statistics_window();app.update()
                win=next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel))
                self.assertFalse(win.statistics_filter_host.winfo_ismapped())
                win.statistics_panes.sashpos(0,int(win.statistics_panes.winfo_width()*0.7))
                app.store.view['statistics_layout']['concurrent']={'keep':True}
                win.statistics_variables['basis'].set('几何代表厚度')
                win.close_statistics()
                saved=app.store.view
                self.assertFalse(saved['statistics_layout']['filters_expanded'])
                self.assertAlmostEqual(saved['statistics_layout']['split_fraction'],0.7,places=2)
                self.assertEqual(saved['statistics_layout']['future'],{'x':1})
                self.assertEqual(saved['statistics_layout']['concurrent'],{'keep':True})
                self.assertEqual(saved['image_review'],{'future':2})
                self.assertNotIn('basis',saved['statistics_layout'])
                self.assertNotIn('group_ids',saved['statistics_layout'])
        finally:app.destroy()

    def test_popup_long_labels_clamp_keys_and_focus(self):
        root=tk.Tk();root.geometry('640x400+0+0');root.update()
        key=('report-full-id','group-full-id')
        other=('report-full-id','another-full-id')
        control=MultiSelectDropdown(root,values={key:'GC202401-00123 / A / 20261027 1200 / group1',other:'长标签'*200})
        control.pack();root.update()
        try:
            self.assertIsNone(control.selection_values())
            control.selected={key};control.update_caption()
            self.assertIn(' / A / ',control.caption.get())
            self.assertEqual(control.selection_values(),[key])
            with patch('statistics_filters.popup_workarea',return_value=(0,0,220,220)):
                control.open_popup();root.update()
            popup=control.popup;canvas=popup.options_canvas
            self.assertLessEqual(popup.winfo_width(),220)
            self.assertLessEqual(popup.winfo_height(),220)
            self.assertGreater(popup.options_frame.winfo_width(),canvas.winfo_width())
            canvas.xview_moveto(1);root.update()
            self.assertGreater(canvas.xview()[0],0)
            self.assertEqual(root.grab_current(),popup)
            popup.focus_force();root.update()
            popup.event_generate('<Escape>');root.update()
            self.assertIsNone(control.popup)
            self.assertEqual(root.focus_get(),control)
            self.assertIsNone(root.grab_current())
            control.set_values(['B','A']);self.assertIsNone(control.selection_values())
            control.selected={'B'};self.assertEqual(control.selection_values(),['B'])
        finally:root.destroy()


if __name__=='__main__':unittest.main()
