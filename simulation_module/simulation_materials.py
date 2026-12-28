"""Read local AEDT AMAT files without loading AEDT, evaluating models or decrypting."""
import hashlib
import math
import os
from pathlib import Path
import re

BEGIN=re.compile(r"^\s*\$begin\s+'((?:\\.|[^'\\])*)'\s*$")
END=re.compile(r"^\s*\$end\s+'((?:\\.|[^'\\])*)'\s*$")
SIMPLE=re.compile(r"^simple\('([^']+)',\s*(.*?)\)\s*$")
ASSIGN=re.compile(r"^(\w+)\s*=\s*(.*?)\s*$")
NUMBER=re.compile(r'^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$',re.I)
FIELDS={'conductivity':'conductivity_s_m','permittivity':'permittivity',
        'dielectric_loss_tangent':'loss_tangent','permeability':'relative_permeability',
        'magnetic_loss_tangent':'magnetic_loss_tangent'}


def block_name(match):
    return re.sub(r"\\(['\\])",r'\1',match.group(1))


def logical_lines(text):
    pending='';start=1
    for number,line in enumerate(text.splitlines(),1):
        if not pending:start=number
        pending+=line.rstrip()
        if pending.endswith('\\'):
            pending=pending[:-1];continue
        yield start,pending
        pending=''
    if pending:raise ValueError('文件结尾存在未完成的续行')


def material_record(name,lines,path,file_sha,start,end,version):
    values={};raw={};complex_properties=set();stack=[];encrypted=False
    for _,line in lines:
        begin=BEGIN.fullmatch(line);finish=END.fullmatch(line)
        root=not stack or stack==['MaterialDef',name]
        if begin:
            child=block_name(begin)
            if root and child in FIELDS:complex_properties.add(child)
            if root and re.search(r'debye|djord|dispersion|frequency|anisotrop|tensor',child,re.I):complex_properties.add(child)
            stack.append(child);continue
        if finish:
            if not stack or stack.pop()!=block_name(finish):raise ValueError('材料子块未配对：'+name)
            continue
        text=line.strip()
        if stack and stack[0]=='MaterialDef' and 'ModifierData' in stack and text:
            complex_properties.add('ModifierData')
        if root and text.lower()=='isencrypted=true':encrypted=True
        if not root:continue
        simple=SIMPLE.fullmatch(text);assignment=ASSIGN.fullmatch(text)
        if simple:key,value=simple.groups()
        elif assignment:key,value=assignment.groups()
        else:
            # Other AMAT functions (tensor/nonlinear/dispersion) are evidence, not constants.
            for key in FIELDS:
                if re.search(r"\('"+re.escape(key)+r"'\s*,",text):complex_properties.add(key)
            continue
        if key not in FIELDS:continue
        raw[key]=value
        scalar=value.strip().strip("'")
        if NUMBER.fullmatch(scalar) and math.isfinite(float(scalar)):
            values[FIELDS[key]]=float(scalar)
        else:complex_properties.add(key)
    if stack:raise ValueError('材料子块未结束：'+name)
    for key in complex_properties:
        if key in FIELDS:values.pop(FIELDS[key],None)
    roles=[]
    if 'conductivity' in raw or 'conductivity' in complex_properties:roles.append('metal')
    if 'permittivity' in raw or 'permittivity' in complex_properties:roles+=['dielectric','solder_mask']
    identifier='ansys:'+hashlib.sha256((version+'|'+path.name+'|'+file_sha+'|'+str(start)+'|'+name).encode()).hexdigest()[:24]
    missing=[]
    if 'metal' in roles and (values.get('conductivity_s_m',0)<=0):missing.append('导电率不可直接使用')
    if 'dielectric' in roles:
        if values.get('permittivity',0)<=0:missing.append('介电常数不可直接使用')
        if 'loss_tangent' not in values:missing.append('未明确提供介质损耗')
    status='encrypted' if encrypted else 'complex' if complex_properties else 'incomplete' if missing else 'scalar' if roles else 'not_applicable'
    return dict(id=identifier,name=name,category='ansys_library',compatible_categories=roles,
                **values,model='constant' if status not in ('complex','encrypted') else 'ansys_unresolved',
                source=f'ANSYS AEDT {version} · {path.name} · {name}',
                library_status=status,library_review_required=status in ('complex','encrypted'),
                library_issues=missing+(['加密定义：未读取参数'] if encrypted else [])+
                               (['复杂模型待原生解析：'+', '.join(sorted(complex_properties))] if complex_properties else []),
                library_origin=dict(version=version,file_name=path.name,path=str(path),sha256=file_sha,
                                    first_line=start,last_line=end,material=name),
                properties_raw=raw)


def read_amat(path,version='unknown'):
    path=Path(path);data=path.read_bytes();sha=hashlib.sha256(data).hexdigest()
    if data.startswith((b'\xff\xfe',b'\xfe\xff')):text=data.decode('utf16');encoding='utf16'
    else:
        try:text=data.decode('utf-8-sig');encoding='utf8'
        except UnicodeDecodeError:text=data.decode('cp1252');encoding='cp1252'
    source_lines=text.splitlines()
    stack=[];records=[];body=[];name='';start=0;warnings=[]
    for number,line in logical_lines(text):
        begin=BEGIN.fullmatch(line);finish=END.fullmatch(line)
        if line.lstrip().startswith(('$begin','$end')) and not (begin or finish):
            raise ValueError(f'{path.name}:{number}无法解析块标记')
        if begin:
            if not stack:name=block_name(begin);start=number;body=[]
            else:body.append((number,line))
            stack.append(block_name(begin))
        elif finish:
            if not stack and block_name(finish)=='$index$':
                warnings.append(f'忽略尾部目录索引结束标记：{number}');continue
            if not stack or stack.pop()!=block_name(finish):raise ValueError(f'{path.name}:{number}块结束标记不匹配')
            if stack:body.append((number,line))
            elif name not in ('$base_index$','$index$','EncryptionData'):
                record=material_record(name,body,path,sha,start,number,version)
                record['library_origin']['encoding']=encoding;records.append(record)
                if record['library_status']!='encrypted':
                    record['definition_raw']='\n'.join(source_lines[start-1:number])+'\n'
        elif stack:body.append((number,line))
    if stack:raise ValueError(path.name+'存在未结束块')
    return records,dict(path=str(path),sha256=sha,records=len(records),encoding=encoding,warnings=warnings)


def discover_material_root():
    candidates=[]
    from simulation_runtime import settings
    configured=settings().get('ansys_directory')
    if configured and (Path(configured)/'syslib').is_dir():return Path(configured)/'syslib'
    for key,value in os.environ.items():
        if re.fullmatch(r'ANSYSEM_ROOT\d+',key,re.I):candidates.append(Path(value)/'syslib')
    candidates+=list(Path('D:/Program Files').glob('ANSYSEM*/ANSYS Inc/v*/AnsysEM/syslib'))
    def version(path):
        match=re.search(r'[\\/]v(\d+)[\\/]',str(path),re.I)
        return int(match.group(1)) if match else 0
    return next(iter(sorted({p.resolve() for p in candidates if p.is_dir()},key=lambda p:(version(p),str(p)),reverse=True)),None)


def load_local_materials(root=None):
    root=Path(root) if root is not None else discover_material_root()
    catalog=dict(materials={},files=[],errors=[],status='not_found')
    if root is None:return catalog
    if not root.is_dir():raise ValueError('材料库目录不存在：'+str(root))
    match=re.search(r'[\\/]v(\d{3})[\\/]',str(root),re.I)
    version=('20'+match.group(1)[:2]+'.'+match.group(1)[2]) if match else 'unknown'
    for path in sorted(root.glob('*.amat')):
        try:
            records,receipt=read_amat(path,version)
            for record in records:catalog['materials'][record['id']]=record
            catalog['files'].append(receipt)
        except (OSError,UnicodeError,ValueError) as error:
            catalog['errors'].append(dict(file=path.name,error=str(error)))
    catalog['status']='partial' if catalog['errors'] else 'loaded' if catalog['files'] else 'not_found'
    return catalog


def constant_material(value):
    """Validate a user copy; the installation's material definitions are immutable."""
    record=dict(value)
    name=str(record.get('name','')).strip()
    if not name or any(c in name for c in "\r\n\x00") or len(name)>200:
        raise ValueError('材料名称为空、过长或含换行')
    category=record.get('category')
    if category not in ('metal','dielectric','solder_mask'):raise ValueError('材料类别无效')
    required=('conductivity_s_m',) if category=='metal' else ('permittivity','loss_tangent')
    for key in FIELDS.values():
        if key not in required and record.get(key) in ('',None):continue
        try:number=float(record.get(key))
        except (TypeError,ValueError):raise ValueError('材料参数应为有限数：'+key) from None
        if isinstance(record.get(key),bool) or not math.isfinite(number) or (number<0 if key in ('loss_tangent','magnetic_loss_tangent') else number<=0):
            raise ValueError('材料参数超出范围：'+key)
        record[key]=number
    record.update(name=name,model='constant',library_status='scalar',library_review_required=False,
                  compatible_categories=[category],material_origin='custom')
    # A custom copy must not masquerade as the untouched original model.
    record.pop('definition_raw',None)
    record['id']='custom:'+hashlib.sha256(repr(sorted((k,record.get(k)) for k in ('name','category',*FIELDS.values()))).encode()).hexdigest()[:24]
    record.setdefault('source','用户自定义常数材料')
    record['library_origin']=dict(file_name='自定义材料',material=name)
    return record


def export_amat(records):
    lines=[];names=set()
    for original in records:
        if original.get('model')!='constant' or original.get('library_status') in ('complex','encrypted'):
            raise ValueError('仅常数材料支持新建AMAT导出：'+str(original.get('name','')))
        record=constant_material(original);name=record['name']
        if name in names:raise ValueError('同名材料定义不唯一：'+name)
        names.add(name)
        quoted=name.replace('\\','\\\\').replace("'","\\'")
        lines += ["$begin '"+quoted+"'","\tCoordinateSystemType='Cartesian'","\tBulkOrSurfaceType=1"]
        for native,key in FIELDS.items():
            if key in record:lines.append('\t'+native+'='+format(float(record[key]),'.17g'))
        lines.append("$end '"+quoted+"'")
    if not lines:raise ValueError('请选择至少一种材料')
    return '\n'.join(lines)+'\n'
