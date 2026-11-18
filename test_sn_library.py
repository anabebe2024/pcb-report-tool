"""SN persistence checks using isolated libraries only."""
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from library_store import LibraryStore, VERSION, digest
from slice_library import import_images
from slice_vision import parse_name
from test_library_store import workbook
from test_slice_images import CODE, fixture


class SNLibraryTests(unittest.TestCase):
    def setUp(self):
        root=Path(r'E:\AI_TempFile\sn_library_tests')
        root.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=root)
        self.base=Path(self.temp.name)
        self.store=LibraryStore(self.base/'library',register=False)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def seed(self,**fields):
        row={'row_id':'report','pcb_code':'GC202401-00123','board_type_rule_version':1,
             'pcb_type':'application','stackup_table':[],**fields}
        with self.store.conn:
            project=self.store._project('project')
            self.store.conn.execute('INSERT INTO reports VALUES(?,?,?,?,NULL,0)',
                                    ('report',project['id'],'identity',json.dumps(row)))
        return row

    def test_missing_only_backfill_backed_up_and_idempotent(self):
        self.seed()
        with patch('library_store.builder.read_workbook',side_effect=AssertionError('no reparse')):
            self.assertEqual(self.store.dataset()['rows'][0]['sn_code'],'GC202401-00123')
        backups=list((self.store.root/'backups').glob('before_sn_codes_*.sqlite'))
        self.assertEqual(len(backups),1)
        with closing(sqlite3.connect(backups[0])) as db:
            self.assertNotIn('sn_code',json.loads(db.execute('SELECT data FROM reports').fetchone()[0]))
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0],str(VERSION))
        with patch('library_store.builder.extract_sn_code',side_effect=AssertionError('no rerun')):
            self.store.dataset()
        self.assertEqual(len(self.store.get_state('sn_code_migration')),1)

    def test_effective_pcb_and_sn_override_preserved(self):
        self.seed()
        cells={'report|parent|0|pcb_code':{'value':'GC202402-00999','locked':False},
               'report|parent|0|sn_code':{'value':'GC202402-00999','locked':True}}
        self.store.save_overrides({'cells':cells})
        folder=self.store.report_folder('report')
        self.assertEqual(self.store.dataset()['rows'][0]['sn_code'],'GC202402-00999')
        self.assertEqual(self.store.get_state('overrides')['cells'],cells)
        self.assertEqual(self.store.report_folder('report'),folder)

    def test_existing_values_including_empty_are_not_rederived(self):
        for value in ('manual',''):
            with self.subTest(value=value):
                with self.store.conn:self.store.conn.execute('DELETE FROM reports')
                self.seed(sn_code=value)
                with patch('library_store.builder.extract_sn_code',side_effect=AssertionError('preserve')):
                    self.assertEqual(self.store.dataset()['rows'][0]['sn_code'],value)

    def test_import_refresh_uses_original_filename_and_preserves_sn_overrides(self):
        path=self.base/'GC202403-00777.xlsx';workbook(path,code='board')
        result=self.store.import_reports([path])
        self.assertEqual(result['failed'],[])
        self.assertEqual(result['imported'],1)
        self.assertEqual(result['pending'],0)
        row=self.store.dataset()['rows'][0]
        self.assertEqual(row['sn_code'],'GC202403-00777')
        rid=row['row_id'];folder=self.store.report_folder(rid)
        for locked in (False,True):
            cells={f'{rid}|parent|0|sn_code':{'value':'GC202403-00777','locked':locked}}
            self.store.save_overrides({'cells':cells})
            self.assertEqual(self.store.refresh()['failed'],[])
            self.assertEqual(self.store.get_state('overrides')['cells'],cells)
            self.assertEqual(self.store.dataset()['rows'][0]['sn_code'],'GC202403-00777')
            self.assertEqual(self.store.report_folder(rid),folder)

    def test_legacy_json_and_bundle_restore(self):
        legacy=self.base/'pcb_report_dataset.json'
        legacy.write_text(json.dumps({'rows':[{'row_id':'old','pcb_code':'GC202404-00456','sn_code':'manual'}]}),encoding='utf-8')
        self.store.migrate_legacy(legacy)
        bundle=self.base/'backup.zip';self.store.export_bundle(bundle,'full',True)
        with LibraryContext(self.base/'restored') as restored:
            restored.import_bundle(bundle,replace=True)
            self.assertEqual(restored.dataset()['rows'][0]['sn_code'],'manual')

    def test_no_directory_guess(self):
        self.seed(pcb_code='',source_pdf=r'E:\GC202508-2690\plain.xlsx')
        self.assertEqual(self.store.dataset()['rows'][0]['sn_code'],'')

    def test_actual_gc_sn_from_pcb_code(self):
        self.seed(pcb_code='GC202508-2690-GDA6641MF-BGA144')
        self.assertEqual(self.store.dataset()['rows'][0]['sn_code'],'GC202508-2690')

    def test_import_does_not_guess_gc_sn_from_directory(self):
        folder=self.base/'GC202508-2690';folder.mkdir()
        path=folder/'plain.xlsx';workbook(path,code='board')
        result=self.store.import_reports([path])
        self.assertEqual(result['failed'],[])
        self.assertEqual(result['imported'],0)
        self.assertEqual(result['pending'],1)
        self.assertEqual(self.store.dataset()['rows'],[])
        problem,=self.store.get_state('import_problems').values()
        self.assertEqual(problem['kind'],'report')
        self.assertEqual(problem['sn_candidates'],[])
        self.assertEqual(self.store.checked(problem['path']).read_bytes(),path.read_bytes())


    def test_old_bundle_missing_sn_backfills_after_restore(self):
        self.seed()
        bundle=self.base/'old.zip';self.store.export_bundle(bundle,'full',True)
        with LibraryContext(self.base/'old_restored') as restored:
            restored.import_bundle(bundle,replace=True)
            self.assertEqual(restored.dataset()['rows'][0]['sn_code'],'GC202401-00123')
            self.assertEqual(len(list((restored.root/'backups').glob('before_sn_codes_*.sqlite'))),1)

    def test_ambiguity_is_delegated_to_shared_helper(self):
        self.seed(pcb_code='',production_model='GC202401-001 GC202402-002')
        with patch('library_store.builder.extract_sn_code',return_value='') as helper:
            self.assertEqual(self.store.dataset()['rows'][0]['sn_code'],'')
        self.assertEqual(helper.call_args.args[:2],('','GC202401-001 GC202402-002'))


class SNImportIntegrationTests(unittest.TestCase):
    """Exercise real persistence, with only image recognition replaced by a fixture."""

    SN = 'GC202401-100'

    def setUp(self):
        root = Path(r'E:\AI_TempFile\sn_import_tests')
        root.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.store = LibraryStore(self.base/'store', register=False)
        self.addCleanup(self.store.close)
        self.report = self.base/'report.xlsx'
        workbook(self.report, code=CODE)
        self.ls = self.base/(CODE+'-LS-L10-A1.png')
        self.via = self.base/(CODE+'-Via-A1.jpg')
        Image.new('RGB', (200, 200), (20, 40, 60)).save(self.ls)
        Image.new('RGB', (200, 200), (160, 80, 40)).save(self.via)
        self.assertNotEqual(digest(self.ls), digest(self.via))

    @staticmethod
    def recognize(paths, *args):
        return fixture(paths[0], kind=parse_name(paths[0])['kind'])

    def rows(self):
        return [json.loads(r[0]) for r in self.store.conn.execute(
            'SELECT data FROM reports WHERE deleted IS NULL AND purged=0')]

    def import_image(self, path):
        with patch('slice_library.process_group', side_effect=self.recognize):
            result = import_images(self.store, [path])
        self.assertEqual(result['failed'], [])
        self.assertEqual(result['pending'], 0)
        self.assertEqual(result['imported'], 1)
        return result

    def assert_archive(self, row):
        rid = row['row_id']
        folder = self.store.report_folder(rid)
        self.assertEqual(folder.name, self.SN+'_GDA6641MF')
        for relative in ('reports/originals', 'reports/markdown', 'images/LS', 'images/Via'):
            self.assertTrue((folder/relative).is_dir(), relative)
        sources = self.store.report_sources(rid)
        self.assertEqual(len(sources), 1)
        source = sources[0]
        original = self.store.checked(source['path'])
        self.assertTrue(original.is_relative_to(folder/'reports/originals'))
        self.assertEqual(original.read_bytes(), self.report.read_bytes())
        markdown = self.store.checked(source['md_path'])
        self.assertTrue(markdown.is_relative_to(folder/'reports/markdown'))
        self.assertIn('C103', markdown.read_text(encoding='utf-8'))
        for field, kind, input_path in (('image_stack_tables', 'LS', self.ls),
                                         ('image_via_tables', 'Via', self.via)):
            tables = row[field]
            self.assertEqual(len(tables), 1, field)
            table = tables[0]
            self.assertEqual(table['import_state'], 'ready')
            self.assertTrue(table['rows'])
            self.assertEqual(len(table['files']), 1)
            file = next(iter(table['files'].values()))
            path = self.store.checked(file['path'])
            self.assertTrue(path.is_relative_to(folder/'images'/kind))
            self.assertEqual(path.parent.name, 'originals')
            self.assertEqual(path.read_bytes(), input_path.read_bytes())
            md = path.parent.parent/'extracted'/'document.md'
            self.assertIn(input_path.name, md.read_text(encoding='utf-8'))
            attachment = self.store.conn.execute('SELECT owner_id,path,sha256 FROM attachments WHERE id=?',
                                                (file['attachment_id'],)).fetchone()
            self.assertEqual(tuple(attachment), (rid, file['path'], digest(input_path)))

    def check_order(self, order):
        self.assertEqual(self.rows(), [])
        for kind in order:
            if kind == 'Report':
                result = self.store.import_reports([self.report])
                self.assertEqual(result['failed'], [])
                self.assertEqual(result['imported'], 1)
            else:
                self.import_image(self.ls if kind == 'LS' else self.via)
            self.assertEqual(len(self.rows()), 1)
        row = self.rows()[0]
        self.assertEqual(row['sn_code'], self.SN)
        # The shared workbook fixture contains hole/mask tables, no stackup sheet.
        self.assertEqual(row['stackup_table'], [])
        self.assertEqual(len(row['hole_copper_tables']), 1)
        self.assertEqual(len(row['solder_mask_tables']), 1)
        self.assertEqual(self.store.sn_parents(), {self.SN: [row['row_id']]})
        self.assert_archive(row)

    def test_order_report_ls_via(self): self.check_order(('Report', 'LS', 'Via'))
    def test_order_report_via_ls(self): self.check_order(('Report', 'Via', 'LS'))
    def test_order_ls_report_via(self): self.check_order(('LS', 'Report', 'Via'))
    def test_order_ls_via_report(self): self.check_order(('LS', 'Via', 'Report'))
    def test_order_via_report_ls(self): self.check_order(('Via', 'Report', 'LS'))
    def test_order_via_ls_report(self): self.check_order(('Via', 'LS', 'Report'))

    def test_same_sn_different_pcb_preserves_both_reports(self):
        other = self.base/'other.xlsx'
        workbook(other, code=self.SN+'-GDA6641MF-revised-BGA196', measured='75')
        result = self.store.import_reports([self.report, other])
        self.assertEqual(result['failed'], [])
        self.assertEqual(result['imported'], 2)
        self.assertEqual(len(self.rows()), 2)
        sources = [s for row in self.rows() for s in self.store.report_sources(row['row_id'])]
        self.assertEqual({s['sha256'] for s in sources}, {digest(self.report), digest(other)})
        for source in sources:
            self.assertTrue(source['available'])
            self.assertTrue(source['markdown_available'])
        self.assertTrue(all(len(row['hole_copper_tables'])==1 and len(row['solder_mask_tables'])==1 for row in self.rows()))

    def test_different_sn_same_project_stays_separate(self):
        other = self.base/'other.xlsx'
        workbook(other, code=CODE.replace(self.SN, 'GC202401-101'))
        result = self.store.import_reports([self.report, other])
        self.assertEqual(result['failed'], [])
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual({r['project_name'] for r in rows}, {'GDA6641MF'})
        self.assertEqual({r['sn_code'] for r in rows}, {self.SN, 'GC202401-101'})
        self.assertEqual(len({self.store.report_folder(r['row_id']) for r in rows}), 2)
        for row in rows:
            self.assertEqual(len(self.store.report_sources(row['row_id'])), 1)
            self.assertEqual(self.store.report_folder(row['row_id']).name, row['sn_code']+'_GDA6641MF')

    def test_failed_image_processing_retains_original_and_parent_table(self):
        self.assertEqual(self.store.import_reports([self.report])['failed'], [])
        before = self.rows()[0]
        for path, field in ((self.ls, 'image_stack_tables'), (self.via, 'image_via_tables')):
            with self.subTest(kind=field):
                with patch('slice_library.process_group', side_effect=RuntimeError('fixture recognition failure')):
                    result = import_images(self.store, [path])
                self.assertEqual(len(result['failed']), 1)
                self.assertIn('fixture recognition failure', str(result['failed']))
                self.assertEqual(len(self.rows()), 1)
                for report_field in ('hole_copper_tables', 'solder_mask_tables'):
                    self.assertEqual(self.rows()[0][report_field], before[report_field])
                self.assertTrue(self.store.report_sources(before['row_id'])[0]['available'])
                table = self.rows()[0][field][0]
                self.assertTrue(table['rows'])
                self.assertNotEqual(table['import_state'], 'ready')
                file = next(iter(table['files'].values()))
                self.assertEqual(self.store.checked(file['path']).read_bytes(), path.read_bytes())
                self.assertFalse(self.store.conn.in_transaction)

    def seed_duplicates(self):
        with self.store.conn:
            project = self.store._project('GDA6641MF')
            for rid, manufacturer in (('legacy_a', 'factory A'), ('legacy_b', 'factory B')):
                row = dict(row_id=rid, sn_code=self.SN, pcb_code=CODE+'-'+rid,
                           project_name='GDA6641MF', manufacturer=manufacturer,
                           stackup_table=[{'item_id':rid+'-item','row_label':rid,'layer_type':'metal'}])
                self.store.conn.execute('INSERT INTO reports VALUES(?,?,?,?,NULL,0)',
                                        (rid, project['id'], rid, json.dumps(row)))
        self.store.set_state('overrides', {'unknown': 'keep', 'cells': {
            'legacy_b|parent|0|manufacturer': {'value':'user factory', 'locked':True},
            'legacy_b|stack|legacy_b-item|measured': {'value':'99', 'locked':True}}})

    def test_legacy_preview_merge_requires_choices_preserves_locks_history_backup(self):
        self.seed_duplicates()
        before = self.rows()
        preview = self.store.sn_migration_preview()
        self.assertEqual(self.rows(), before)
        group, = preview['duplicates']
        self.assertEqual(set(group['ids']), {'legacy_a', 'legacy_b'})
        self.assertEqual(group['conflicts']['manufacturer']['legacy_b'], 'user factory')
        with self.assertRaises(ValueError):
            self.store.merge_sn_parents(self.SN, 'legacy_a', {})
        self.assertEqual(self.rows(), before)
        choices = {field:'legacy_b' for field in group['conflicts']}
        result = self.store.merge_sn_parents(self.SN, 'legacy_a', choices)
        self.assertTrue(Path(result['backup']).is_file())
        import zipfile
        with zipfile.ZipFile(result['backup']) as archive:
            self.assertIsNone(archive.testzip())
        row, = self.rows()
        self.assertEqual(row['manufacturer'], 'user factory')
        self.assertEqual(len(row['stackup_table']), 2)
        self.assertEqual(row['merged_parent_history'][0]['row_id'], 'legacy_b')
        saved = self.store.get_state('overrides')
        self.assertEqual(saved['unknown'], 'keep')
        self.assertEqual(saved['cells']['legacy_a|parent|0|manufacturer'], {'value':'user factory','locked':True})
        self.assertEqual(saved['cells']['legacy_a|stack|legacy_b-item|measured'], {'value':'99','locked':True})
        self.assertEqual(self.store.get_state('sn_aliases')['legacy_b'], 'legacy_a')
        self.assertEqual(self.store.sn_migration_preview()['duplicates'], [])

    def test_legacy_merge_does_not_replace_explicit_target_choice_with_other_override(self):
        self.seed_duplicates()
        group, = self.store.sn_migration_preview()['duplicates']
        self.store.merge_sn_parents(self.SN, 'legacy_a', {f:'legacy_a' for f in group['conflicts']})
        row, = self.rows()
        self.assertEqual(row['manufacturer'], 'factory A')
        cells = self.store.get_state('overrides')['cells']
        effective = cells.get('legacy_a|parent|0|manufacturer', {}).get('value', row['manufacturer'])
        self.assertEqual(effective, 'factory A', 'A rejected source override must not override the explicit choice')

    def test_cancellation_before_import_writes_nothing(self):
        self.store.cancelled = lambda: True
        report = self.store.import_reports([self.report])
        with patch('slice_library.process_group') as process:
            images = import_images(self.store, [self.ls, self.via])
        process.assert_not_called()
        for summary in (report, images):
            self.assertTrue(summary['cancelled'])
            self.assertEqual(summary['imported'], 0)
            self.assertEqual(summary['failed'], [])
        self.assertEqual(self.rows(), [])
        for table in ('sources', 'attachments', 'report_sources'):
            self.assertEqual(self.store.conn.execute('SELECT count(*) FROM '+table).fetchone()[0], 0)
        self.assertEqual(self.store.get_state('import_problems', {}), {})
        self.assertFalse(self.store.conn.in_transaction)

    def test_cancellation_between_image_groups_keeps_completed_group(self):
        stopped = []
        self.store.cancelled = lambda: bool(stopped)
        def recognize(paths,guides=None):
            result = self.recognize(paths)
            stopped.append(True)
            return result
        with patch('slice_library.process_group', side_effect=recognize) as process:
            result = import_images(self.store, [self.ls, self.via])
        self.assertTrue(result['cancelled'])
        self.assertEqual(result['imported'], 1)
        self.assertEqual(result['failed'], [])
        self.assertEqual(process.call_count, 1)
        row, = self.rows()
        self.assertEqual(len(row['image_stack_tables']), 1)
        self.assertEqual(row.get('image_via_tables', []), [])
        self.assertFalse(self.store.conn.in_transaction)
        self.store.cancelled = lambda: False
        self.import_image(self.via)
        self.assertEqual(len(self.rows()[0]['image_via_tables']), 1)

    def test_cancellation_between_reports_keeps_completed_report(self):
        other = self.base/'second.xlsx'
        workbook(other, code=CODE.replace(self.SN, 'GC202401-101'))
        stopped = []
        self.store.cancelled = lambda: bool(stopped)
        def progress(event):
            if event['phase'] == '报告已处理':
                stopped.append(True)
        self.store.progress = progress
        result = self.store.import_reports([self.report, other])
        self.assertTrue(result['cancelled'])
        self.assertEqual(result['imported'], 1)
        self.assertEqual(result['failed'], [])
        row, = self.rows()
        self.assertEqual(row['sn_code'], self.SN)
        source, = self.store.report_sources(row['row_id'])
        self.assertEqual(self.store.checked(source['path']).read_bytes(), self.report.read_bytes())
        self.assertTrue(source['markdown_available'])
        self.assertFalse(self.store.conn.in_transaction)

    def test_no_sn_report_stages_original_then_retries(self):
        path = self.base/'plain.xlsx'
        workbook(path, code='board')
        result = self.store.import_reports([path])
        self.assertEqual(result['pending'], 1)
        self.assertEqual(result['failed'], [])
        self.assertEqual(self.rows(), [])
        problem, = self.store.get_state('import_problems').values()
        staged = self.store.checked(problem['path'])
        self.assertEqual(staged.read_bytes(), path.read_bytes())
        path.unlink()
        result = self.store.retry_import_problem(problem['problem_id'], sn=self.SN)
        self.assertEqual(result['imported'], 1)
        self.assertEqual(result['failed'], [])
        self.assertEqual(self.rows()[0]['sn_code'], self.SN)
        self.assertEqual(self.store.get_state('import_problems'), {})
        self.assertFalse(staged.exists())
        self.assertIsNone(self.store.import_sn_override)

    def test_no_sn_image_stages_then_retries_to_existing_parent(self):
        self.store.import_reports([self.report])
        rid = self.rows()[0]['row_id']
        path = self.base/'board-Via-B1.jpg'
        Image.new('RGB', (200, 200), (80, 20, 90)).save(path)
        result = import_images(self.store, [path])
        self.assertEqual(result['pending'], 1)
        problem, = self.store.get_state('import_problems').values()
        self.assertEqual(self.store.checked(problem['path']).read_bytes(), path.read_bytes())
        path.unlink()
        with patch('slice_library.process_group', side_effect=self.recognize):
            result = self.store.retry_import_problem(problem['problem_id'], rid=rid)
        self.assertEqual(result['failed'], [])
        self.assertEqual(result['imported'], 1)
        row, = self.rows()
        self.assertEqual(row['row_id'], rid)
        self.assertEqual(len(row['image_via_tables']), 1)
        self.assertEqual(self.store.get_state('import_problems'), {})

    def test_cancelled_problem_retry_preserves_staged_original(self):
        path = self.base/'plain.xlsx'
        workbook(path, code='board')
        self.store.import_reports([path])
        problem, = self.store.get_state('import_problems').values()
        staged = self.store.checked(problem['path'])
        self.store.cancelled = lambda: True
        result = self.store.retry_import_problem(problem['problem_id'], sn=self.SN)
        self.assertTrue(result['cancelled'])
        self.assertIn(problem['problem_id'], self.store.get_state('import_problems'))
        self.assertEqual(staged.read_bytes(), path.read_bytes())
        self.assertEqual(self.rows(), [])


    def test_pending_image_retry_keeps_the_whole_group_together(self):
        paths=[]
        for n in (1,2):
            p=self.base/f'UNKNOWN-LS-L10-A{n}.png';Image.new('RGB',(200,200),(n*40,20,10)).save(p);paths.append(p)
        result=import_images(self.store,paths);self.assertEqual(result['pending'],1)
        problem=next(iter(self.store.get_state('import_problems').values()))
        self.assertEqual(len(problem['files']),2)
        with patch('slice_library.process_group',side_effect=self.recognize) as process:
            value=self.store.retry_import_problem(problem['problem_id'],sn=self.SN)
        self.assertEqual(value['failed'],[]);self.assertEqual(len(process.call_args[0][0]),2)
        self.assertEqual(len(self.rows()),1);self.assertEqual(len(self.rows()[0]['image_stack_tables'][0]['files']),2)

    def test_same_sn_same_filename_from_other_database_retains_both_contents(self):
        self.store.import_reports([self.report]);folder=self.base/'remote';folder.mkdir();path=folder/self.report.name
        workbook(path,measured='91')
        with LibraryContext(self.base/'remote_app') as remote:
            remote.import_reports([path]);bundle=self.base/'remote.zip';remote.export_bundle(bundle)
        self.store.import_bundle(bundle)
        self.assertEqual(len(self.rows()),2)
        sources=[s for row in self.rows() for s in self.store.report_sources(row['row_id'])];self.assertEqual(len(sources),2)
        self.assertEqual({digest(s['absolute_path']) for s in sources},{digest(self.report),digest(path)})
        self.assertTrue(all(s['markdown_available'] for s in sources))

    def test_light_package_keeps_image_markdown_without_binary_originals(self):
        self.import_image(self.ls);bundle=self.base/'light.zip';self.store.export_bundle(bundle,'light')
        with LibraryContext(self.base/'restored') as remote:
            remote.import_bundle(bundle);row=remote.dataset()['rows'][0]
            file=next(iter(row['image_stack_tables'][0]['files'].values()));original=remote.checked(file['path'])
            self.assertFalse(original.exists());self.assertTrue((original.parent.parent/'extracted/document.md').is_file())

    def test_assign_sn_moves_existing_catalog_and_keeps_original_ids(self):
        self.store.import_reports([self.report]);row=self.rows()[0];rid=row['row_id']
        self.store.assign_sn(rid,'GC202511-00099')
        self.assertTrue(self.store.report_folder(rid).name.startswith('GC202511-00099_'))
        self.assertEqual(self.store.sn_parents()['GC202511-00099'],[rid])
        self.assertTrue(all(s['available'] for s in self.store.report_sources(rid)))

    def test_multiple_same_sn_reports_do_not_block_more_reports_or_images(self):
        second=self.base/'second.xlsx';third=self.base/'third.xlsx'
        workbook(second,measured='75');workbook(third,measured='81')
        result=self.store.import_reports([self.report,second,third]);self.assertEqual(result['failed'],[])
        self.assertEqual(len(self.rows()),3);self.assertTrue(all(len(self.store.report_sources(r['row_id']))==1 for r in self.rows()))
        self.store.choose_import_parent=lambda info,candidates:'__new__'
        images=self.import_image(self.ls);self.assertEqual(images['pending'],0)
        self.assertEqual(len(self.rows()),4)
        self.assertEqual(len({self.store.report_folder(r['row_id']) for r in self.rows()}),4)

    def test_explicit_merge_only_combines_compared_records(self):
        second=self.base/'second.xlsx';third=self.base/'third.xlsx'
        workbook(second,measured='75');workbook(third,measured='81')
        self.store.import_reports([self.report,second,third]);rows=self.rows();ids=[r['row_id'] for r in rows]
        unchanged=json.loads(self.store.conn.execute('SELECT data FROM reports WHERE id=?',(ids[2],)).fetchone()[0])
        preview=self.store.sn_migration_preview(ids[:2])['duplicates'][0]
        choices={field:ids[0] for field in preview['conflicts']}
        self.store.merge_sn_parents(self.SN,ids[0],choices,report_ids=ids[:2])
        self.assertEqual(len(self.rows()),2);self.assertEqual(len(self.store.report_sources(ids[0])),2)
        self.assertEqual(json.loads(self.store.conn.execute('SELECT data FROM reports WHERE id=?',(ids[2],)).fetchone()[0]),unchanged)

    def test_reimport_backup_respects_user_confirmed_merge_aliases(self):
        second=self.base/'second.xlsx';workbook(second,measured='75')
        self.store.import_reports([self.report,second]);ids=[r['row_id'] for r in self.rows()]
        bundle=self.base/'before_merge.zip';self.store.export_bundle(bundle)
        preview=self.store.sn_migration_preview(ids)['duplicates'][0]
        self.store.merge_sn_parents(self.SN,ids[0],{field:ids[0] for field in preview['conflicts']},report_ids=ids)
        self.store.import_bundle(bundle)
        self.assertEqual(len(self.rows()),1)
        self.assertEqual(len(self.store.report_sources(ids[0])),2)
        self.assertEqual(self.store.report_sources(ids[1]),[])

    def test_ambiguous_image_requires_choice_then_can_change_parent_without_recognition(self):
        second=self.base/'second.xlsx';workbook(second,measured='75')
        self.store.import_reports([self.report,second]);ids=[r['row_id'] for r in self.rows()]
        pending=import_images(self.store,[self.ls]);self.assertEqual(pending['pending'],1);self.assertEqual(len(self.rows()),2)
        self.store.choose_import_parent=lambda info,candidates:ids[0]
        problem_id=pending['details'][0]['problem_id']
        from unittest.mock import patch
        from test_slice_images import fixture
        with patch('slice_library.process_group',side_effect=lambda paths,*args:fixture(paths[0])):
            imported=self.store.retry_import_problem(problem_id,rid=ids[0])
        gid=imported['groups'][0]['id']
        from slice_library import get_table,image_path
        table=get_table(self.store,ids[0],gid,False);item=table['rows'][0];file=next(iter(table['files'].values()))
        original=image_path(self.store,file);sha=digest(original)
        old_key=f"{ids[0]}|image_stack|{item['item_id']}|image_stack.measured"
        new_key=f"{ids[1]}|image_stack|{item['item_id']}|image_stack.measured"
        self.store.set_state('overrides',{'cells':{old_key:{'value':'33','locked':True}}});self.store.dataset(include_history=False)
        with patch('slice_library.process_group',side_effect=AssertionError('must not re-recognize')):
            self.store.move_image_group(ids[0],gid,ids[1])
        table=get_table(self.store,ids[1],gid,False);moved=image_path(self.store,next(iter(table['files'].values())))
        self.assertEqual(digest(moved),sha);self.assertFalse(original.exists())
        self.assertNotIn(old_key,self.store.get_state('overrides')['cells']);self.assertTrue(self.store.get_state('overrides')['cells'][new_key]['locked'])
        self.assertEqual(self.store.get_state('overrides')['cells'][new_key]['value'],'33')
        self.assertEqual(len(next(r for r in self.store.dataset(include_history=False)['rows'] if r['row_id']==ids[0])['image_stack_tables']),0)

    def test_move_group_save_failure_rolls_back_files_and_parent(self):
        second=self.base/'second.xlsx';workbook(second,measured='75');self.store.import_reports([self.report,second])
        ids=[r['row_id'] for r in self.rows()];self.store.choose_import_parent=lambda *_:ids[0]
        result=self.import_image(self.ls);gid=result['groups'][0]['id']
        from slice_library import get_table,image_path
        table=get_table(self.store,ids[0],gid);file=next(iter(table['files'].values()));path=image_path(self.store,file)
        with patch.object(self.store,'write_image_md',side_effect=RuntimeError('save failed')):
            with self.assertRaises(RuntimeError):self.store.move_image_group(ids[0],gid,ids[1])
        self.assertTrue(path.is_file());self.assertEqual(get_table(self.store,ids[0],gid),table)


class LibraryContext:
    def __init__(self,root):self.root=root
    def __enter__(self):
        self.store=LibraryStore(self.root,register=False)
        return self.store
    def __exit__(self,*args):self.store.close()


if __name__=='__main__':unittest.main()
