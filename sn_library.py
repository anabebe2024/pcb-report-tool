"""SN parent identity and portable, human-readable project archives."""
import copy
from datetime import datetime
import json
from pathlib import Path
import re
import uuid


def sn_values(*values):
    found=set()
    for value in values:
        for month,number in re.findall(r'GC\s*(\d{6})\s*-\s*(\d+)',str(value or ''),re.I):
            if 1<=int(month[-2:])<=12:found.add('GC'+month+'-'+number)
    return sorted(found)


def normalize_sn(value):
    text=str(value or '').strip().upper()
    found=sn_values(text)
    if len(found)!=1 or not re.fullmatch(r'GC\d{6}-\d+',text):raise ValueError('SN格式应为GC年月-编号，例如GC202508-2690')
    return found[0]


class SNLibraryMixin:
    def move_image_group(self,source_rid,gid,target_rid):
        from library_store import encode,safe_name
        from slice_library import get_table,IMAGE_KEYS,image_path
        sn=next((key for key,ids in self.sn_parents().items() if source_rid in ids),None)
        if not sn or target_rid not in self.sn_parents().get(sn,[]):raise ValueError('只能转移到同SN的有效父组')
        if source_rid==target_rid:return dict(imported=0,failed=[],details=[dict(report_id=target_rid,status='归属未改变')])
        table=get_table(self,source_rid,gid,False);key=IMAGE_KEYS[table['kind']]
        if self.conn.execute("SELECT 1 FROM reports r,json_each(r.data,?) g WHERE r.id=? AND json_extract(g.value,'$.table_id')=?",('$.'+key,target_rid,gid)).fetchone():raise ValueError('目标父组已包含该图片组')
        folder=self.report_folder(target_rid)/'images'/('LS' if table['kind']=='image_stack' else 'Via')/datetime.now().strftime('%Y%m%d_%H%M%S_%f')/safe_name(table.get('title','组'))
        ids={row['item_id'] for row in table['rows']};kind=table['kind']
        with self.transaction() as tx:
            index=self.conn.execute("SELECT g.key FROM reports r,json_each(r.data,?) g WHERE r.id=? AND json_extract(g.value,'$.table_id')=?",('$.'+key,source_rid,gid)).fetchone()[0]
            path=f'$.{key}[{index}]';raw=self.conn.execute('SELECT json_extract(data,?) FROM reports WHERE id=?',(path,source_rid)).fetchone()[0]
            cached={};siblings=[]
            if self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='report_view_cache'").fetchone():
                cached={r[0]:r[1] for r in self.conn.execute('SELECT report_id,data FROM report_view_cache WHERE report_id IN (?,?)',(source_rid,target_rid))}
                siblings=self.conn.execute('SELECT group_id,report_id,data FROM image_group_view_cache WHERE report_id IN (?,?) AND group_id!=?',(source_rid,target_rid,gid)).fetchall()
            old_documents=set()
            for file in table['files'].values():
                owner=self.conn.execute('SELECT owner_id FROM attachments WHERE id=?',(file['attachment_id'],)).fetchone()
                if owner and owner[0]!=source_rid:raise ValueError('该原图由其他父组引用，未移动共享资料')
                old=image_path(self,file);target=self.unique_file(folder/'originals',file['name'])
                old_documents.add(old.parent.parent/'extracted/document.md')
                if old.exists():tx.move(old,target)
                file['path']=self.relative(target)
                self.conn.execute('UPDATE attachments SET owner_id=?,path=? WHERE id=? AND owner_kind=? AND owner_id=?',(target_rid,file['path'],file['attachment_id'],'report',source_rid))
            overrides=self.get_state('overrides',{});cells=overrides.get('cells',{})
            source_key=f'{source_rid}|{kind}';target_key=f'{target_rid}|{kind}'
            for entry in overrides.get('manual_rows',{}).get(source_key,[]):
                item=entry.get('item',entry)
                if entry.get('table_id')==gid or item.get('table_id')==gid:ids.add(item.get('item_id'))
            for cell,entry in list(cells.items()):
                parts=cell.split('|')
                if len(parts)!=4 or parts[:2]!=[source_rid,kind] or parts[2] not in ids:continue
                dest='|'.join([target_rid]+parts[1:])
                if dest in cells and cells[dest]!=entry:raise ValueError('目标存在不同的人工修改，未转移')
                cells[dest]=entry;del cells[cell]
            for namespace in ('manual_rows','deleted_rows'):
                mapping=overrides.get(namespace,{})
                moving=[v for v in mapping.get(source_key,[]) if (v in ids if namespace=='deleted_rows' else v.get('item',v).get('item_id') in ids)]
                if moving:
                    mapping[source_key]=[v for v in mapping[source_key] if v not in moving]
                    mapping.setdefault(target_key,[]).extend(v for v in moving if v not in mapping.get(target_key,[]))
            self._state('overrides',overrides)
            self.conn.execute("UPDATE reports SET data=json_set(data,?,json_insert(COALESCE(json_extract(data,?),'[]'),'$[#]',json_set(json(?),'$.files',json(?)))) WHERE id=?",('$.'+key,'$.'+key,raw,encode(table['files']),target_rid))
            self.conn.execute('UPDATE reports SET data=json_remove(data,?) WHERE id=?',(path,source_rid))
            moves=self.get_state('image_parent_moves',[]);moves.append(dict(group_id=gid,source=source_rid,target=target_rid,at=datetime.now().isoformat()));self._state('image_parent_moves',moves)
            for old in old_documents:
                if old.is_file():tx.move(old,self.unique_file(folder/'extracted',old.name))
            self.write_image_md(target_rid,table,tx,folder/'extracted')
            if cached:
                self.conn.executemany('INSERT OR REPLACE INTO image_group_view_cache VALUES(?,?,?)',siblings)
                summary=self._cache_image_group(target_rid,table)
                for rid,data in cached.items():
                    view=json.loads(data)
                    if view.get('_view_cache_version')!=2:continue
                    if rid==source_rid:view[key]=[t for t in view.get(key,[]) if t['table_id']!=gid]
                    else:view.setdefault(key,[]).append(summary)
                    self.conn.execute('INSERT OR REPLACE INTO report_view_cache VALUES(?,?)',(rid,encode(view)))
        return dict(imported=0,updated=1,failed=[],details=[dict(sn=sn,report_id=target_rid,file=table.get('title','图片组'),status='图片组及数据已更换归属（含修改与锁定）')])

    def incoming_report_match(self,incoming,report):
        """SN is a comparison key; only stable IDs with compatible source files may coalesce."""
        rid=report['id']
        hashes={r[0] for r in incoming.conn.execute('SELECT s.sha256 FROM sources s JOIN report_sources rs ON rs.source_id=s.id WHERE rs.report_id=?',(rid,)) if r[0]}
        alias=self.get_state('sn_aliases',{}).get(rid)
        if alias:
            own={r[0] for r in self.conn.execute('SELECT s.sha256 FROM sources s JOIN report_sources rs ON rs.source_id=s.id WHERE rs.report_id=?',(alias,)) if r[0]}
            if not hashes or hashes&own:return alias
        local=self.conn.execute('SELECT id FROM reports WHERE id=?',(rid,)).fetchone()
        if alias:local=None
        if local:
            own={r[0] for r in self.conn.execute('SELECT s.sha256 FROM sources s JOIN report_sources rs ON rs.source_id=s.id WHERE rs.report_id=?',(rid,)) if r[0]}
            if not hashes or not own or hashes&own:return rid
        if hashes:
            matches={r[0] for sha in hashes for r in self.conn.execute('SELECT rs.report_id FROM report_sources rs JOIN sources s ON s.id=rs.source_id JOIN reports r ON r.id=rs.report_id WHERE s.sha256=? AND r.purged=0 AND r.deleted IS NULL',(sha,))}
            return next(iter(matches)) if len(matches)==1 else None
        return None

    def notify_import(self,phase,current=0,total=0,file='',**extra):
        callback=getattr(self,'progress',None)
        if callback:callback(dict(phase=phase,current=current,total=total,file=str(file),**extra))

    def import_cancelled(self):
        return bool(getattr(self,'cancelled',lambda:False)())

    def sn_parents(self,include_deleted=False):
        cells=self.get_state('overrides',{}).get('cells',{});index={};catalog=self.get_state('sn_catalog',{})
        ids=[r[0] for r in self.conn.execute('SELECT id FROM reports WHERE purged=0'+(" AND (deleted IS NULL OR deleted NOT LIKE 'merged:%')" if include_deleted else ' AND deleted IS NULL'))]
        records=[(rid,'',catalog[rid]['sn']) for rid in ids if rid in catalog]
        legacy=[rid for rid in ids if rid not in catalog]
        if legacy:
            records.extend(self.conn.execute("SELECT id,json_extract(data,'$.pcb_code'),json_extract(data,'$.sn_code') FROM reports WHERE id IN ("+','.join('?' for _ in legacy)+')',legacy).fetchall())
        for rid,pcb,sn in records:
            pcb=cells.get(f'{rid}|parent|0|pcb_code',{}).get('value',pcb)
            value=cells.get(f'{rid}|parent|0|sn_code',{}).get('value',sn)
            candidates=sn_values(value) if value else sn_values(pcb)
            if len(candidates)==1:index.setdefault(candidates[0],[]).append(rid)
        return index

    def parent_for_sn(self,sn):
        sn=normalize_sn(sn);ids=self.sn_parents().get(sn,[])
        if len(ids)>1:
            images=[rid for rid in ids if not self.conn.execute('SELECT 1 FROM report_sources WHERE report_id=? LIMIT 1',(rid,)).fetchone()]
            return images[0] if len(images)==1 else None
        if ids:return ids[0]
        if self.sn_parents(True).get(sn) or self.conn.execute("SELECT 1 FROM tombstones WHERE kind='sn' AND key=?",(sn,)).fetchone():
            raise ValueError(f'{sn}已在回收站或已删除，请先明确恢复')
        return None

    def _sn_folder(self,sn,name,rid):
        from library_store import safe_name
        base=self.root/'library/projects'/f'{sn}_{safe_name(name)}'
        used={v['folder'] for k,v in self.get_state('sn_catalog',{}).items() if k!=rid}
        target=base;n=2
        while self.relative(target) in used or target.exists() and any(p.is_file() for p in target.rglob('*')):
            target=base.with_name(base.name+f' ({n})');n+=1
        return target

    def register_sn_folder(self,rid,sn,name,tx):
        catalog=self.get_state('sn_catalog',{})
        if rid in catalog:return self.checked(catalog[rid]['folder'])
        old=self.report_folder(rid);target=self._sn_folder(sn,name,rid)
        if old.exists():self._move_tree(tx,old,target)
        for relative in ('reports/originals','reports/markdown','images/LS','images/Via','notes','attachments'):
            # Empty directories carry no business state; all file mutations use the undo journal.
            (target/relative).mkdir(parents=True,exist_ok=True)
        catalog[rid]={'sn':sn,'folder':self.relative(target)};self._state('sn_catalog',catalog)
        # Rewrite image pointers, including historical observations, with the moved paths.
        old_prefix=self.relative(old)+'/'
        data=self.conn.execute('SELECT data FROM reports WHERE id=?',(rid,)).fetchone()[0]
        if old_prefix in data:
            self.conn.execute('UPDATE reports SET data=? WHERE id=?',(data.replace(old_prefix,self.relative(target)+'/'),rid))
        return target

    def ensure_sn_parent(self,row,tx,force_new=False,parent_id=None):
        from library_store import encode
        sn=normalize_sn(row['sn_code'])
        if parent_id and parent_id not in self.sn_parents().get(sn,[]):raise ValueError('目标父组不存在或SN不一致')
        rid=parent_id or self.parent_for_sn(sn);rid=None if force_new else rid;created=rid is None
        if created:
            rid=row.get('row_id') or uuid.uuid4().hex
            if self.conn.execute('SELECT 1 FROM reports WHERE id=?',(rid,)).fetchone():rid=uuid.uuid4().hex
            row['row_id']=rid
            project=self._project(row.get('project_name',''))
            self.conn.execute('INSERT INTO reports VALUES(?,?,?,?,NULL,0)',(rid,project['id'],'image:'+rid,encode(self._canonical(row))))
        name=self.conn.execute('SELECT p.name FROM reports r JOIN projects p ON p.id=r.project_id WHERE r.id=?',(rid,)).fetchone()[0]
        self.register_sn_folder(rid,sn,name,tx)
        catalog=self.get_state('sn_catalog',{})
        if created and all(r[0] in catalog for r in self.conn.execute('SELECT id FROM reports WHERE purged=0 AND deleted IS NULL')):self._state('sn_migration_checked',True)
        return rid,created

    def unique_file(self,folder,name):
        name=Path(name);stem=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',name.stem).strip(' .') or '未命名'
        base=folder/(stem+name.suffix.lower());target=base;n=2
        occupied={r[0] for r in self.conn.execute('SELECT path FROM sources UNION SELECT md_path FROM sources UNION SELECT path FROM attachments')}
        while target.exists() or self.relative(target) in occupied:
            target=base.with_name(f'{base.stem} ({n}){base.suffix}');n+=1
        return target

    def populate_report_dates(self,sn=None):
        from excel_dataset_builder import read_report_dates
        ids=self.sn_parents().get(sn,[]) if sn else [r[0] for r in self.conn.execute('SELECT id FROM reports WHERE deleted IS NULL AND purged=0')]
        dates=self.get_state('report_dates',{});changed=False
        for rid in ids:
            for source in self.report_sources(rid):
                if source['id'] in dates:continue
                self.notify_import('读取报告出具时间',file=source['name'],busy=True)
                if source['available']:
                    try:dates[source['id']]=read_report_dates(source['absolute_path'])
                    except Exception as exc:dates[source['id']]={'report_issue_date':'','report_date_note':'日期读取失败：'+str(exc)}
                    changed=True
        if changed:self.set_state('report_dates',dates)

    def parent_candidates(self,sn):
        dates=self.get_state('report_dates',{});cells=self.get_state('overrides',{}).get('cells',{});result=[]
        for rid in self.sn_parents().get(sn,[]):
            record=self.conn.execute("SELECT json_extract(data,'$.pcb_code'),json_extract(data,'$.report_issue_date'),json_extract(data,'$.report_reference_date'),p.name FROM reports r JOIN projects p ON p.id=r.project_id WHERE r.id=?",(rid,)).fetchone()
            sources=self.report_sources(rid);values=[dates.get(s['id'],{}) for s in sources]
            exact={v.get('report_issue_date') for v in values if v.get('report_issue_date')}
            refs={v.get('report_reference_date') for v in values if v.get('report_reference_date')}
            manual=cells.get(f'{rid}|parent|0|report_issue_date')
            date=(manual.get('value') if manual is not None else '' if len(exact)>1 else record[1] or (next(iter(exact)) if len(exact)==1 else ''))
            result.append(dict(id=rid,sn=sn,pcb_code=record[0],project_name=record[3],report_issue_date=date,
                dates_cached=all(s['id'] in dates for s in sources),
                report_reference_date=record[2] or (next(iter(refs)) if len(refs)==1 else ''),
                report_date_note='同一父组含不同出具时间：'+', '.join(sorted(exact)) if len(exact)>1 else '仅图片工程，无报告出具时间' if not sources else '出具时间未识别' if not date else '',
                source_names=[s['name'] for s in sources]))
        return sorted(result,key=lambda c:(c['report_issue_date'] or '',','.join(c['source_names']),c['id']))

    def sync_sn_folder(self,rid,sn,name,tx):
        from library_store import safe_name
        sn=normalize_sn(sn);catalog=self.get_state('sn_catalog',{});entry=catalog.get(rid)
        if not entry:return self.register_sn_folder(rid,sn,name,tx)
        old=self.checked(entry['folder']);desired=self.root/'library/projects'/f'{sn}_{safe_name(name)}'
        if old==desired:return old
        target=self._sn_folder(sn,name,rid)
        if old.exists():self._move_tree(tx,old,target)
        entry.update(sn=sn,folder=self.relative(target));self._state('sn_catalog',catalog)
        raw=self.conn.execute('SELECT data FROM reports WHERE id=?',(rid,)).fetchone()[0]
        self.conn.execute('UPDATE reports SET data=? WHERE id=?',(raw.replace(self.relative(old)+'/',self.relative(target)+'/'),rid))
        return target

    def hold_import_problem(self,path,kind,error,candidates=()):
        from library_store import digest
        sha=digest(path)
        for problem in self.get_state('import_problems',{}).values():
            if problem.get('sha256')==sha and problem.get('kind')==kind:return problem
        pid=uuid.uuid4().hex;target=self.root/'library/pending_imports'/pid/Path(path).name
        with self.transaction() as tx:
            tx.write(target,Path(path));problems=self.get_state('import_problems',{})
            problems[pid]=dict(problem_id=pid,kind=kind,original_name=Path(path).name,path=self.relative(target),
                               error=str(error),sn_candidates=list(candidates),sha256=digest(target))
            self._state('import_problems',problems)
        return problems[pid]

    def retry_import_problem(self,problem_id,sn=None,rid=None):
        if problem_id.startswith('legacy:'):
            gid=problem_id.split(':',1)[1];table=self.get_state('image_pending',{})[gid]
            from slice_library import associate_pending
            if not rid:
                sn=normalize_sn(sn)
                with self.transaction() as tx:
                    rid,_=self.ensure_sn_parent(dict(sn_code=sn,pcb_code=table['result']['pcb_code'],project_name=table['result'].get('pcb_code',''),stackup_table=[]),tx)
            associate_pending(self,gid,rid)
            with self.transaction() as tx:self._organize_sn_files(rid,tx)
            return dict(imported=1,failed=[],details=[dict(report_id=rid,status='旧图片组已关联')])
        problem=self.get_state('import_problems',{})[problem_id]
        if rid:
            mapping=self.sn_parents();sn=next((key for key,ids in mapping.items() if rid in ids),None)
            if not sn:raise ValueError('目标工程须先填写有效SN')
        sn=normalize_sn(sn)
        self.import_sn_override=sn
        self.import_target_parent=rid
        try:
            path=self.checked(problem['path'])
            paths=[self.checked(p) for p in problem.get('files',[problem['path']])]
            if problem['kind']=='report':result=self.import_reports([path])
            else:
                from slice_library import import_images
                result=import_images(self,paths)
            if result.get('pending') or result.get('failed') or result.get('cancelled'):return result
            with self.transaction() as tx:
                problems=self.get_state('import_problems',{});problems.pop(problem_id,None);self._state('import_problems',problems)
                for index,source in enumerate(paths):
                    if source.exists():tx.move(source,tx.folder/f'{index}_{source.name}')
            return result
        finally:self.import_sn_override=None;self.import_target_parent=None

    def hold_image_group(self,paths,error,candidates=()):
        from library_store import digest
        problem=self.hold_import_problem(paths[0],'image',error,candidates)
        with self.transaction() as tx:
            stored=[]
            for source in paths:
                target=self.checked(problem['path']).parent/source.name
                if not target.exists():tx.write(target,source)
                stored.append(self.relative(target))
            problems=self.get_state('import_problems',{});problem['files']=stored
            problem['file_hashes']={p:digest(self.checked(p)) for p in stored}
            problems[problem['problem_id']]=problem;self._state('import_problems',problems)
        return problem

    def sn_migration_preview(self,report_ids=None):
        index=self.sn_parents()
        if report_ids is not None:index={sn:[rid for rid in ids if rid in report_ids] for sn,ids in index.items()}
        duplicates=[];known={rid for ids in index.values() for rid in ids}
        fields=('pcb_code','project_name','date_yyyymm','pcb_type','manufacturer','metal_layer_count','layer_count_category','resin_plug_category')
        overrides=self.get_state('overrides',{}).get('cells',{})
        for sn,ids in index.items():
            if len(ids)<2:continue
            columns=','.join("json_extract(data,'$."+field+"')" for field in fields)
            rows={rid:dict(zip(fields,self.conn.execute('SELECT '+columns+' FROM reports WHERE id=?',(rid,)).fetchone())) for rid in ids}
            conflicts={}
            for field in fields:
                values={rid:overrides.get(f'{rid}|parent|0|{field}',{}).get('value',row.get(field,'')) for rid,row in rows.items()}
                if len({str(v) for v in values.values() if v not in ('',None)})>1:conflicts[field]=values
            records={rid:dict(pcb_code=row.get('pcb_code',''),project_name=row.get('project_name',''),sources=[s['name'] for s in self.report_sources(rid)]) for rid,row in rows.items()}
            duplicates.append(dict(sn=sn,ids=ids,conflicts=conflicts,records=records))
        missing=[dict(id=r[0],pcb_code=r[1]) for r in self.conn.execute("SELECT id,json_extract(data,'$.pcb_code') FROM reports WHERE purged=0 AND deleted IS NULL") if r[0] not in known]
        pending=list(self.get_state('import_problems',{}).values())
        pending.extend(dict(problem_id='legacy:'+gid,original_name=table.get('result',{}).get('pcb_code',gid),error='旧版未关联图片组') for gid,table in self.get_state('image_pending',{}).items())
        return dict(duplicates=duplicates,missing=missing,pending=pending)

    def _sn_backup(self):
        self.notify_import('创建升级前完整备份',busy=True)
        folder=self.root/'backups';folder.mkdir(exist_ok=True)
        target=folder/f'before_sn_upgrade_{datetime.now():%Y%m%d_%H%M%S_%f}.zip'
        self.export_bundle(target,'full',True)
        return str(target)

    def migrate_sn_library(self):
        preview=self.sn_migration_preview();index=self.sn_parents()
        todo=[(sn,rid) for sn,ids in index.items() for rid in ids if rid not in self.get_state('sn_catalog',{})]
        backup=self._sn_backup() if todo else None
        for n,(sn,rid) in enumerate(todo,1):
            if self.import_cancelled():break
            self.notify_import('迁移工程文件库',n,len(todo),sn)
            with self.transaction() as tx:
                row=json.loads(self.conn.execute('SELECT data FROM reports WHERE id=?',(rid,)).fetchone()[0]);row['sn_code']=sn
                self.conn.execute('UPDATE reports SET data=? WHERE id=?',(json.dumps(row,ensure_ascii=False),rid))
                name=self.conn.execute('SELECT name FROM projects WHERE id=(SELECT project_id FROM reports WHERE id=?)',(rid,)).fetchone()[0]
                self.register_sn_folder(rid,sn,name,tx)
                self._organize_sn_files(rid,tx)
        for gid,table in list(self.get_state('image_pending',{}).items()):
            candidates=sn_values(table.get('result',{}).get('pcb_code',''))
            if len(candidates)==1 and len(self.sn_parents().get(candidates[0],[]))<=1:
                try:self.retry_import_problem('legacy:'+gid,sn=candidates[0])
                except ValueError:pass
        self.set_state('sn_migration_checked',True)
        return dict(imported=0,duplicate=0,failed=[],details=[],backup=backup,**self.sn_migration_preview())

    def _organize_sn_files(self,rid,tx):
        folder=self.report_folder(rid)
        image_attachments=set()
        for key in ('image_stack_tables','image_via_tables'):
            image_attachments.update(r[0] for r in self.conn.execute("SELECT json_extract(f.value,'$.attachment_id') FROM reports r,json_each(r.data,?) g,json_each(g.value,'$.files') f WHERE r.id=?",('$.'+key,rid)))
        project=self.conn.execute('SELECT project_id FROM reports WHERE id=?',(rid,)).fetchone()[0]
        for kind,owner in (('report',rid),('project',project)):
            base=self.owner_folder(kind,owner)
            note=self.conn.execute('SELECT path FROM notes WHERE owner_kind=? AND owner_id=?',(kind,owner)).fetchone()
            if note:
                target=base/'notes'/('project.md' if kind=='project' else 'notes.md');old=self.checked(note[0])
                if old!=target and old.exists():tx.move(old,target)
                self.conn.execute('UPDATE notes SET path=? WHERE owner_kind=? AND owner_id=?',(self.relative(target),kind,owner))
            for attachment in self.conn.execute('SELECT id,name,path FROM attachments WHERE owner_kind=? AND owner_id=?',(kind,owner)).fetchall():
                # Images are organized separately by their LS/Via group below.
                if attachment['id'] in image_attachments:continue
                old=self.checked(attachment['path']);target=self.unique_file(base/'attachments',attachment['name'])
                if old.parent!=target.parent and old.exists():
                    tx.move(old,target);self.conn.execute('UPDATE attachments SET path=? WHERE id=?',(self.relative(target),attachment['id']))
        for source in self.report_sources(rid):
            for field,sub,name in (('path','reports/originals',source['name']),('md_path','reports/markdown',Path(source['name']).stem+'.md')):
                old=self.checked(source[field]);target=self.unique_file(folder/sub,Path(source['name']).stem)/'document.md' if field=='md_path' else self.unique_file(folder/sub,name)
                if old.parent==folder/sub:continue
                if field=='md_path' and old.parent.parent==folder/sub:continue
                if old.exists():tx.move(old,target)
                self.conn.execute(f'UPDATE sources SET {field}=? WHERE id=?',(self.relative(target),source['id']))
        data=json.loads(self.conn.execute('SELECT data FROM reports WHERE id=?',(rid,)).fetchone()[0])
        for key,kind in (('image_stack_tables','LS'),('image_via_tables','Via')):
            for table in data.get(key,[]):
                batch=table.get('created_at','旧版批次').replace(':','-')
                base=folder/'images'/kind/batch/(str(table.get('title','组')))
                first=next(iter(table.get('files',{}).values()),None)
                if first and self.checked(first['path']).is_relative_to(folder/'images'/kind):base=self.checked(first['path']).parent.parent
                for file in table.get('files',{}).values():
                    old=self.checked(file['path']);target=self.unique_file(base/'originals',file['name'])
                    if old.parent==target.parent:continue
                    if old.exists():tx.move(old,target)
                    file['path']=self.relative(target)
                    self.conn.execute('UPDATE attachments SET path=? WHERE id=?',(file['path'],file['attachment_id']))
                self.write_image_md(rid,table,tx,base/'extracted')
        self.conn.execute('UPDATE reports SET data=? WHERE id=?',(json.dumps(data,ensure_ascii=False),rid))

    def write_image_md(self,rid,table,tx,folder=None):
        if folder is None:
            file=next(iter(table.get('files',{}).values()),None)
            if not file:return
            folder=self.checked(file['path']).parent.parent/'extracted'
        lines=[f'# 图片组 {table.get("title","")}',f'父组ID：{rid}','', '| 层号/位置 | 类别 | 主测量 | 单位 | 几何值 | 来源图片 |','| --- | --- | --- | --- | --- | --- |']
        for row in table.get('rows',[]):
            values=[row.get('layer',''),row.get('category',''),row.get('values',{}).get('measured',{}).get('value',''),row.get('unit',''),row.get('geometry_um',''),row.get('sheet','')]
            lines.append('| '+' | '.join(str(v).replace('|','\\|') for v in values)+' |')
        tx.write(folder/'document.md','\n'.join(lines)+'\n')

    def assign_sn(self,rid,sn):
        sn=normalize_sn(sn);other=self.sn_parents().get(sn,[])
        with self.transaction() as tx:
            self.conn.execute("UPDATE reports SET data=json_set(data,'$.sn_code',?) WHERE id=?",(sn,rid))
            overrides=self.get_state('overrides',{});overrides.setdefault('cells',{})[f'{rid}|parent|0|sn_code']={'value':sn,'locked':False};self._state('overrides',overrides)
            name=self.conn.execute('SELECT name FROM projects WHERE id=(SELECT project_id FROM reports WHERE id=?)',(rid,)).fetchone()[0]
            self.sync_sn_folder(rid,sn,name,tx)
            self._organize_sn_files(rid,tx)

    def merge_sn_parents(self,sn,target_rid,choices,report_ids=None):
        from library_store import encode
        group=next(g for g in self.sn_migration_preview(report_ids)['duplicates'] if g['sn']==normalize_sn(sn))
        ids=group['ids']
        if target_rid not in ids:raise ValueError('归并目标不属于该SN')
        for field in group['conflicts']:
            if choices.get(field) not in ids:raise ValueError(f'请明确选择冲突字段 {field} 的来源')
        backup=self._sn_backup()
        with self.transaction() as tx:
            rows={rid:json.loads(self.conn.execute('SELECT data FROM reports WHERE id=?',(rid,)).fetchone()[0]) for rid in ids}
            merged=rows[target_rid];overrides=self.get_state('overrides',{});cells=overrides.setdefault('cells',{});aliases=self.get_state('sn_aliases',{})
            for field,source in choices.items():
                merged[field]=copy.deepcopy(cells.get(f'{source}|parent|0|{field}',{}).get('value',rows[source].get(field,'')))
                entry=cells.get(f'{source}|parent|0|{field}')
                if entry:cells[f'{target_rid}|parent|0|{field}']=copy.deepcopy(entry)
                else:cells.pop(f'{target_rid}|parent|0|{field}',None)
            merged.setdefault('merged_parent_history',[])
            for rid,row in rows.items():
                if rid==target_rid:continue
                merged['merged_parent_history'].append({'row_id':rid,'data':row,'overrides':{k:v for k,v in cells.items() if k.startswith(rid+'|')}})
                for field in ('stackup_table','hole_copper_tables','solder_mask_tables','image_stack_tables','image_via_tables'):
                    known={x.get('item_id') or x.get('table_id') for x in merged.get(field,[])}
                    merged.setdefault(field,[]).extend(x for x in row.get(field,[]) if (x.get('item_id') or x.get('table_id')) not in known)
                for key,entry in list(cells.items()):
                    parts=key.split('|')
                    if parts[0]!=rid:continue
                    target='|'.join([target_rid]+parts[1:])
                    if parts[1]!='parent' or parts[3] not in choices and target not in cells:cells[target]=entry
                    del cells[key]
                for field in ('manual_rows','deleted_rows','stack_rows','rows'):
                    for key,value in list(overrides.get(field,{}).items()):
                        if key.split('|')[0]!=rid:continue
                        dest=target_rid+key[len(rid):]
                        current=overrides[field].get(dest)
                        if current is not None and current!=value:raise ValueError('人工子行/删除规则冲突，请先处理后再归并')
                        overrides[field][dest]=value;del overrides[field][key]
                ordinal=self.conn.execute('SELECT COALESCE(MAX(ordinal),-1)+1 FROM report_sources WHERE report_id=?',(target_rid,)).fetchone()[0]
                for offset,source in enumerate(self.report_sources(rid)):self.conn.execute('INSERT OR IGNORE INTO report_sources VALUES(?,?,?)',(target_rid,source['id'],ordinal+offset))
                self.conn.execute('DELETE FROM report_sources WHERE report_id=?',(rid,))
                self.conn.execute("UPDATE attachments SET owner_id=? WHERE owner_kind='report' AND owner_id=?",(target_rid,rid))
                note=self.get_note('report',rid)
                if note:
                    target=self.report_folder(target_rid)/'notes'/f'归并备注_{rid}.md';tx.write(target,note)
                    aid=uuid.uuid4().hex
                    from library_store import digest
                    self.conn.execute('INSERT INTO attachments VALUES(?,?,?,?,?,?)',(aid,'report',target_rid,target.name,self.relative(target),digest(target)))
                self.conn.execute('UPDATE reports SET deleted=? WHERE id=?',('merged:'+target_rid,rid));aliases[rid]=target_rid
            merged['sn_code']=sn;self.conn.execute('UPDATE reports SET data=? WHERE id=?',(encode(merged),target_rid))
            self._state('overrides',overrides);self._state('sn_aliases',aliases)
            name=merged.get('project_name','')
            project=self._project(name)
            self.conn.execute('UPDATE reports SET project_id=? WHERE id=?',(project['id'],target_rid))
            self.sync_sn_folder(target_rid,sn,name,tx);self._organize_sn_files(target_rid,tx)
        return dict(imported=0,failed=[],details=[],backup=backup)
