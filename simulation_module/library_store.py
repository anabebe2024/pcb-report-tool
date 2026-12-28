"""Portable SQLite catalogue and project-owned files. No external services."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from contextlib import contextmanager, nullcontext, closing
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

import excel_dataset_builder as builder
from measurement_data import KINDS, stable_id, extract_measurements
from sn_library import SNLibraryMixin, sn_values
from file_io import digest
from measurement_contracts import report_issues,require

VERSION = 5
VIEW_CACHE_VERSION = 3
APP_VERSION = 'v15.8.7'
REGISTRY = {}
LEGACY_NAMES = {"pcb_report_dataset.json":"dataset", "pcb_report_user_overrides.json":"overrides",
                "pcb_ounce_thresholds.json":"ounce", "pcb_view_settings.json":"view"}
TABLES = ("projects", "reports", "sources", "report_sources", "attachments", "notes", "state", "tombstones")


def now():
    return datetime.now().isoformat(timespec="seconds")


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def clean(value):
    if isinstance(value, dict):
        return {k:clean(v) for k,v in value.items() if k != "_table"}
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value


def safe_name(value):
    text=re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(value)).strip(' .')[:48] or '未命名'
    if re.fullmatch(r'CON|PRN|AUX|NUL|COM\d|LPT\d',text,re.I):text='_'+text
    return text


def lookup(path):
    return REGISTRY.get(str(Path(path).parent.resolve()))


def legacy_read(path):
    store=lookup(path)
    name=LEGACY_NAMES.get(Path(path).name)
    if not store or not name:return None
    return store.dataset() if name=="dataset" else store.get_state(name,{})


def legacy_write(path,value):
    store=lookup(path);name=LEGACY_NAMES.get(Path(path).name)
    if not store or not name:return False
    if name=="dataset":raise RuntimeError("业务数据请通过项目文件库导入，不可覆盖 SQLite 数据库")
    store.set_state(name,value)
    return True


class FileTransaction:
    """An on-disk undo journal bridges SQLite transactions and filesystem changes."""
    def __init__(self,store):
        self.store=store;self.id=uuid.uuid4().hex
        self.folder=store.root/'data'/'.transactions'/self.id
        self.folder.mkdir(parents=True)
        self.ops=[]

    def record(self,operation):
        self.ops.append(operation)
        value={"id":self.id,"folder":self.folder.relative_to(self.store.root).as_posix(),"ops":self.ops}
        temp=self.store.journal.with_suffix('.tmp')
        with temp.open('w',encoding='utf-8') as handle:
            handle.write(encode(value));handle.flush();os.fsync(handle.fileno())
        os.replace(temp,self.store.journal)

    def write(self,target,data):
        target=self.store.checked(target)
        target.parent.mkdir(parents=True,exist_ok=True)
        backup=None
        if target.exists():
            backup=self.folder/f'before_{len(self.ops)}'
            shutil.copy2(target,backup)
        self.record({"type":"write","target":self.store.relative(target),"backup":self.store.relative(backup) if backup else None})
        temp=self.folder/f'write_{len(self.ops)}'
        if isinstance(data,Path):shutil.copyfile(data,temp)
        else:temp.write_bytes(data if isinstance(data,bytes) else data.encode('utf-8'))
        os.replace(temp,target)

    def move(self,src,dst):
        src=self.store.checked(src);dst=self.store.checked(dst)
        if not src.exists():return
        if dst.exists():raise FileExistsError(dst)
        dst.parent.mkdir(parents=True,exist_ok=True)
        self.record({"type":"move","source":self.store.relative(src),"target":self.store.relative(dst)})
        os.replace(src,dst)


class LibraryStore(SNLibraryMixin):
    def __init__(self,root,register=True):
        self.root=Path(root).resolve()
        (self.root/'data').mkdir(parents=True,exist_ok=True)
        self.db_path=self.root/'data'/'pcb_library.sqlite'
        self.journal=self.root/'data'/'pending_operations.json'
        self.conn=sqlite3.connect(self.db_path,timeout=30)
        self.conn.row_factory=sqlite3.Row
        self.conn.execute('PRAGMA journal_mode=DELETE')
        self.conn.execute('PRAGMA foreign_keys=ON')
        self.conn.executescript('''
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT NOT NULL,folder TEXT NOT NULL UNIQUE);
        CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),identity TEXT NOT NULL,data TEXT NOT NULL,deleted TEXT,purged INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY,sha256 TEXT UNIQUE,name TEXT NOT NULL,original_path TEXT,path TEXT NOT NULL,md_path TEXT NOT NULL,md_sha256 TEXT);
        CREATE TABLE IF NOT EXISTS report_sources(report_id TEXT REFERENCES reports(id),source_id TEXT REFERENCES sources(id),ordinal INTEGER,PRIMARY KEY(report_id,source_id));
        CREATE TABLE IF NOT EXISTS attachments(id TEXT PRIMARY KEY,owner_kind TEXT NOT NULL,owner_id TEXT NOT NULL,name TEXT NOT NULL,path TEXT NOT NULL,sha256 TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS notes(owner_kind TEXT,owner_id TEXT,text TEXT NOT NULL,path TEXT NOT NULL,PRIMARY KEY(owner_kind,owner_id));
        CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tombstones(kind TEXT,key TEXT,PRIMARY KEY(kind,key));
        ''')
        version=self.conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if version and int(version[0])>VERSION:
            self.conn.close()
            raise ValueError('数据库版本高于软件，请先升级软件')
        if version and int(version[0])<VERSION:
            backup_dir=self.root/'backups';backup_dir.mkdir(exist_ok=True)
            self.conn.commit()
            with closing(sqlite3.connect(backup_dir/f'before_image_schema_{datetime.now():%Y%m%d_%H%M%S_%f}.sqlite')) as backup:self.conn.backup(backup)
            self.conn.execute("UPDATE meta SET value=? WHERE key='schema_version'",(str(VERSION),))
        self.conn.execute("INSERT OR IGNORE INTO meta VALUES('schema_version',?)",(str(VERSION),))
        self.conn.commit()
        self.recover()
        self.registered=register
        if register:REGISTRY[str(self.root)]=self

    def close(self):
        if REGISTRY.get(str(self.root)) is self:REGISTRY.pop(str(self.root),None)
        self.conn.close()

    def checked(self,path):
        path=Path(path)
        path=(self.root/path).resolve() if not path.is_absolute() else path.resolve()
        if not path.is_relative_to(self.root):raise ValueError(f'文件库路径超出软件目录: {path}')
        return path

    def relative(self,path):
        return self.checked(path).relative_to(self.root).as_posix()

    def recover(self):
        if not self.journal.exists():return
        journal=json.loads(self.journal.read_text(encoding='utf-8'))
        marker=self.conn.execute("SELECT value FROM meta WHERE key='last_transaction'").fetchone()
        if not marker or marker[0]!=journal['id']:
            for op in reversed(journal['ops']):
                target=self.checked(op['target'])
                if op['type']=='move':
                    source=self.checked(op['source'])
                    if target.exists() and not source.exists():source.parent.mkdir(parents=True,exist_ok=True);os.replace(target,source)
                elif op.get('backup'):
                    backup=self.checked(op['backup'])
                    if backup.exists():target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(backup,target)
                elif target.is_file():target.unlink()
        folder=self.checked(journal['folder'])
        if folder.is_dir():shutil.rmtree(folder)
        self.journal.unlink(missing_ok=True)

    @contextmanager
    def transaction(self):
        if self.journal.exists():self.recover()
        tx=FileTransaction(self)
        self.conn.execute('BEGIN IMMEDIATE')
        try:
            yield tx
            self.conn.execute("INSERT OR REPLACE INTO meta VALUES('last_transaction',?)",(tx.id,))
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            if self.journal.exists():self.recover()
            elif tx.folder.exists():shutil.rmtree(tx.folder)
            raise
        else:
            if self.journal.exists():self.recover()
            elif tx.folder.exists():shutil.rmtree(tx.folder)

    def get_state(self,key,default=None):
        row=self.conn.execute('SELECT value FROM state WHERE key=?',(key,)).fetchone()
        return json.loads(row[0]) if row else copy.deepcopy(default)

    def set_state(self,key,value):
        with self.conn:
            self.conn.execute('INSERT OR REPLACE INTO state VALUES(?,?)',(key,encode(clean(value))))

    def _state(self,key,value):
        self.conn.execute('INSERT OR REPLACE INTO state VALUES(?,?)',(key,encode(clean(value))))

    def _project(self,name):
        name=str(name or '未识别项目').strip()
        row=self.conn.execute('SELECT * FROM projects WHERE lower(name)=lower(?)',(name,)).fetchone()
        if row:return dict(row)
        pid=stable_id('project',name.casefold())
        folder=f'library/projects/{safe_name(name)}__{pid[:10]}'
        self.conn.execute('INSERT INTO projects VALUES(?,?,?)',(pid,name,folder))
        return {'id':pid,'name':name,'folder':folder}

    def report_folder(self,rid):
        entry=self.get_state('sn_catalog',{}).get(rid)
        if entry:return self.checked(entry['folder'])
        row=self.conn.execute('SELECT p.folder FROM reports r JOIN projects p ON p.id=r.project_id WHERE r.id=?',(rid,)).fetchone()
        if not row:raise KeyError(rid)
        return self.root/row[0]/'reports'/rid

    def source(self,file_id):
        row=self.conn.execute('SELECT * FROM sources WHERE id=?',(file_id,)).fetchone()
        if not row:return None
        result=dict(row)
        result['absolute_path']=str(self.checked(row['path']))
        result['available']=self.checked(row['path']).is_file()
        result['markdown_available']=self.checked(row['md_path']).is_file()
        return result

    def report_sources(self,rid):
        return [self.source(row[0]) for row in self.conn.execute('SELECT source_id FROM report_sources WHERE report_id=? ORDER BY ordinal',(rid,))]

    def source_fields(self,rid,project_id=None):
        if project_id is None:
            record=self.conn.execute('SELECT project_id FROM reports WHERE id=?',(rid,)).fetchone()
            if not record:raise KeyError(rid)
            project_id=record[0]
        sources=self.report_sources(rid)
        return dict(project_id=project_id,source_ids=[s['id'] for s in sources],
            source_files=[s['absolute_path'] for s in sources if s['available']],
            source_pdf=sources[0]['absolute_path'] if sources else '',
            review_md=str(self.checked(sources[0]['md_path'])) if sources else '',
            document_dir=str(self.report_folder(rid)),
            source_status='原件可用' if sources and all(s['available'] for s in sources) else '原件未提供或缺失')

    def dataset(self,include_deleted=False,include_history=True):
        if not include_history:
            if self.conn.in_transaction:raise RuntimeError('UI view must be loaded outside a transaction')
            self._upgrade_display_cache()
        self.normalize_sn_codes()
        self.normalize_board_types()
        rows=[]
        data='r.data'
        if not include_history:
            if self.conn.in_transaction:raise RuntimeError('UI view must be loaded outside a transaction')
            self.conn.executescript('''
                CREATE TABLE IF NOT EXISTS report_view_cache(report_id TEXT PRIMARY KEY,data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS image_group_view_cache(group_id TEXT PRIMARY KEY,report_id TEXT NOT NULL,data TEXT NOT NULL);
                CREATE TRIGGER IF NOT EXISTS invalidate_report_view_update AFTER UPDATE OF data ON reports
                BEGIN DELETE FROM report_view_cache WHERE report_id=NEW.id; END;
                CREATE TRIGGER IF NOT EXISTS invalidate_report_view_delete AFTER DELETE ON reports
                BEGIN DELETE FROM report_view_cache WHERE report_id=OLD.id; END;
                CREATE TRIGGER IF NOT EXISTS invalidate_image_group_view_update AFTER UPDATE OF data ON reports
                BEGIN DELETE FROM image_group_view_cache WHERE report_id=NEW.id; END;
                CREATE TRIGGER IF NOT EXISTS invalidate_image_group_view_delete AFTER DELETE ON reports
                BEGIN DELETE FROM image_group_view_cache WHERE report_id=OLD.id; END;
            ''')
            for key in ('image_stack_tables','image_via_tables'):
                data=f"json_set({data}, '$.{key}', json(COALESCE((SELECT json_group_array(json_remove(value,'$.history')) FROM json_each(r.data,'$.{key}')), '[]')))"
            missing=self.conn.execute(f"SELECT r.id,{data} FROM reports r WHERE r.purged=0 AND NOT EXISTS(SELECT 1 FROM report_view_cache c WHERE c.report_id=r.id AND json_extract(c.data,'$._view_cache_version')={VIEW_CACHE_VERSION})").fetchall()
            with self.conn:
                for rid,raw in missing:
                    item=json.loads(raw)
                    item['_view_cache_version']=VIEW_CACHE_VERSION
                    for key in ('image_stack_tables','image_via_tables'):
                        item[key]=[self._cache_image_group(rid,table) for table in item.get(key,[])]
                    self.conn.execute('INSERT OR REPLACE INTO report_view_cache VALUES(?,?)',(rid,encode(item)))
            data='(SELECT c.data FROM report_view_cache c WHERE c.report_id=r.id)'
        for record in self.conn.execute(f'SELECT r.id,r.project_id,{data} AS data,p.name FROM reports r JOIN projects p ON p.id=r.project_id WHERE r.purged=0 '+('' if include_deleted else 'AND r.deleted IS NULL')):
            item=json.loads(record['data']);item['project_id']=record['project_id'];item['project_name']=record['name']
            sources=self.report_sources(record['id'])
            item['source_ids']=[s['id'] for s in sources]
            item['source_files']=[s['absolute_path'] for s in sources if s['available']]
            item['source_pdf']=sources[0]['absolute_path'] if sources else ''
            item['review_md']=str(self.checked(sources[0]['md_path'])) if sources else ''
            item['document_dir']=str(self.report_folder(record['id']))
            item['source_status']='原件可用' if sources and all(s['available'] for s in sources) else '原件未提供或缺失'
            for key in KINDS.values():
                for table in item.get(key,[]):
                    source=self.source(table.get('source_id',''))
                    table['source_file']=source['absolute_path'] if source else ''
                    for child in table['rows']:child['source_file']=table['source_file'];child['source_id']=table.get('source_id','')
            rows.append(item)
        return {'schema_version':VERSION,'mode':'managed_library','rows':rows,'processed_documents':len(rows)}

    def _cache_image_group(self,rid,table):
        raw=encode(table)
        self.conn.execute('INSERT OR REPLACE INTO image_group_view_cache VALUES(?,?,?)',(table['table_id'],rid,raw))
        summary=json.loads(raw);summary['_ui_summary']=True
        return self._compact_image_summary(summary)

    def _compact_image_summary(self,summary):
        parts=[part for image in summary.get('result',{}).get('images',[]) for part in image.get('items',[])]
        parts.extend(part for row in summary.get('rows',[]) for part in row.get('observations',[]))
        parts.extend(summary.get('rows',[]))
        for part in parts:
            for field in ('contour_measurement','legacy_measurement','lines','localization_lines','_prepared_fit'):part.pop(field,None)
        return summary

    def _upgrade_display_cache(self):
        if not self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='report_view_cache'").fetchone():return
        ids=[r[0] for r in self.conn.execute("SELECT report_id FROM report_view_cache WHERE json_extract(data,'$._view_cache_version')=2")]
        # Version 2 is already normalized; compact its view instead of re-reading report histories.
        with self.conn:
            for rid in ids:
                item=json.loads(self.conn.execute('SELECT data FROM report_view_cache WHERE report_id=?',(rid,)).fetchone()[0])
                for kind in ('image_stack_tables','image_via_tables'):
                    for table in item.get(kind,[]):self._compact_image_summary(table)
                item['_view_cache_version']=VIEW_CACHE_VERSION
                self.conn.execute('UPDATE report_view_cache SET data=? WHERE report_id=?',(encode(item),rid))

    def _sn_code(self,item,rid=None,sources=(),overrides=None):
        cells=(overrides if overrides is not None else self.get_state('overrides',{})).get('cells',{})
        pcb=cells.get(f'{rid}|parent|0|pcb_code',{}).get('value',item.get('pcb_code',''))
        return builder.extract_sn_code(pcb,item.get('production_model',''),item.get('production_batch',''),
                                       *item.get('sn_sources',[]),*sources)

    def _uncached_normalization_filter(self):
        if not self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='report_view_cache'").fetchone():return ''
        # Only normalized records enter this cache; every raw-data update invalidates it.
        return f" AND NOT EXISTS(SELECT 1 FROM report_view_cache c WHERE c.report_id=reports.id AND json_extract(c.data,'$._view_cache_version')={VIEW_CACHE_VERSION})"

    def normalize_sn_codes(self):
        updates=[];changes=[]
        overrides=self.get_state('overrides',{})
        uncached=self._uncached_normalization_filter()
        for record in self.conn.execute("WITH candidates AS MATERIALIZED (SELECT id FROM reports WHERE purged=0"+uncached+") SELECT id,data FROM reports WHERE id IN(SELECT id FROM candidates) AND json_type(data,'$.sn_code') IS NULL"):
            item=json.loads(record['data'])
            if 'sn_code' in item:continue
            names=[s['name'] for s in self.report_sources(record['id'])]
            item['sn_code']=self._sn_code(item,record['id'],names,overrides)
            updates.append((encode(item),record['id']))
            changes.append({'report_id':record['id'],'new':item['sn_code']})
        if not updates:return
        if self.conn.in_transaction:raise RuntimeError('SN backfill requires a backup outside a transaction')
        folder=self.root/'backups';folder.mkdir(exist_ok=True)
        target=folder/f'before_sn_codes_{datetime.now():%Y%m%d_%H%M%S_%f}.sqlite'
        with closing(sqlite3.connect(target)) as backup:self.conn.backup(backup)
        with self.conn:
            self.conn.executemany('UPDATE reports SET data=? WHERE id=?',updates)
            history=self.get_state('sn_code_migration',[])
            history.append({'at':now(),'version':APP_VERSION,'changes':changes})
            self._state('sn_code_migration',history)

    def normalize_board_types(self):
        updates=[];changes=[]
        self.conn.create_function('_pcb_has_text',1,lambda value:bool(str(value or '').strip()),deterministic=True)
        uncached=self._uncached_normalization_filter()
        for record in self.conn.execute("WITH candidates AS MATERIALIZED (SELECT id FROM reports WHERE purged=0"+uncached+") SELECT id,data FROM reports WHERE id IN(SELECT id FROM candidates) AND (json_extract(data,'$.board_type_rule_version') IS NOT 1 OR NOT _pcb_has_text(json_extract(data,'$.pcb_type')))"):
            item=json.loads(record['data'])
            if item.get('board_type_rule_version')==1 and str(item.get('pcb_type') or '').strip():continue
            old=item.get('pcb_type')
            item['pcb_type']=builder.extract_board_type(item.get('pcb_code',''))
            item['board_type_rule_version']=1
            updates.append((encode(item),record['id']))
            if old!=item['pcb_type']:changes.append({'report_id':record['id'],'old':old,'new':item['pcb_type']})
        overrides=self.get_state('overrides',{})
        dirty=False
        for key,entry in overrides.get('cells',{}).items():
            if key.endswith('|parent|0|pcb_type') and not str(entry.get('value') or '').strip():
                entry['value']='应用板';dirty=True
                changes.append({'override':key,'new':'应用板','locked':entry.get('locked',False)})
        if not updates and not dirty:return
        if not self.conn.in_transaction:
            folder=self.root/'backups';folder.mkdir(exist_ok=True)
            target=folder/f'before_board_types_{datetime.now():%Y%m%d_%H%M%S_%f}.sqlite'
            with closing(sqlite3.connect(target)) as backup:self.conn.backup(backup)
        with (nullcontext() if self.conn.in_transaction else self.conn):
            self.conn.executemany('UPDATE reports SET data=? WHERE id=?',updates)
            if dirty:self._state('overrides',overrides)
            history=self.get_state('board_type_migration',[])
            history.append({'at':now(),'version':APP_VERSION,'changes':changes})
            self._state('board_type_migration',history)

    def save_overrides(self,value):
        overrides=clean(value)
        previous=self.get_state('overrides',{}).get('cells',{})
        from sn_library import normalize_sn
        for key,entry in overrides.get('cells',{}).items():
            if key.endswith('|parent|0|report_issue_date') and entry!=previous.get(key):
                date=builder.parse_report_date(entry.get('value',''))
                if str(entry.get('value') or '').strip() and not date:raise ValueError('报告出具时间请输入有效日期，例如2025-11-13或2025-11-13 09:30')
                entry['value']=date
            if key.endswith('|parent|0|sn_code') and entry!=previous.get(key):
                sn=normalize_sn(entry.get('value'));rid=key.split('|')[0]
                entry['value']=sn
        for key,entry in overrides.get('cells',{}).items():
            if key.endswith('|parent|0|pcb_type') and not str(entry.get('value') or '').strip():entry['value']='应用板'
        with self.transaction() as tx:
            for key,entry in overrides.get('cells',{}).items():
                parts=key.split('|')
                if len(parts)!=4 or parts[1:]!=['parent','0','project_name']:continue
                record=self.conn.execute('SELECT project_id FROM reports WHERE id=?',(parts[0],)).fetchone()
                if not record:continue
                project=self._project(entry.get('value',''))
                if project['id']!=record[0]:
                    old=self.report_folder(parts[0]);new=self.root/project['folder']/'reports'/parts[0]
                    if parts[0] not in self.get_state('sn_catalog',{}) and old.exists():self._move_tree(tx,old,new)
                    self.conn.execute('UPDATE reports SET project_id=? WHERE id=?',(project['id'],parts[0]))
            self._state('overrides',overrides)
            changed={key.split('|')[0] for key,entry in overrides.get('cells',{}).items() if key.endswith(('|parent|0|project_name','|parent|0|sn_code')) and entry!=previous.get(key)}
            for rid,entry in list(self.get_state('sn_catalog',{}).items()):
                if rid not in changed:continue
                record=self.conn.execute('SELECT p.name FROM reports r JOIN projects p ON p.id=r.project_id WHERE r.id=?',(rid,)).fetchone()
                if record:
                    sn=overrides.get('cells',{}).get(f'{rid}|parent|0|sn_code',{}).get('value',entry['sn'])
                    self.sync_sn_folder(rid,sn,record[0],tx)

    def _move_tree(self,tx,src,dst):
        old=self.relative(src);new=self.relative(dst)
        tx.move(src,dst)
        for table,fields in (('sources',('path','md_path')),('attachments',('path',)),('notes',('path',))):
            for field in fields:
                for record in self.conn.execute(f'SELECT rowid,{field} FROM {table}').fetchall():
                    path=record[1]
                    if path==old or path.startswith(old+'/'):
                        self.conn.execute(f'UPDATE {table} SET {field}=? WHERE rowid=?',(new+path[len(old):],record[0]))

    def rename_project(self,pid,name):
        name=str(name).strip()
        if not name:raise ValueError('项目名称不能为空')
        duplicate=self.conn.execute('SELECT id FROM projects WHERE lower(name)=lower(?) AND id!=?',(name,pid)).fetchone()
        if duplicate:raise ValueError('已有同名项目，请通过父级项目名单元格将报告归入该项目')
        with self.transaction() as tx:
            row=self.conn.execute('SELECT folder FROM projects WHERE id=?',(pid,)).fetchone()
            if not row:raise KeyError(pid)
            folder=f'library/projects/{safe_name(name)}__{pid[:10]}'
            if row[0]!=folder and self.checked(row[0]).exists():self._move_tree(tx,self.checked(row[0]),self.checked(folder))
            self.conn.execute('UPDATE projects SET name=?,folder=? WHERE id=?',(name,folder,pid))
            for rid, in self.conn.execute('SELECT id FROM reports WHERE project_id=?',(pid,)).fetchall():
                entry=self.get_state('sn_catalog',{}).get(rid)
                if entry:self.sync_sn_folder(rid,entry['sn'],name,tx)
            overrides=self.get_state('overrides',{})
            for rid, in self.conn.execute('SELECT id FROM reports WHERE project_id=?',(pid,)):
                key=f'{rid}|parent|0|project_name'
                if key in overrides.get('cells',{}):overrides['cells'][key]['value']=name
            self._state('overrides',overrides)

    def _canonical(self,row):
        row=clean(copy.deepcopy(row))
        for key in ('source_pdf','review_md','document_dir','source_files'):row[key]=[] if key=='source_files' else ''
        row.pop('source_status',None)
        occurrences={}
        for item in row.get('stackup_table',[]):
            pair=(item.get('row_label',''),item.get('layer_type',''))
            occurrence=occurrences.get(pair,0);occurrences[pair]=occurrence+1
            item['item_id']=item.get('item_id') or stable_id(row['row_id'],'stack',*pair,occurrence)
        for key in KINDS.values():
            for table in row.get(key,[]):
                table['source_file']=''
                for child in table['rows']:child['source_file']=''
        return row

    def _markdown(self,path,row,file_id):
        source=self.source(file_id)
        lines=[f'# {source["name"] if source else path.name}', '',f'- 文件ID: `{file_id}`',f'- PCB: {row.get("pcb_code", "")}', '', '## 工作表原始单元格','']
        def escape(v):return str(v or '').replace('|','\\|').replace('\r','').replace('\n','<br>')
        with zipfile.ZipFile(path) as archive:
            shared=builder.read_shared_strings(archive)
            for sheet,target in builder.read_sheet_map(archive):
                lines.extend([f'### {sheet}','','| 单元格 | 原始值/缓存值 | 公式 | 公式属性 |','| --- | --- | --- | --- |'])
                xml=ET.fromstring(archive.read(target))
                for cell in xml.findall('.//a:sheetData/a:row/a:c',builder.NS):
                    value=builder.cell_value(cell,shared);formula=cell.find('a:f',builder.NS)
                    if not value and formula is None:continue
                    lines.append('| '+ ' | '.join(map(escape,[cell.attrib['r'],value,formula.text if formula is not None else '',encode(formula.attrib) if formula is not None else '']))+' |')
                merges=[n.attrib['ref'] for n in xml.findall('.//a:mergeCell',builder.NS)]
                lines.extend(['', '合并单元格: '+', '.join(merges),''])
        lines.extend(['## 厚度测量提取','', '### PCB叠层', '', '| 层名 | 类型 | 要求 | 实测 | 单位 | 来源 |', '| --- | --- | --- | --- | --- | --- |'])
        for item in row.get('stackup_table',[]):
            if item.get('source_id')!=file_id:continue
            lines.append('| '+' | '.join(escape(item.get(k,'')) for k in ('row_label','layer_type','requirement','measured','unit','source_line'))+' |')
        for kind,label in (('hole_copper_tables','孔铜厚'),('solder_mask_tables','阻焊厚度')):
            lines.extend(['',f'### {label}','','| 测点 | 测量子列 | 要求 | 实测 | 原判定 | Sheet | 单元格 |','| --- | --- | --- | --- | --- | --- | --- |'])
            for table in row.get(kind,[]):
                if table.get('source_id')!=file_id:continue
                for item in table['rows']:
                    for col in table['columns']:
                        info=item['values'].get(col['key'],{})
                        values=[item['point'],col['label'],item.get('requirement',''),info.get('value',''),item.get('status',''),table['sheet'],info.get('cell','')]
                        lines.append('| '+' | '.join(map(escape,values))+' |')
        return '\n'.join(lines)+'\n'

    def _adopt(self,tx,path,rid,file_id=None,known_sha=None):
        sha=known_sha or digest(path)
        existing=self.conn.execute('SELECT id FROM sources WHERE sha256=?',(sha,)).fetchone()
        if existing:
            sid=existing[0]
            record=self.source(sid)
            if not record['available']:tx.write(self.checked(record['path']),path)
        else:
            sid=file_id or sha
            folder=self.report_folder(rid)
            if rid in self.get_state('sn_catalog',{}):
                target=self.unique_file(folder/'reports/originals',path.name)
                md=self.unique_file(folder/'reports/markdown',target.stem)/'document.md'
            else:
                target=folder/'originals'/f'{sid[:16]}_{safe_name(path.stem)}{path.suffix.lower()}'
                md=folder/'markdown'/sid/'document.md'
            tx.write(target,path)
            self.conn.execute('INSERT INTO sources VALUES(?,?,?,?,?,?,?)',(sid,sha,path.name,str(path),self.relative(target),self.relative(md),None))
        ordinal=self.conn.execute('SELECT COALESCE(MAX(ordinal),-1)+1 FROM report_sources WHERE report_id=?',(rid,)).fetchone()[0]
        self.conn.execute('INSERT OR IGNORE INTO report_sources VALUES(?,?,?)',(rid,sid,ordinal))
        return sid

    def _parse(self,path,sid,rid=None,previous=None):
        values,stack,resin=builder.read_workbook(path)
        identity=builder.group_key(values,path)
        rid=rid or hashlib.sha1(identity.encode('utf-8',errors='ignore')).hexdigest()[:12]
        count=builder.derive_layer_count(values.get('layer_count',''),values.get('production_model',''))
        from report_stack_parser import layer_evidence
        # New source-backed tables carry numeric global layer labels; legacy top/bom tables retain their rules.
        if any(item.source_cell for item in stack):
            count,stack_warnings,count_basis=layer_evidence(stack,count)
        else:
            stack_warnings=[];count_basis='报告原有层数规则'
        if not stack:
            stack_warnings.append('未发现逐层铜厚/介质实测表；不从金相汇总值推定各层厚度')
        row={'row_id':rid,'pcb_code':values.get('pcb_code',''),'pcb_code_raw':values.get('pcb_code',''),
             'project_name':builder.extract_project_name(values.get('pcb_code',''),values.get('production_model','')),
             'pcb_type':builder.extract_board_type(values.get('pcb_code','')),
             'board_type_rule_version':1,
             'date_yyyymm':builder.extract_date_yyyymm(values.get('pcb_code',''),values.get('production_batch','')),
             'layer_count_category':f'{count}层板' if count and count>=2 else '', 'metal_layer_count':count,
             'production_model':values.get('production_model',''),'production_batch':values.get('production_batch',''),
             'manufacturer':values.get('manufacturer',''),'resin_plug_category':resin,
             'report_issue_date':values.get('report_issue_date',''),'report_reference_date':values.get('report_reference_date',''),
             'report_date_note':values.get('report_date_note',''),'report_date_evidence':values.get('report_date_evidence',[]),
             'stackup_table':[builder.asdict(i) for i in stack], 'warnings':stack_warnings, 'needs_review':bool(stack_warnings),
             'layer_count_basis':count_basis}
        source=self.source(sid)
        row['sn_sources']=[str(value) for value in values.values() if value]
        row['sn_code']=self._sn_code(row,rid,[source['name'] if source else path.name])
        if 'sn_code' in (previous or {}):row['sn_code']=previous['sn_code']
        for image_key in ('image_stack_tables','image_via_tables'):
            if image_key in (previous or {}):row[image_key]=copy.deepcopy(previous[image_key])
        for item in row['stackup_table']:item['source_id']=sid
        extracted=extract_measurements(path,sid)
        for kind,tables in extracted.items():
            for table in tables:
                table['source_id']=sid
                old=next((t for t in (previous or {}).get(kind,[]) if t.get('source_id')==sid and t.get('sheet')==table['sheet'] and t.get('start_cell')==table['start_cell']),None)
                if old:
                    table['table_id']=old['table_id']
                    for item in table['rows']:
                        match=next((i for i in old['rows'] if i.get('source_row')==item['source_row']),None)
                        if match:item['item_id']=match['item_id']
            row[kind]=tables
        require(report_issues(row))
        return self._canonical(row),identity

    def import_reports(self,paths,allow_deleted=False):
        expanded=[]
        for value in paths:
            p=Path(value)
            expanded.extend(p.rglob('*.xlsx') if p.is_dir() else [p])
        summary={'imported':0,'duplicate':0,'restored_files':0,'restored_reports':0,'recycled':0,'failed':[],'created':0,'updated':0,'pending':0,'details':[]}
        work=self.root/'data'/'.work';work.mkdir(exist_ok=True)
        originals=sorted(set(expanded))
        for number,original in enumerate(originals,1):
            if self.import_cancelled():summary['cancelled']=True;break
            self.notify_import('复制校验报告',number-1,len(originals),original.name)
            if original.suffix.lower()!='.xlsx' or original.name.startswith('~$'):continue
            try:
                sha=digest(original)
                if not allow_deleted and self.conn.execute("SELECT 1 FROM tombstones WHERE kind='sha256' AND key=?",(sha,)).fetchone():summary['recycled']+=1;continue
                existing=self.conn.execute('SELECT * FROM sources WHERE sha256=?',(sha,)).fetchone()
                if existing:
                    if allow_deleted:
                        deleted=[r[0] for r in self.conn.execute('SELECT r.id FROM reports r JOIN report_sources rs ON rs.report_id=r.id WHERE rs.source_id=? AND r.deleted IS NOT NULL AND r.purged=0',(existing['id'],))]
                        if deleted:self.restore_reports(deleted);summary['restored_reports']+=len(deleted)
                    if not self.checked(existing['path']).is_file():
                        self.relink_source(existing['id'],original);summary['restored_files']+=1
                    else:summary['duplicate']+=1
                    summary['details'].append(dict(file=original.name,status='重复跳过/补齐原件',report_id=self.conn.execute('SELECT report_id FROM report_sources WHERE source_id=? LIMIT 1',(existing['id'],)).fetchone()[0]))
                    continue
                with tempfile.TemporaryDirectory(dir=work) as temp:
                    staged=Path(temp)/original.name;shutil.copy2(original,staged)
                    if digest(staged)!=sha:raise ValueError('复制后文件哈希不一致，原文件可能正在变化')
                    self.notify_import('提取报告与识别SN',number-1,len(originals),original.name)
                    row,identity=self._parse(staged,sha)
                    candidates=sn_values(row.get('pcb_code'),*row.get('sn_sources',[]))
                    if not candidates:candidates=sn_values(original.name)
                    forced=getattr(self,'import_sn_override',None)
                    if forced:candidates=[forced]
                    if len(candidates)!=1:
                        problem=self.hold_import_problem(staged,'report','未找到唯一SN，请填写或关联工程',candidates)
                        summary['pending']+=1;summary['details'].append(dict(file=original.name,status='待关联',**problem));continue
                    row['sn_code']=candidates[0]
                    rid=row['row_id']
                    if allow_deleted:
                        deleted_ids=self.sn_parents(True).get(row['sn_code'],[])
                        for deleted_id in deleted_ids:
                            if self.conn.execute('SELECT deleted FROM reports WHERE id=?',(deleted_id,)).fetchone()[0]:self.restore_reports([deleted_id])
                        with self.conn:self.conn.execute("DELETE FROM tombstones WHERE kind='sn' AND key=?",(row['sn_code'],))
                    parents=self.sn_parents().get(row['sn_code'],[])
                    # A first report may fill one image-only parent; distinct reports stay independent.
                    image_only=[i for i in parents if not self.conn.execute('SELECT 1 FROM report_sources WHERE report_id=? LIMIT 1',(i,)).fetchone()]
                    matched=image_only[0] if len(image_only)==1 else None
                    old=self.conn.execute("SELECT id,deleted,purged,json_remove(data,'$.image_stack_tables','$.image_via_tables','$.merged_parent_history') AS data FROM reports WHERE id=?",(matched,)).fetchone() if matched else None
                    if not allow_deleted and (old and old['deleted'] or self.conn.execute("SELECT 1 FROM tombstones WHERE kind='identity' AND key=?",(identity,)).fetchone()):summary['recycled']+=1;continue
                    if old and old['deleted'] and not old['purged'] and allow_deleted:
                        self.restore_reports([old['id']]);summary['restored_reports']+=1
                    if old:
                        rid=old['id'];row['row_id']=rid
                        before=json.loads(old['data'])
                        for key,value in row.items():
                            if key in KINDS.values():before.setdefault(key,[]).extend(value)
                            elif key=='stackup_table':
                                before.setdefault(key,[]).extend(value)
                            elif key=='sn_code' and key in before:continue
                            elif not before.get(key):before[key]=value
                        row=before
                    with self.transaction() as tx:
                        if not old:
                            rid,created=self.ensure_sn_parent(row,tx,force_new=True);row['row_id']=rid
                        else:
                            project=self.conn.execute('SELECT p.name FROM reports r JOIN projects p ON p.id=r.project_id WHERE r.id=?',(rid,)).fetchone()[0]
                            locked=self.get_state('overrides',{}).get('cells',{}).get(f'{rid}|parent|0|project_name',{}).get('locked')
                            if project in ('','未识别项目') and row.get('project_name') and not locked:
                                project=self._project(row['project_name'])
                                self.conn.execute('UPDATE reports SET project_id=? WHERE id=?',(project['id'],rid))
                                self.sync_sn_folder(rid,row['sn_code'],row['project_name'],tx)
                            else:self.register_sn_folder(rid,row['sn_code'],row['project_name'],tx)
                        if allow_deleted:
                            self.conn.execute('UPDATE reports SET deleted=NULL,purged=0 WHERE id=?',(rid,))
                            self.conn.execute("DELETE FROM tombstones WHERE kind='identity' AND key=?",(identity,))
                            self.conn.execute("DELETE FROM tombstones WHERE kind='sha256' AND key=?",(sha,))
                        self._adopt(tx,staged,rid,sha,sha)
                        self.conn.execute('UPDATE reports SET identity=? WHERE id=?',('report:'+sha,rid))
                        dates=self.get_state('report_dates',{});dates[sha]={k:row.get(k,'') for k in ('report_issue_date','report_reference_date','report_date_note','report_date_evidence')};self._state('report_dates',dates)
                        self.conn.execute('UPDATE sources SET original_path=? WHERE id=?',(str(original),sha))
                        self.conn.execute('UPDATE reports SET data=json_patch(data,json(?)) WHERE id=?',(encode(self._canonical(row)),rid))
                        source=self.source(sha)
                        md=self._markdown(staged,row,sha)
                        tx.write(self.checked(source['md_path']),md)
                        self.conn.execute('UPDATE sources SET md_sha256=? WHERE id=?',(hashlib.sha256(md.encode()).hexdigest(),sha))
                    summary['imported']+=1
                    summary['created' if not old else 'updated']+=1
                    summary['details'].append(dict(file=original.name,sn=row['sn_code'],report_id=rid,status='独立录入，可比较同SN报告' if not old else '补齐图片工程的首份报告'))
            except Exception as exc:
                if '多个历史父组' in str(exc) or '已在回收站' in str(exc):
                    problem=self.hold_import_problem(original,'report',str(exc))
                    summary['pending']+=1;summary['details'].append(dict(file=original.name,status='待处理',**problem));continue
                summary['failed'].append({'file':str(original),'error':str(exc)})
                summary['details'].append(dict(file=original.name,status='失败',error=str(exc)))
            self.notify_import('报告已处理',number,len(originals),original.name)
        return summary

    def refresh(self):
        failed=[];updated=0;overrides=self.get_state('overrides',{})
        for report in self.conn.execute('SELECT * FROM reports WHERE deleted IS NULL AND purged=0').fetchall():
            before=json.loads(report['data']);combined=None
            try:
                for source in self.report_sources(report['id']):
                    if not source['available']:continue
                    path=Path(source['absolute_path'])
                    if source['sha256'] and digest(path)!=source['sha256']:raise ValueError(f"受管原件已被外部修改，未刷新: {source['name']}；请重新导入作为新版本")
                    row,_=self._parse(path,source['id'],report['id'],before)
                    if combined is None:combined=row
                    else:
                        for kind in KINDS.values():combined[kind].extend(row[kind])
                        if len(row['stackup_table'])>len(combined['stackup_table']):combined['stackup_table']=row['stackup_table']
                if combined is None:continue
                with self.transaction() as tx:
                    self.conn.execute('UPDATE reports SET data=? WHERE id=?',(encode(combined),report['id']))
                    for source in self.report_sources(report['id']):
                        if source['available']:
                            md=self._markdown(Path(source['absolute_path']),combined,source['id'])
                            tx.write(self.checked(source['md_path']),md)
                    cells=overrides.get('cells',{})
                    prefix=report['id']+'|'
                    manual_ids={str((entry.get('item') or entry).get('item_id')) for key,entries in overrides.get('manual_rows',{}).items() if key.startswith(prefix) for entry in entries}
                    overrides['cells']={k:v for k,v in cells.items() if not k.startswith(prefix) or v.get('locked') or k.endswith('|parent|0|sn_code') or k.split('|')[2] in manual_ids}
                    self._state('overrides',overrides)
                updated+=1
            except Exception as exc:failed.append({'report':report['id'],'error':str(exc)})
        return {'updated':updated,'failed':failed}

    def relink_source(self,sid,path,allow_unknown=False):
        record=self.source(sid)
        if not record:raise KeyError(sid)
        sha=digest(path)
        if record['sha256'] and sha!=record['sha256']:raise ValueError('所选文件与原件 SHA-256 不一致，未关联')
        if not record['sha256'] and not allow_unknown:raise ValueError('旧记录缺少哈希，需要用户明确确认原件身份')
        with self.transaction() as tx:
            tx.write(self.checked(record['path']),Path(path))
            self.conn.execute('UPDATE sources SET sha256=?,original_path=? WHERE id=?',(sha,str(path),sid))
            link=self.conn.execute('SELECT report_id FROM report_sources WHERE source_id=? LIMIT 1',(sid,)).fetchone()
            if link and not record['markdown_available']:
                row=json.loads(self.conn.execute('SELECT data FROM reports WHERE id=?',(link[0],)).fetchone()[0])
                tx.write(self.checked(record['md_path']),self._markdown(Path(path),row,sid))

    def add_attachment(self,kind,owner,path):
        if kind not in ('project','report'):raise ValueError('未知附件范围')
        path=Path(path);aid=uuid.uuid4().hex
        folder=self.owner_folder(kind,owner)
        target=folder/'attachments'/f'{aid[:10]}_{safe_name(path.name)}'
        sha=digest(path)
        with self.transaction() as tx:
            tx.write(target,path)
            if digest(target)!=sha:raise ValueError('附件复制校验失败')
            self.conn.execute('INSERT INTO attachments VALUES(?,?,?,?,?,?)',(aid,kind,owner,path.name,self.relative(target),sha))
        return aid

    def owner_folder(self,kind,owner):
        if kind=='report':return self.report_folder(owner)
        catalog=self.get_state('sn_catalog',{})
        for rid, in self.conn.execute('SELECT id FROM reports WHERE project_id=? AND deleted IS NULL AND purged=0 ORDER BY id',(owner,)):
            if rid in catalog:return self.checked(catalog[rid]['folder'])
        row=self.conn.execute('SELECT folder FROM projects WHERE id=?',(owner,)).fetchone()
        if not row:raise KeyError(owner)
        return self.checked(row[0])

    def save_note(self,kind,owner,text):
        path=self.owner_folder(kind,owner)/'notes'/('project.md' if kind=='project' else 'notes.md')
        with self.transaction() as tx:
            tx.write(path,text)
            self.conn.execute('INSERT OR REPLACE INTO notes VALUES(?,?,?,?)',(kind,owner,text,self.relative(path)))

    def get_note(self,kind,owner):
        row=self.conn.execute('SELECT text FROM notes WHERE owner_kind=? AND owner_id=?',(kind,owner)).fetchone()
        return row[0] if row else ''

    def delete_reports(self,ids):
        ids=sorted(set(ids));batch=uuid.uuid4().hex
        with self.transaction() as tx:
            for rid in ids:
                row=self.conn.execute('SELECT * FROM reports WHERE id=? AND deleted IS NULL AND purged=0',(rid,)).fetchone()
                if not row:continue
                self.conn.execute('UPDATE reports SET deleted=? WHERE id=?',(batch,rid))
                for sn,parents in self.sn_parents(True).items():
                    if rid in parents:self.conn.execute('INSERT OR IGNORE INTO tombstones VALUES(?,?)',('sn',sn))
                self.conn.execute('INSERT OR IGNORE INTO tombstones VALUES(?,?)',('identity',row['identity']))
                for source in self.report_sources(rid):
                    if source['sha256']:self.conn.execute('INSERT OR IGNORE INTO tombstones VALUES(?,?)',('sha256',source['sha256']))
            for source in self.conn.execute('SELECT * FROM sources').fetchall():
                active=self.conn.execute('SELECT 1 FROM report_sources rs JOIN reports r ON r.id=rs.report_id WHERE rs.source_id=? AND r.deleted IS NULL AND r.purged=0',(source['id'],)).fetchone()
                if active:continue
                for field in ('path','md_path'):
                    old=self.checked(source[field]);dest=self.root/'library'/'trash'/batch/'files'/source['id']/field/old.name
                    if old.exists() and not source[field].startswith('library/trash/'):
                        tx.move(old,dest);self.conn.execute(f'UPDATE sources SET {field}=? WHERE id=?',(self.relative(dest),source['id']))
            for kind,owner in self._inactive_owners():
                for attachment in self.conn.execute('SELECT * FROM attachments WHERE owner_kind=? AND owner_id=?',(kind,owner)).fetchall():
                    old=self.checked(attachment['path']);dest=self.root/'library'/'trash'/batch/'attachments'/attachment['id']/old.name
                    if old.exists() and not attachment['path'].startswith('library/trash/'):
                        tx.move(old,dest);self.conn.execute('UPDATE attachments SET path=? WHERE id=?',(self.relative(dest),attachment['id']))
                note=self.conn.execute('SELECT * FROM notes WHERE owner_kind=? AND owner_id=?',(kind,owner)).fetchone()
                if note and not note['path'].startswith('library/trash/') and self.checked(note['path']).exists():
                    dest=self.root/'library'/'trash'/batch/'notes'/f'{kind}_{owner}.md'
                    tx.move(self.checked(note['path']),dest);self.conn.execute('UPDATE notes SET path=? WHERE owner_kind=? AND owner_id=?',(self.relative(dest),kind,owner))
        return batch

    def _inactive_owners(self):
        owners=[('report',r[0]) for r in self.conn.execute('SELECT id FROM reports WHERE deleted IS NOT NULL')]
        owners.extend(('project',r[0]) for r in self.conn.execute('SELECT p.id FROM projects p WHERE NOT EXISTS(SELECT 1 FROM reports r WHERE r.project_id=p.id AND r.deleted IS NULL AND r.purged=0)'))
        return owners

    def restore_reports(self,ids):
        with self.transaction() as tx:
            for rid in set(ids):
                row=self.conn.execute('SELECT * FROM reports WHERE id=? AND purged=0',(rid,)).fetchone()
                if not row:continue
                if str(row['deleted'] or '').startswith('merged:'):raise ValueError('该父组已归并为历史记录，请使用归并前备份恢复，不可单独恢复为重复父组')
                self.conn.execute('UPDATE reports SET deleted=NULL WHERE id=?',(rid,))
                for sn,parents in self.sn_parents(True).items():
                    if rid in parents:self.conn.execute("DELETE FROM tombstones WHERE kind='sn' AND key=?",(sn,))
                self.conn.execute("DELETE FROM tombstones WHERE kind='identity' AND key=?",(row['identity'],))
                folder=self.report_folder(rid)
                for source in self.report_sources(rid):
                    if source['sha256']:self.conn.execute("DELETE FROM tombstones WHERE kind='sha256' AND key=?",(source['sha256'],))
                    for field,target in (('path',folder/'originals'/f"{source['id'][:16]}_{safe_name(source['name'])}"),('md_path',folder/'markdown'/source['id']/'document.md')):
                        old=self.checked(source[field])
                        if source[field].startswith('library/trash/'):
                            if old.exists():tx.move(old,target)
                            self.conn.execute(f'UPDATE sources SET {field}=? WHERE id=?',(self.relative(target),source['id']))
                for kind,owner in (('report',rid),('project',row['project_id'])):
                    for attachment in self.conn.execute('SELECT * FROM attachments WHERE owner_kind=? AND owner_id=?',(kind,owner)).fetchall():
                        if attachment['path'].startswith('library/trash/'):
                            target=self.owner_folder(kind,owner)/'attachments'/f"{attachment['id'][:10]}_{safe_name(attachment['name'])}"
                            if self.checked(attachment['path']).exists():tx.move(self.checked(attachment['path']),target)
                            self.conn.execute('UPDATE attachments SET path=? WHERE id=?',(self.relative(target),attachment['id']))
                    note=self.conn.execute('SELECT * FROM notes WHERE owner_kind=? AND owner_id=?',(kind,owner)).fetchone()
                    if note and note['path'].startswith('library/trash/'):
                        target=self.owner_folder(kind,owner)/'notes.md'
                        if self.checked(note['path']).exists():tx.move(self.checked(note['path']),target)
                        self.conn.execute('UPDATE notes SET path=? WHERE owner_kind=? AND owner_id=?',(self.relative(target),kind,owner))

    def purge_reports(self,ids):
        with self.transaction() as tx:
            for rid in set(ids):
                row=self.conn.execute('SELECT * FROM reports WHERE id=? AND deleted IS NOT NULL',(rid,)).fetchone()
                if not row:continue
                self.conn.execute("UPDATE reports SET purged=1,data='{}' WHERE id=?",(rid,))
                self.conn.execute('DELETE FROM report_sources WHERE report_id=?',(rid,))
                for attachment in self.conn.execute("SELECT * FROM attachments WHERE owner_kind='report' AND owner_id=?",(rid,)).fetchall():
                    old=self.checked(attachment['path'])
                    if old.exists():tx.move(old,tx.folder/uuid.uuid4().hex)
                self.conn.execute("DELETE FROM attachments WHERE owner_kind='report' AND owner_id=?",(rid,))
                note=self.conn.execute("SELECT path FROM notes WHERE owner_kind='report' AND owner_id=?",(rid,)).fetchone()
                if note and self.checked(note[0]).exists():tx.move(self.checked(note[0]),tx.folder/uuid.uuid4().hex)
                self.conn.execute("DELETE FROM notes WHERE owner_kind='report' AND owner_id=?",(rid,))
            for project in self.conn.execute('SELECT id FROM projects WHERE NOT EXISTS(SELECT 1 FROM reports r WHERE r.project_id=projects.id AND r.purged=0)').fetchall():
                for item in self.conn.execute("SELECT path FROM attachments WHERE owner_kind='project' AND owner_id=?",(project[0],)).fetchall():
                    if self.checked(item[0]).exists():tx.move(self.checked(item[0]),tx.folder/uuid.uuid4().hex)
                note=self.conn.execute("SELECT path FROM notes WHERE owner_kind='project' AND owner_id=?",(project[0],)).fetchone()
                if note and self.checked(note[0]).exists():tx.move(self.checked(note[0]),tx.folder/uuid.uuid4().hex)
                self.conn.execute("DELETE FROM attachments WHERE owner_kind='project' AND owner_id=?",(project[0],))
                self.conn.execute("DELETE FROM notes WHERE owner_kind='project' AND owner_id=?",(project[0],))
            for source in self.conn.execute('SELECT * FROM sources WHERE NOT EXISTS(SELECT 1 FROM report_sources WHERE source_id=sources.id)').fetchall():
                for field in ('path','md_path'):
                    path=self.checked(source[field])
                    if path.exists():tx.move(path,tx.folder/uuid.uuid4().hex)
                self.conn.execute('DELETE FROM sources WHERE id=?',(source['id'],))
            overrides=self.get_state('overrides',{})
            for key in ('cells','manual_rows','deleted_rows','stack_rows','rows'):
                overrides[key]={k:v for k,v in overrides.get(key,{}).items() if k.split('|')[0] not in ids}
            self._state('overrides',overrides)

    def migrate_legacy(self,path):
        if self.get_state('initialized',False):return
        path=Path(path)
        if not path.is_file():
            self.set_state('initialized',True)
            return
        data=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data.get('rows'),list):raise ValueError('旧数据库缺少 rows 数组')
        base=path.parent
        def read(name,default):
            p=base/name
            return json.loads(p.read_text(encoding='utf-8')) if p.is_file() else copy.deepcopy(default)
        overrides=read('pcb_report_user_overrides.json',{})
        for name in ('cells','rows','stack_rows','manual_rows','deleted_rows'):overrides.setdefault(name,{})
        backup=self.root/'backups'/f'legacy_before_v3_{datetime.now():%Y%m%d_%H%M%S_%f}.zip'
        backup.parent.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(backup,'w',zipfile.ZIP_DEFLATED) as archive:
            for p in base.glob('*.json'):archive.write(p,p.name)
        errors=[]
        with self.transaction() as tx:
            for raw in data['rows']:
                original=copy.deepcopy(raw);rid=original['row_id']
                oldrow=overrides.get('rows',{}).get(rid,{})
                for field,value in oldrow.get('values',{}).items():
                    if field=='stackup_table':overrides['stack_rows'].setdefault(rid,value)
                    else:overrides['cells'].setdefault(f'{rid}|parent|0|{field}',{'value':value,'locked':field in oldrow.get('locked_fields',[])})
                project_override=overrides['cells'].get(f'{rid}|parent|0|project_name')
                name=project_override.get('value','') if project_override else builder.extract_project_name(original.get('pcb_code',''),original.get('production_model','')) or original.get('project_name','')
                project=self._project(name)
                original['project_name']=name;original['project_id']=project['id']
                if rid in overrides['stack_rows']:
                    original['stackup_table']=copy.deepcopy(overrides['stack_rows'].pop(rid))
                row=self._canonical(original)
                for idx,item in enumerate(row.get('stackup_table',[])):
                    for field in item:
                        old=f'{rid}|stack|{idx}|{field}';new=f"{rid}|stack|{item['item_id']}|{field}"
                        if old in overrides['cells']:overrides['cells'].setdefault(new,overrides['cells'].pop(old))
                # Snapshot-style legacy manual structures retain their original stable identities.
                for item in overrides['manual_rows'].get(rid+'|stack',[]):
                    if not item.get('item_id'):item['item_id']=stable_id(rid,'legacy_manual',item.get('row_order'),item.get('row_label'))
                identity='|'.join(str(row.get(k,'') or '') for k in ('production_model','production_batch','pcb_code')).strip('|') or rid
                self.conn.execute('INSERT INTO reports VALUES(?,?,?,?,NULL,0)',(rid,project['id'],identity,encode(row)))
                values=list(original.get('source_files') or [])
                if original.get('source_pdf') and original['source_pdf'] not in values:values.insert(0,original['source_pdf'])
                values.extend(t.get('source_file','') for kind in KINDS.values() for t in original.get(kind,[]) if t.get('source_file') not in values)
                mapping={}
                old_root=Path(data.get('source_root') or base/'source_files')
                if not old_root.is_absolute():old_root=base/old_root
                for value in dict.fromkeys(values):
                    if not value:continue
                    candidates=[Path(value) if Path(value).is_absolute() else base/value]
                    rel=data.get('portable_sources',{}).get(value)
                    if rel:candidates.append(base/'source_files'/rel)
                    try:candidates.append(base/'source_files'/Path(value).relative_to(old_root))
                    except ValueError:pass
                    if value==original.get('source_pdf') and original.get('relative_path'):candidates.append(base/'source_files'/original['relative_path'])
                    actual=next((p for p in candidates if p.is_file()),None)
                    if actual:
                        sid=self._adopt(tx,actual,rid)
                    else:
                        sid=stable_id('missing_source',value)
                        folder=self.report_folder(rid)
                        target=folder/'originals'/f'{sid}_{safe_name(Path(value).name)}'
                        md=folder/'markdown'/sid/'document.md'
                        self.conn.execute('INSERT OR IGNORE INTO sources VALUES(?,NULL,?,?,?,?,NULL)',(sid,Path(value).name,value,self.relative(target),self.relative(md)))
                        self.conn.execute('INSERT OR IGNORE INTO report_sources VALUES(?,?,?)',(rid,sid,len(mapping)))
                        errors.append({'report':rid,'missing_source':value})
                    mapping[value]=sid
                for kind in KINDS.values():
                    for table,oldtable in zip(row.get(kind,[]),original.get(kind,[])):
                        sid=mapping.get(oldtable.get('source_file')) or (next(iter(mapping.values())) if len(mapping)==1 else '')
                        table['source_id']=sid
                        for child in table['rows']:child['source_id']=sid
                # v11 may not have either of the newer measurement groups.
                signature=lambda items:[(i.get('row_label'),str(i.get('measured',''))) for i in items]
                expected=signature(row.get('stackup_table',[]))
                stack_source=None
                for source in self.report_sources(rid):
                    if source['available']:
                        try:
                            _, source_stack, _=builder.read_workbook(Path(source['absolute_path']))
                            if source_stack and signature([builder.asdict(i) for i in source_stack])==expected:
                                stack_source=source['id'];break
                        except Exception:pass
                for child in row.get('stackup_table',[]):child['source_id']=stack_source or ''
                for source in self.report_sources(rid):
                    if source['available']:
                        try:
                            if any(k not in original for k in KINDS.values()):
                                extracted=extract_measurements(Path(source['absolute_path']),source['id'])
                                for kind,tables in extracted.items():
                                    if kind not in original:
                                        for table in tables:table['source_id']=source['id']
                                        row.setdefault(kind,[]).extend(tables)
                            md=self._markdown(Path(source['absolute_path']),row,source['id'])
                            tx.write(self.checked(source['md_path']),md)
                        except Exception as exc:errors.append({'report':rid,'error':str(exc)})
                self.conn.execute('UPDATE reports SET data=? WHERE id=?',(encode(self._canonical(row)),rid))
            self._state('overrides',overrides)
            self._state('ounce',read('pcb_ounce_thresholds.json',builder.DEFAULT_OUNCE_CONFIG))
            self._state('view',read('pcb_view_settings.json',{}))
            self._state('migration_report',{'time':now(),'backup':str(backup),'issues':errors})
            self._state('initialized',True)

    def _prune_snapshot(self,db,include_deleted):
        if include_deleted:return
        ids={r[0] for r in db.execute('SELECT id FROM reports WHERE deleted IS NULL AND purged=0')}
        db.execute('DELETE FROM report_sources WHERE report_id NOT IN(SELECT id FROM reports WHERE deleted IS NULL AND purged=0)')
        db.execute('DELETE FROM reports WHERE deleted IS NOT NULL OR purged!=0')
        db.execute("DELETE FROM attachments WHERE owner_kind='report' AND owner_id NOT IN(SELECT id FROM reports)")
        db.execute("DELETE FROM notes WHERE owner_kind='report' AND owner_id NOT IN(SELECT id FROM reports)")
        db.execute('DELETE FROM sources WHERE id NOT IN(SELECT source_id FROM report_sources)')
        db.execute("DELETE FROM attachments WHERE owner_kind='project' AND owner_id NOT IN(SELECT project_id FROM reports)")
        db.execute("DELETE FROM notes WHERE owner_kind='project' AND owner_id NOT IN(SELECT project_id FROM reports)")
        db.execute('DELETE FROM projects WHERE id NOT IN(SELECT project_id FROM reports)')
        row=db.execute("SELECT value FROM state WHERE key='overrides'").fetchone()
        state=json.loads(row[0]) if row else {}
        for key in ('cells','rows','stack_rows','manual_rows','deleted_rows'):
            state[key]={k:v for k,v in state.get(key,{}).items() if k.split('|')[0] in ids}
        db.execute("INSERT OR REPLACE INTO state VALUES('overrides',?)",(encode(state),))
        db.execute('DELETE FROM tombstones')

    def export_bundle(self,path,mode='full',include_trash=True):
        if mode not in ('full','light'):raise ValueError('未知导出类型')
        work=self.root/'data'/'.work';work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as temp:
            snapshot=Path(temp)/'pcb_library.sqlite'
            db=sqlite3.connect(snapshot)
            try:
                self.conn.backup(db)
                db.execute('PRAGMA foreign_keys=OFF')
                self._prune_snapshot(db,include_trash and mode=='full')
                # Local machine paths remain provenance only; they never resolve source files.
                files={};missing=[]
                for source in db.execute('SELECT id,path,md_path,sha256 FROM sources'):
                    for field,rel in (('original',source[1]),('markdown',source[2])):
                        if field=='original' and mode=='light':continue
                        candidate=self.checked(rel)
                        if candidate.is_file():
                            if field=='original' and source[3] and digest(candidate)!=source[3]:raise ValueError(f'受管原件已被外部修改，请先核查原件版本: {candidate.name}')
                            files[rel]=candidate
                        else:missing.append({'id':source[0],'type':field})
                if mode=='full':
                    for aid,rel in db.execute('SELECT id,path FROM attachments').fetchall():
                        candidate=self.checked(rel)
                        if candidate.is_file():
                            files[rel]=candidate
                            db.execute('UPDATE attachments SET sha256=? WHERE id=?',(digest(candidate),aid))
                        else:missing.append({'id':aid,'type':'attachment'})
                for kind,owner,text,rel in db.execute('SELECT * FROM notes'):
                    candidate=self.checked(rel)
                    if candidate.is_file():files[rel]=candidate
                for rid, in db.execute('SELECT id FROM reports WHERE purged=0'):
                    base=self.report_folder(rid)/'images'
                    if base.is_dir():
                        for candidate in base.glob('**/extracted/*.md'):files[self.relative(candidate)]=candidate
                if mode=='full':
                    for problem in self.get_state('import_problems',{}).values():
                        for name in problem.get('files',[problem['path']]):
                            candidate=self.checked(name)
                            if candidate.is_file():files[name]=candidate
                    for group in self.get_state('image_pending',{}).values():
                        for file in group.get('files',{}).values():
                            candidate=self.checked(file['path'])
                            if candidate.is_file():files[file['path']]=candidate
                counts={table:db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in ('reports','sources','attachments')}
                db.commit()
            finally:db.close()
            files['data/pcb_library.sqlite']=snapshot
            manifest={'schema_version':VERSION,'app_version':APP_VERSION,'package_type':mode,'exported_at':now(),
                      'includes_trash':bool(include_trash and mode=='full'),'counts':counts,'missing_payloads':missing,
                      'files':{name:{'sha256':digest(file),'bytes':file.stat().st_size} for name,file in files.items()}}
            path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
            temporary=path.with_name(path.name+'.partial')
            try:
                with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED) as archive:
                    for name,file in files.items():archive.write(file,name)
                    archive.writestr('backup_manifest.json',encode(manifest))
                os.replace(temporary,path)
            finally:temporary.unlink(missing_ok=True)
            return manifest

    @contextmanager
    def read_bundle(self,path):
        work=self.root/'data'/'.work';work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as temp:
            folder=Path(temp)
            with zipfile.ZipFile(path) as archive:
                if len(archive.namelist())!=len(set(archive.namelist())):raise ValueError('备份包包含重复文件名')
                names=set(archive.namelist())
                if 'backup_manifest.json' not in names or 'data/pcb_library.sqlite' not in names:raise ValueError('不是 v13 数据包')
                manifest=json.loads(archive.read('backup_manifest.json'))
                if manifest.get('schema_version') not in (3,4,VERSION):raise ValueError('数据版本不兼容')
                for name,meta in manifest['files'].items():
                    target=(folder/name).resolve()
                    if not target.is_relative_to(folder) or not (name=='data/pcb_library.sqlite' or name.startswith('library/')):raise ValueError('数据包路径非法')
                    if name not in names:raise ValueError(f'数据包文件缺失: {name}')
                    target.parent.mkdir(parents=True,exist_ok=True)
                    with archive.open(name) as src,target.open('wb') as dst:shutil.copyfileobj(src,dst)
                    if digest(target)!=meta['sha256']:raise ValueError(f'文件校验失败: {name}')
            incoming=LibraryStore(folder,register=False)
            try:
                if incoming.conn.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('SQLite 完整性校验失败')
                if incoming.conn.execute('PRAGMA foreign_key_check').fetchone():raise ValueError('数据库包含失效的关联记录')
                for row in incoming.conn.execute('SELECT folder FROM projects'):
                    incoming.checked(row[0])
                    if not row[0].startswith('library/projects/'):raise ValueError('项目目录不在文件库内')
                for entry in incoming.get_state('sn_catalog',{}).values():
                    incoming.checked(entry['folder'])
                    if not entry['folder'].startswith('library/projects/'):raise ValueError('SN工程目录不在文件库内')
                for row in incoming.conn.execute('SELECT path,md_path FROM sources'):
                    incoming.checked(row[0]);incoming.checked(row[1])
                    if not all(str(p).startswith('library/') for p in row):raise ValueError('原件目录不在文件库内')
                for row in incoming.conn.execute('SELECT path,sha256 FROM sources UNION ALL SELECT path,sha256 FROM attachments'):
                    if row[1] and incoming.checked(row[0]).is_file() and digest(incoming.checked(row[0]))!=row[1]:raise ValueError('文件内容与数据库记录的 SHA-256 不一致')
                for table in ('attachments','notes'):
                    for row in incoming.conn.execute(f'SELECT path FROM {table}'):incoming.checked(row[0])
                yield incoming,manifest
            finally:incoming.close()

    def bundle_preview(self,path):
        with self.read_bundle(path) as (incoming,manifest):
            local={r['id']:r for r in self.conn.execute('SELECT * FROM reports')}
            identities={r['identity']:r for r in local.values()}
            rows=list(incoming.conn.execute('SELECT * FROM reports'))
            existing=lambda r:local.get(self.incoming_report_match(incoming,r))
            conflicts=sum(bool(existing(r)) and existing(r)['data']!=r['data'] for r in rows)
            local_overrides=self.get_state('overrides',{}).get('cells',{})
            incoming_overrides=incoming.get_state('overrides',{}).get('cells',{})
            edit_conflicts=sum(k in local_overrides and local_overrides[k]!=v for k,v in incoming_overrides.items())
            return {'new':sum(not bool(existing(r)) for r in rows),'duplicate':sum(bool(existing(r)) for r in rows),'conflicts':conflicts,
                    'edit_conflicts':edit_conflicts,'missing':sum(not incoming.source(r[0])['available'] for r in incoming.conn.execute('SELECT id FROM sources')),
                    'package_type':manifest['package_type'],'exported_at':manifest['exported_at']}

    def import_bundle(self,path,replace=False):
        if replace:
            backup=self.root/'backups'/f'before_restore_{datetime.now():%Y%m%d_%H%M%S_%f}.zip'
            self.export_bundle(backup,'full',True)
        with self.read_bundle(path) as (incoming,manifest):
            with self.transaction() as tx:
                if replace:
                    for name in ('projects','trash'):
                        folder=self.root/'library'/name
                        if folder.exists():tx.move(folder,tx.folder/f'old_{name}')
                    for table in ('report_sources','attachments','notes','sources','reports','projects','state','tombstones'):
                        self.conn.execute(f'DELETE FROM {table}')
                project_map={}
                for project in incoming.conn.execute('SELECT * FROM projects'):
                    existing=self.conn.execute('SELECT * FROM projects WHERE id=? OR lower(name)=lower(?)',(project['id'],project['name'])).fetchone()
                    if existing:project_map[project['id']]=existing['id']
                    else:
                        self.conn.execute('INSERT INTO projects VALUES(?,?,?)',tuple(project));project_map[project['id']]=project['id']
                source_map={}
                for source in incoming.conn.execute('SELECT * FROM sources'):
                    local=self.conn.execute('SELECT id,sha256 FROM sources WHERE id=?',(source['id'],)).fetchone()
                    if local and local['sha256'] and source['sha256'] and local['sha256']!=source['sha256']:raise ValueError('源文件ID与哈希冲突')
                    same_hash=self.conn.execute('SELECT id FROM sources WHERE sha256=?',(source['sha256'],)).fetchone() if source['sha256'] else None
                    source_map[source['id']]=local['id'] if local else same_hash[0] if same_hash else source['id']
                report_map={}
                local_sn=self.sn_parents();remote_sn=incoming.sn_parents()
                for report in incoming.conn.execute('SELECT id,identity FROM reports'):
                    match=self.incoming_report_match(incoming,report)
                    local=(match,) if match else None
                    sn=next((key for key,ids in remote_sn.items() if report['id'] in ids),None)
                    available=report['id'] if not self.conn.execute('SELECT 1 FROM reports WHERE id=?',(report['id'],)).fetchone() else uuid.uuid4().hex
                    report_map[report['id']]=local[0] if local else available
                    if local and sn:
                        name=self.conn.execute('SELECT p.name FROM reports r JOIN projects p ON p.id=r.project_id WHERE r.id=?',(local[0],)).fetchone()[0]
                        self.register_sn_folder(local[0],sn,name,tx)
                catalog=self.get_state('sn_catalog',{})
                for rid,entry in incoming.get_state('sn_catalog',{}).items():
                    target=report_map.get(rid,rid)
                    if target in catalog:continue
                    entry=dict(entry)
                    if entry['folder'] in {e['folder'] for e in catalog.values()}:
                        name=incoming.conn.execute('SELECT p.name FROM reports r JOIN projects p ON p.id=r.project_id WHERE r.id=?',(rid,)).fetchone()[0]
                        entry['folder']=self.relative(self._sn_folder(entry['sn'],name,target))
                    catalog[target]=entry;self._state('sn_catalog',catalog)
                self._state('sn_catalog',catalog)
                new_ids=set()
                child_map={};table_map={}
                def list_identity(item):
                    return item.get('item_id') or item.get('item',{}).get('item_id') or item.get('table_id')
                def fill_missing(a,b):
                    if not isinstance(a,dict) or not isinstance(b,dict):return a
                    for key,value in b.items():
                        if key not in a:a[key]=value
                        elif isinstance(a[key],dict):fill_missing(a[key],value)
                        elif isinstance(a[key],list) and isinstance(value,list) and all(isinstance(i,dict) and list_identity(i) for i in a[key]+value):
                            keys={list_identity(i):i for i in a[key]}
                            for item in value:
                                identity=list_identity(item)
                                if identity not in keys:a[key].append(item)
                                else:fill_missing(keys[identity],item)
                    return a
                for report in incoming.conn.execute('SELECT * FROM reports'):
                    canonical_rid=report_map[report['id']]
                    existing=self.conn.execute('SELECT * FROM reports WHERE id=?',(canonical_rid,)).fetchone()
                    remote_data=json.loads(report['data'])
                    require(report_issues(remote_data,legacy=True))
                    old_root=incoming.relative(incoming.report_folder(report['id']))
                    entry=catalog.get(canonical_rid)
                    if entry and old_root!=entry['folder']:
                        remote_data=json.loads(encode(remote_data).replace(old_root+'/',entry['folder']+'/'))
                    if remote_data:remote_data['row_id']=canonical_rid
                    local_data=json.loads(existing['data']) if existing else {}
                    for child in remote_data.get('stackup_table',[]):
                        if child.get('source_id'):child['source_id']=source_map.get(child['source_id'],child['source_id'])
                    for kind in KINDS.values():
                        for table in remote_data.get(kind,[]):
                            table['source_id']=source_map.get(table.get('source_id'),table.get('source_id'))
                            same=next((t for t in local_data.get(kind,[]) if t.get('source_id')==table.get('source_id') and t.get('sheet')==table.get('sheet') and t.get('start_cell')==table.get('start_cell')),None)
                            if same:
                                table_map[table['table_id']]=same['table_id'];table['table_id']=same['table_id']
                                for item in table['rows']:
                                    match=next((i for i in same['rows'] if i.get('source_row')==item.get('source_row')),None)
                                    if match:child_map[(report['id'],item['item_id'])]=match['item_id'];item['item_id']=match['item_id']
                            for item in table['rows']:
                                if item.get('source_id'):item['source_id']=source_map.get(item['source_id'],item['source_id'])
                    # Identical image groups imported on different PCs have different UUIDs.
                    for kind in ('image_stack_tables','image_via_tables'):
                        for table in remote_data.get(kind,[]):
                            hashes={f['sha256'] for f in table.get('files',{}).values()}
                            same=next((t for t in local_data.get(kind,[]) if hashes and hashes=={f['sha256'] for f in t.get('files',{}).values()}),None)
                            if not same:continue
                            table_map[table['table_id']]=same['table_id'];table['table_id']=same['table_id']
                            for item in table['rows']:
                                observations={(o['image_id'],o['category'],o['local_index']) for o in item.get('observations',[])}
                                match=next((i for i in same['rows'] if observations & {(o['image_id'],o['category'],o['local_index']) for o in i.get('observations',[])}),None)
                                if match:child_map[(report['id'],item['item_id'])]=match['item_id'];item['item_id']=match['item_id']
                    if not existing:
                        self.conn.execute('INSERT INTO reports VALUES(?,?,?,?,?,?)',(canonical_rid,project_map[report['project_id']],report['identity'],encode(remote_data),report['deleted'],report['purged']))
                        new_ids.add(canonical_rid)
                    elif not existing['purged'] and not report['purged']:
                        value=fill_missing(local_data,remote_data)
                        self.conn.execute('UPDATE reports SET data=? WHERE id=?',(encode(value),canonical_rid))
                prefixes=[]
                for old,new in project_map.items():
                    old_folder=incoming.conn.execute('SELECT folder FROM projects WHERE id=?',(old,)).fetchone()[0]
                    new_folder=self.conn.execute('SELECT folder FROM projects WHERE id=?',(new,)).fetchone()[0]
                    prefixes.append((old_folder,new_folder))
                for report in incoming.conn.execute('SELECT id FROM reports'):
                    prefixes.append((incoming.relative(incoming.report_folder(report[0])),self.relative(self.report_folder(report_map[report[0]]))))
                prefixes.sort(key=lambda pair:len(pair[0]),reverse=True)
                def mapped_path(rel):
                    for old,new in prefixes:
                        if rel==old or rel.startswith(old+'/'):return new+rel[len(old):]
                    return rel
                for source in incoming.conn.execute('SELECT * FROM sources'):
                    canonical_id=source_map[source['id']]
                    existing=self.conn.execute('SELECT * FROM sources WHERE id=?',(canonical_id,)).fetchone()
                    if existing and existing['sha256'] and source['sha256'] and existing['sha256']!=source['sha256']:raise ValueError('源文件ID与哈希冲突')
                    if not existing:
                        values=dict(source);values['path']=mapped_path(values['path']);values['md_path']=mapped_path(values['md_path'])
                        link=incoming.conn.execute('SELECT report_id FROM report_sources WHERE source_id=? LIMIT 1',(source['id'],)).fetchone()
                        entry=catalog.get(report_map.get(link[0])) if link else None
                        if entry:
                            base=self.checked(entry['folder']);original=self.unique_file(base/'reports/originals',source['name'])
                            values['path']=self.relative(original);values['md_path']=self.relative(self.unique_file(base/'reports/markdown',original.stem)/'document.md')
                        for field in ('path','md_path'):
                            target=self.checked(values[field])
                            used=self.conn.execute(f'SELECT 1 FROM sources WHERE {field}=?',(values[field],)).fetchone()
                            if target.exists() or used:
                                target=self.unique_file(target.parent,target.name) if field=='path' else self.unique_file(target.parent.parent,target.parent.name)/target.name
                                values[field]=self.relative(target)
                        self.conn.execute('INSERT INTO sources VALUES(?,?,?,?,?,?,?)',tuple(values.values()));existing=values
                    for field in ('path','md_path'):
                        target=self.checked(existing[field]);payload=incoming.checked(source[field])
                        if not target.is_file() and payload.is_file():tx.write(target,payload)
                for link in incoming.conn.execute('SELECT * FROM report_sources ORDER BY report_id,ordinal'):
                    rid=report_map[link['report_id']]
                    record=self.conn.execute('SELECT purged,deleted FROM reports WHERE id=?',(rid,)).fetchone()
                    if record and not record['purged']:
                        ordinal=self.conn.execute('SELECT COALESCE(MAX(ordinal),-1)+1 FROM report_sources WHERE report_id=?',(rid,)).fetchone()[0]
                        self.conn.execute('INSERT OR IGNORE INTO report_sources VALUES(?,?,?)',(rid,source_map[link['source_id']],ordinal))
                image_destinations={};image_documents=[]
                for parent in incoming.dataset(include_history=False)['rows']:
                    for key,kind in (('image_stack_tables','LS'),('image_via_tables','Via')):
                        for group in parent.get(key,[]):
                            entry=catalog.get(report_map[parent['row_id']])
                            if not entry:continue
                            base=self.checked(entry['folder'])/'images'/kind/group.get('created_at','历史批次').replace(':','-')/safe_name(group.get('title','组'))/'originals'
                            image_documents.append((report_map[parent['row_id']],group,base.parent/'extracted'))
                            for file in group.get('files',{}).values():image_destinations[file['attachment_id']]=base/file['name']
                for attachment in incoming.conn.execute('SELECT * FROM attachments'):
                    existing=self.conn.execute('SELECT * FROM attachments WHERE id=?',(attachment['id'],)).fetchone()
                    if existing and existing['sha256']!=attachment['sha256']:
                        if self.checked(existing['path']).is_file():continue
                        self.conn.execute('UPDATE attachments SET sha256=? WHERE id=?',(attachment['sha256'],attachment['id']))
                    if not existing:
                        values=list(attachment)
                        if values[1]=='project':values[2]=project_map[values[2]]
                        else:values[2]=report_map[values[2]]
                        values[4]=mapped_path(values[4])
                        if attachment['id'] in image_destinations:values[4]=self.relative(image_destinations[attachment['id']])
                        if self.checked(values[4]).exists():values[4]=self.relative(self.unique_file(self.checked(values[4]).parent,attachment['name']))
                        self.conn.execute('INSERT INTO attachments VALUES(?,?,?,?,?,?)',values)
                        existing=dict(attachment);existing['path']=values[4]
                    target=self.checked(existing['path']);payload=incoming.checked(attachment['path'])
                    if not target.is_file() and payload.is_file():tx.write(target,payload)
                for note in incoming.conn.execute('SELECT * FROM notes'):
                    owner=project_map[note['owner_id']] if note['owner_kind']=='project' else report_map[note['owner_id']]
                    if not self.conn.execute('SELECT 1 FROM notes WHERE owner_kind=? AND owner_id=?',(note['owner_kind'],owner)).fetchone():
                        target=self.checked(mapped_path(note['path'])) if note['path'].startswith('library/trash/') else self.owner_folder(note['owner_kind'],owner)/'notes.md'
                        self.conn.execute('INSERT INTO notes VALUES(?,?,?,?)',(note['owner_kind'],owner,note['text'],self.relative(target)))
                        tx.write(target,note['text'])
                for key,value in incoming.conn.execute('SELECT * FROM state'):
                    if key in ('last_transaction','migration_report'):continue
                    current=self.get_state(key,None);remote=json.loads(value)
                    if key=='view':
                        for settings in remote.get('grid_dimensions',{}).values():
                            remapped={}
                            for token,height in settings.get('rows',{}).items():
                                parts=token.split('|');rid=parts[0]
                                if len(parts)==3:parts[2]=child_map.get((rid,parts[2]),parts[2])
                                parts[0]=report_map.get(rid,rid);remapped['|'.join(parts)]=height
                            settings['rows']=remapped
                            hidden=[]
                            for token in settings.get('hidden_rows',[]):
                                parts=token.split('|');rid=parts[0]
                                if len(parts)==3:parts[2]=child_map.get((rid,parts[2]),parts[2])
                                parts[0]=report_map.get(rid,rid);hidden.append('|'.join(parts))
                            settings['hidden_rows']=hidden
                        self._state(key,fill_missing(current or {},remote));continue
                    if key=='image_sampling':
                        remote={report_map.get(rid,rid):entry for rid,entry in remote.items()}
                        self._state(key,fill_missing(current or {},remote));continue
                    if key=='image_guide_drafts':
                        remote={table_map.get(gid,gid):entry for gid,entry in remote.items()}
                    if key=='sn_catalog':
                        remote={report_map.get(rid,rid):entry for rid,entry in remote.items() if report_map.get(rid,rid) not in (current or {})}
                        self._state(key,{**(current or {}),**remote});continue
                    if key=='overrides':
                        cells={}
                        for cell,value in remote.get('cells',{}).items():
                            parts=cell.split('|')
                            if len(parts)==4:
                                parts[2]=child_map.get((parts[0],parts[2]),parts[2]);parts[0]=report_map.get(parts[0],parts[0])
                            cells['|'.join(parts)]=value
                        remote['cells']=cells
                        for group,entries in remote.get('manual_rows',{}).items():
                            rid=group.split('|')[0]
                            for entry in entries:
                                if entry.get('table_id') in table_map:entry['table_id']=table_map[entry['table_id']]
                                for item in (entry,entry.get('item',{}),entry.get('table',{})):
                                    if item.get('source_id'):item['source_id']=source_map.get(item['source_id'],item['source_id'])
                                    if item.get('table_id') in table_map:item['table_id']=table_map[item['table_id']]
                        for group,ids in remote.get('deleted_rows',{}).items():
                            rid=group.split('|')[0];remote['deleted_rows'][group]=[child_map.get((rid,i),i) for i in ids]
                        for group_name in ('manual_rows','deleted_rows','stack_rows','rows'):
                            mapped={}
                            for group,value in remote.get(group_name,{}).items():
                                parts=group.split('|');parts[0]=report_map.get(parts[0],parts[0]);mapped['|'.join(parts)]=value
                            remote[group_name]=mapped
                    if current is None:self._state(key,remote)
                    elif key in ('overrides','image_pending','image_guide_drafts'):self._state(key,fill_missing(current,remote))
                for group in incoming.get_state('image_pending',{}).values():
                    for file in group.get('files',{}).values():
                        target=self.checked(file['path']);payload=incoming.checked(file['path'])
                        if not target.exists() and payload.is_file():tx.write(target,payload)
                for row in incoming.conn.execute('SELECT * FROM tombstones'):
                    if row['kind']=='identity' and self.conn.execute('SELECT 1 FROM reports WHERE identity=? AND deleted IS NULL AND purged=0',(row['key'],)).fetchone():continue
                    if row['kind']=='sha256' and self.conn.execute('SELECT 1 FROM sources s JOIN report_sources rs ON rs.source_id=s.id JOIN reports r ON r.id=rs.report_id WHERE s.sha256=? AND r.deleted IS NULL AND r.purged=0',(row['key'],)).fetchone():continue
                    self.conn.execute('INSERT OR IGNORE INTO tombstones VALUES(?,?)',tuple(row))
                for name in manifest['files']:
                    if '/extracted/' in name and name.endswith('.md') or name.startswith('library/pending_imports/'):
                        source=incoming.checked(name);target=self.checked(mapped_path(name))
                        if source.is_file() and not target.exists():tx.write(target,source)
                for rid,group,folder in image_documents:self.write_image_md(rid,group,tx,folder)
                for key in ('image_stack_tables','image_via_tables'):
                    for rid,index,raw in self.conn.execute("SELECT r.id,j.key,json_extract(j.value,'$.files') FROM reports r,json_each(r.data,?) j",('$.'+key,)).fetchall():
                        files=json.loads(raw or '{}');changed=False
                        for file in files.values():
                            path=self.conn.execute('SELECT path FROM attachments WHERE id=?',(file.get('attachment_id'),)).fetchone()
                            if path and file['path']!=path[0]:file['path']=path[0];changed=True
                        if changed:self.conn.execute('UPDATE reports SET data=json_set(data,?,json(?)) WHERE id=?',(f'$.{key}[{index}].files',encode(files),rid))
                self._state('initialized',True)
            return {'imported':len(new_ids),'mode':'replace' if replace else 'merge','package_type':manifest['package_type']}
