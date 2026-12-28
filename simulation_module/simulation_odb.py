"""Read ODB++ source identities, never native solver objects or inferred thickness.

Record layout follows Siemens ODB++ Design 8.1 CMP/TOP and NET/SNT records.
Pin indices are identities; toeprint labels need not be unique.
"""
from contextlib import ExitStack
from pathlib import Path
import shlex
import re
import shutil
import tarfile
import zipfile
import math

from simulation_io import design_info,safe_member
from simulation_circuit import UNITS
from simulation_electrical import number

SOURCE_BINDING_VERSION = 2


def component_metadata(record):
    properties=record.get('properties',{})
    def unique(keys):
        values={v['value'] for k,items in properties.items() if k.casefold() in keys for v in items}
        return next(iter(values)) if len(values)==1 else ''
    record['part_number']=unique({'manufacturerpartnumber','partnumber','cpn'})
    record['package']=unique({'packagereference','footprint','pkg'})
    record['raw_value']=unique({'value'})
    match=re.fullmatch(r'\s*([+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)\s*([A-Za-z]+)\s*',record['raw_value'],re.I)
    if match:
        for kind,units in UNITS.items():
            if match[2] in units:record['source_model']=dict(kind=kind,**{kind:dict(value=match[1],unit=match[2])})


def tokens(text):
    lexer=shlex.shlex(text,posix=True,punctuation_chars=';')
    lexer.whitespace_split=True;lexer.commenters='';lexer.escape=''
    values=list(lexer)
    # shlex groups adjacent punctuation: both ';' and ';;' start ODB attributes/IDs.
    end=next((i for i,value in enumerate(values) if value and set(value)=={';'}),len(values))
    return values[:end]


def identifier(value):
    if not value or '\ufffd' in value or any(ord(c)<32 for c in value):raise ValueError('源标识为空或无法可靠解码')
    return value


class ODBSource:
    """Index only; never extract archives to arbitrary paths or decode geometry."""
    def __init__(self,path,encoding="utf-8-sig"):

        if encoding not in ('auto','utf-8-sig','gb18030'):raise ValueError('请选择自动检测、UTF-8或GB18030源编码')
        self.encoding=encoding;self.path=Path(path);self.stack=ExitStack();self.notes=[];self.index={}

    def __enter__(self):
        try:
            if self.path.is_dir():
                entries=[(p.relative_to(self.path).as_posix(),p) for p in self.path.rglob('*') if p.is_file()]
                self.read_bytes=lambda p:p.read_bytes()
            elif self.path.suffix.lower()=='.zip':
                archive=self.stack.enter_context(zipfile.ZipFile(self.path))
                entries=[(e.filename,e) for e in archive.infolist() if not e.is_dir()]
                self.read_bytes=archive.read
            else:
                archive=self.stack.enter_context(tarfile.open(self.path,'r:*'))
                entries=[(e.name,e) for e in archive.getmembers() if e.isfile()]
                def read(member):
                    with archive.extractfile(member) as stream:return stream.read()
                self.read_bytes=read
            for name,entry in entries:
                safe_member(name);key=name.replace('\\','/').strip('/').casefold()
                if key in self.index:raise ValueError('归档路径重复或大小写冲突：'+name)
                self.index[key]=(name,entry)
            matrices=[k for k in self.index if k=='matrix/matrix' or k.endswith('/matrix/matrix')]
            if len(matrices)!=1:raise ValueError('必须且只能包含一个ODB++设计根目录')
            self.root=matrices[0][:-len('matrix/matrix')]
            return self
        except Exception:
            self.stack.close();raise

    def __exit__(self,*args):self.stack.close()

    def text(self,relative):
        key=self.root+relative.casefold()
        if key not in self.index:raise ValueError('缺少ODB++资料：'+relative)
        name,entry=self.index[key]
        size=entry.stat().st_size if isinstance(entry,Path) else getattr(entry,'file_size',getattr(entry,'size',0))
        if size>64*1024*1024:raise ValueError('源清单文本超过64 MiB读取限额：'+name)
        data=self.read_bytes(entry)
        try:
            if self.encoding=='auto':
                try:text=data.decode('utf-8-sig');detected='utf-8-sig'
                except UnicodeDecodeError:text=data.decode('gb18030');detected='gb18030'
                if not data.isascii():
                    self.encoding=detected;self.notes.append('源文本编码检测为'+detected+'：'+name+'；请核对中文网络名称，异常时可手动指定编码')
            else:text=data.decode(self.encoding)
        except UnicodeDecodeError as exc:raise ValueError('源文本编码不匹配：请在导入区的“文字编码”选择GB18030或UTF-8后重新解析；未替换乱码。文件：'+name) from exc
        return [(n,line.strip()) for n,line in enumerate(text.splitlines(),1) if line.strip() and not line.lstrip().startswith('#')]


def matrix_blocks(rows):
    result={'STEP':[],'LAYER':[]};kind=None;record={}
    for line,text in rows:
        if text.endswith('{'):
            if kind is not None:raise ValueError('matrix存在嵌套块')
            kind=text[:-1].strip();record={'source_line':line}
            if kind not in result:raise ValueError('不支持的matrix块：'+kind)
        elif text=='}':
            if kind is None:raise ValueError('matrix结束标记无起始块')
            result[kind].append(record);kind=None
        elif kind:
            key,separator,value=text.partition('=')
            if not separator or key.strip() in record:raise ValueError('matrix字段无效或重复')
            record[key.strip()]=value.strip()
        else:raise ValueError('matrix块外存在未识别内容')
    if kind is not None:raise ValueError('matrix块未结束')
    return result


def layer_thickness(rows,category,relative):
    """Standard attrlist units: copper MM means microns, INCH means oz/ft²."""
    attribute='.copper_weight' if category=='metal' else '.layer_dielectric'
    entries={}
    for line,text in rows:
        key,separator,value=text.partition('=')
        if separator:entries.setdefault(key.strip(),[]).append(dict(line=line,value=value.strip()))
    evidence=dict(file=relative,attribute=attribute,records=entries.get(attribute,[]),unit_records=entries.get('UNITS',[]))
    values={r['value'] for r in evidence['records']};units={r['value'] for r in evidence['unit_records']}
    result=dict(thickness_um=None,thickness_status='missing',thickness_source=evidence)
    if not values:result['thickness_issue']='源文件未提供本层厚度属性';return result
    if len(values)!=1 or len(units)!=1:result['thickness_issue']='厚度属性或单位缺失／冲突';return result
    raw=next(iter(values));unit=next(iter(units));evidence.update(raw_value=raw,source_unit=unit)
    if unit not in ('INCH','MM') or not number(raw,positive=True):result['thickness_issue']='源厚度或单位无效，未推测填值';return result
    if category=='metal':
        # Imperial copper weight is not an exact geometric measurement; retain confirmation.
        factor=1 if unit=='MM' else 1.35*25.4
        evidence.update(method='copper_microns' if unit=='MM' else 'copper_weight_nominal',um_per_source_unit=factor)
        status='valid' if unit=='MM' else 'candidate'
    else:
        factor=1000 if unit=='MM' else 25400
        evidence.update(method='length_unit_conversion',um_per_source_unit=factor);status='valid'
    value=float(raw)*factor
    if not math.isfinite(value):result['thickness_issue']='源厚度换算溢出';return result
    result.update(thickness_um=value,thickness_status=status,thickness_issue='铜重按1 oz/ft²≈1.35 mil名义换算，需核对设计铜厚' if status=='candidate' else '')
    return result


def cadnet_points(source,relative):
    """Independent pad-location evidence; CADNET B means both sides, D means bottom."""
    if source.root+relative not in source.index:return {}
    rows=source.text(relative);units=next((t.split('=',1)[1] for _,t in rows if t.startswith('UNITS=')),None)
    if units not in ('MM','INCH'):return {}
    scale=25.4 if units=='INCH' else 1.;names={};points={}
    for line,text in rows:
        fields=tokens(text)
        if not fields:continue
        if fields[0].startswith('$') and len(fields)==2:names[fields[0][1:]]=fields[1]
        elif fields[0].isdigit() and len(fields)>=5 and fields[0] in names and fields[4] in ('T','D','B'):
            x,y=float(fields[2])*scale,float(fields[3])*scale
            if not math.isfinite(x) or not math.isfinite(y):continue
            for side in ('T','B') if fields[4]=='B' else ('T',) if fields[4]=='T' else ('B',):
                points.setdefault((side,round(x,6),round(y,6)),[]).append(dict(net=names[fields[0]],x=x,y=y,line=line))
    return points


def cadnet_matches(points,side,x,y):
    return [p for p in points.get((side,round(x,6),round(y,6)),[]) if math.isclose(p['x'],x,rel_tol=0,abs_tol=1e-7) and math.isclose(p['y'],y,rel_tol=0,abs_tol=1e-7)]


def source_inventory(path,step='',encoding='utf-8-sig',progress=lambda value:None):
    """Return source-only identities and evidence. No native capability is granted."""
    with ODBSource(path,encoding) as source:
        blocks=matrix_blocks(source.text('matrix/matrix'));steps=[identifier(r.get('NAME','')) for r in blocks['STEP']]
        if not steps or len({s.casefold() for s in steps})!=len(steps):raise ValueError('设计步骤为空或重复')
        if not step and len(steps)>1:return dict(state='requires_step_selection',steps=steps,native_settings_applied=False)
        selected=next((s for s in steps if s.casefold()==step.casefold()),None) if step else steps[0]
        if selected is None:raise ValueError('所选设计步骤不存在')
        if '/' in selected or '\\' in selected or selected in ('.','..'):raise ValueError('设计步骤标识无效')
        prefix='steps/'+selected.casefold()+'/';layers=[];other=[];names=set();orders=set()
        categories={'SIGNAL':'metal','POWER_GROUND':'metal','MIXED':'metal','DIELECTRIC':'dielectric','SOLDER_MASK':'solder_mask'}
        for record in blocks['LAYER']:
            name=identifier(record.get('NAME',''));order=int(record.get('ROW','0'))
            if '/' in name or '\\' in name or name in ('.','..') or name.casefold() in names or order<=0 or order in orders:raise ValueError('层名称或matrix顺序无效／重复')
            names.add(name.casefold());orders.add(order);kind=record.get('TYPE','')
            row=dict(id='odb:'+str(order),name=name,order=order,native_type=kind,source=dict(file='matrix/matrix',line=record['source_line'],raw=record))
            if kind in categories and record.get('CONTEXT')=='BOARD':
                row['category']=categories[kind];row['thickness_um']=None;row['material_name']=record.get('DIELECTRIC_NAME','')
                attr=prefix+'layers/'+name.casefold()+'/attrlist'
                attributes=source.text(attr) if source.root+attr in source.index else []
                row['source_attributes']=[text for _,text in attributes]
                row.update(layer_thickness(attributes,row['category'],attr))
                layers.append(row)
            else:other.append(row)
        layers.sort(key=lambda r:r['order']);other.sort(key=lambda r:r['order'])
        if not layers:raise ValueError('未读取到物理叠层')
        progress(dict(phase='读取网络及器件引脚',current=0,total=None))
        eda_path=prefix+'eda/data';net_names=[];subnet=-1;links={};subnets={};subnet_lines={}
        for line,text in source.text(eda_path):
            if text.split(None,1)[0] not in ('NET','SNT'):continue
            fields=tokens(text)
            if fields[0]=='NET':
                if len(fields)!=2:raise ValueError('NET记录格式无效：'+str(line))
                net_names.append(identifier(fields[1]));subnet=-1
            elif fields[0]=='SNT':
                if not net_names:raise ValueError('SNT记录前缺少NET')
                subnet+=1
                if len(fields)>1 and fields[1]=='TOP':
                    if len(fields)!=5 or fields[2] not in ('T','B'):raise ValueError('SNT TOP记录格式不支持')
                    key=(fields[2],int(fields[3]),int(fields[4]))
                    links.setdefault(key,[]).append((len(net_names)-1,subnet))
                    subnets[(len(net_names)-1,subnet)]=key
                    subnet_lines[(len(net_names)-1,subnet)]=line
        if not net_names or len(set(net_names))!=len(net_names):raise ValueError('网络清单为空或重复')
        components={};details={};seen_links=set();files=[];conflicts=[];reconciled=[];unconnected=0;cadnet=None
        cadnet_path=prefix+'netlists/cadnet/netlist'
        for name,side in [('comp_+_top','T'),('comp_+_bot','B')]:
            relative=prefix+'layers/'+name+'/components'
            if source.root+relative in source.index:files.append((relative,side))
        if not files:raise ValueError('缺少标准器件components文件，不能建立完整连接清单')
        reference_modes={}
        for relative,side in files:
            records=source.text(relative);component_index=-1;ordinal=0;checks=[]
            for _,text in records:
                fields=tokens(text)
                if not fields:continue
                if fields[0]=='CMP':component_index+=1;ordinal=0
                elif fields[0]=='TOP' and len(fields)==9:
                    pin,net,sub=int(fields[1]),int(fields[6]),int(fields[7])
                    if 0<=net<len(net_names) and net_names[net]!='$NONE$':
                        actual=subnets.get((net,sub))
                        checks.append((actual==(side,component_index,ordinal),actual==(side,component_index,pin)))
                    ordinal+=1
            # Unopposed backlinks establish one file-level convention; conflicting pins stay excluded.
            explicit=any(indexed and not ordered for ordered,indexed in checks) and not any(ordered and not indexed for ordered,indexed in checks)
            reference_modes[relative]='explicit_pin_index' if explicit else 'record_ordinal'
            units=next((t.split('=',1)[1] for _,t in records if t.startswith('UNITS=')),'INCH')
            component=None;index=-1;pin_indices=set()
            for line,text in records:
                if component is not None and text.split(None,1)[0] in ('PRP','CPN','PKG','IPN'):
                    data=tokens(text)
                    if len(data)>=3 and data[0]=='PRP':key,value=data[1],' '.join(data[2:])
                    elif data[0] in ('CPN','PKG','IPN'):key,value=data[0],' '.join(data[1:])
                    else:raise ValueError('器件属性字段不完整：'+relative+':'+str(line))
                    details[component]['properties'].setdefault(key,[]).append(dict(value=value,source_line=line));continue
                if text.split(None,1)[0] not in ('CMP','TOP'):continue
                fields=tokens(text)
                if fields[0]=='CMP':
                    if len(fields)<8:raise ValueError('CMP记录字段不足')
                    component=identifier(fields[6]);index+=1;pin_indices=set()
                    if component in components:raise ValueError('器件名称重复，不能唯一绑定：'+component)
                    components[component]={};details[component]=dict(source_file=relative,source_line=line,source_index=index,side=side,pins={},properties={},part_name=fields[7],package_index=fields[1])
                else:
                    if component is None or len(fields)!=9:raise ValueError('TOP记录缺少器件或字段数量不符')
                    pin_index,net_index,sub_index=int(fields[1]),int(fields[6]),int(fields[7]);label=identifier(fields[8])
                    if pin_index<0 or pin_index in pin_indices or not 0<=net_index<len(net_names):raise ValueError('TOP引脚索引或网络索引无效')
                    record_index=len(pin_indices);pin_indices.add(pin_index);link=(side,index,pin_index if explicit else record_index)
                    reference=(net_index,sub_index);seen_links.add(reference);pin_id=side+':'+str(pin_index)
                    backlinks=links.get(link,[]);method='direct';point_evidence=[]
                    valid=subnets.get(reference)==link and {n for n,_ in backlinks}=={net_index}
                    connected=net_names[net_index]!='$NONE$'
                    if connected and not valid and backlinks and {n for n,_ in backlinks}=={net_index}:
                        valid=True;method='eda_reverse_same_net'
                    # Missing EDA toeprints require an independent pad coordinate/net, never label alone.
                    if connected and not valid and not backlinks and units in ('MM','INCH'):
                        if cadnet is None:cadnet=cadnet_points(source,cadnet_path)
                        scale=25.4 if units=='INCH' else 1.;x,y=float(fields[2])*scale,float(fields[3])*scale
                        point_evidence=cadnet_matches(cadnet,side,x,y)
                        valid=bool(point_evidence) and {p['net'] for p in point_evidence}=={net_names[net_index]}
                        if valid:method='cadnet_position_same_net'
                    if connected and valid:
                        seen_links.update(backlinks)
                        if method!='direct':reconciled.append(dict(component=component,pin_id=pin_id,net=net_names[net_index],method=method,source_file=relative,source_line=line,declared_subnet=sub_index,eda_references=[dict(net_index=n,subnet_index=s,line=subnet_lines[(n,s)]) for n,s in backlinks],cadnet_file=cadnet_path if point_evidence else '',cadnet_lines=[p['line'] for p in point_evidence]))
                    if connected and not valid:conflicts.append(dict(component=component,pin_id=pin_id,label=label,source_file=relative,source_line=line,
                        declared_net=net_names[net_index],net_index=net_index,subnet_index=sub_index,expected_reference=list(link),
                        actual_reference=list(subnets.get(reference,())),eda_file=eda_path,eda_line=subnet_lines.get(reference),reason='TOP与EDA网络子网引用不唯一或不一致；待人工核对'))
                    if net_names[net_index]=='$NONE$':unconnected+=1
                    elif valid:components[component][pin_id]=net_names[net_index]
                    scale=25.4 if units=='INCH' else 1.
                    details[component]['pins'][pin_id]=dict(label=label,index=pin_index,record_index=record_index,net_index=net_index,subnet_index=sub_index,source_line=line,net=net_names[net_index],eligible=valid and connected,binding_evidence=method if valid and connected else 'unconnected' if not connected else 'conflict',x_mm=float(fields[2])*scale,y_mm=float(fields[3])*scale,coordinate_units_known=units in ('MM','INCH'))
            progress(dict(phase='读取器件引脚',current=len(components),total=None))
        for record in details.values():component_metadata(record)
        orphans=[dict(net_index=n,subnet_index=s,reference=list(key),source_file=eda_path,source_line=subnet_lines[(n,s)]) for (n,s),key in subnets.items() if (n,s) not in seen_links]
        return dict(schema_version=1,state='source_inventory_ready',steps=steps,step=selected,layers=layers,nonstack_layers=other,
                    nets=[n for n in net_names if n!='$NONE$'],components=components,component_details=details,
                    source_encoding='utf-8-sig' if source.encoding=='auto' else source.encoding,origin='odb_source_verified',binding_kind='odb_source_index',native_settings_applied=False,native_verified=False,
                    multizone=None,notes=source.notes,source_validation=dict(reference_modes=reference_modes,conflicts=conflicts,reconciled=reconciled,orphan_references=orphans,unconnected=unconnected,selectable_pins=sum(len(p) for p in components.values()),total_pins=sum(len(c['pins']) for c in details.values())),limitations=['仅源清单交叉核验；未转换为ANSYS原生对象','厚度按源属性读取，铜重名义换算需确认，材料性能未推测；CADNET仅用于独立焊盘连接核对','同名引脚以源索引区分，不能直接当作原生引脚名称'])


def read_source_inventory(request,workspace,progress=lambda value:None):
    source=design_info(request['design']['path'])
    if source['format']!='odb++':raise ValueError('此入口只接受ODB++；EDB接入已搁置')
    if source['sha256']!=request['design']['sha256']:raise ValueError('源设计内容已变化')
    workspace=Path(workspace).resolve();original=Path(source['path'])
    if workspace==original or workspace.is_relative_to(original):raise ValueError('工作目录不能位于源设计内')
    workspace.mkdir(parents=True,exist_ok=True);progress(dict(phase='复制校验源文件',current=0,total=None))
    if original.is_dir():
        copied=workspace/'input';shutil.copytree(original,copied)
    else:
        copied=workspace/('input'+''.join(original.suffixes));shutil.copy2(original,copied)
    if design_info(copied)['sha256']!=source['sha256']:raise ValueError('源文件复制校验失败')
    result=source_inventory(copied,request['design'].get('step',''),request.get('encoding','utf-8-sig'),progress=progress)
    if design_info(original)!=source:raise ValueError('读取期间源设计内容已变化')
    result['design_sha256']=source['sha256'];result['source_copy']=str(copied)
    return result
