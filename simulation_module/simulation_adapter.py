"""Solver capability boundary. No optional dependency is imported by the desktop."""
from importlib import metadata
from pathlib import Path
import os
import gzip
import io
import shutil
import tarfile
from simulation_io import design_info
from simulation_odb import ODBSource


def capabilities(backend='ansys'):
    if backend=='clarity':return dict(backend=backend,available=False,status='尚未实现',can_apply=False)
    versions={}
    for name in ('pyaedt','pyedb','ansys-pythonnet','pywin32'):
        try:versions[name]=metadata.version(name)
        except metadata.PackageNotFoundError:versions[name]=None
    installations={k:v for k,v in os.environ.items() if k.startswith('ANSYSEM_ROOT') and Path(v,'ansysedt.exe').is_file()}
    return dict(backend='ansys',available=all(versions.values()) and bool(installations),versions=versions,
                installations=installations,missing_dependencies=[name for name,value in versions.items() if not value],
                can_apply=False,status='仅清单读取试点；未验证原生设置写入')


def stage_design(source, workspace):
    """Copy EDB unchanged; normalize ODB input to the converter's TGZ format."""
    info=design_info(source);source=Path(info['path']);workspace=Path(workspace).resolve()
    if workspace==source or workspace.is_relative_to(source):raise ValueError('暂存目录不能位于源设计内')
    workspace.mkdir(parents=True,exist_ok=True)
    staged=workspace/('input.aedb' if info['format']=='edb' else 'input.tgz')
    if staged.exists():raise ValueError('暂存目标已存在，不能覆盖')
    if info['format']=='edb':
        shutil.copytree(source,staged)
        if design_info(staged)['sha256']!=info['sha256'] or design_info(source)['sha256']!=info['sha256']:
            raise ValueError('EDB复制校验失败或源文件发生变化')
        return staged
    # The native extractor needs both a root matrix and a .tar gzip member name.
    with ODBSource(source) as odb,staged.open('xb') as raw,gzip.GzipFile(filename='input.tar',mode='wb',fileobj=raw) as compressed,tarfile.open(fileobj=compressed,mode='w') as archive:
        depth=len(odb.root.split('/'))-1
        for key,(name,entry) in odb.index.items():
            if not key.startswith(odb.root):continue
            relative='/'.join(name.replace('\\','/').strip('/').split('/')[depth:])
            data=odb.read_bytes(entry);member=tarfile.TarInfo(relative);member.size=len(data)
            archive.addfile(member,io.BytesIO(data))
    if design_info(source)['sha256']!=info['sha256']:raise ValueError('暂存期间源设计内容已变化')
    return staged


def native_error(error):
    """Explain known native failures without probing or changing authorization."""
    text=str(error);lower=text.lower()
    if 'legacy provider loading failed' in lower or 'evp_decryptinit' in lower:
        return 'EDB_OPENSSL_CONFLICT','原生OpenSSL库加载冲突；请使用匹配的独立Python环境，未修改系统DLL'
    if "can't acquire license" in lower or 'cannot acquire license' in lower:
        return 'EDB_AUTHORIZATION_UNAVAILABLE','原生EDB接口未取得所需授权；已停止，不进行授权查验或修复'
    if 'cannot checkout al4odb++' in lower or 'cannot checkout siwave_level1' in lower:
        return 'ODB_TRANSLATOR_AUTHORIZATION_UNAVAILABLE','ODB++原生转换器未取得所需授权；未转换成功，不进行授权查验或修复'
    return 'EDB_NATIVE_ERROR',text or '原生进程失败，未取得有效回执'


def read_inventory(request, workspace):
    if request.get('backend','ansys')!='ansys':raise RuntimeError('Cadence Clarity尚未实现')
    info=design_info(request['design']['path'])
    if info['sha256']!=request['design']['sha256']:raise ValueError('设计内容已变化')
    capability=capabilities()
    if not capability['available']:raise RuntimeError('独立环境未就绪；缺少依赖：'+', '.join(capability['missing_dependencies'])+'；请检查AEDT安装，并按离线依赖说明准备匹配Python版本的完整wheel目录')
    version=str(request.get('version',''))
    # This is the discovered local pilot, not a claim of blanket 2022+ compatibility.
    if version!='2025.2':raise RuntimeError('该版本尚未通过适配试点；当前仅开放2025.2清单读取')
    workspace=Path(workspace);workspace.mkdir(parents=True,exist_ok=True)
    staged=stage_design(info['path'],workspace)
    from pyedb import Edb
    edb=None
    try:
        edb=Edb(edbpath=str(staged/'edb.def') if info['format']=='edb' else str(staged),version=version,grpc=False,isreadonly=info['format']=='edb')
        cells=edb.cell_names
        selected=request['design'].get('cell')
        if selected and selected not in cells:raise ValueError('指定Cell不存在')
        if not selected and len(cells)>1:
            return dict(schema_version=1,design_sha256=info['sha256'],cells=cells,state='requires_cell_selection',native_settings_applied=False)
        if selected:edb.active_cell=selected
        layers=[]
        for order,(name,layer) in enumerate(edb.stackup.layers.items()):
            kind=str(layer.type).lower()
            category='metal' if kind in ('signal','conducting') else 'dielectric' if kind=='dielectric' else 'unsupported'
            layers.append(dict(id=name,name=name,category=category,order=order))
        components={}
        for name,component in edb.components.instances.items():
            components[name]={pin_name:pin.net_name for pin_name,pin in component.pins.items()}
        mode=str(getattr(edb.stackup,'mode','unknown')).lower()
        return dict(schema_version=1,design_sha256=info['sha256'],cells=cells,layers=layers,nets=list(edb.nets.nets),
                    components=components,origin='native_inventory_pilot',native_settings_applied=False,
                    multizone=False if mode=='laminate' else None,
                    limitations=['材料类别、阻焊映射及多区域结构须人工复核；首版不能应用原生设置'])
    finally:
        if edb is not None:edb.close_edb()
        if design_info(info['path'])['sha256']!=info['sha256']:raise ValueError('原设计内容已变化，本次读取不验收')


def apply_plan(plan):
    raise NotImplementedError('原生EDB读取及写入尚未通过验收；当前只生成配置草稿，不修改原仿真工程')
