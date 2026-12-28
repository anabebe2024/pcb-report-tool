"""SIwave ODB import in an ASCII-only scratch directory; source remains unchanged."""
import json
import gzip
import io
import os
from pathlib import Path
import subprocess
import time
import tarfile
import uuid
import re

from simulation_adapter import stage_design
from simulation_io import atomic_json,design_info
from simulation_odb import source_inventory
from simulation_runtime import native_process
from simulation_siwave import solver_net_name


def canonical_subnets(staged,encoding,inventory):
    """Normalize proved source links only in the disposable translator input."""
    from simulation_odb import ODBSource,tokens
    changes={};report=[]
    records=inventory.get('source_validation',{}).get('reconciled',[])
    if not records:return changes,report
    relative='steps/'+inventory['step'].casefold()+'/eda/data'
    with ODBSource(staged,encoding) as odb:
        eda=odb.read_bytes(odb.index[odb.root+relative][1]).decode(encoding).splitlines()
        layer_names=next((tokens(line)[1:] for line in eda if line.startswith('LYR ')),[])
        metals={r['name'].casefold() for r in inventory['layers'] if r['category']=='metal'}
        points={};features={};geometric={};targets={};net=-1;subnet=-1;active=None
        for ref,detail in inventory['component_details'].items():
            for identity,pin in detail['pins'].items():
                if pin['eligible'] and pin.get('coordinate_units_known'):
                    key=(detail['side'],detail['source_index'],pin['net_index'],round(pin['x_mm'],6),round(pin['y_mm'],6))
                    points.setdefault(key,[]).append((ref,identity,pin))
        def finish():
            if active and len(targets)==1:
                ref,identity=next(iter(targets));pin=inventory['component_details'][ref]['pins'][identity]
                detail=inventory['component_details'][ref];mode=inventory['source_validation']['reference_modes'][detail['source_file']]
                index=pin['index'] if mode=='explicit_pin_index' else pin['record_index']
                eda[active[0]]='SNT TOP '+detail['side']+' '+str(detail['source_index'])+' '+str(index)
                geometric.setdefault((ref,identity),[]).append(active[1])
        for line_index,line in enumerate(list(eda)):
            fields=tokens(line)
            if not fields:continue
            if fields[0] in ('NET','SNT','PKG'):
                finish();active=None;targets={}
            if fields[0]=='NET':net+=1;subnet=-1
            elif fields[0]=='SNT':
                subnet+=1
                if fields[1]=='TOP':active=(line_index,subnet,fields[2],int(fields[3]))
            elif fields[0]=='FID' and active and fields[1]=='C' and 0<=int(fields[2])<len(layer_names):
                name=layer_names[int(fields[2])].casefold()
                if name not in metals:continue
                if name not in features:
                    file=relative.split('/eda/')[0]+'/layers/'+name+'/features';pads={};index=-1
                    if odb.root+file in odb.index:
                        rows=odb.text(file);units=next((v.split('=',1)[1] for _,v in rows if v.startswith('UNITS=')),None)
                        for _,text in rows:
                            f=tokens(text)
                            if f and f[0] in ('P','L','A','T','S','B'):
                                index+=1
                                if f[0]=='P' and len(f)>=6 and f[4]=='P' and units in ('MM','INCH'):
                                    scale=25.4 if units=='INCH' else 1.;pads[index]=(float(f[1])*scale,float(f[2])*scale)
                    features[name]=pads
                point=features[name].get(int(fields[3]))
                if point:
                    key=(active[2],active[3],net,round(point[0],6),round(point[1],6))
                    for ref,identity,pin in points.get(key,[]):
                        if abs(pin['x_mm']-point[0])<=1e-7 and abs(pin['y_mm']-point[1])<=1e-7:targets[(ref,identity)]=True
        finish()
        component_files={}
        by_pin={(r['component'],r['pin_id']):r for r in records}
        for ref,identity in dict.fromkeys([*by_pin,*geometric]):
            record=by_pin.get((ref,identity));detail=inventory['component_details'][ref];pin=detail['pins'][identity]
            if not pin['eligible']:raise ValueError('不能规范化未核对的源引脚')
            matches=geometric.get((ref,identity),[])
            if matches:subnet=pin['subnet_index'] if pin['subnet_index'] in matches else min(matches);method='fid_geometry'
            elif record['method']=='eda_reverse_same_net':
                subnet=min(r['subnet_index'] for r in record['eda_references'] if r['net_index']==pin['net_index'])
                method=record['method']
            else:raise ValueError('共享焊盘缺少唯一的FID几何关联：'+ref+'/'+identity)
            file=detail['source_file']
            if file not in component_files:component_files[file]=odb.read_bytes(odb.index[odb.root+file][1]).decode(encoding).splitlines()
            lines=component_files[file];line=pin['source_line']-1;fields=tokens(lines[line])
            if fields[0]!='TOP' or int(fields[1])!=pin['index']:raise ValueError('源引脚行身份变化')
            lines[line]=re.sub(r'^(\s*TOP\s+\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+)\S+',lambda m:m[1]+str(subnet),lines[line],count=1)
            report.append(dict(component=ref,pin_id=identity,method=method,old_subnet=pin['subnet_index'],new_subnet=subnet,net=pin['net']))
        output_encoding='utf-8' if encoding=='utf-8-sig' else encoding
        changes[odb.root+relative]=('\n'.join(eda)+'\n').encode(output_encoding)
        changes.update({odb.root+file:('\n'.join(lines)+'\n').encode(output_encoding) for file,lines in component_files.items()})
    return changes,report


def stage_net_names(staged,encoding,step=None,inventory=None):
    """Translate Unicode net identifiers only in the disposable import copy."""
    from simulation_odb import tokens
    mapping={};target=staged.with_name('native-input.tgz')
    normalized,records=canonical_subnets(staged,encoding,inventory) if inventory else ({},[])
    with tarfile.open(staged,'r:gz') as source,target.open('xb') as raw,gzip.GzipFile(filename='native-input.tar',mode='wb',fileobj=raw) as compressed,tarfile.open(fileobj=compressed,mode='w') as output:
        for member in source.getmembers():
            name=member.name.replace('\\','/').lower()
            data=normalized.get(name)
            if data is None:data=source.extractfile(member).read()
            if step and name.startswith('steps/') and name.split('/')[1]!=step.casefold():continue
            if step and name=='matrix/matrix':
                text=data.decode(encoding)
                def select(match):
                    identity=re.search(r'(?m)^\s*NAME\s*=\s*(.*?)\s*$',match[0])
                    if not identity or identity[1].strip('"').casefold()!=step.casefold():return ''
                    return re.sub(r'(?m)^(\s*COL\s*=)\s*\d+',r'\g<1>1',match[0])
                data=re.sub(r'(?ms)^STEP\s*\{.*?^\s*\}',select,text).encode(encoding)
            if step and name=='steps/'+step.casefold()+'/stephdr' and re.search(rb'STEP-REPEAT\s*\{',data,re.I):
                raise ValueError('所选步骤包含拼板重复引用；当前转换不能删除其子步骤，请导出独立PCB步骤')
            if member.name.replace('\\','/').lower().endswith('/eda/data'):
                lines=[]
                for line in data.decode(encoding).splitlines(keepends=True):
                    fields=tokens(line) if line.strip() else []
                    if fields and fields[0]=='NET' and len(fields)==2 and not fields[1].isascii():
                        alias=solver_net_name(fields[1]);mapping[fields[1]]=alias;line='NET '+alias+'\n'
                    lines.append(line)
                data=''.join(lines).encode(encoding)
            member.size=len(data);output.addfile(member,io.BytesIO(data))
    if records:atomic_json(staged.parent/'source-reference-normalization.json',records)
    return target,mapping


def surface_pad_evidence(source, inventory):
    """Positive circular source pads only; no inference from a component name."""
    from simulation_odb import ODBSource, tokens
    evidence=[]
    with ODBSource(source,inventory['source_encoding']) as odb:
        for layer in inventory['layers']:
            if layer['category']!='metal':continue
            relative='steps/'+inventory['step'].lower()+'/layers/'+layer['name'].lower()+'/features'
            if odb.root+relative not in odb.index:continue
            rows=odb.text(relative);units=next((s.split('=',1)[1] for _,s in rows if s.startswith('UNITS=')),None)
            if units not in ('MM','INCH'):continue
            scale=25.4 if units=='INCH' else 1.;symbols={}
            for number,line in rows:
                match=re.fullmatch(r'\$(\d+) r([\d.]+)',line)
                if match:symbols[match[1]]=float(match[2])*scale/1000
                fields=tokens(line)
                if len(fields)>=6 and fields[0]=='P' and fields[4]=='P' and fields[3] in symbols:
                    evidence.append(dict(layer=layer['name'],x=float(fields[1])*scale,y=float(fields[2])*scale,diameter=symbols[fields[3]],file=relative,line=number))
    return evidence


def repair_surface_pins(text, evidence):
    """Repair impossible spans only with matching source pad and zero-drill geometry."""
    import math
    if not re.search(r'^UNITS 0[.]001 mm',text,re.M):raise ValueError('ANF单位不是mm，不能修复引脚范围')
    layer_block=text.split('B_LAYERS',1)[1].split('E_LAYERS',1)[0]
    layers={m[1]:m[2] for m in re.finditer(r'^\s*(\d+) `([^`]+)` METAL ',layer_block,re.M)}
    block=text.split('B_PADSTACKS',1)[1].split('E_PADSTACKS',1)[0];stacks={};empty=set();new_stacks={}
    next_id=max((int(v) for v in re.findall(r'^  (\d+) `',block,re.M)),default=0)+1
    for match in re.finditer(r'(?ms)^  (\d+) `[^`]+`[^\n]*\n\s*B_PADSTACK_GEOM\n(.*?)\s*E_PADSTACK_GEOM',block):
        rows=[line.split() for line in match[2].splitlines() if line.strip()]
        if rows and all(len(row)>=6 and row[1]=='E' and all(float(v)==0 for v in row[2:5]) for row in rows):empty.add(match[1])
        if len(rows)==1 and len(rows[0])>=6:
            row=rows[0]
            if row[0] in layers and row[1]=='E' and float(row[2])>0 and float(row[4])==0 and math.isclose(float(row[2]),float(row[3]),abs_tol=1e-9):stacks[match[1]]=(row[0],float(row[2]))
    indexed={}
    for item in evidence:indexed.setdefault((item['layer'].casefold(),round(item['x'],4),round(item['y'],4)),[]).append(item)
    repairs=[]
    def update(match):
        fields=match[0].split()
        if len(fields)<11 or fields[2]==fields[3] or fields[4] not in stacks and fields[4] not in empty:return match[0]
        x,y=float(fields[5]),float(fields[6]);matches=[]
        candidates=[stacks[fields[4]]] if fields[4] in stacks else [(layer,None) for layer in layers]
        for layer,diameter in candidates:
            items=indexed.get((layers[layer].casefold(),round(x,4),round(y,4)),[])
            matches.extend((layer,item) for item in items if abs(item['x']-x)<1e-5 and abs(item['y']-y)<1e-5 and (diameter is None or abs(item['diameter']-diameter)<1e-5))
        if len(matches)!=1:return match[0]
        layer,item=matches[0];pad=fields[4]
        if pad in empty:
            key=(layer,item['diameter'])
            if key not in new_stacks:new_stacks[key]=str(next_id+len(new_stacks))
            pad=new_stacks[key]
        repairs.append(dict(ref=fields[9],pin=fields[10],x=x,y=y,old_layers=fields[2:4],layer=layer,padstack=pad,evidence=item))
        fields[2]=fields[3]=layer;fields[4]=pad
        return '  '+' '.join(fields)
    result=re.sub(r'(?m)^\s*X [^\n]+',update,text)
    additions=''.join('  '+identity+' `SIM_SOURCE_PAD_'+identity+'` "copper" 1 0 0 0 0 0\n    B_PADSTACK_GEOM\n      '+layer+' E '+str(diameter)+' '+str(diameter)+' 0 REGULAR 0 0\n    E_PADSTACK_GEOM\n' for (layer,diameter),identity in new_stacks.items())
    return result.replace('E_PADSTACKS',additions+'E_PADSTACKS',1),repairs


SCRIPT=r'''
import io,json,os,time,traceback,clr
clr.AddReference('System.Windows.Forms')
from System.Windows.Forms import Application
with io.open(REQUEST,encoding='utf8') as stream:request=json.load(stream)
root=os.path.dirname(REQUEST)
try:
 if request.get('repair'):
  oApp.ImportAnfFile(request['repair'])
 else:oApp.ImportOdb(str(request['input']),'')
 deadline=time.time()+300
 while time.time()<deadline:
  Application.DoEvents();doc=oApp.GetActiveProject()
  if doc and list(doc.ScrGetNetNameList()):break
  time.sleep(.2)
 nets=[unicode(v) for v in doc.ScrGetNetNameList()]
 if request.get('repair'):
  if not doc.ScrImportComponentFile(request['component_restore']):raise RuntimeError('Restore original electrical components failed')
 components=[unicode(v) for v in doc.ScrGetComponentList('all')]
 if not nets or not components:raise RuntimeError('ODB import produced no networks/components')
 if not doc.ScrExportComponentFile(os.path.join(root,'components.cmp')):raise RuntimeError('Component export failed')
 if not doc.ScrExportAnf(os.path.join(root,'geometry.anf')):raise RuntimeError('Geometry export failed')
 doc.ScrExportLayerStackup(os.path.join(root,'stackup.txt'))
 if not doc.ScrSaveProjectAs(request['project']):raise RuntimeError('Save imported project failed')
 doc.ScrCloseProject();oApp.OpenProject(request['project'])
 deadline=time.time()+60;after=[]
 while time.time()<deadline:
  Application.DoEvents();doc=oApp.GetActiveProject()
  after=[unicode(v) for v in doc.ScrGetNetNameList()]
  if sorted(after)==sorted(nets):break
  time.sleep(.2)
 if sorted(after)!=sorted(nets):raise RuntimeError('Reopened networks differ: before='+unicode(nets)+' after='+unicode(after))
 if sorted([unicode(v) for v in doc.ScrGetComponentList('all')])!=sorted(components):raise RuntimeError('Reopened components differ')
 if request.get('repair') and not doc.ScrExportAnf(os.path.join(root,'geometry.anf')):raise RuntimeError('Reopened geometry export failed')
 result=dict(ok=True,nets=nets,components=components,reopen_verified=True)
except Exception as exc:result=dict(ok=False,error=unicode(exc),traceback=traceback.format_exc())
finally:
 try:oApp.GetActiveProject().ScrCloseProject()
 except Exception:pass
text=unicode(json.dumps(result,ensure_ascii=False))
with io.open(os.path.join(root,'response.json.tmp'),'w',encoding='utf8') as stream:stream.write(text)
os.rename(os.path.join(root,'response.json.tmp'),os.path.join(root,'response.json'))
'''


def render(request):
    return '# -*- coding: utf-8 -*-\nREQUEST=u'+json.dumps(str(request))+'\n'+SCRIPT


def verify_inventory(source,native,stack_text,component_text=None,source_positions=None):
    """Only unique exact/casefold layer names may form conversion bindings."""
    import re
    import shlex
    layers=re.findall(r"LayerName='([^']+)'",stack_text)
    bindings=[]
    for row in source['layers']:
        matches=[name for name in layers if name.casefold()==row['name'].casefold()]
        if len(matches)!=1:raise ValueError('转换层缺失或不唯一：'+row['name'])
        bindings.append(dict(source_id=row['id'],native_name=matches[0],category=row['category']))
    # The exported CMP stores the reference separately; descriptors can contain spaces.
    from simulation_siwave import component_positions
    positions=component_positions(component_text) if component_text is not None else []
    exported={p['ref'] for p in positions}
    expected=set(source['components']);report=[];missing=[];used=set()
    native['exported_component_references']=sorted(exported)
    for ref in sorted(expected):
        if ref in exported:
            report.append(dict(source_name=ref,native_reference=ref,evidence='component_export',status='matched'))
            continue
        descriptors=[value for value in native['components'] if value==ref or value.endswith(' '+ref) or shlex.split(value) and shlex.split(value)[-1]==ref]
        # Without a CMP record, only an unambiguous full descriptor can identify a pinless part.
        unique=[value for value in descriptors if sum(value==other or value.endswith(' '+other) or shlex.split(value) and shlex.split(value)[-1]==other for other in expected)==1]
        if component_text is None and len(unique)==1 and unique[0] not in used:
            used.add(unique[0]);report.append(dict(source_name=ref,native_reference=ref,native_descriptions=unique,evidence='exact_descriptor',status='matched'))
        elif component_text is not None and not source['components'][ref] and len(unique)==1:
            report.append(dict(source_name=ref,native_reference=ref,native_descriptions=unique,evidence='exact_descriptor',status='matched_pinless'))
        else:
            missing.append(ref);report.append(dict(source_name=ref,native_descriptions=descriptors,status='missing_or_ambiguous'))
    # A changed name needs all source pin positions to identify one native component.
    if source_positions:
        from simulation_siwave import match_position
        assigned={r['native_reference'] for r in report if 'native_reference' in r}
        proposals={}
        for ref in missing:
            points=[p for (component,_),p in source_positions.items() if component==ref]
            candidates=[]
            for candidate in exported-assigned:
                try:
                    matches=[match_position(positions,candidate,p['x_mm'],p['y_mm'],p['label']) for p in points]
                except ValueError:continue
                if points and len({(p['pin'],p['x_mm'],p['y_mm']) for p in matches})==len(points):candidates.append(candidate)
            proposals[ref]=candidates
        for row in report:
            candidates=proposals.get(row['source_name'],[])
            if len(candidates)==1 and sum(candidates[0] in values for values in proposals.values())==1:
                row.update(native_reference=candidates[0],evidence='all_source_pin_positions',status='matched_renamed')
                missing.remove(row['source_name'])
    native['component_mapping']={r['source_name']:r['native_reference'] for r in report if 'native_reference' in r}
    native['component_correspondence']=report
    native['component_missing']=missing
    if missing:raise ValueError('转换后器件缺失或名称无法对应：'+'、'.join(missing))
    return bindings


def verify_pins(source,inventory,component_file,component_mapping=None):
    from simulation_native import source_positions
    from simulation_siwave import component_positions,match_position
    positions=source_positions(source,inventory['step'],inventory['source_encoding'])
    native=component_positions(Path(component_file).read_text('gb18030'))
    count=0
    for ref,pins in inventory['components'].items():
        for identity in pins:
            point=positions[(ref,identity)]
            match_position(native,(component_mapping or {}).get(ref,ref),point['x_mm'],point['y_mm'],point['label']);count+=1
    return count


def run_conversion(request, root, executable, progress, cancelled):
    atomic_json(root/'request.json',request);(root/'native.py').write_text(render(root/'request.json'),'utf8')
    response=root/'response.json'
    if response.exists():response.rename(root/('response-'+uuid.uuid4().hex+'.json'))
    startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=0
    with (root/'launch.log').open('ab') as log:
        child=native_process([str(executable),'-RunScriptAndExit',str(root/'native.py')],cwd=root,env=dict(os.environ,TEMP=str(root),TMP=str(root)),startupinfo=startup,stdout=log,stderr=log)
        start=time.monotonic()
        while child.poll() is None:
            if cancelled():progress(dict(phase='已请求停止；等待原生导入返回'))
            if time.monotonic()-start>600:
                child.terminate();child.wait(timeout=20);raise TimeoutError('转换超时，日志：'+str(root))
            time.sleep(.2)
    if child.returncode or not response.is_file():raise RuntimeError('转换没有有效回执，日志：'+str(root))
    native=json.loads(response.read_text('utf8'))
    if not native.get('ok'):raise RuntimeError(native.get('error','转换失败')+'；日志：'+str(root))
    if cancelled():raise InterruptedError('已取消，不采用本次转换')
    return native


def convert(source,step,encoding,workspace,progress=lambda value:None,cancelled=lambda:False,target_version='2025.2'):
    from simulation_environment import installations
    info=design_info(source);inventory=source_inventory(source,step,encoding)
    if inventory['state']!='source_inventory_ready':raise ValueError('请先选择设计步骤')
    drive=Path(workspace).resolve().drive
    if drive.upper() not in ('D:','E:'):raise ValueError('转换工作目录须位于D/E盘')
    root=Path(drive+'/AI_TempFile/siwave_conversion')/uuid.uuid4().hex
    root.mkdir(parents=True)
    staged=stage_design(source,root)
    staged,net_mapping=stage_net_names(staged,inventory['source_encoding'],inventory['step'],inventory)
    normalized=source_inventory(staged,inventory['step'],inventory['source_encoding'])
    expected={ref:{pin:net_mapping.get(net,net) for pin,net in pins.items()} for ref,pins in inventory['components'].items()}
    if normalized['components']!=expected or normalized['source_validation']['conflicts']:raise ValueError('规范化导入副本的连接回读不一致')
    request=dict(input=str(staged),project=str(root/'imported.siw'))
    from simulation_parameters import VERSIONS
    if target_version not in VERSIONS:raise ValueError('目标AEDT版本未登记：'+str(target_version))
    executable=next((Path(v['path']).with_name('siwave.exe') for v in installations() if v['version']==target_version),None)
    if executable is None or not executable.is_file():raise ValueError('未找到目标SIwave：'+target_version)
    progress(dict(phase='在独立英文路径转换ODB++',native_directory=str(root)))
    native=run_conversion(request,root,executable,progress,cancelled)
    evidence=surface_pad_evidence(source,inventory)
    geometry=(root/'geometry.anf').read_text('gb18030')
    repaired,repairs=repair_surface_pins(geometry,evidence)
    if repairs:
        progress(dict(phase='按源焊盘证据校正导入引脚层范围',count=len(repairs)))
        (root/'original-geometry.anf').write_text(geometry,'gb18030')
        (root/'repaired.anf').write_text(repaired,'gb18030')
        components=(root/'components.cmp').read_text('gb18030')
        fixed=[]
        for line in components.splitlines():
            fields=line.split()
            if len(fields)>=11 and fields[0]=='X':
                for repair in repairs:
                    if fields[9:11]==[repair['ref'],repair['pin']] and abs(float(fields[5])-repair['x'])<1e-5 and abs(float(fields[6])-repair['y'])<1e-5:
                        fields[2]=fields[3]=repair['layer'];fields[4]=repair['padstack'];line=' '.join(fields);break
            fixed.append(line)
        (root/'component-restore.cmp').write_text('\n'.join(fixed)+'\n','gb18030')
        atomic_json(root/'geometry-repairs.json',repairs)
        request.update(repair=str(root/'repaired.anf'),component_restore=str(root/'component-restore.cmp'))
        before=native;native=run_conversion(request,root,executable,progress,cancelled)
        if sorted(before['nets'])!=sorted(native['nets']) or sorted(before['components'])!=sorted(native['components']):raise ValueError('几何校正前后设计身份变化')
        _,remaining=repair_surface_pins((root/'geometry.anf').read_text('gb18030'),evidence)
        if remaining:raise ValueError('引脚层范围校正回读未通过')
    translated=[net_mapping.get(n,n) for n in inventory['nets']]
    if len(set(translated))!=len(translated):raise ValueError('转换网络别名与现有名称冲突')
    missing=set(translated)-set(native['nets'])
    if missing:raise ValueError('转换网络缺失：'+'、'.join(sorted(missing)))
    try:
        from simulation_native import source_positions
        positions=source_positions(source,inventory['step'],inventory['source_encoding'])
        bindings=verify_inventory(inventory,native,(root/'stackup.txt').read_text('utf8',errors='replace'),(root/'components.cmp').read_text('gb18030'),positions)
    except ValueError as exc:
        atomic_json(root/'component-correspondence.json',dict(source_components=list(inventory['components']),native=native,error=str(exc),stage='conversion_identity'))
        raise ValueError(str(exc)+'；对象对照：'+str(root/'component-correspondence.json')) from exc
    atomic_json(root/'component-correspondence.json',dict(source_components=list(inventory['components']),native=native,stage='conversion_identity',ok=True))
    verified_pins=verify_pins(source,inventory,root/'components.cmp',native['component_mapping'])
    if design_info(source)!=info:raise ValueError('转换期间源设计变化')
    from file_io import digest
    from simulation_odb import SOURCE_BINDING_VERSION
    cache=dict(schema_version=1,source_binding_version=SOURCE_BINDING_VERSION,target_version=target_version,design_sha256=info['sha256'],project='imported.siw',project_sha256=digest(root/'imported.siw'),layers=bindings,owned_sources=[],generic_conversion=True,
               warnings=['原生导入告警及引脚对应仍须在执行前核对'],geometry_repairs=repairs,verified_pins=verified_pins,net_mapping=net_mapping,native_inventory=native,source_validation=inventory['source_validation'])
    atomic_json(root/'cache.json',cache)
    return dict(cache=str(root/'cache.json'),native_directory=str(root),layers=len(bindings),components=len(native['components']),networks=len(native['nets']),reopen_verified=True)
