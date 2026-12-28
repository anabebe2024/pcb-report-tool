"""Offline spreadsheet/configuration exchange; no solver or UI dependency."""
import copy
import csv
import hashlib
import json
from pathlib import Path,PurePosixPath
import tarfile
import time
import uuid
import zipfile
from xml.sax.saxutils import escape
from excel_dataset_builder import read_shared_strings,read_sheet_map,read_sheet_rows
from file_io import digest
from simulation_model import new_task,operation_plan,SCHEMA_VERSION
from simulation_electrical import DC_FIELDS,SI_FIELDS,normalize_connection

LAYER_FIELDS=('name','category','thickness','unit','material','notes')



def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        temp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
        # Windows readers can briefly deny replacement of an otherwise writable progress file.
        for attempt in range(10):
            try:temp.replace(path);break
            except PermissionError as exc:
                if getattr(exc,'winerror',None) not in (5,32,33) or attempt==9:raise
                time.sleep(.02)
    finally:
        if temp.exists():temp.unlink()


def read_table(path):
    path=Path(path)
    if path.suffix.lower()=='.csv':
        with path.open(encoding='utf-8-sig',newline='') as stream:
            reader=csv.DictReader(stream);header=reader.fieldnames or []
            if len(set(header))!=len(header):raise ValueError('表头包含重复列名')
            rows=list(reader)
            if any(None in row for row in rows):raise ValueError('CSV数据列数超出表头')
            return rows
    if path.suffix.lower()!='.xlsx':raise ValueError('仅支持UTF-8 CSV或XLSX')
    with zipfile.ZipFile(path) as z:
        shared=read_shared_strings(z);sheets=read_sheet_map(z)
        if len(sheets)!=1:raise ValueError('标准模板应只有一个工作表')
        rows=read_sheet_rows(z,sheets[0][1],shared,max_rows=1048576)
        if not rows:return []
        header=rows[0]
        if len(set(header))!=len(header):raise ValueError('表头包含重复列名')
        return [{key:row[i] if i<len(row) else '' for i,key in enumerate(header) if key} for row in rows[1:] if any(row)]


def write_table(path,fields,rows=()):
    path=Path(path)
    rows=[{k:(','.join(v) if isinstance(v,list) else v) for k,v in row.items()} for row in rows]
    if path.suffix.lower()=='.csv':
        with path.open('w',encoding='utf-8-sig',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
        return
    if path.suffix.lower()!='.xlsx':raise ValueError('请选择CSV或XLSX')
    from measurement_data import column_name
    ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    xml=[]
    for r,values in enumerate([list(fields)]+[[row.get(k,'') for k in fields] for row in rows],1):
        cells=''.join(f'<c r="{column_name(c)}{r}" t="inlineStr"><is><t xml:space="preserve">{escape(str(v))}</t></is></c>' for c,v in enumerate(values,1))
        xml.append(f'<row r="{r}">{cells}</row>')
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="template" sheetId="1" r:id="r1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml',f'<worksheet xmlns="{ns}"><sheetData>'+''.join(xml)+'</sheetData></worksheet>')


def external_layers(path):
    result=[];sha=digest(path)
    for index,row in enumerate(read_table(path)):
        if not all(key in row for key in LAYER_FIELDS[:4]):raise ValueError('叠层模板缺少name/category/thickness/unit列')
        result.append(dict(row,id=uuid.uuid4().hex,status='manual',source=dict(kind='external',file_name=Path(path).name,
                      file_sha256=sha,row=index+2,raw=copy.deepcopy(row))))
    return result


def safe_member(name):
    name=name.replace('\\','/')
    p=PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts or ':' in name:raise ValueError('ODB++压缩包包含不安全路径')


def design_info(path):
    path=Path(path).absolute()
    if path.is_symlink() or path.is_junction():raise ValueError('设计输入不能是链接')
    path=path.resolve()
    edb=path.suffix.lower() in ('.edb','.aedb')
    if edb and (not path.is_dir() or not (path/'edb.def').is_file() or not (path/'edb.def').stat().st_size):
        raise ValueError('EDB目录必须包含非空edb.def')
    if path.is_dir():
        files=sorted(p for p in path.rglob('*') if p.is_file())
        if any(p.is_symlink() or p.is_junction() for p in path.rglob('*')):raise ValueError('设计目录不能包含链接')
        names=[p.relative_to(path).as_posix().lower() for p in files]
        h=hashlib.sha256()
        for p in files:h.update(p.relative_to(path).as_posix().encode()+b'\0'+bytes.fromhex(digest(p)))
        sha=h.hexdigest()
    elif path.name.lower().endswith(('.tgz','.tar.gz','.zip')):
        if path.suffix.lower()=='.zip':
            with zipfile.ZipFile(path) as z:
                entries=z.infolist();names=[i.filename.lower() for i in entries]
                if any((i.external_attr>>16)&0o170000==0o120000 for i in entries):raise ValueError('设计包不能包含链接')
        else:
            with tarfile.open(path,'r:*') as archive:
                entries=archive.getmembers();names=[i.name.lower() for i in entries]
                if any(not(i.isfile() or i.isdir()) for i in entries):raise ValueError('设计包不能包含链接或设备文件')
        for name in names:safe_member(name)
        sha=digest(path)
    else:raise ValueError('请选择ODB++目录、TGZ、TAR.GZ或ZIP')
    if not edb and (not any(n.endswith('matrix/matrix') for n in names) or not any('/steps/' in '/'+n for n in names)):
        raise ValueError('未找到ODB++的matrix/matrix和steps结构')
    return dict(path=str(path),format='edb' if edb else 'odb++',sha256=sha,name=path.name)


def load_task(data):
    if not isinstance(data,dict) or type(data.get('schema_version')) is not int or data.get('schema_version') not in (SCHEMA_VERSION,2):raise ValueError('不支持的仿真任务版本')
    task=new_task();task.update(copy.deepcopy(data))
    for key in ('layers','dc_sources','si_ports'):
        if not isinstance(task[key],list) or not all(isinstance(v,dict) for v in task[key]):raise ValueError('任务列表无效：'+key)
    for key in ('materials','mapping','inventory','design','confirmations','setup'):
        if not isinstance(task[key],dict):raise ValueError('任务对象无效：'+key)
    ids=[row.get('id') for row in task['layers']]
    if not all(isinstance(value,str) and value for value in ids) or len(set(ids))!=len(ids):raise ValueError('叠层记录ID无效或重复')
    if not all(isinstance(value,dict) for value in task['materials'].values()):raise ValueError('材料模板必须为对象')
    if not all(isinstance(value,str) for value in task['mapping'].values()):raise ValueError('目标层ID必须为文本')
    if task['schema_version']==2:
        from simulation_parameters import upgrade_task
        task=upgrade_task(task)
        for key in ('dc_sources','si_ports'):
            task[key]=[dict(normalize_connection(r),id=r.get('id',f'legacy-{key}-{i}')) for i,r in enumerate(task[key])]
        for key in ('dc_sources','si_ports','si_pairs'):
            if not isinstance(task[key],list) or not all(isinstance(r,dict) for r in task[key]):raise ValueError('任务列表无效：'+key)
            ids=[r['id'] for r in task[key] if 'id' in r]
            if not all(isinstance(v,str) and v for v in ids) or len(set(ids))!=len(ids):raise ValueError('连接ID无效或重复')
        if not isinstance(task['si_pairs'],list) or not all(isinstance(r,dict) for r in task['si_pairs']):raise ValueError('差分配对应为记录列表')
        inventory=task['inventory']
        layers=inventory.get('layers',[]);nets=inventory.get('nets',[]);components=inventory.get('components',{})
        if not isinstance(layers,list) or not all(isinstance(r,dict) and isinstance(r.get('id'),str) and r['id'] and ('order' not in r or type(r['order']) is int) for r in layers):raise ValueError('设计层清单结构无效')
        if len({r['id'] for r in layers})!=len(layers):raise ValueError('设计层ID重复')
        if not isinstance(nets,list) or not all(isinstance(v,str) and v for v in nets) or len(set(nets))!=len(nets):raise ValueError('网络清单无效')
        if not isinstance(components,dict) or not all(isinstance(v,dict) and all(isinstance(n,str) for n in v.values()) for v in components.values()):raise ValueError('器件引脚清单无效')
        details=inventory.get('component_details',{})
        if not isinstance(details,dict) or not all(isinstance(d,dict) and isinstance(d.get('pins',{}),dict) and all(isinstance(p,dict) for p in d.get('pins',{}).values()) and isinstance(d.get('source_model',{}),dict) for d in details.values()):raise ValueError('器件来源及引脚详情结构无效')
        for key in ('project','boundaries','execution','parameter_modes','parameter_sources'):
            if not isinstance(task[key],dict):raise ValueError('任务对象无效：'+key)
        if 'net_review' in task and (not isinstance(task['net_review'],dict) or not isinstance(task['net_review'].get('roles',{}),dict) or not all(isinstance(v,dict) for v in task['net_review'].get('roles',{}).values())):raise ValueError('网络审核应为对象')
        if 'component_history' in task and (not isinstance(task['component_history'],list) or not all(isinstance(r,dict) for r in task['component_history'])):raise ValueError('器件历史应为记录列表')
        if not isinstance(task['component_rules'],list) or not all(isinstance(r,dict) for r in task['component_rules']):
            raise ValueError('元件配置应为记录列表')
    return task


def write_bundle(path,task):
    plan=operation_plan(task)
    if design_info(task['design']['path'])['sha256']!=task['design']['sha256']:raise ValueError('ODB++内容已变化，请重新审核')
    files={'task.json':json.dumps(task,ensure_ascii=False,indent=2,allow_nan=False).encode(),
           'plan.json':json.dumps(plan,ensure_ascii=False,indent=2,allow_nan=False).encode(),
           'README.txt':'仿真前处理配置包；未执行求解，未声明原生软件设置成功。原ODB++和仿真工程不随包提供。'.encode('utf8')}
    manifest=dict(schema_version=SCHEMA_VERSION,files={n:hashlib.sha256(v).hexdigest() for n,v in files.items()})
    path=Path(path);temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED) as z:
            for name,value in files.items():z.writestr(name,value)
            z.writestr('manifest.json',json.dumps(manifest,indent=2))
        temp.replace(path)
    finally:
        if temp.exists():temp.unlink()


def read_bundle(path):
    with zipfile.ZipFile(path) as z:
        manifest=json.loads(z.read('manifest.json'))
        if manifest.get('schema_version')!=SCHEMA_VERSION:raise ValueError('不支持的配置包版本')
        if len(set(z.namelist()))!=len(z.namelist()):raise ValueError('配置包含重复文件')
        if not {'task.json','plan.json','README.txt'}<=set(manifest.get('files',{})):raise ValueError('配置包缺少必需校验项')
        for name,sha in manifest['files'].items():
            safe_member(name)
            if hashlib.sha256(z.read(name)).hexdigest()!=sha:raise ValueError('配置包校验失败：'+name)
        return load_task(json.loads(z.read('task.json')))
