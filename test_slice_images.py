"""Image grouping, calibrated geometry, persistence and offline review regressions."""
import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from library_store import LibraryStore, digest
from slice_vision import parse_name, process_group, measure_image, vision_modules, calibration, stable
from slice_library import import_images, get_table, image_path, reprocess, associate_pending
from test_library_store import workbook

CODE='GC202401-100-GDA6641MF评估板-BGA144'


def fixture(path,kind='image_stack'):
    info=parse_name(path)
    item={'item_id':stable(path.name,'metal',1),'category':'metal' if kind=='image_stack' else 'left_wall','local_index':1,
          'layer_number':None,'mean_px':20.,'min_px':18.,'max_px':22.,'center':[50.,80.],
          'lines':[[50,70,50,90]],'geometry_um':10.,'min_um':9.,'max_um':11.,'measured':10.,'method':'geometry','warnings':[]}
    return {**info,'engine_version':1,'images':[{'file_name':path.name,'image_id':digest(path),
            'width':200,'height':200,'roi':[0,0,200,200],'calibration':{'um_per_pixel':.5,'warnings':[]},
            'annotations':[],'items':[item],'warnings':[]}],'guides':{},'physical_layers_found':1,'warnings':['局部测量']}


class SliceTests(unittest.TestCase):
    def test_template_rejection_happens_before_parent_or_file_commit(self):
        reports=self.store.conn.execute('SELECT COUNT(*) FROM reports').fetchone()[0]
        files=self.store.conn.execute('SELECT COUNT(*) FROM attachments').fetchone()[0]
        with patch('stack_templates.preflight',side_effect=ValueError('厚度标注数量不合格')):
            result=import_images(self.store,[self.path])
        self.assertEqual(result['imported'],0);self.assertEqual(len(result['failed']),1)
        self.assertEqual(result['details'][-1]['sn'],'GC202401-100')
        self.assertEqual(self.store.conn.execute('SELECT COUNT(*) FROM reports').fetchone()[0],reports)
        self.assertEqual(self.store.conn.execute('SELECT COUNT(*) FROM attachments').fetchone()[0],files)

    def test_reprocess_unites_same_image_fragments_without_losing_locks(self):
        initial=fixture(self.path);first=initial['images'][0]['items'][0]
        second=copy.deepcopy(first);second.update(item_id='fragment-two',center=[50,120])
        initial['images'][0]['items'].append(second)
        with patch('slice_library.process_group',return_value=initial):summary=import_images(self.store,[self.path])
        gid=summary['groups'][0]['id'];old=get_table(self.store,self.rid,gid,False)
        updated=copy.deepcopy(initial);merged=updated['images'][0]['items'][0]
        merged.update(center=[50,100],annotation_region={'merged_candidate_ids':[first['item_id'],second['item_id']]})
        updated['images'][0]['items']=[merged]
        cells={f"{self.rid}|image_stack|{row['item_id']}|image_stack.measured":{'value':77+n,'locked':True} for n,row in enumerate(old['rows'])}
        self.store.set_state('overrides',{'cells':cells})
        with patch('slice_library.process_group',return_value=updated),self.assertRaisesRegex(ValueError,'锁定值冲突'):
            reprocess(self.store,self.rid,gid,{})
        self.assertEqual(get_table(self.store,self.rid,gid,False)['rows'],old['rows'])
        self.assertEqual(self.store.get_state('overrides')['cells'],cells)
        locked=old['rows'][1]['item_id'];key=f'{self.rid}|image_stack|{locked}|image_stack.measured'
        self.store.set_state('overrides',{'cells':{key:cells[key]}})
        with patch('slice_library.process_group',return_value=updated):new=reprocess(self.store,self.rid,gid,{})
        self.assertEqual(len(new['rows']),1);self.assertEqual(new['rows'][0]['item_id'],locked)
        self.assertEqual(self.store.get_state('overrides')['cells'][key],cells[key])

    def _duplicate_observation_fixture(self):
        from PIL import Image
        second=self.path.with_name(CODE+'-LS-L10-A2.jpg');Image.new('RGB',(200,200),'white').save(second)
        initial=fixture(self.path);initial['images'].append(fixture(second)['images'][0])
        for im in initial['images']:im['items'][0]['layer_number']=4
        with patch('slice_library.process_group',return_value=initial):result=import_images(self.store,[self.path,second])
        gid=result['groups'][0]['id'];old=get_table(self.store,self.rid,gid,False)
        updated=copy.deepcopy(initial)
        for im in updated['images']:im['items'][0].update(physical_layer_id='joined',layer_number=3)
        return gid,old,updated

    def test_reprocess_merges_duplicate_rows_and_keeps_single_locked_value(self):
        gid,old,updated=self._duplicate_observation_fixture();locked=old['rows'][1]['item_id']
        key=f'{self.rid}|image_stack|{locked}|image_stack.measured'
        self.store.set_state('overrides',{'cells':{key:{'value':77,'locked':True}}})
        with patch('slice_library.process_group',return_value=updated):new=reprocess(self.store,self.rid,gid,{})
        self.assertEqual(len(new['rows']),1);self.assertEqual(new['rows'][0]['item_id'],locked)
        self.assertEqual(new['rows'][0]['layer'],'Metal-3');self.assertEqual(len(new['rows'][0]['observations']),2)
        self.assertEqual(self.store.get_state('overrides')['cells'][key]['value'],77)

    def test_conflicting_locked_duplicate_values_roll_back_without_data_loss(self):
        gid,old,updated=self._duplicate_observation_fixture()
        cells={f"{self.rid}|image_stack|{r['item_id']}|image_stack.measured":{'value':77+n,'locked':True} for n,r in enumerate(old['rows'])}
        self.store.set_state('overrides',{'cells':cells})
        with patch('slice_library.process_group',return_value=updated),self.assertRaisesRegex(ValueError,'锁定值冲突'):
            reprocess(self.store,self.rid,gid,{})
        self.assertEqual(get_table(self.store,self.rid,gid,False)['rows'],old['rows'])
        self.assertEqual(self.store.get_state('overrides')['cells'],cells)

    def test_duplicate_does_not_restore_deleted_managed_original(self):
        gid=self.imported();table=get_table(self.store,self.rid,gid,False)
        target=image_path(self.store,next(iter(table['files'].values())))
        self.store.delete_reports([self.rid]);self.assertFalse(target.exists())
        with patch('slice_library.process_group',side_effect=AssertionError('deleted duplicate must not run')):
            result=import_images(self.store,[self.path])
        self.assertEqual(result['duplicate'],1);self.assertEqual(result['recycled'],1)
        self.assertEqual(result['overwritten_originals'],0);self.assertFalse(target.exists())

    def test_same_source_overwrites_original_without_touching_locked_measurement(self):
        gid=self.imported();table=get_table(self.store,self.rid,gid,False)
        key=f"{self.rid}|image_stack|{table['rows'][0]['item_id']}|image_stack.measured"
        overrides={'cells':{key:{'value':77,'locked':True}}};self.store.set_state('overrides',overrides)
        file=next(iter(table['files'].values()));target=image_path(self.store,file);target.write_bytes(b'corrupt original')
        with patch('slice_library.process_group',side_effect=AssertionError('unchanged content must not re-recognize')):
            result=import_images(self.store,[self.path])
        self.assertEqual(result['overwritten_originals'],1)
        self.assertEqual(digest(target),digest(self.path))
        self.assertEqual(self.store.get_state('overrides'),overrides)
        self.assertEqual(get_table(self.store,self.rid,gid,False)['rows'],table['rows'])

    def test_held_group_repeat_does_not_run_recognition_but_explicit_retry_works(self):
        problem=self.store.hold_image_group([self.path],'需要选择父组')
        with patch('slice_library.process_group',side_effect=AssertionError('held repeat must not run')):
            result=import_images(self.store,[self.path])
        self.assertEqual(result['duplicate'],1);self.assertEqual(len(self.store.get_state('import_problems',{})),1)
        with patch('slice_library.process_group',side_effect=lambda paths,*args:fixture(paths[0])):
            result=self.store.retry_import_problem(problem['problem_id'],sn='GC202401-100',rid=self.rid)
        self.assertEqual(result['imported'],1);self.assertEqual(result['failed'],[])
        self.assertFalse(self.store.get_state('import_problems',{}))

    def test_renamed_known_image_skips_before_filename_validation(self):
        self.imported();renamed=self.root/'无SN副本.jpg';shutil.copyfile(self.path,renamed)
        before=self.store.conn.execute('SELECT COUNT(*) FROM attachments').fetchone()[0]
        with patch('slice_library.process_group',side_effect=AssertionError('duplicate must not run recognition')):
            result=import_images(self.store,[renamed])
        self.assertEqual(result['duplicate'],1);self.assertEqual(result['pending'],0)
        self.assertEqual(result['failed'],[])
        self.assertEqual(self.store.conn.execute('SELECT COUNT(*) FROM attachments').fetchone()[0],before)

    def setUp(self):
        folder=Path(r'E:\AI_TempFile\pcb_slice_tests');folder.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=folder);self.root=Path(self.temp.name)
        self.store=LibraryStore(self.root/'app');self.store.migrate_legacy(self.store.root/'pcb_report_dataset.json')
        excel=self.root/'source.xlsx';workbook(excel);self.store.import_reports([excel])
        self.rid=self.store.dataset()['rows'][0]['row_id']
        self.path=self.root/(CODE+'-LS-L10-A1.jpg')
        from PIL import Image
        Image.new('RGB',(200,200),'black').save(self.path)

    def tearDown(self):
        self.store.close();self.temp.cleanup()

    def imported(self):
        with patch('slice_library.process_group',side_effect=lambda paths,*args:fixture(paths[0])):
            summary=import_images(self.store,[self.path])
        self.assertEqual(summary['failed'],[]);self.assertEqual(summary['imported'],1)
        return summary['groups'][0]['id']

    def test_filename_natural_order_and_validation(self):
        self.assertEqual(parse_name(CODE+'-LS-L10-A10.jpg')['sequence'],10)
        self.assertEqual(parse_name(CODE+'-Via-A1.jpg')['kind'],'image_via')
        self.assertEqual(parse_name(self.path)['expected_layers'],10)
        with self.assertRaises(ValueError):parse_name('bad.jpg')
        with self.assertRaises(ValueError):process_group([self.path,self.path.with_name(CODE+'-LS-L10-B2.jpg')])

    def test_geometry_scale_roi_no_scale_and_conflicting_guides(self):
        cv,np=vision_modules();im=np.zeros((300,400,3),np.uint8)
        im[50:70,20:380]=[90,180,220];im[170:190,20:380]=[90,180,220]
        cv.imencode('.jpg',im)[1].tofile(str(self.path))
        with patch('slice_vision.annotations',return_value=[]):
            a=measure_image(self.path,parse_name(self.path),{'calibration':[0,0,100,0,50]})
            self.assertEqual(len(a['items']),2);self.assertAlmostEqual(a['items'][0]['geometry_um'],10,delta=1)
            b=measure_image(self.path,parse_name(self.path))
            self.assertIsNone(b['items'][0]['geometry_um']);self.assertGreater(b['items'][0]['mean_px'],0)
            with self.assertRaises(ValueError):measure_image(self.path,parse_name(self.path),{'anchors':[{'x':100,'y':60,'layer':5},{'x':100,'y':180,'layer':4}]})
        with self.assertRaises(ValueError):calibration(im,[1,1,1,1,10])

    def test_import_dedup_and_five_separate_groups(self):
        gid=self.imported();self.assertEqual(import_images(self.store,[self.path])['duplicate'],1)
        from PIL import Image
        for i,letter in enumerate('BCDE',1):
            p=self.path.with_name(CODE+f'-LS-L10-{letter}1.jpg');Image.new('RGB',(200,200),(i*40,0,0)).save(p)
            with patch('slice_library.process_group',side_effect=lambda paths,*args:fixture(paths[0])):import_images(self.store,[p])
        row=self.store.dataset()['rows'][0]
        self.assertEqual(len(row['image_stack_tables']),5)
        table=get_table(self.store,self.rid,gid);self.assertTrue(image_path(self.store,next(iter(table['files'].values()))).is_file())
        self.path.unlink();self.assertTrue(image_path(self.store,next(iter(table['files'].values()))).is_file())

    def test_ui_cache_preserves_raw_history_and_invalidates_on_sql_update(self):
        gid=self.imported()
        with patch('slice_library.process_group',side_effect=lambda paths,*args:fixture(paths[0])):
            reprocess(self.store,self.rid,gid,{})
        raw=get_table(self.store,self.rid,gid);self.assertEqual(len(raw['history']),1)
        view=self.store.dataset(include_history=False)['rows'][0]['image_stack_tables'][0]
        self.assertNotIn('history',view);self.assertTrue(view['_ui_summary'])
        record=json.loads(self.store.conn.execute('SELECT data FROM reports WHERE id=?',(self.rid,)).fetchone()[0])
        record['image_stack_tables'][0]['title']='changed'
        self.store.conn.execute('UPDATE reports SET data=? WHERE id=?',(json.dumps(record),self.rid));self.store.conn.commit()
        view=self.store.dataset(include_history=False)['rows'][0]['image_stack_tables'][0]
        self.assertEqual(view['title'],'changed');self.assertEqual(len(get_table(self.store,self.rid,gid)['history']),1)
        self.assertEqual(get_table(self.store,self.rid,gid,include_history=False)['title'],'changed')

    def test_ui_cache_load_does_not_commit_an_open_transaction(self):
        self.imported();self.store.dataset(include_history=False)
        self.store.conn.execute("UPDATE reports SET data=json_set(data,'$.pcb_type','test') WHERE id=?",(self.rid,))
        with self.assertRaises(RuntimeError):self.store.dataset(include_history=False)
        self.assertTrue(self.store.conn.in_transaction);self.store.conn.rollback()

    def test_prepared_contours_leave_display_cache_but_remain_available_for_review(self):
        from library_store import VIEW_CACHE_VERSION
        gid=self.imported()
        record=json.loads(self.store.conn.execute('SELECT data FROM reports WHERE id=?',(self.rid,)).fetchone()[0])
        item=record['image_stack_tables'][0]['result']['images'][0]['items'][0]
        item['_prepared_fit']={'raw_pixels':list(range(3000))}
        with self.store.conn:self.store.conn.execute('UPDATE reports SET data=? WHERE id=?',(json.dumps(record),self.rid))
        visible=self.store.dataset(include_history=False)['rows'][0]
        self.assertEqual(visible['_view_cache_version'],VIEW_CACHE_VERSION)
        self.assertNotIn('_prepared_fit',visible['image_stack_tables'][0]['result']['images'][0]['items'][0])
        self.assertEqual(get_table(self.store,self.rid,gid,False)['result']['images'][0]['items'][0]['_prepared_fit'],item['_prepared_fit'])
        with self.store.conn:self.store.conn.execute("UPDATE report_view_cache SET data=json_set(data,'$._view_cache_version',2) WHERE report_id=?",(self.rid,))
        self.assertEqual(self.store.dataset(include_history=False)['rows'][0]['_view_cache_version'],VIEW_CACHE_VERSION)

    def test_reprocess_sql_history_keeps_last_ten_snapshots(self):
        gid=self.imported()
        for _ in range(12):
            with patch('slice_library.process_group',side_effect=lambda paths,*args:fixture(paths[0])):
                reprocess(self.store,self.rid,gid,{})
        history=get_table(self.store,self.rid,gid)['history']
        self.assertEqual(len(history),10);self.assertTrue(all('rows' in h and 'result' in h for h in history))

    def test_full_light_relocation_and_excel_refresh(self):
        gid=self.imported();self.store.refresh()
        self.store.dataset(include_history=False)
        self.assertEqual(len(self.store.dataset()['rows'][0]['image_stack_tables']),1)
        for mode in ('full','light'):
            bundle=self.root/(mode+'.zip');self.store.export_bundle(bundle,mode)
            other=LibraryStore(self.root/mode)
            try:
                other.import_bundle(bundle)
                table=get_table(other,self.rid,gid);path=image_path(other,next(iter(table['files'].values())))
                self.assertEqual(path.is_file(),mode=='full');self.assertEqual(len(table['rows']),1)
                if mode=='light':
                    with patch('slice_library.process_group',side_effect=AssertionError('不得重新提取')):
                        restored=import_images(other,[self.path])
                    self.assertEqual(restored['restored_originals'],1);self.assertTrue(path.is_file())
            finally:other.close()

    def test_duplicate_group_from_another_pc_merges_without_duplicate_rows(self):
        self.imported();bundle=self.root/'first.zip';self.store.export_bundle(bundle,'full')
        other=LibraryStore(self.root/'second')
        try:
            excel=self.root/'second.xlsx';shutil.copyfile(self.root/'source.xlsx',excel);other.import_reports([excel])
            with patch('slice_library.process_group',side_effect=lambda paths,*args:fixture(paths[0])):import_images(other,[self.path])
            other.import_bundle(bundle)
            row=other.dataset()['rows'][0]
            self.assertEqual(len(row['image_stack_tables']),1);self.assertEqual(len(row['image_stack_tables'][0]['rows']),1)
        finally:other.close()

    def test_reprocess_retains_locks_and_manual_rows(self):
        gid=self.imported();table=get_table(self.store,self.rid,gid);item=table['rows'][0]
        key=f"{self.rid}|image_stack|{item['item_id']}|image_stack.measured"
        self.store._state('overrides',{'cells':{key:{'value':'99','locked':True}}});self.store.conn.commit()
        row=json.loads(self.store.conn.execute('SELECT data FROM reports WHERE id=?',(self.rid,)).fetchone()[0])
        manual=copy.deepcopy(item);manual.update(item_id='manual1',manual=True,observations=[])
        row['image_stack_tables'][0]['rows'].append(manual)
        self.store.conn.execute('UPDATE reports SET data=? WHERE id=?',(json.dumps(row),self.rid));self.store.conn.commit()
        with patch('slice_library.process_group',side_effect=lambda paths,*args:fixture(paths[0])):reprocess(self.store,self.rid,gid,{})
        result=get_table(self.store,self.rid,gid)
        self.assertEqual(len(result['rows']),2);self.assertEqual(result['rows'][0]['item_id'],item['item_id'])
        self.assertEqual(self.store.get_state('overrides')['cells'][key]['value'],'99')

    def test_reprocess_refreshes_only_unlocked_auto_cells_in_target_group(self):
        gid=self.imported();item=get_table(self.store,self.rid,gid)['rows'][0]
        prefix=f"{self.rid}|image_stack|{item['item_id']}|image_stack."
        cells={prefix+'measured':{'value':'60','locked':False},
               prefix+'geometry_um':{'value':'61','locked':True},
               prefix+'remark':{'value':'my note','locked':False},
               f'{self.rid}|image_stack|other-group|image_stack.measured':{'value':'77','locked':False}}
        self.store.set_state('overrides',{'cells':cells,'unknown_setting':True})
        self.store.dataset(include_history=False)
        with patch('slice_library.process_group',side_effect=lambda paths,*args:fixture(paths[0])):
            result=reprocess(self.store,self.rid,gid,{})
        saved=self.store.get_state('overrides')
        self.assertNotIn(prefix+'measured',saved['cells'])
        self.assertEqual(len(saved['cells']),3);self.assertTrue(saved['unknown_setting'])
        self.assertEqual(result['rows'][0]['values']['measured']['value'],10.)
        self.assertEqual(get_table(self.store,self.rid,gid)['history'][-1]['refreshed_overrides'][prefix+'measured']['value'],'60')
        with patch('library_store.LibraryStore._cache_image_group',side_effect=AssertionError('cache rebuilt')):
            view=self.store.dataset(include_history=False)['rows'][0]['image_stack_tables'][0]
        self.assertEqual(view['rows'][0]['values']['measured']['value'],10.)
        self.assertEqual(get_table(self.store,self.rid,gid,False)['rows'][0]['values']['measured']['value'],10.)

    def test_failed_reprocess_keeps_unlocked_user_value(self):
        gid=self.imported();item=get_table(self.store,self.rid,gid)['rows'][0]
        key=f"{self.rid}|image_stack|{item['item_id']}|image_stack.measured"
        self.store.set_state('overrides',{'cells':{key:{'value':'60','locked':False}}})
        with patch('slice_library.process_group',side_effect=RuntimeError('recognition failed')):
            with self.assertRaises(RuntimeError):reprocess(self.store,self.rid,gid,{})
        self.assertEqual(self.store.get_state('overrides')['cells'][key]['value'],'60')

    def test_reprocess_keeps_sibling_current_views_without_rebuilding(self):
        gid=self.imported();other=self.path.with_name(CODE+'-LS-L10-B1.jpg')
        from PIL import Image
        Image.new('RGB',(200,200),'red').save(other)
        with patch('slice_library.process_group',side_effect=lambda paths,*args:fixture(paths[0])):
            other_gid=import_images(self.store,[other])['groups'][0]['id']
            self.store.dataset(include_history=False)
            before=get_table(self.store,self.rid,other_gid,False)
            reprocess(self.store,self.rid,gid,{})
        with patch('library_store.LibraryStore._cache_image_group',side_effect=AssertionError('cache rebuilt')):
            self.assertEqual(len(self.store.dataset(include_history=False)['rows'][0]['image_stack_tables']),2)
        self.assertEqual(get_table(self.store,self.rid,other_gid,False),before)

    def test_vision_uses_bounded_native_threads(self):
        cv,_=vision_modules()
        self.assertLessEqual(cv.getNumThreads(),2)

    def test_reprocess_commit_failure_rolls_back_override_refresh_and_views(self):
        gid=self.imported();before=get_table(self.store,self.rid,gid)
        key=f"{self.rid}|image_stack|{before['rows'][0]['item_id']}|image_stack.measured"
        self.store.set_state('overrides',{'cells':{key:{'value':'60','locked':False}}})
        self.store.dataset(include_history=False)
        with patch('slice_library.process_group',side_effect=lambda paths,*args:fixture(paths[0])),patch.object(self.store,'_cache_image_group',side_effect=RuntimeError('save failed')):
            with self.assertRaises(RuntimeError):reprocess(self.store,self.rid,gid,{})
        self.assertEqual(get_table(self.store,self.rid,gid),before)
        self.assertEqual(self.store.get_state('overrides')['cells'][key]['value'],'60')
        self.assertEqual(get_table(self.store,self.rid,gid,False)['rows'],before['rows'])

    def test_unmatched_sn_group_creates_its_own_parent(self):
        from PIL import Image
        path=self.root/'GC202601-9999-OTHER-LS-L4-A1.jpg';Image.new('RGB',(20,20),'white').save(path)
        with patch('slice_library.process_group',side_effect=lambda paths,*args:fixture(paths[0])):summary=import_images(self.store,[path])
        self.assertEqual(summary['pending'],0);gid=summary['groups'][0]['id'];rid=summary['groups'][0]['report_id']
        self.assertNotEqual(rid,self.rid);self.assertEqual(len(self.store.dataset()['rows']),2)
        self.assertTrue(image_path(self.store,next(iter(get_table(self.store,rid,gid)['files'].values()))).is_file())

    def test_roi_index_reuse_does_not_move_locked_value_to_another_layer(self):
        gid=self.imported();old=get_table(self.store,self.rid,gid)['rows'][0]
        key=f"{self.rid}|image_stack|{old['item_id']}|image_stack.measured"
        self.store.set_state('overrides',{'cells':{key:{'value':'99','locked':True}}})
        moved=fixture(self.path);moved['images'][0]['items'][0]['center'][1]+=100
        with patch('slice_library.process_group',return_value=moved):new=reprocess(self.store,self.rid,gid,{})
        fresh=next(r for r in new['rows'] if not r.get('historical_unmatched'))
        retained=next(r for r in new['rows'] if r.get('historical_unmatched'))
        self.assertNotEqual(fresh['item_id'],old['item_id']);self.assertEqual(retained['item_id'],old['item_id'])
        self.assertEqual(self.store.get_state('overrides')['cells'][key]['value'],'99')

    def test_via_horizontal_roi_move_does_not_reuse_locked_wall(self):
        via=self.path.with_name(CODE+'-Via-A1.jpg');shutil.copyfile(self.path,via)
        initial=fixture(via,'image_via')
        with patch('slice_library.process_group',return_value=initial):
            summary=import_images(self.store,[via])
        gid=summary['groups'][0]['id'];old=get_table(self.store,self.rid,gid)['rows'][0]
        key=f"{self.rid}|image_via|{old['item_id']}|image_via.measured"
        self.store.set_state('overrides',{'cells':{key:{'value':'99','locked':True}}})
        moved=copy.deepcopy(initial);moved['images'][0]['items'][0]['center'][0]+=100
        with patch('slice_library.process_group',return_value=moved):new=reprocess(self.store,self.rid,gid,{})
        fresh=next(r for r in new['rows'] if not r.get('historical_unmatched'))
        self.assertNotEqual(fresh['item_id'],old['item_id'])
        self.assertTrue(any(r.get('historical_unmatched') and r['item_id']==old['item_id'] for r in new['rows']))
        self.assertEqual(self.store.get_state('overrides')['cells'][key]['value'],'99')

    def test_same_group_same_name_different_files_are_rejected_before_processing(self):
        other=self.root/'another';other.mkdir();collision=other/self.path.name
        collision.write_bytes(b'different image content')
        before=self.store.conn.execute('SELECT COUNT(*) FROM attachments').fetchone()[0]
        with patch('slice_library.process_group',side_effect=AssertionError('ambiguous group must not run')):
            report=import_images(self.store,[self.path,collision])
        self.assertEqual(report['imported'],0);self.assertEqual(len(report['failed']),1)
        self.assertIn('同名',report['failed'][0]['error'])
        self.assertEqual(self.store.conn.execute('SELECT COUNT(*) FROM attachments').fetchone()[0],before)

    def test_real_tk_image_view_edit_and_opaque_themes(self):
        import pcb_report_app as gui
        from slice_ui import SliceReview
        gid=self.imported()
        with patch.object(gui,'dataset_path',return_value=self.store.root/gui.DATASET_NAME):
            app=gui.PcbReportApp()
            try:
                app._switch_view('image_stack');app.update()
                self.assertEqual(len(app.filtered_rows),1)
                key=next(k for k,l,w in app._all_columns if k.startswith('image_stack@') and k.endswith('.measured'))
                idx=next(i for i in range(len(app.visual_rows)) if app._child(i,key))
                app._set_cell_value(idx,key,'25');app._lock_selected_cells()
                self.assertEqual(app._cell_value(idx,key),'25')
                for theme in ('dark','light'):
                    app.theme_manager.set_preferences(theme=theme)
                    review=SliceReview(app,self.rid,'image_stack',get_table(app.store,self.rid,gid));app.update()
                    self.assertTrue(review.photo.width()>0);review.resize(1.2);review.close()
                headers,rows=app._export_rows_for_table();self.assertTrue(any('主测量' in h for h in headers));self.assertEqual(len(rows),len(app.visual_rows))
            finally:app.destroy()

    def test_contour_annotation_priority_rejection_and_pixel_calibration(self):
        from slice_library import result_table
        cv,np=vision_modules();image=np.zeros((300,400,3),np.uint8);image[50:70,20:380]=[90,180,220]
        cv.imencode('.jpg',image)[1].tofile(str(self.path))
        label={'bbox':[80,55,20,10],'annotated_um':12.,'text':'12um','label_index':None,'dimension_line':[90,50,90,70]}
        with patch('slice_vision.annotations',return_value=[label]):
            a=measure_image(self.path,parse_name(self.path),{'calibration':[0,0,100,0,50],'geometry_supplement':True})
        self.assertEqual(a['items'][0]['measured'],12.)
        self.assertEqual(a['items'][0]['method'],'annotation');self.assertAlmostEqual(a['items'][0]['geometry_um'],10,delta=1)
        with patch('slice_vision.annotations',return_value=[]):
            rejected=measure_image(self.path,parse_name(self.path),{'calibration':[0,0,100,0,50],'measurement_parameters':{'min_points':2000}})
            pixels=measure_image(self.path,parse_name(self.path))
        self.assertIsNone(rejected['items'][0]['measured']);self.assertEqual(rejected['items'][0]['method'],'candidate')
        self.assertIsNone(pixels['items'][0]['geometry_um']);self.assertIsNotNone(pixels['items'][0]['geometry_px'])

    def test_new_contours_survive_light_backup_and_live_theme_changes(self):
        from contour_metrology import analyze_pairs,attach_result
        from slice_ui import SliceReview
        import pcb_report_app as gui
        result=fixture(self.path);attach_result(result['images'][0]['items'][0],analyze_pairs(list(range(150)),[50]*150,[80]*150),.5)
        result.setdefault('guides',{})[self.path.name]={'exclusions':[[10,10,40,40]]}
        with patch('slice_library.process_group',return_value=result):summary=import_images(self.store,[self.path])
        gid=summary['groups'][0]['id'];bundle=self.root/'contours_light.zip';self.store.export_bundle(bundle,'light')
        other=LibraryStore(self.root/'receiver')
        try:
            other.import_bundle(bundle);table=get_table(other,self.rid,gid)
            self.assertTrue(table['result']['images'][0]['items'][0]['contour_measurement']['profile'])
            self.assertEqual(table['result']['guides'][self.path.name]['exclusions'],[[10,10,40,40]])
        finally:other.close()
        with patch.object(gui,'dataset_path',return_value=self.store.root/gui.DATASET_NAME):
            app=gui.PcbReportApp()
            try:
                review=SliceReview(app,self.rid,'image_stack',get_table(app.store,self.rid,gid));app.update()
                review.tree.selection_set('0');review.select_measurement();app.update()
                self.assertGreater(len(review.plots.canvas.find_all()),10);self.assertFalse(review.normal_curve.get())
                for mode in ('dark','light'):
                    app.theme_manager.set_preferences(theme=mode);app.update();self.assertEqual(review.plots.canvas.cget('bg'),gui.GLASS_BG)
                for flag in review.overlay_flags.values():flag.set(False)
                review.paint();review.close()
            finally:app.destroy()

    def test_candidate_review_never_uses_profile_mean_as_primary_and_clear_is_scoped(self):
        from contour_metrology import analyze_pairs,attach_result
        from slice_ui import SliceReview
        import pcb_report_app as gui
        result=fixture(self.path)
        attach_result(result['images'][0]['items'][0],analyze_pairs(range(100),[50]*100,[80]*100,
            config={'min_points':200}),.5)
        with patch('slice_library.process_group',return_value=result):summary=import_images(self.store,[self.path])
        gid=summary['groups'][0]['id']
        with patch.object(gui,'dataset_path',return_value=self.store.root/gui.DATASET_NAME):
            app=gui.PcbReportApp()
            try:
                review=SliceReview(app,self.rid,'image_stack',get_table(app.store,self.rid,gid));app.update()
                self.assertEqual(review.tree.item('0','values')[2],'15（仅候选）')
                guide=review.guides.setdefault(review.name,{})
                guide['exclusions']=[[10,10,40,40]];guide['anchors']=[{'x':50,'y':50,'layer':1}]
                review.clear_exclusions()
                self.assertNotIn('exclusions',guide);self.assertEqual(guide['anchors'][0]['layer'],1)
                self.assertIsNone(review.image['items'][0]['measured']);review.close()
            finally:app.destroy()

    def test_frame_clipped_layer_is_excluded_before_fitting_even_with_ocr(self):
        from PIL import Image
        from slice_library import result_table
        _,np=vision_modules()
        for lower in (False,True):
            image=np.zeros((200,200,3),np.uint8)
            if lower:image[160:200,:]=[220,180,90]
            else:image[0:40,:]=[220,180,90]
            Image.fromarray(image).save(self.path,format='PNG')
            labels=[{'bbox':[60,170 if lower else 5,20,10],'annotated_um':20.,'text':'20 um','label_index':None}]
            with patch('slice_vision.annotations',return_value=labels),patch('slice_vision.calibration',return_value={'um_per_pixel':.5,'warnings':[]}):
                data=measure_image(self.path,parse_name(self.path))
            self.assertEqual(len(data['items']),1);item=data['items'][0]
            self.assertFalse(item['acquisition_eligible']);self.assertEqual(item['method'],'excluded')
            self.assertIsNone(item['measured']);self.assertIsNone(item['geometry_um'])
            self.assertNotIn('contour_measurement',item)
            self.assertEqual(item['frame_clipping']['evidence'][0]['side'],'lower' if lower else 'upper')
            data['image_id']='clipped';result={**parse_name(self.path),'images':[data]}
            files={self.path.name:{'attachment_id':'file'}}
            table=result_table(result,'group',files)
            self.assertTrue(all(row.get('is_placeholder') for row in table['rows']))

    def test_one_pixel_photo_background_allows_complete_near_edge_layer(self):
        from PIL import Image
        _,np=vision_modules()
        for lower in (False,True):
            image=np.zeros((200,200,3),np.uint8)
            a,b=(179,199) if lower else (1,21)
            image[a:b,:]=[220,180,90];Image.fromarray(image).save(self.path,format='PNG')
            with patch('slice_vision.annotations',return_value=[]),patch('slice_vision.calibration',return_value={'um_per_pixel':.5,'warnings':[]}):
                data=measure_image(self.path,parse_name(self.path))
            self.assertEqual(len(data['items']),1);item=data['items'][0]
            self.assertTrue(item['acquisition_eligible']);self.assertAlmostEqual(item['geometry_um'],10,delta=.5)
            self.assertTrue(item['contour_measurement']['edge_extraction']['near_frame_contrast']['complete'])
            self.assertNotIn('边界触及ROI，可能为不完整层',item['warnings'])

    def test_roi_clipping_and_tangent_image_edges_are_not_photo_clipping(self):
        from PIL import Image
        from slice_vision import frame_clip_evidence
        _,np=vision_modules();image=np.zeros((200,200,3),np.uint8)
        image[50:85,:]=[220,180,90];Image.fromarray(image).save(self.path,format='PNG')
        with patch('slice_vision.annotations',return_value=[]),patch('slice_vision.calibration',return_value={'um_per_pixel':.5,'warnings':[]}):
            data=measure_image(self.path,parse_name(self.path),{'roi':[0,60,200,140]})
        self.assertTrue(data['items']);self.assertTrue(all(i['acquisition_eligible'] for i in data['items']))
        mask=np.zeros((100,100),np.uint8);mask[20:80,:20]=1
        clip=frame_clip_evidence(mask,[[0,30,20,30]],'y',[0,0,100,100])
        self.assertTrue(clip['excluded']);self.assertEqual(clip['evidence'][0]['side'],'left')
        closed=np.zeros((100,100),np.uint8);closed[:25,:]=1
        raw=closed.copy();raw[:2,:]=0
        self.assertFalse(frame_clip_evidence(closed,[[30,2,30,25]],'x',[0,2,100,100],raw)['excluded'])

    def test_excluded_observation_does_not_remove_complete_same_layer_observation(self):
        from slice_library import result_table
        result=fixture(self.path);bad=result['images'][0]['items'][0]
        bad.update(acquisition_eligible=False,physical_layer_id='same',measured=None,geometry_um=None,method='excluded')
        complete=copy.deepcopy(result['images'][0]);complete['file_name']='complete.jpg';complete['image_id']='complete'
        good=complete['items'][0];good.update(acquisition_eligible=True,measured=10.,geometry_um=10.,method='geometry')
        result['images'].append(complete)
        table=result_table(result,'group',{self.path.name:{'attachment_id':'bad'},'complete.jpg':{'attachment_id':'good'}})
        self.assertEqual(len(table['rows']),1);self.assertEqual(table['rows'][0]['values']['measured']['value'],10.)
        self.assertEqual(len(table['rows'][0]['observations']),1)

    def test_clipped_reprocess_preserves_locked_history_but_review_shows_exclusion(self):
        from contour_metrology import analyze_pairs
        from slice_ui import SliceReview
        import pcb_report_app as gui
        gid=self.imported();old=get_table(self.store,self.rid,gid)['rows'][0]
        key=f"{self.rid}|image_stack|{old['item_id']}|image_stack.measured"
        with self.store.transaction():
            overrides=self.store.get_state('overrides',{});overrides.setdefault('cells',{})[key]={'value':'99','locked':True}
            self.store._state('overrides',overrides)
        result=fixture(self.path);item=result['images'][0]['items'][0]
        item.update(acquisition_eligible=False,frame_clipping={'excluded':True,'reason':'frame_clipped'},
            measured=None,geometry_um=None,geometry_px=None,method='excluded',contour_measurement=analyze_pairs([],[],[]))
        with patch('slice_library.process_group',return_value=result):replacement=reprocess(self.store,self.rid,gid,{})
        retained=next(r for r in replacement['rows'] if r['item_id']==old['item_id'])
        self.assertTrue(retained['auto_acquisition_excluded'])
        self.assertEqual(self.store.get_state('overrides')['cells'][key],{'value':'99','locked':True})
        with patch.object(gui,'dataset_path',return_value=self.store.root/gui.DATASET_NAME):
            app=gui.PcbReportApp()
            try:
                review=SliceReview(app,self.rid,'image_stack',get_table(app.store,self.rid,gid));app.update()
                review.tree.selection_set('0');review.select_measurement();app.update()
                self.assertIn('99',review.tree.item('0','values')[2]);self.assertIn('自动采样排除',review.tree.item('0','values')[2])
                self.assertIn('拍摄不全',review.plots.summary.get());self.assertEqual(review.plots.canvas.find_all(),())
                review.close()
            finally:app.destroy()


if __name__=='__main__':unittest.main()
