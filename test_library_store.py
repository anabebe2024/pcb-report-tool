"""Managed-library migration, merge, recovery and portability acceptance tests."""
import copy
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

from library_store import LibraryStore, digest, VERSION
from test_measurements import make_workbook
import pcb_report_app as gui


def workbook(path,code='GC202401-100-GDA6641MF评估板-BGA144',batch='20240101-01',measured='70'):
    make_workbook(path)
    with zipfile.ZipFile(path) as z:files={n:z.read(n) for n in z.namelist()}
    def text(ref,value):return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'
    header='<row r="3">'+text('A3','客户型号')+text('C3',code)+'</row>'
    header+='<row r="4">'+text('A4','生产型号')+text('C4','MODEL01')+'</row>'
    header+='<row r="5">'+text('A5','生产批次')+text('C5',batch)+'</row>'
    xml=files['xl/worksheets/sheet1.xml'].decode().replace('<sheetData>','<sheetData>'+header).replace('<t>70</t>',f'<t>{measured}</t>')
    files['xl/worksheets/sheet1.xml']=xml.encode()
    with zipfile.ZipFile(path,'w') as z:
        for n,b in files.items():z.writestr(n,b)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        root=Path(r'E:\AI_TempFile\pcb_library_tests');root.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=root);self.base=Path(self.temp.name)
        self.inputs=self.base/'inputs';self.inputs.mkdir()
        self.file=self.inputs/'report.xlsx';workbook(self.file)
        self.store=LibraryStore(self.base/'software')
        self.store.migrate_legacy(self.store.root/'pcb_report_dataset.json')

    def tearDown(self):
        if self.store:self.store.close()
        self.temp.cleanup()

    def import_one(self):
        result=self.store.import_reports([self.file])
        self.assertEqual(result['failed'],[])
        self.assertEqual(result['imported'],1)
        return self.store.dataset()['rows'][0]

    def test_import_is_managed_incremental_and_hash_deduplicated(self):
        row=self.import_one();sid=row['source_ids'][0]
        self.assertEqual(row['project_name'],'GDA6641MF')
        self.assertTrue(Path(row['source_pdf']).is_relative_to(self.store.root/'library'))
        source=self.store.source(sid)
        self.assertEqual(digest(source['absolute_path']),digest(self.file))
        md=self.store.checked(source['md_path']).read_text(encoding='utf-8')
        self.assertIn('C103',md);self.assertIn('F114',md);self.assertIn('覆盖导体',md)
        self.assertEqual(self.store.import_reports([self.file])['duplicate'],1)
        duplicate=self.inputs/'renamed.xlsx';shutil.copy2(self.file,duplicate)
        self.assertEqual(self.store.import_reports([duplicate])['duplicate'],1)
        other=self.base/'other';other.mkdir();second=other/'report.xlsx'
        workbook(second,batch='20240201-02',measured='75')
        self.assertEqual(self.store.import_reports([second])['imported'],1)
        self.assertEqual(len(self.store.dataset()['rows']),2)
        broken=self.inputs/'broken.xlsx';broken.write_bytes(b'not excel')
        self.assertEqual(len(self.store.import_reports([broken])['failed']),1)
        self.assertEqual(len(self.store.dataset()['rows']),2)
        shutil.rmtree(self.inputs)
        self.assertTrue(self.store.source(sid)['available'])
        moved=self.base/'moved';self.store.close();self.store=None
        shutil.copytree(self.base/'software',moved)
        self.store=LibraryStore(moved)
        self.assertTrue(Path(self.store.dataset()['rows'][0]['source_pdf']).is_relative_to(moved))
        self.assertTrue(self.store.source(sid)['available'])

    def test_same_report_preserves_distinct_source_tables(self):
        row=self.import_one()
        version=self.inputs/'second.xlsx';workbook(version,measured='75')
        result=self.store.import_reports([version]);self.assertEqual(result['failed'],[])
        rows=self.store.dataset()['rows'];self.assertEqual(len(rows),2)
        self.assertTrue(all(len(r['source_ids'])==1 for r in rows))
        self.assertTrue(all(len(r['hole_copper_tables'])==1 and len(r['solder_mask_tables'])==1 for r in rows))
        self.assertIn(row['row_id'],{r['row_id'] for r in rows})

    def test_shared_file_is_not_moved_while_another_report_uses_it(self):
        row=self.import_one();rid=row['row_id'];sid=row['source_ids'][0]
        with self.store.conn:
            record=self.store.conn.execute('SELECT * FROM reports WHERE id=?',(rid,)).fetchone()
            data=json.loads(record['data']);data['row_id']='shared_report'
            self.store.conn.execute('INSERT INTO reports VALUES(?,?,?,?,NULL,0)',('shared_report',row['project_id'],'shared_identity',json.dumps(data)))
            self.store.conn.execute('INSERT INTO report_sources VALUES(?,?,0)',('shared_report',sid))
        old=self.store.source(sid)['path']
        self.store.delete_reports([rid])
        self.assertEqual(self.store.source(sid)['path'],old)
        self.store.purge_reports([rid])
        self.assertTrue(self.store.source(sid)['available'])
        self.assertEqual(len(self.store.dataset()['rows']),1)

    def test_project_note_and_attachments_are_cleaned_by_permanent_delete(self):
        row=self.import_one();rid=row['row_id'];pid=row['project_id']
        self.store.save_note('project',pid,'project note')
        file=self.inputs/'project.txt';file.write_text('project attachment')
        self.store.add_attachment('project',pid,file)
        self.store.delete_reports([rid])
        files=[self.store.checked(r[0]) for r in self.store.conn.execute('SELECT path FROM attachments UNION ALL SELECT path FROM notes')]
        self.assertTrue(all(p.exists() for p in files))
        self.store.purge_reports([rid])
        self.assertFalse(any(p.exists() for p in files))

    def test_merge_same_content_different_source_ids_does_not_duplicate_measurements(self):
        row=self.import_one();sid=row['source_ids'][0];rid=row['row_id']
        original=self.base/'original.zip';self.store.export_bundle(original)
        remote=LibraryStore(self.base/'alias')
        try:
            remote.import_bundle(original)
            alternate='legacy_source_id'
            with remote.conn:
                source=dict(remote.conn.execute('SELECT * FROM sources WHERE id=?',(sid,)).fetchone())
                source['id']=alternate
                remote.conn.execute('PRAGMA defer_foreign_keys=ON')
                remote.conn.execute('UPDATE sources SET id=? WHERE id=?',(alternate,sid))
                remote.conn.execute('UPDATE report_sources SET source_id=? WHERE source_id=?',(alternate,sid))
                data=json.loads(remote.conn.execute('SELECT data FROM reports WHERE id=?',(rid,)).fetchone()[0])
                for kind in ('hole_copper_tables','solder_mask_tables'):
                    for table in data[kind]:
                        table['source_id']=alternate;table['table_id']='remote_'+table['table_id']
                        for item in table['rows']:item['item_id']='remote_'+item['item_id']
                remote.conn.execute('UPDATE reports SET data=? WHERE id=?',(json.dumps(data),rid))
            package=self.base/'alias.zip';remote.export_bundle(package)
            self.store.import_bundle(package)
            after=self.store.dataset()['rows'][0]
            self.assertEqual(after['source_ids'],[sid])
            self.assertEqual(len(after['hole_copper_tables']),1)
            self.assertEqual(len(after['solder_mask_tables']),1)
        finally:remote.close()

    def test_light_full_merge_relink_notes_and_attachment(self):
        row=self.import_one();rid=row['row_id'];sid=row['source_ids'][0]
        note='人工备注，迁移不丢失'
        self.store.save_note('report',rid,note)
        attachment=self.inputs/'note.txt';attachment.write_text('附件内容',encoding='utf-8')
        aid=self.store.add_attachment('report',rid,attachment)
        key=f'{rid}|parent|0|manufacturer'
        self.store.save_overrides({'cells':{key:{'value':'人工厂家','locked':True}}})
        light=self.base/'light.zip';full=self.base/'full.zip'
        self.store.export_bundle(light,'light');self.store.export_bundle(full,'full')
        with zipfile.ZipFile(light) as z:
            self.assertFalse(any('/originals/' in n or '/attachments/' in n for n in z.namelist()))
            self.assertTrue(any(n.endswith('document.md') for n in z.namelist()))
        remote=LibraryStore(self.base/'remote')
        try:
            remote.import_bundle(light)
            self.assertEqual(len(remote.dataset()['rows']),1)
            self.assertFalse(remote.source(sid)['available'])
            self.assertTrue(remote.source(sid)['markdown_available'])
            self.assertEqual(remote.get_note('report',rid),note)
            self.assertFalse(remote.checked(remote.conn.execute('SELECT path FROM attachments WHERE id=?',(aid,)).fetchone()[0]).exists())
            overrides=remote.get_state('overrides',{});overrides['cells'][key]['value']='本机优先'
            remote.save_overrides(overrides)
            self.assertEqual(remote.bundle_preview(full)['edit_conflicts'],1)
            remote.import_bundle(full)
            self.assertEqual(remote.get_state('overrides',{})['cells'][key]['value'],'本机优先')
            self.assertTrue(remote.source(sid)['available'])
            self.assertTrue(remote.checked(remote.conn.execute('SELECT path FROM attachments WHERE id=?',(aid,)).fetchone()[0]).exists())
            remote.import_bundle(full)
            self.assertEqual(len(remote.dataset()['rows']),1)
        finally:remote.close()

    def test_delete_restore_purge_tombstones(self):
        row=self.import_one();rid=row['row_id'];sid=row['source_ids'][0]
        self.store.save_note('report',rid,'保留备注')
        attachment=self.inputs/'note.txt';attachment.write_text('attachment')
        self.store.add_attachment('report',rid,attachment)
        self.store.delete_reports([rid])
        self.assertEqual(len(self.store.dataset()['rows']),0)
        self.assertIn('library/trash/',self.store.source(sid)['path'])
        self.assertEqual(self.store.import_reports([self.file])['recycled'],1)
        result=self.store.import_reports([self.file],allow_deleted=True)
        self.assertEqual(result['failed'],[])
        self.assertEqual(len(self.store.dataset()['rows']),1)
        self.store.restore_reports([rid])
        self.assertEqual(len(self.store.dataset()['rows']),1)
        self.assertTrue(self.store.source(sid)['available'])
        self.assertEqual(self.store.get_note('report',rid),'保留备注')
        self.store.delete_reports([rid]);self.store.purge_reports([rid])
        self.assertIsNone(self.store.source(sid))
        self.assertEqual(self.store.import_reports([self.file])['recycled'],1)
        self.assertEqual(self.store.import_reports([self.file],True)['failed'],[])
        self.assertEqual(len(self.store.dataset()['rows']),1)

    def test_refresh_keeps_locked_fields_manual_rows_and_notes(self):
        row=self.import_one();rid=row['row_id']
        overrides={'cells':{f'{rid}|parent|0|manufacturer':{'value':'锁定厂家','locked':True},
                            f'{rid}|parent|0|pcb_type':{'value':'临时类型','locked':False}},
                   'manual_rows':{rid+'|stack':[{'item_id':'user_row','row_label':'人工层','layer_type':'metal','measured':'42','unit':'um'}]}}
        self.store.save_overrides(overrides)
        self.store.save_note('report',rid,'用户修订')
        result=self.store.refresh();self.assertEqual(result['failed'],[])
        state=self.store.get_state('overrides',{})
        self.assertIn(f'{rid}|parent|0|manufacturer',state['cells'])
        self.assertNotIn(f'{rid}|parent|0|pcb_type',state['cells'])
        self.assertEqual(state['manual_rows'][rid+'|stack'][0]['item_id'],'user_row')
        self.assertEqual(self.store.get_note('report',rid),'用户修订')

    def test_full_backup_roundtrip_retains_recycle_bin(self):
        row=self.import_one();rid=row['row_id']
        self.store.save_note('report',rid,'trash note');self.store.delete_reports([rid])
        full=self.base/'with_trash.zip';light=self.base/'without_trash.zip'
        self.store.export_bundle(full,'full',True);self.store.export_bundle(light,'light',True)
        remote=LibraryStore(self.base/'trash_restore')
        try:
            remote.import_bundle(full)
            self.assertEqual(remote.dataset()['rows'],[])
            note=remote.conn.execute("SELECT path FROM notes WHERE owner_kind='report'").fetchone()[0]
            self.assertTrue(note.startswith('library/trash/'))
            self.assertTrue(remote.checked(note).is_file())
            remote.restore_reports([rid]);self.assertEqual(len(remote.dataset()['rows']),1)
            self.assertEqual(remote.get_note('report',rid),'trash note')
        finally:remote.close()
        with self.store.read_bundle(light) as (incoming,_):self.assertEqual(incoming.conn.execute('SELECT COUNT(*) FROM reports').fetchone()[0],0)

    def test_sqlite_and_file_rollback_and_crash_recovery(self):
        marker=self.store.root/'library'/'marker.txt'
        with self.assertRaises(RuntimeError):
            with self.store.transaction() as tx:
                tx.write(marker,'created')
                self.store.conn.execute("INSERT INTO projects VALUES('failure','failure','library/failure')")
                raise RuntimeError('模拟提交失败')
        self.assertFalse(marker.exists())
        self.assertIsNone(self.store.conn.execute("SELECT 1 FROM projects WHERE id='failure'").fetchone())
        from library_store import FileTransaction
        tx=FileTransaction(self.store);tx.write(marker,'uncommitted')
        # Equivalent to process interruption before the SQLite commit marker.
        self.store.recover();self.assertFalse(marker.exists())
        self.assertFalse(self.store.journal.exists())

    def test_rename_moves_files_without_changing_ids(self):
        row=self.import_one();sid=row['source_ids'][0];rid=row['row_id'];pid=row['project_id']
        self.store.save_note('project',pid,'项目备注')
        self.store.rename_project(pid,'新项目名称')
        updated=self.store.dataset()['rows'][0]
        self.assertEqual(updated['row_id'],rid);self.assertEqual(updated['source_ids'],[sid])
        self.assertIn('新项目名称',updated['source_pdf'])
        self.assertTrue(self.store.source(sid)['available'])
        self.assertEqual(self.store.get_note('project',pid),'项目备注')

    def test_replace_backup_and_corrupt_package_no_changes(self):
        row=self.import_one();full=self.base/'full.zip';self.store.export_bundle(full)
        newer=self.inputs/'new.xlsx';workbook(newer,code='GC202405-101-GDA6641MF评估板',batch='20240501-02')
        self.store.import_reports([newer]);self.assertEqual(len(self.store.dataset()['rows']),2)
        self.store.import_bundle(full,replace=True)
        self.assertEqual(len(self.store.dataset()['rows']),1)
        self.assertTrue(list((self.store.root/'backups').glob('before_restore*.zip')))
        corrupt=self.base/'corrupt.zip'
        with zipfile.ZipFile(full) as src,zipfile.ZipFile(corrupt,'w') as dst:
            for name in src.namelist():dst.writestr(name,b'wrong' if '/originals/' in name else src.read(name))
        with self.assertRaises(ValueError):self.store.import_bundle(corrupt,True)
        self.assertEqual(len(self.store.dataset()['rows']),1)
        self.assertTrue(self.store.source(row['source_ids'][0])['available'])

    def test_light_original_relink_verifies_hash(self):
        row=self.import_one();sid=row['source_ids'][0];light=self.base/'light.zip';self.store.export_bundle(light,'light')
        remote=LibraryStore(self.base/'relink')
        try:
            remote.import_bundle(light)
            bad=self.inputs/'bad.xlsx';workbook(bad,measured='99')
            with self.assertRaises(ValueError):remote.relink_source(sid,bad)
            self.assertFalse(remote.source(sid)['available'])
            self.assertEqual(remote.import_reports([self.file])['restored_files'],1)
            self.assertTrue(remote.source(sid)['available'])
        finally:remote.close()

    def test_legacy_migration_and_gui_edits_use_sqlite(self):
        legacy=self.base/'legacy';legacy.mkdir()
        source_data=self.store._parse(self.file,'old_file')[0]
        rid=source_data['row_id'];source_data.update(project_name='BGA144',source_pdf=str(self.file),source_files=[str(self.file)])
        for kind in ('hole_copper_tables','solder_mask_tables'):
            for table in source_data[kind]:table['source_file']=str(self.file)
        data=legacy/'pcb_report_dataset.json';data.write_text(json.dumps({'schema_version':2,'source_root':str(self.inputs),'rows':[source_data]}),encoding='utf-8')
        key=f'{rid}|parent|0|manufacturer'
        overrides=legacy/'pcb_report_user_overrides.json';overrides.write_text(json.dumps({'cells':{key:{'value':'保留厂家','locked':True}}}),encoding='utf-8')
        before=data.read_bytes()
        with patch.object(gui,'dataset_path',return_value=data):
            app=gui.PcbReportApp();app.withdraw();app.update()
            # This case checks JSON-to-SQLite migration, not the separate SN upgrade worker.
            app.store.set_state('sn_migration_checked',True)
            try:
                self.assertEqual(app.rows[0]['manufacturer'],'保留厂家')
                self.assertEqual(app.rows[0]['project_name'],'GDA6641MF')
                self.assertEqual(data.read_bytes(),before)
                self.assertTrue(list((legacy/'backups').glob('legacy_before*.zip')))
                self.assertTrue(app.store.source(app.rows[0]['source_ids'][0])['available'])
                app._set_cell_value(0,'manufacturer','新厂家');app._save_overrides();app._reload_data()
                self.assertEqual(app.rows[0]['manufacturer'],'新厂家')
                self.assertEqual(json.loads(overrides.read_text())['cells'][key]['value'],'保留厂家')
                app._switch_view('hole');app._open_project_resources();app._open_statistics_window();app.update()
                self.assertEqual(app._selected_file_id(),app.rows[0]['source_ids'][0])
            finally:app.destroy()

    def test_empty_gui_background_import_and_light_export(self):
        folder=self.base/'empty_ui';folder.mkdir()
        path=folder/'pcb_report_dataset.json'
        with patch.object(gui,'dataset_path',return_value=path):
            app=gui.PcbReportApp();app.update()
            def pump():
                deadline=time.monotonic()+10
                while getattr(app,'_busy',False) and time.monotonic()<deadline:app.update();time.sleep(.01)
                self.assertFalse(getattr(app,'_busy',False))
            try:
                self.assertEqual(app.rows,[])
                results=[]
                app._run_library_task('导入测试',lambda store:store.import_reports([self.file]),results.append)
                pump();self.assertEqual(results[0]['imported'],1)
                self.assertEqual(len(app.rows),1)
                self.assertFalse(path.exists())
                app._switch_view('hole');app.selection={app._cell_key(0,'hole.c3')}
                with patch('managed_library_ui.os.startfile') as opened:
                    app._open_source_file()
                    opened.assert_called_once_with(app.store.source(app._selected_file_id())['absolute_path'])
                app._open_project_resources();app.update()
                resource=[w for w in app.winfo_children() if isinstance(w,gui.tk.Toplevel) and hasattr(w,'save_pending_note')][0]
                text=[w for w in resource.winfo_children() if isinstance(w,gui.tk.Text)][0]
                text.insert('1.0','未点击保存也不能丢的备注')
                package=self.base/'gui_light.zip'
                with patch('managed_library_ui.filedialog.asksaveasfilename',return_value=str(package)),patch('managed_library_ui.messagebox.showinfo'):
                    app._export_database()
                    export=[w for w in app.winfo_children() if isinstance(w,gui.tk.Toplevel) and w.title()=='导出数据库 / 提取数据'][0]
                    radios=[w for w in export.winfo_children() if isinstance(w,gui.ttk.Radiobutton)]
                    radios[1].invoke()
                    [w for w in export.winfo_children() if isinstance(w,gui.ttk.Button)][0].invoke()
                    pump()
                with app.store.read_bundle(package) as (incoming,manifest):
                    self.assertEqual(manifest['package_type'],'light')
                    self.assertEqual(incoming.get_note('report',app.rows[0]['row_id']),'未点击保存也不能丢的备注')
            finally:app.destroy()


if __name__=='__main__':unittest.main(verbosity=2)
