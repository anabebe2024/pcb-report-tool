"""Candidate drafts and one ordered reducer shared by both review tables."""
import copy,json,uuid
from datetime import datetime
from measurement_units import normalize,scalar_um
from measurement_structure import layer_fields


def layer_key(row):
    if row.get('category') in ('left_wall','right_wall','visible_diameter'):return (row['category'],row.get('layer') or row.get('candidate_id'))
    return (row.get('category'),row.get('surface') if row.get('category')=='solder_mask' else row.get('layer_number') or row.get('candidate_id',row.get('item_id')))


def layer_order(row):
    return -1 if row.get('surface')=='Top' else 100000 if row.get('surface')=='Bottom' else (row.get('layer_number') or 10000)*2+(row.get('category')=='dielectric')


class CandidateDraft:
    def __init__(self,table,rid,cells=None):
        from slice_library import result_table
        from slice_vision import stable
        self.table=table;self.rid=rid;self.kind=table['kind']
        self.cells=copy.deepcopy({k:v for k,v in (cells or {}).items() if k.startswith(rid+'|'+self.kind+'|')})
        self.base={};self.image_ids=[im['image_id'] for im in table['result']['images']]
        self.state=copy.deepcopy(table.get('review_editor') or dict(version=1,revision=0,records={},photo_order={},group_order=[],group_manual=False))
        self.state.setdefault('records',{});initial=[]
        identities={(r.get('image_id'),r.get('image_item_id')):cid for cid,r in self.state['records'].items() if not r.get('manual')}
        for image in table['result']['images']:
            items=[]
            for item in image['items']:
                if item.get('sequence_excluded'):continue
                cid=identities.get((image['image_id'],item['item_id'])) or stable(table['table_id'],'candidate',image['image_id'],item['item_id'])
                part=dict(item,physical_layer_id=cid);items.append(part)
                self.state['records'].setdefault(cid,dict(image_id=image['image_id'],image_item_id=item['item_id'],changes={},locks={}))
                initial.append(cid)
            if not items:continue
            result={**table['result'],'images':[{**image,'items':items}]}
            result.setdefault('layer_matching',{'state':'legacy_unverified','statistics_allowed':False,'message':'旧观测，尚未按新版层序复核'})
            # Evidence is read-only; edits live separately in state, not dense contours.
            for row in result_table(result,table['table_id'],table['files'],copy_observations=False)['rows']:
                if not row.get('image_item_id'):continue
                cid=identities.get((row['image_id'],row['image_item_id'])) or stable(table['table_id'],'candidate',row['image_id'],row['image_item_id'])
                self.base[cid]=row
        for row in table['rows']:
            if row.get('source_candidate_id') in self.state['records']:continue
            if row.get('source_selection',{}).get('policy')=='intermediate_order':continue
            if row.get('observations'):continue
            cid='legacy:'+row['item_id'];self.base[cid]=copy.deepcopy(row)
            self.state['records'].setdefault(cid,dict(image_id=row.get('image_id'),manual=bool(row.get('manual')),base={k:copy.deepcopy(v) for k,v in row.items() if k!='observations'},changes={},locks={}))
            initial.append(cid)
        for cid,record in self.state['records'].items():
            if cid in self.base:record.pop('unmatched',None)
            else:
                if record.get('base'):
                    self.base[cid]=copy.deepcopy(record['base'])
                    if record.get('image_item_id') and not record.get('manual'):record['unmatched']=True
                else:
                    record['unmatched']=True
                    self.base[cid]=dict(item_id=cid,layer='未匹配历史候选',category='unrecognized',unit='um',values={'measured':{'value':None}},method='历史候选',observations=[],remark='本轮未匹配原始区域',measurement_missing=True)
        for cid,record in self.state['records'].items():
            base=self.base[cid]
            if base.get('category')!='dielectric' or record.get('neighbor_candidates'):continue
            neighbors=base.get('adjacent_metal_ids',[])
            matches=[other for other,r in self.state['records'].items() if r.get('image_id')==record.get('image_id') and self.base[other].get('category')=='metal' and
                     (r.get('image_item_id') in neighbors if len(neighbors)==2 else self.base[other].get('layer_number') in (base.get('layer_number'),(base.get('layer_number') or 0)+1))]
            if len(matches)==2:record['neighbor_candidates']=sorted(matches,key=lambda other:self.base[other].get('layer_number') or 0)
        for iid in self.image_ids+['']:
            current=[cid for cid in initial if (self.state['records'][cid].get('image_id') or '')==iid]
            current.sort(key=lambda cid:layer_order(self.base[cid]))
            previous=self.state.setdefault('photo_order',{}).setdefault(iid,[])
            previous.extend(cid for cid in current if cid not in previous)
        default=self.photo_sequence()
        group=self.state.setdefault('group_order',[]);group.extend(cid for cid in default if cid not in group)
        self._migrate_overrides()
        self.reduce()
        self.baseline=copy.deepcopy(self.state);self.listeners=[]

    @property
    def dirty(self):return self.state!=self.baseline

    def changed(self):
        for callback in list(self.listeners):callback()

    def photo_sequence(self):
        return [cid for iid in self.image_ids+[''] for cid in self.state['photo_order'].get(iid,[]) if cid in self.state['records']]

    def ids(self,image_id=None):
        order=self.state['group_order'] if image_id is None else self.state['photo_order'].get(image_id,[])
        return [cid for cid in order if cid in self.state['records'] and not self.state['records'][cid].get('deleted')]

    def row(self,cid):
        record=self.state['records'][cid];row=copy.copy(self.base[cid])
        row['values']=copy.deepcopy(row.get('values',{'measured':{'value':None}}));row['candidate_id']=cid
        row['values'].setdefault('measured',{'value':None})
        for key,value in record.get('changes',{}).items():
            if key=='measured':row['values']['measured']['value']=value
            else:row[key]=value
        if record.get('manual_value'):
            value=scalar_um(row['values']['measured']['value'],row.get('unit'))
            row.update(method=record['changes'].get('method','人工修订'),manual=True,replacement_applied=False,decision={'status':'accepted' if value is not None else 'unavailable','value':value,'unit':'um'})
        row['manual_geometry']=bool(record.get('manual_geometry') or row.get('manual_line'))
        if record.get('unmatched'):row['association_issue']='重识别未匹配原始区域，请核对'
        if row.get('category')=='dielectric' and record.get('neighbor_candidates'):
            neighbors=record['neighbor_candidates'];metals=[self.row(other) for other in neighbors]
            a,b=[m.get('layer_number') for m in metals]
            valid=all(m.get('category')=='metal' for m in metals) and a and b==a+1 and not any(self.state['records'][other].get('deleted') for other in neighbors)
            if valid and ('layer' not in record['changes'] or row.get('layer_number')==a):row.update(layer='Dielectric-'+str(a),layer_number=a)
            else:row['association_issue']='相邻铜层归属不连续或介质人工层号冲突，保留原厚度待确认'
        return row

    def _migrate_overrides(self):
        for old in self.table['rows']:
            prefix=f"{self.rid}|{self.kind}|{old['item_id']}|{self.kind}."
            edits={k[len(prefix):]:v for k,v in self.cells.items() if k.startswith(prefix)}
            if not edits:continue
            for field,entry in edits.items():
                iid=entry.get('source_image_id',old.get('image_id'));item_id=entry.get('source_image_item_id',old.get('image_item_id'))
                matches=[cid for cid,r in self.state['records'].items() if iid and item_id and r.get('image_id')==iid and r.get('image_item_id')==item_id]
                if len(matches)!=1:
                    cid='override:'+old['item_id']
                    if cid not in self.base:
                        self.base[cid]=copy.deepcopy(old);self.base[cid]['observations']=[]
                        self.base[cid].update(image_id=None,sheet='历史人工覆盖（来源未唯一关联）')
                        self.state['records'][cid]=dict(manual=True,image_id=None,base={k:v for k,v in self.base[cid].items() if k!='observations'},changes={},locks={})
                        self.state['photo_order'].setdefault('',[]).append(cid);self.state['group_order'].append(cid)
                    matches=[cid]
                record=self.state['records'][matches[0]]
                record['changes'][field]=entry['value'];record['locks'][field]=bool(entry.get('locked'))
                if field=='measured':record['manual_value']=True
                if field=='measured' and self.base[matches[0]].get('custom_measurement'):record['changes']['method']='人工修订'
                if field=='geometry_um':record['manual_geometry']=True
                if field=='measured' and entry.get('source_unit'):record['changes']['unit']=entry['source_unit']

    def edit(self,cid,field,value,unit='um'):
        record=self.state['records'][cid]
        if record.get('locks',{}).get(field):raise ValueError('此字段已锁定，请先解锁')
        changes=record['changes'];row=self.row(cid)
        if field in ('layer','layer_number'):
            if self.kind=='image_via':
                changes['layer']=str(value);record['locks']['layer']=True;self.changed();return
            if field=='layer_number':value=('Metal-' if row['category']=='metal' else 'Dielectric-')+str(value)
            fields=layer_fields(value)
            if fields['category']!='solder_mask':fields['surface']=None
            else:fields['layer_number']=None
            if any(record['locks'].get(k) and row.get(k)!=v for k,v in fields.items()):raise ValueError('关联的材料或层号已锁定')
            changes.update(fields)
            for key in fields:record['locks'][key]=True
        elif field=='category':
            if self.kind=='image_via':
                if value not in ('left_wall','right_wall','visible_diameter'):raise ValueError('请选择left_wall、right_wall或visible_diameter')
                changes[field]=value;record['locks'][field]=True;self.changed();return
            if value not in ('metal','dielectric','solder_mask'):raise ValueError('材料类别无效')
            name='SolderMask-'+(row.get('surface') or 'Top') if value=='solder_mask' else ('Metal-' if value=='metal' else 'Dielectric-')+str(row.get('layer_number') or 1)
            return self.edit(cid,'layer',name,unit)
        else:
            if field in ('measured','geometry_um'):
                blank=value is None or not str(value).strip()
                value=None if blank else scalar_um(value,unit)
                if not blank and (value is None or value<0):raise ValueError('请输入有效的非负长度，或清空为缺失值')
                if field=='measured':changes['unit']='um'
                if field=='measured':record['manual_value']=True
                if field=='measured' and row.get('custom_measurement'):changes['method']='人工修订'
                if field=='geometry_um':record['manual_geometry']=True
            if field=='unit':
                value=normalize(value)
                if not value:raise ValueError('未知源单位')
            changes[field]=value;record['locks'][field]=True
        if not self.state.get('group_manual'):self.state['group_order']=self.photo_sequence()
        self.changed()

    def lock(self,cid,locked,fields=None):
        record=self.state['records'][cid]
        fields=set(fields) if fields is not None else set(record.get('locks',{}))|{'measured','layer','layer_number','category','geometry_um','unit','remark'}
        if locked:
            row=self.row(cid)
            for field in fields:
                value=row['values']['measured'].get('value') if field=='measured' else row.get(field)
                record['changes'].setdefault(field,value)
        record['locks'].update({field:locked for field in fields});self.changed()

    def add(self,image_id=None):
        cid=uuid.uuid4().hex
        row=dict(item_id=cid,image_id=image_id,image_item_id='',layer='Metal-1',layer_number=1,category='metal',unit='um',
            values={'measured':{'value':None}},geometry_um=None,minimum=None,maximum=None,pixels=None,method='人工补录',manual=True,
            observations=[],sheet=next((im['file_name'] for im in self.table['result']['images'] if im['image_id']==image_id),'组级人工补录'),remark='',source_file='',is_summary=False,acquisition_eligible=True)
        self.base[cid]=row;self.state['records'][cid]=dict(manual=True,image_id=image_id,base=copy.deepcopy(row),changes={},locks={})
        self.state['photo_order'].setdefault(image_id or '',[]).append(cid);self.state['group_order'].append(cid)
        self.changed();return cid

    def delete(self,cid):
        self.state['records'][cid]['deleted']=True;self.changed()

    def restore_deleted(self):
        for record in self.state['records'].values():record.pop('deleted',None)
        self.changed()

    def move(self,cid,step,image_id=None):
        order=self.state['group_order'] if image_id is None else self.state['photo_order'][image_id]
        visible=self.ids(image_id);index=visible.index(cid);target=index+step
        if not 0<=target<len(visible):return
        a,b=order.index(cid),order.index(visible[target]);order[a],order[b]=order[b],order[a]
        if image_id is None:self.state['group_manual']=True
        elif not self.state.get('group_manual'):self.state['group_order']=self.photo_sequence()
        self.changed()

    def sort(self,image_id=None):
        order=self.state['group_order'] if image_id is None else self.state['photo_order'][image_id]
        order.sort(key=lambda cid:layer_order(self.row(cid)))
        if image_id is None:self.state['group_manual']=True
        elif not self.state.get('group_manual'):self.state['group_order']=self.photo_sequence()
        self.changed()

    def reset_order(self):
        self.state['group_manual']=False;self.state['group_order']=self.photo_sequence();self.changed()

    def discard(self):self.state=copy.deepcopy(self.baseline);self.changed()

    def valid(self,cid):
        row=self.row(cid)
        value=scalar_um(row.get('values',{}).get('measured',{}).get('value'),row.get('unit'))
        accepted=row.get('manual') or row.get('replacement_applied') or row.get('decision',{}).get('status')=='accepted'
        return value is not None and bool(accepted) and not row.get('association_issue') and not self.state['records'][cid].get('unmatched')

    def winners(self):
        chosen={};groups={}
        for cid in self.ids():
            key=layer_key(self.row(cid));groups.setdefault(key,[]).append(cid)
            if self.valid(cid):chosen[key]=cid
        return chosen,groups

    def reduce(self):
        from slice_vision import stable
        from layer_sequence import admission
        chosen,groups=self.winners();rows=[];old={layer_key(r):r for r in self.table['rows']}
        matching=admission(self.table['result'])
        for key,ids in groups.items():
            cid=chosen.get(key,ids[-1]);row={k:copy.deepcopy(v) for k,v in self.row(cid).items() if k!='observations'};previous=old.get(key)
            row['item_id']=previous['item_id'] if previous else stable(self.table['table_id'],'effective',*key)
            row['source_candidate_id']=cid;row['candidate_ids']=ids
            row['candidate_locks']=copy.deepcopy(self.state['records'][cid]['locks'])
            row['source_selection']={'policy':'intermediate_order','candidate_id':cid,'image_id':row.get('image_id'),'image_item_id':row.get('image_item_id')}
            row['observations']=[o for i in ids for o in self.row(i).get('observations',[])]
            row['measurement_missing']=key not in chosen
            if key not in chosen:
                row['values']['measured']['value']=None;row['geometry_um']=None
                row['decision']={'status':'unavailable','value':None,'unit':row.get('unit','um')};row['remark']='同层全部候选无有效值；'+row.get('remark','')
            row['statistics_allowed']=matching['statistics_allowed'];row['group_matching_state']=matching['state']
            rows.append(row)
        for key,previous in old.items():
            if key not in groups:
                row={k:copy.deepcopy(v) for k,v in previous.items() if k!='observations'};row.update(observations=[],geometry_um=None,measurement_missing=True,manual=False,
                    replacement_applied=False,decision={'status':'unavailable','value':None},remark='该层没有参与汇总的候选')
                row['values']={'measured':{'value':None}};row['source_selection']={'policy':'intermediate_order'};rows.append(row)
        expected=self.table['result'].get('expected_layers')
        present={self.row(cid).get('layer_number') for cid in self.ids() if self.row(cid).get('category')=='metal'}
        invalid=bool(expected and present!=set(range(1,expected+1))) or any(self.row(cid).get('association_issue') for cid in self.ids())
        self.state['invalid_structure']=invalid
        if invalid:
            for row in rows:row.update(statistics_allowed=False,group_matching_state='conflict')
        return sorted(rows,key=layer_order)

    def preview(self):
        before={layer_key(r):r for r in self.table['rows']};lines=[]
        for row in self.reduce():
            old=before.get(layer_key(row),{});a=old.get('values',{}).get('measured',{}).get('value');b=row['values']['measured'].get('value')
            if a!=b or old.get('source_candidate_id')!=row.get('source_candidate_id') or old.get('sheet')!=row.get('sheet'):
                lines.append(f"{row['layer']}: {a} → {b} {row.get('unit','')}；来源 {row.get('sheet','')}，候选 {row.get('source_candidate_id','')[:8]}")
        return lines or ['采用结果未改变；将保存候选、顺序或锁定修改。']


def commit(store,draft):
    from slice_library import IMAGE_KEYS,get_table
    prefix=draft.rid+'|'+draft.kind+'|';ids={r['item_id'] for r in draft.table['rows']}
    def relevant(data):
        return {k:v for k,v in data.items() if k.startswith(prefix) and k.split('|')[2] in ids}
    rows=draft.reduce();state=copy.deepcopy(draft.state);state['revision']=state.get('revision',0)+1
    with store.transaction() as tx:
        current=get_table(store,draft.rid,draft.table['table_id'],False)
        if current.get('review_editor',{}).get('revision',0)!=draft.baseline.get('revision',0) or current['result']!=draft.table['result']:
            raise ValueError('该图片组已在其他窗口修改，请重新打开后合并')
        cells=store.get_state('overrides',{}).get('cells',{})
        if relevant(cells)!=relevant(draft.cells):raise ValueError('主表的相关单元格已修改，请重新打开审查，避免覆盖外部修改')
        cached=store.conn.execute('SELECT data FROM report_view_cache WHERE report_id=?',(draft.rid,)).fetchone() if store.conn.execute("SELECT 1 FROM sqlite_master WHERE name='report_view_cache'").fetchone() else None
        siblings=store.conn.execute('SELECT group_id,report_id,data FROM image_group_view_cache WHERE report_id=? AND group_id!=?',(draft.rid,draft.table['table_id'])).fetchall() if cached else []
        field=IMAGE_KEYS[draft.kind]
        index=store.conn.execute("SELECT j.key FROM reports r,json_each(r.data,?) j WHERE r.id=? AND json_extract(j.value,'$.table_id')=?",('$.'+field,draft.rid,draft.table['table_id'])).fetchone()
        if index is None:raise ValueError('图片组已删除')
        path=f'$.{field}[{index[0]}]'
        history=json.dumps(dict(at=datetime.now().isoformat(),review_editor=current.get('review_editor'),rows=[{k:v for k,v in r.items() if k!='observations'} for r in current['rows']]),ensure_ascii=False)
        store.conn.execute("UPDATE reports SET data=json_set(data,?,json(?),?,json(?),?,json_insert(COALESCE(json_extract(data,?),'[]'),'$[#]',json(?))) WHERE id=?",
            (path+'.rows',json.dumps(rows,ensure_ascii=False),path+'.review_editor',json.dumps(state,ensure_ascii=False),path+'.edit_history',path+'.edit_history',history,draft.rid))
        overrides=store.get_state('overrides',{});overrides['cells']={k:v for k,v in overrides.get('cells',{}).items() if k not in relevant(cells)};store._state('overrides',overrides)
        updated={**current,'rows':rows,'review_editor':state};store.write_image_md(draft.rid,updated,tx)
        if cached:
            view=json.loads(cached[0]);store.conn.executemany('INSERT OR REPLACE INTO image_group_view_cache VALUES(?,?,?)',siblings)
            summary=store._cache_image_group(draft.rid,updated);view[field]=[summary if t['table_id']==updated['table_id'] else t for t in view.get(field,[])]
            store.conn.execute('INSERT OR REPLACE INTO report_view_cache VALUES(?,?)',(draft.rid,json.dumps(view,ensure_ascii=False)))
    draft.state=state;draft.baseline=copy.deepcopy(state);draft.table=updated;draft.cells=copy.deepcopy(overrides['cells']);draft.changed()
    return updated


def rebase(previous,replacement,rid,cells):
    draft=CandidateDraft(previous,rid,cells)
    for cid,record in draft.state['records'].items():
        if not record.get('manual'):
            if record.get('image_item_id'):
                before=draft.row(cid)
                record['base']={k:copy.deepcopy(v) for k,v in before.items() if k!='observations'}
                record['base']['observations']=[{k:copy.deepcopy(v) for k,v in o.items() if k not in ('contour_measurement','legacy_measurement','lines','localization_lines')} for o in before.get('observations',[])]
            record['changes']={k:v for k,v in record['changes'].items() if record.get('locks',{}).get(k) or k=='remark'}
            if 'measured' not in record['changes']:record.pop('manual_value',None)
            if 'geometry_um' not in record['changes']:record.pop('manual_geometry',None)
    replacement['review_editor']=draft.state
    refreshed=CandidateDraft(replacement,rid)
    refreshed.state['revision']=draft.state.get('revision',0)+1
    replacement['rows']=refreshed.reduce();replacement['review_editor']=refreshed.state
    return replacement
