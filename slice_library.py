"""Image groups in the existing SQLite report catalogue and managed attachment library."""
import copy
from datetime import datetime
import json
import math
from pathlib import Path
import re
import uuid

from slice_vision import parse_name,process_group,stable,ENGINE_VERSION
from image_materials import layer_name
from slice_text import measurement_value

IMAGE_KEYS={'image_stack':'image_stack_tables','image_via':'image_via_tables'}


def observation_rank(row):
    d=row.get('decision',{})
    if d:
        if d['status']=='accepted' and d.get('value') is not None:return (3,0,0)
        if d['status']=='candidate' and d.get('recommended_value') is not None:
            return (2 if d.get('unit')=='um' else 1,d.get('model') in ('parallel','variable'),d.get('pair_count',0))
        return (0,0,0)
    value=row.get('values',{}).get('measured',{}).get('value')
    numeric=isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>0
    from measurement_decision import pending
    eligible=row.get('acquisition_eligible',True) and not pending(row)
    return (3 if numeric and eligible and row.get('unit')=='um' else 1 if numeric and eligible else 0,0,0)


def match_report(store,code,key):
    if key:
        candidates=store.sn_parents().get(key.upper(),[])
        return (candidates[0] if len(candidates)==1 else None),candidates
    records=[]
    for rid,pcb,sn,sn_type in store.conn.execute("SELECT id,json_extract(data,'$.pcb_code'),json_extract(data,'$.sn_code'),json_type(data,'$.sn_code') FROM reports WHERE deleted IS NULL AND purged=0"):
        row={'pcb_code':pcb or ''}
        if sn_type is not None:row['sn_code']=sn
        records.append((rid,row))
    exact=[rid for rid,row in records if row.get('pcb_code','').casefold()==code.casefold()]
    if len(exact)==1:return exact[0],exact
    from excel_dataset_builder import extract_sn_code
    cells=store.get_state('overrides',{}).get('cells',{})
    candidates=[]
    for rid,row in records:
        sn=cells.get(f'{rid}|parent|0|sn_code',{}).get('value',row.get('sn_code',extract_sn_code(row.get('pcb_code',''))))
        if key and str(sn).casefold()==key.casefold():candidates.append(rid)
    return (candidates[0] if len(candidates)==1 else None),candidates


def result_table(result,group_id,files,*,copy_observations=True):
    columns=[{'key':'measured','label':'主厚度/孔径(um)'}]
    rows=[];seen={}
    for image in result['images']:
        for item in image['items']:
            if item.get('sequence_excluded') or not item.get('acquisition_eligible',True) and item['category']=='metal' and 'layer_matching' not in result:continue
            identity=item.get('physical_layer_id') or stable(image['image_id'],item['item_id'])
            item_id=stable(group_id,identity)
            from measurement_decision import for_item
            item['decision']=for_item(item,image['calibration'])
            value,unit=measurement_value(item,image['calibration'])
            sampling=item.get('contour_measurement',{}).get('resampling',{})
            notices=[]
            if item.get('annotation_only'):notices.append(item.get('annotation_status','整图只读标注，未执行几何测厚'))
            if sampling.get('published'):
                attempt=next(a for a in sampling['attempts'] if a['round']==sampling['selected_round'])
                notices.append(f"第{sampling['selected_round']}轮局部有效区域代表厚度；首次扫描保留{attempt['original_scan_coverage']:.1%}")
            row={'item_id':item_id,'image_item_id':item['item_id'],'image_id':image['image_id'],
                 'attachment_id':files[image['file_name']]['attachment_id'],
                 'group':result['letter'],'layer':layer_name(item),
                 'category':item['category'],'unit':unit,
                 'decision':copy.deepcopy(item['decision']),
                 'values':{'measured':{'value':value}},
                 'minimum':item.get('min_um'),'maximum':item.get('max_um'),'geometry_um':item.get('geometry_um'),'pixels':item['mean_px'],
                 'method':{'annotation':'图中标注','geometry':'几何均值','pixels_only':'仅像素','geometry_parallel':'平行拟合',
                    'geometry_profile':'变厚度均值','candidate':'仅候选','excluded':'拍摄不全，已排除'}[item['method']],
                 'remark':'；'.join(dict.fromkeys(item['warnings']+[item.get('group_status','')]+notices)),'point':item['category'],'is_summary':False,
                 'acquisition_eligible':item.get('acquisition_eligible',True),'acquisition_status':item.get('group_status',item.get('acquisition_status','')),
                 'layer_number':item.get('layer_number'),'surface':item.get('surface'),'local_index':item.get('local_index'),
                 'raw_measured_um':item.get('raw_measured_um',item.get('measured')),
                 'adjacent_metal_ids':item.get('adjacent_metal_ids',[]),
                 'adjacent_metal_physical_ids':item.get('adjacent_metal_physical_ids',[]),
                 'source_row':'','sheet':image['file_name'],'source_file':'','source_id':'',
                 'observations':[{'image_id':image['image_id'],**(copy.deepcopy(item) if copy_observations else item)}]}
            if 'mask_fallback_allowed' in item:row['mask_fallback_allowed']=item['mask_fallback_allowed']
            if identity in seen:
                previous=seen[identity];observations=previous['observations']+row['observations']
                if observation_rank(row)>=observation_rank(previous):
                    previous.update(row)
                previous['observations']=observations
            else:seen[identity]=row;rows.append(row)
    if not rows:
        first=result['images'][0];file=files[first['file_name']]
        clipped=any(not item.get('acquisition_eligible',True) for image in result['images'] for item in image['items'])
        rows.append({'item_id':stable(group_id,'unrecognized'),'image_id':first['image_id'],'attachment_id':file['attachment_id'],
            'group':result['letter'],'layer':'无完整可采集区域' if clipped else '未识别区域','category':'unrecognized','unit':'','values':{'measured':{'value':''}},
            'method':'拍摄不全，已排除' if clipped else '未识别','remark':'本组没有自动厚度结果；请使用拍摄完整的图片' if clipped else '本组未获得测量；双击调整ROI、校准或进行人工两点测量','sheet':first['file_name'],
            'source_file':'','observations':[],'is_placeholder':True})
    if result['kind']=='image_stack' and rows:
        image_order={image['image_id']:index for index,image in enumerate(result['images'])}
        rows.sort(key=lambda r:(-1 if r.get('surface')=='Top' else 100000 if r.get('surface')=='Bottom' else
                  (r.get('layer_number') or 10000)*2+(r.get('category')=='dielectric'),
                  image_order.get(r.get('image_id'),10000),(r.get('observations') or [{}])[0].get('center',[0,0])[1]))
        from layer_sequence import admission
        from image_materials import mask_display
        status=admission(result)
        for row in rows:
            row['group_matching_state']=status['state'];row['statistics_allowed']=status['statistics_allowed']
            if not status['statistics_allowed']:row['remark']=status['message']+'；'+row['remark']
            row['source_selection']={'policy':'latest_qualified_observation',
                'image_id':row['image_id'],'image_item_id':row.get('image_item_id',''),
                'reason':'后拍合格观测优先；不合格时回退前拍；不跨图平均' if observation_rank(row)[0]==3 else '全部观测均无合格值，展示模型与配对证据较充分的推荐候选'}
            selected_index=image_order.get(row['image_id'],-1)
            row['source_selection']['rejected_later']=[dict(image_id=o['image_id'],item_id=o['item_id'],
                method=o.get('method'),acquisition_eligible=o.get('acquisition_eligible',True),warnings=o.get('warnings',[]))
                for o in row.get('observations',[]) if image_order.get(o['image_id'],-1)>selected_index]
            if row['category']=='solder_mask':
                value,replaced=mask_display(row,result=result)
                row['values']['measured']['value']=value;row['replacement_applied']=replaced
                if replaced:
                    row.update(method='异常替代，非实测',unit='um')
                    row['remark']='异常替代25μm，非实测；'+row['remark']
    for row in rows:
        value=row.get('values',{}).get('measured',{}).get('value')
        row['measurement_missing']=value is None or value==''
    return {'table_id':group_id,'kind':result['kind'],'title':result['letter'],'columns':columns,'rows':rows,
            'result':result,'files':files,'created_at':datetime.now().isoformat(timespec='seconds'),'image_schema_version':9}


def import_images(store,paths):
    from library_store import digest
    expanded=[]
    for value in paths:
        p=Path(value)
        expanded.extend(p.rglob('*') if p.is_dir() else [p])
    expanded=[p for p in expanded if p.is_file() and p.suffix.lower() in ('.jpg','.jpeg','.png','.tif','.tiff','.bmp')]
    report={'imported':0,'duplicate':0,'restored_originals':0,'overwritten_originals':0,'pending':0,'failed':[],'groups':[],'created':0,'updated':0,'details':[]}
    report['recognition']=dict(layer_passed=0,layer_blocked=0,uncalibrated_images=0,missing_values=0,mask_replacements=0)
    existing=set();existing_files={};recycled_hashes=set()
    for key in IMAGE_KEYS.values():
        for record in store.conn.execute("SELECT f.value,r.deleted,r.purged FROM reports r,json_each(r.data,?) g,json_each(g.value,'$.files') f",('$.'+key,)):
            file=json.loads(record[0])
            existing.add(file['sha256'])
            if record[1] is None and not record[2]:existing_files.setdefault(file['sha256'],[]).append(file)
            else:recycled_hashes.add(file['sha256'])
    pending=store.get_state('image_pending',{})
    existing.update(f['sha256'] for group in pending.values() for f in group.get('files',{}).values())
    for group in pending.values():
        for file in group.get('files',{}).values():existing_files.setdefault(file['sha256'],[]).append(file)
    held={}
    held_files={}
    if not getattr(store,'import_target_parent',None) and not getattr(store,'import_sn_override',None):
        for problem in store.get_state('import_problems',{}).values():
            if problem.get('kind')=='image':
                for sha in [problem.get('sha256'),*problem.get('file_hashes',{}).values()]:
                    if sha:held[sha]=problem['problem_id']
                held_files[problem.get('sha256')]=problem['path']
                held_files.update({sha:path for path,sha in problem.get('file_hashes',{}).items()})
    batches={}
    for number,path in enumerate(expanded,1):
        if store.import_cancelled():report['cancelled']=True;break
        store.notify_import('扫描图片与校验身份',number-1,len(expanded),path.name)
        try:
            sha=digest(path)
            if sha in held:
                target=store.checked(held_files[sha])
                with store.transaction() as tx:
                    tx.write(target,path)
                    if digest(target)!=sha:raise ValueError('待关联原件覆盖后哈希不一致')
                report['overwritten_originals']+=1
                report['duplicate']+=1
                report['details'].append(dict(file=path.name,status='同源原件已覆盖，仍待选择父组',problem_id=held[sha],duplicate=True));continue
            if sha in existing:
                report['duplicate']+=1
                for file in existing_files.get(sha,[]):
                    target=image_path(store,file)
                    missing=not target.is_file()
                    with store.transaction() as tx:
                        tx.write(target,path)
                        if digest(target)!=sha:raise ValueError('重复原件覆盖后哈希不一致')
                    report['overwritten_originals']+=1
                    if missing:report['restored_originals']+=1
                status='同源原件已覆盖，沿用已有数据' if existing_files.get(sha) else '同批内容重复，保留一份收录'
                if sha in recycled_hashes and not existing_files.get(sha):
                    report['recycled']=report.get('recycled',0)+1;status='同源记录已删除，未自动恢复'
                report['details'].append(dict(file=path.name,status=status,duplicate=True));continue
            info=parse_name(path)
            existing.add(sha)
            key=(info['pcb_code'],info['kind'],info['letter'])
            batches.setdefault(key,[]).append(path)
        except Exception as exc:
            problem=store.hold_import_problem(path,'image',str(exc))
            report['pending']+=1;report['details'].append(dict(file=path.name,status='待处理',**problem))
    for number,(key,group_paths) in enumerate(batches.items(),1):
        if store.import_cancelled():report['cancelled']=True;break
        rid=None;group_id=None;sn=''
        try:
            if len({p.name for p in group_paths})!=len(group_paths):
                raise ValueError('同批次同组存在同名不同内容图片，请分批导入或使用不同组号；未收录此组')
            info=parse_name(group_paths[0])
            sn=info.get('pcb_key','')
            check=None
            if info['kind']=='image_stack':
                from stack_templates import preflight
                store.notify_import('预检标注模板及层数',number-1,len(batches),group_paths[0].name,busy=True)
                check=store.image_compute('preflight',group_paths) if getattr(store,'image_compute',None) else preflight(group_paths)
            from sn_library import sn_values
            candidates=sn_values(info['pcb_code'])
            if getattr(store,'import_sn_override',None):candidates=[store.import_sn_override]
            if len(candidates)!=1:
                problem=store.hold_image_group(group_paths,'图片组没有唯一SN，请填写或关联工程',candidates)
                report['pending']+=1;report['details'].append(dict(file=', '.join(p.name for p in group_paths),status='待关联',**problem))
                continue
            sn=candidates[0]
            parents=store.sn_parents().get(sn,[]);target=getattr(store,'import_target_parent',None);force_new=False
            if target and target not in parents:raise ValueError('指定父组不存在或SN不一致')
            if len(parents)>1 and not target:
                store.populate_report_dates(sn)
                choose=getattr(store,'choose_import_parent',None)
                target=choose({**info,'sn':sn,'group_name':info['letter'],'source_names':[p.name for p in group_paths]},store.parent_candidates(sn)) if choose else None
                if target is None:
                    problem=store.hold_image_group(group_paths,'同SN有多个父组，请按报告出具时间选择归属',[sn])
                    report['pending']+=1;report['details'].append(dict(file=', '.join(p.name for p in group_paths),status='待选择父组',**problem));continue
                if target=='__new__':target=None;force_new=True
            group_id=stable(uuid.uuid4().hex,key);files={}
            store.notify_import('创建或关联工程并收录图片',number-1,len(batches),group_paths[0].name)
            with store.transaction() as tx:
                import excel_dataset_builder as builder
                row=dict(row_id=uuid.uuid4().hex,pcb_code=info['pcb_code'],sn_code=sn,
                    project_name=builder.extract_project_name(info['pcb_code'],''),pcb_type=builder.extract_board_type(info['pcb_code']),
                    board_type_rule_version=1,date_yyyymm=sn[2:8],manufacturer='',resin_plug_category='',
                    metal_layer_count=info['expected_layers'],layer_count_category=f"{info['expected_layers']}层板" if info['expected_layers'] else '',
                    stackup_table=[],hole_copper_tables=[],solder_mask_tables=[],warnings=[])
                rid,created=store.ensure_sn_parent(row,tx,force_new=force_new,parent_id=target)
                batch=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
                folder=store.report_folder(rid)/'images'/('LS' if info['kind']=='image_stack' else 'Via')/batch/info['letter']
                images=[]
                for path in group_paths:
                    sha=digest(path);aid=uuid.uuid4().hex
                    target=folder/'originals'/path.name
                    tx.write(target,path)
                    if digest(target)!=sha:raise ValueError('图片收录后哈希不一致')
                    store.conn.execute('INSERT INTO attachments VALUES(?,?,?,?,?,?)',(aid,'report',rid,path.name,store.relative(target),sha))
                    files[path.name]={'attachment_id':aid,'sha256':sha,'path':store.relative(target),'name':path.name}
                    from PIL import Image
                    try:
                        with Image.open(target) as im:width,height=im.size
                    except Exception:width=height=1
                    images.append(dict(file_name=path.name,image_id=sha,width=width,height=height,roi=[0,0,width,height],
                        calibration={'um_per_pixel':None,'warnings':[]},annotations=[],items=[],warnings=[]))
                pending_result={**info,'images':images,'guides':{},'physical_layers_found':0,'warnings':['已收录，等待识别'],'engine_version':ENGINE_VERSION}
                table=result_table(pending_result,group_id,files);table['import_state']='processing'
                field='$.'+IMAGE_KEYS[info['kind']]
                store.conn.execute("UPDATE reports SET data=json_set(data,?,json_insert(COALESCE(json_extract(data,?),'[]'),'$[#]',json(?))) WHERE id=?",(field,field,json.dumps(table,ensure_ascii=False),rid))
            report['imported']+=len(group_paths);report['created' if created else 'updated']+=1
            store.notify_import('校准与识别图片组',number-1,len(batches),group_paths[0].name,busy=True)
            managed=[image_path(store,f) for f in files.values()]
            # Managed originals keep camera filenames, so recognition never needs the old input directory.
            from sampling_policy import with_parent
            routing=with_parent(store,rid)
            if check:routing['_stack_preflight']=check
            result=store.image_compute('group',managed,routing) if getattr(store,'image_compute',None) else process_group(managed,routing)
            table=result_table(result,group_id,files);table['import_state']='ready'
            quality=dict(layer_passed=int(info['kind']=='image_stack' and result.get('layer_matching',{}).get('statistics_allowed',False)),
                layer_blocked=int(info['kind']=='image_stack' and not result.get('layer_matching',{}).get('statistics_allowed',False)),
                uncalibrated_images=sum(not im['calibration'].get('um_per_pixel') for im in result['images']),
                missing_values=sum(not isinstance(row['values']['measured']['value'],(int,float)) or row.get('unit')!='um' for row in table['rows']),
                mask_replacements=sum(bool(row.get('replacement_applied')) for row in table['rows']))
            with store.transaction() as tx:
                index=store.conn.execute("SELECT j.key FROM reports r,json_each(r.data,?) j WHERE r.id=? AND json_extract(j.value,'$.table_id')=?",(field,rid,group_id)).fetchone()[0]
                store.conn.execute('UPDATE reports SET data=json_set(data,?,json(?)) WHERE id=?',(f'{field}[{index}]',json.dumps(table,ensure_ascii=False),rid))
                store.write_image_md(rid,table,tx,folder/'extracted')
            report['groups'].append({'id':group_id,'report_id':rid,'letter':result['letter'],'kind':result['kind'],
                                      'physical_layers':result['physical_layers_found'],'warnings':result['warnings'],'quality':quality})
            for name,value in quality.items():report['recognition'][name]+=value
            issue=bool(quality['layer_blocked'] or quality['uncalibrated_images'] or quality['missing_values'])
            explanation='；'.join(result['warnings']+[f"无校准图片{quality['uncalibrated_images']}张，缺少微米数值{quality['missing_values']}行，阻焊替代{quality['mask_replacements']}行"])
            report['details'].append(dict(file=', '.join(p.name for p in group_paths),sn=sn,report_id=rid,group_id=group_id,kind=info['kind'],status='已收录，存在识别问题' if issue else '已收录，识别完成',error=explanation))
        except Exception as exc:
            if rid is None and ('多个历史父组' in str(exc) or '已在回收站' in str(exc)):
                problem=store.hold_image_group(group_paths,str(exc),locals().get('candidates',[]))
                report['pending']+=1;report['details'].append(dict(file=', '.join(p.name for p in group_paths),status='待处理',**problem));continue
            report['failed'].append({'group':str(key),'error':str(exc)})
            report['details'].append(dict(file=', '.join(p.name for p in group_paths),sn=locals().get('sn',''),report_id=rid,status='识别失败，可重试' if rid else '收录失败',error=str(exc)))
            if rid and group_id:
                with store.transaction() as tx:
                    index=store.conn.execute("SELECT j.key FROM reports r,json_each(r.data,?) j WHERE r.id=? AND json_extract(j.value,'$.table_id')=?",('$.'+IMAGE_KEYS[info['kind']],rid,group_id)).fetchone()
                    if index:
                        table['import_state']='failed';table['import_error']=str(exc)
                        for child in table['rows']:child['remark']='识别失败，可重试：'+str(exc)
                        store.conn.execute('UPDATE reports SET data=json_set(data,?,json(?)) WHERE id=?',(f"$.{IMAGE_KEYS[info['kind']]}[{index[0]}]",json.dumps(table,ensure_ascii=False),rid))
                        store.write_image_md(rid,table,tx)
        store.notify_import('图片组已处理',number,len(batches),group_paths[0].name)
    return report


def get_table(store,rid,gid,include_history=True):
    if not include_history and store.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='image_group_view_cache'").fetchone():
        cached=store.conn.execute('SELECT data FROM image_group_view_cache WHERE report_id=? AND group_id=?',(rid,gid)).fetchone()
        if cached:return json.loads(cached[0])
    value='j.value' if include_history else "json_remove(j.value,'$.history','$.edit_history')"
    for key in IMAGE_KEYS.values():
        row=store.conn.execute(f"SELECT {value} FROM reports r,json_each(r.data,?) j WHERE r.id=? AND json_extract(j.value,'$.table_id')=?",
                               ('$.'+key,rid,gid)).fetchone()
        if row:return json.loads(row[0])
    raise KeyError(gid)


def image_path(store,file):
    attachment=store.conn.execute('SELECT path FROM attachments WHERE id=?',(file['attachment_id'],)).fetchone()
    return store.checked(attachment[0] if attachment else file['path'])


def reprocess(store,rid,gid,guides):
    table=get_table(store,rid,gid,include_history=False)
    paths=[image_path(store,f) for f in table['files'].values()]
    if any(not p.is_file() for p in paths):raise ValueError('本组原图缺失；轻量包需先补齐图片原件')
    # Restore original names in a managed scratch area; attachment prefixes are not filename semantics.
    import tempfile,shutil
    work=store.root/'data'/'.work';work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as temp:
        originals=[]
        for name,file in table['files'].items():
            target=Path(temp)/name;shutil.copyfile(image_path(store,file),target);originals.append(target)
        from sampling_policy import with_parent
        routing=with_parent(store,rid,guides)
        result=store.image_compute('group',originals,routing) if getattr(store,'image_compute',None) else process_group(originals,routing)
    replacement=result_table(result,gid,table['files'])
    excluded={(im['image_id'],item['item_id']) for im in result['images'] for item in im['items']
              if not item.get('acquisition_eligible',True)}
    old_rows=[r for r in table['rows'] if not r.get('manual') and r.get('observations')];used=set();aliases={}
    previous_overrides=store.get_state('overrides',{}).get('cells',{})
    axis=1 if result['kind']=='image_stack' else 0
    for new in replacement['rows']:
        identities={(o['image_id'],o['item_id']) for o in new.get('observations',[])}
        def same_region(old):
            if result.get('template_preflight') and old.get('layer_number')==new.get('layer_number') and old.get('surface')==new.get('surface'):return True
            for before in old['observations']:
                for after in new.get('observations',[]):
                    if before['image_id']==after['image_id'] and before['item_id'] in after.get('annotation_region',{}).get('merged_candidate_ids',[]):return True
                    if (before['image_id'],before['item_id'])!=(after['image_id'],after['item_id']):continue
                    if abs(before['center'][axis]-after['center'][axis])<=max(25,(before.get('mean_px') or 0)*.5):return True
            return False
        shared=[r for r in old_rows if r['item_id'] not in used and r['category']==new['category']
                and same_region(r)]
        if shared:
            def priority(row):
                prefix=f"{rid}|{result['kind']}|{row['item_id']}|"
                return (sum(entry.get('locked',False) for cell,entry in previous_overrides.items() if cell.startswith(prefix)),
                        sum((o['image_id'],o['item_id']) in identities for o in row['observations']))
            old=max(shared,key=priority);new['item_id']=old['item_id']
            used.update(r['item_id'] for r in shared)
            aliases.update({r['item_id']:new['item_id'] for r in shared if r['item_id']!=new['item_id']});continue
        candidates=[r for r in old_rows if r['item_id'] not in used and r['category']==new['category'] and any(o['image_id']==new['image_id'] for o in r.get('observations',[]))]
        if new['category']=='dielectric':
            candidates=[r for r in candidates if r.get('adjacent_metal_ids')==new.get('adjacent_metal_ids')]
        elif new['category']=='solder_mask':candidates=[r for r in candidates if r.get('surface')==new.get('surface')]
        if candidates:
            new_center=new['observations'][0]['center']
            def distance(r):return min(abs(o['center'][axis]-new_center[axis]) for o in r['observations'] if o['image_id']==new['image_id'])
            old=min(candidates,key=distance)
            if new['category']=='solder_mask' or distance(old)<25:new['item_id']=old['item_id'];used.add(old['item_id'])
    old_ids={r['item_id'] for r in table['rows']}
    for new in replacement['rows']:
        if new['item_id'] in old_ids and new['item_id'] not in used:
            # A reused local index after ROI changes is not the old physical region.
            new['item_id']=uuid.uuid4().hex
    if table.get('review_editor'):
        from review_candidates import rebase
        replacement=rebase(table,replacement,rid,previous_overrides)
    with store.transaction() as tx:
        key=IMAGE_KEYS[result['kind']]
        index=store.conn.execute("SELECT j.key FROM reports r,json_each(r.data,?) j WHERE r.id=? AND json_extract(j.value,'$.table_id')=?",('$.'+key,rid,gid)).fetchone()
        if index is None:raise KeyError(gid)
        path=f'$.{key}[{index[0]}]';history_path=path+'.history'
        overrides=store.get_state('overrides',{})
        old_by_id={r['item_id']:r for r in table['rows']}
        refreshed={}
        if table.get('review_editor'):
            for cell in list(overrides.get('cells',{})):
                parts=cell.split('|')
                if len(parts)==4 and parts[:2]==[rid,result['kind']] and parts[2] in old_by_id:
                    refreshed[cell]=overrides['cells'].pop(cell)
        for cell,entry in list(overrides.get('cells',{}).items()):
            parts=cell.split('|')
            if len(parts)!=4 or parts[:2]!=[rid,result['kind']] or parts[2] not in aliases:continue
            destination='|'.join(parts[:2]+[aliases[parts[2]],parts[3]])
            current=overrides['cells'].get(destination)
            if entry.get('locked'):
                source_unit=entry.get('source_unit',old_by_id[parts[2]].get('unit'))
                target_unit=(current or {}).get('source_unit',old_by_id[aliases[parts[2]]].get('unit'))
                if current and current.get('locked') and (current.get('value')!=entry.get('value') or parts[3].endswith('.measured') and source_unit!=target_unit):
                    raise ValueError('同一物理层的历史锁定值冲突，请先在原记录中选择保留值后重新识别')
                if parts[3].endswith('.measured') and source_unit!=old_by_id[aliases[parts[2]]].get('unit'):entry={**entry,'source_unit':source_unit}
                overrides['cells'][destination]=entry
            elif parts[3]==result['kind']+'.remark':
                if not current:overrides['cells'][destination]=entry
                elif current.get('value')!=entry.get('value'):
                    overrides['cells'][destination]={**current,'value':str(current.get('value',''))+'\n'+str(entry.get('value',''))}
            refreshed[cell]=overrides['cells'].pop(cell)
        for cell,entry in list(overrides.get('cells',{}).items()):
            parts=cell.split('|')
            if len(parts)!=4 or parts[:2]!=[rid,result['kind']]:continue
            old=old_by_id.get(parts[2])
            if old and not old.get('manual') and not entry.get('locked') and parts[3]!=result['kind']+'.remark':
                refreshed[cell]=overrides['cells'].pop(cell)
        edited={k.split('|')[2] for k in overrides.get('cells',{}) if k.split('|')[0]==rid}
        for item in replacement['rows']:
            measurement_key=f"{rid}|{result['kind']}|{item['item_id']}|{result['kind']}.measured"
            if overrides.get('cells',{}).get(measurement_key,{}).get('locked') and item['item_id'] in old_by_id:
                item['unit']=overrides['cells'][measurement_key].get('source_unit',old_by_id[item['item_id']]['unit'])
        present={r['item_id'] for r in replacement['rows']}
        for old in table['rows']:
            if not table.get('review_editor') and old['item_id'] not in present and old['item_id'] not in aliases and (old.get('manual') or old['item_id'] in edited):
                retained=copy.deepcopy(old);retained['remark']=retained.get('remark','')+'；人工或锁定记录保留，当前自动结果未匹配'
                retained['historical_unmatched']=True
                if any((o['image_id'],o['item_id']) in excluded for o in old.get('observations',[])):
                    retained.update(auto_acquisition_excluded=True,method='人工保留（自动采集已排除）')
                    retained['remark']+='；拍摄不全，自动采集已排除；保留历史人工/锁定输入，不作为新的自动测量'
                replacement['rows'].append(retained)
        replacement['observation_row_aliases']=aliases
        store._state('overrides',overrides)
        drafts=store.get_state('image_guide_drafts',{});drafts.pop(gid,None);store._state('image_guide_drafts',drafts)
        snapshot=json.dumps({'at':datetime.now().isoformat(),'result':table['result'],'rows':table['rows'],'review_editor':table.get('review_editor'),'refreshed_overrides':refreshed},ensure_ascii=False)
        cached=None;siblings=[]
        if store.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='report_view_cache'").fetchone():
            cached=store.conn.execute('SELECT data FROM report_view_cache WHERE report_id=?',(rid,)).fetchone()
            if cached:siblings=store.conn.execute('SELECT group_id,report_id,data FROM image_group_view_cache WHERE report_id=? AND group_id!=?',(rid,gid)).fetchall()
        # Keep history in SQLite: Python/Tk never needs to decode past pixel contours.
        store.conn.execute("""UPDATE reports SET data=json_set(data,?,json_set(json(?),'$.edit_history',json(COALESCE(json_extract(data,?),'[]')),'$.history',json((
            SELECT json_group_array(json(value)) FROM json_each(json_insert(
                COALESCE(json_extract(data,?),'[]'),'$[#]',json(?)))
            WHERE CAST(key AS INTEGER)>=MAX(0,COALESCE(json_array_length(data,?),0)+1-10)
        )))) WHERE id=?""",(path,json.dumps(replacement,ensure_ascii=False),path+'.edit_history',history_path,snapshot,history_path,rid))
        store.write_image_md(rid,replacement,tx)
        # Only this group changed; restore sibling views without parsing their histories.
        if cached:
            view=json.loads(cached[0])
            from library_store import VIEW_CACHE_VERSION
            if view.get('_view_cache_version')==VIEW_CACHE_VERSION:
                store.conn.executemany('INSERT OR REPLACE INTO image_group_view_cache VALUES(?,?,?)',siblings)
                summary=store._cache_image_group(rid,replacement)
                view[key]=[summary if t['table_id']==gid else t for t in view[key]]
                store.conn.execute('INSERT OR REPLACE INTO report_view_cache VALUES(?,?)',(rid,json.dumps(view,ensure_ascii=False)))
    return replacement


def associate_pending(store,gid,rid):
    pending=store.get_state('image_pending',{});table=pending[gid]
    if not store.conn.execute('SELECT id FROM reports WHERE id=? AND deleted IS NULL AND purged=0',(rid,)).fetchone():raise ValueError('目标报告不存在')
    with store.transaction() as tx:
        for file in table['files'].values():
            source=store.checked(file['path']);target=store.report_folder(rid)/'attachments'/f"{file['attachment_id'][:10]}_{file['name']}"
            if source.is_file():tx.move(source,target)
            file['path']=store.relative(target)
            store.conn.execute('INSERT INTO attachments VALUES(?,?,?,?,?,?)',(file['attachment_id'],'report',rid,file['name'],file['path'],file['sha256']))
        row=json.loads(store.conn.execute('SELECT data FROM reports WHERE id=?',(rid,)).fetchone()[0])
        row.setdefault(IMAGE_KEYS[table['kind']],[]).append(table)
        store.conn.execute('UPDATE reports SET data=? WHERE id=?',(json.dumps(row,ensure_ascii=False),rid))
        del pending[gid];store._state('image_pending',pending)
