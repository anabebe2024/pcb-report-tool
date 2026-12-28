"""DCIR export selections, independent job expansion and output-content checks."""
import copy
from html.parser import HTMLParser
import math
from pathlib import Path
from urllib.parse import unquote, urlsplit


CATALOG = [
    dict(id='power_tree', group='电源分配树', label='Power Tree · 电源分配树', recommended=True, output='image'),
    dict(id='report', group='报告与说明', label='DCIR报告', recommended=True),
    dict(id='configuration', group='报告与说明', label='参数及来源说明', recommended=True),
    dict(id='diagnostics', group='报告与说明', label='收敛与告警记录', recommended=True),
    dict(id='voltage_sources', group='数值表', label='电压源', recommended=True),
    dict(id='current_sources', group='数值表', label='电流负载', recommended=True),
    dict(id='vias', group='数值表', label='过孔', recommended=True),
    dict(id='voltage_probes', group='数值表', label='电压探针', recommended=False),
    dict(id='bondwires', group='数值表', label='键合线', recommended=False),
    dict(id='loop_resistance', group='电阻与电感', label='回路电阻', recommended=False),
    dict(id='voltage', group='云图', label='电压分布', recommended=True, unit='V'),
    dict(id='current_density', group='云图', label='电流密度', recommended=True, unit='A/mm²'),
    dict(id='power_density', group='云图', label='功率密度', recommended=True, unit='W/mm³'),
    dict(id='via_current', group='云图', label='过孔电流', recommended=False, unit='A'),
    dict(id='probe_plot', group='云图', label='电压探针图', recommended=False, unit='V', scope='probes'),
    dict(id='metallization', group='数值表', label='金属区域数据', recommended=False),
    dict(id='path_resistance', group='电阻与电感', label='路径电阻矩阵', recommended=False),
    dict(id='rl_table', group='电阻与电感', label='RL表', recommended=False),
    dict(id='spice', group='下游数据', label='DCIR SPICE网表', recommended=False),
    dict(id='icepak', group='下游数据', label='Icepak功耗映射', recommended=False),
    dict(id='mechanical', group='下游数据', label='Mechanical功耗映射', recommended=False),
    dict(id='convergence', group='报告与说明', label='求解收敛记录', recommended=False),
    dict(id='profile', group='报告与说明', label='运行日志', recommended=False),
    dict(id='simulation_properties', group='报告与说明', label='求解属性', recommended=False),
    dict(id='refinement', group='报告与说明', label='细化与功耗统计', recommended=False),
]
FIELD_ITEMS = {'voltage','current_density','power_density','via_current'}
UNITS = dict(voltage=['mV','V','uV'], current_density=['A/mm^2','A/um^2','A/mil^2','A/cm^2','A/in^2','A/m^2'],
             power_density=['W/mm^3','W/um^3','W/mil^3','W/cm^3','W/in^3','W/m^3'],via_current=['A'])


def default_config():
    return dict(schema_version=2, items=[r['id'] for r in CATALOG if r['recommended']],
                formats=['md'], trigger='manual', networks=dict(mode='participating', selected=[]),
                layers=dict(mode='conductors', selected=[]), net_layout='separate',
                layer_layout='separate', scale=dict(mode='auto', minimum='', maximum='', logarithmic=False),
                matrix_mode='all', matrix={}, power_tree=dict(aggregate_pins=True,net_power=True,nodes=[],default_current_limit='1',default_voltage_tolerance='5'),
                queries={},units={q:values[0] for q,values in UNITS.items()})


def validate_config(value):
    """Preserve unknown metadata, but never run unknown options or guess bindings."""
    result=copy.deepcopy(value)
    if not isinstance(result,dict) or type(result.get('schema_version')) is not int or result['schema_version'] not in (1,2):raise ValueError('输出配置版本无效')
    legacy=result['schema_version']==1
    if legacy:
        # Legacy selections stay selected; migration never silently adds Power Tree.
        result=dict(default_config(),**result);result['schema_version']=2
        result['migration']={'from':1,'note':'原有选择保留；新增成果需另行勾选'}
    for key,allowed in [('items',{r['id'] for r in CATALOG}),('formats',{'md','docx','xlsx'})]:
        if not isinstance(result.get(key),list) or not all(isinstance(v,str) and v in allowed for v in result[key]):raise ValueError('存在未支持的输出项或格式：'+key)
        if len(result[key])!=len(set(result[key])):raise ValueError('输出配置含重复选择：'+key)
    for key,allowed in [('trigger',{'manual','after_solve'}),('net_layout',{'separate','combined'}),('layer_layout',{'separate','combined'})]:
        if result.get(key) not in allowed:raise ValueError('输出配置选项无效：'+key)
    for key,rule in [('networks','participating'),('layers','conductors')]:
        selection=result.get(key)
        modes=(rule,'selected','all_results') if key=='networks' else (rule,'selected')
        if not isinstance(selection,dict) or selection.get('mode') not in modes or not isinstance(selection.get('selected'),list) or not all(isinstance(v,str) for v in selection['selected']):raise ValueError('网络／层选择无效')
        if selection['mode']=='selected' and not selection['selected']:raise ValueError('请选择至少一个网络或图层')
        if len(selection['selected'])!=len(set(selection['selected'])):raise ValueError('网络／层选择不能重复')
    scales=result.get('scales',{})
    if not isinstance(scales,dict) or any(k not in {r['id'] for r in CATALOG if r['group']=='云图'} for k in scales):raise ValueError('物理量色标设置无效')
    for scale in [result.get('scale',{})]+list(scales.values()):
        if not isinstance(scale,dict) or scale.get('mode') not in ('auto','fixed') or type(scale.get('logarithmic')) is not bool:raise ValueError('色标设置无效')
        if scale['mode']=='fixed':
            try:lo,hi=float(scale['minimum']),float(scale['maximum'])
            except (KeyError,TypeError,ValueError):raise ValueError('请填写色标上下限') from None
            if not math.isfinite(lo) or not math.isfinite(hi) or lo>=hi or scale['logarithmic'] and lo<=0:raise ValueError('色标范围须递增；对数下限必须大于零')
    if result.get('matrix_mode') not in ('all','explicit'):raise ValueError('云图矩阵模式无效')
    matrix=result.get('matrix')
    if not isinstance(matrix,dict):raise ValueError('云图矩阵无效')
    for layer,quantities in matrix.items():
        if not isinstance(layer,str) or not isinstance(quantities,list) or any(q not in FIELD_ITEMS for q in quantities) or len(quantities)!=len(set(quantities)):raise ValueError('云图矩阵物理量无效')
    tree=result.get('power_tree')
    if not isinstance(tree,dict) or any(type(tree.get(k)) is not bool for k in ('aggregate_pins','net_power')) or not isinstance(tree.get('nodes'),list):raise ValueError('Power Tree设置无效')
    tree.setdefault('default_current_limit','1');tree.setdefault('default_voltage_tolerance','5')
    for key,maximum in (('default_current_limit',None),('default_voltage_tolerance',100)):
        try:number=float(tree[key])
        except (TypeError,ValueError):raise ValueError('Power Tree缺省限值须为数值') from None
        if not math.isfinite(number) or number<0 or maximum is not None and number>maximum:raise ValueError('Power Tree缺省限值超出范围')
    for node in tree['nodes']:
        if not isinstance(node,dict) or not isinstance(node.get('id'),str) or not node['id'].strip():raise ValueError('电源树节点身份无效')
        if node.get('voltage_mode','none') not in ('none','percentage','minimum'):raise ValueError('电源树电压限值方式无效')
        for key in ('expected','minimum','maximum','current_limit','voltage_limit'):
            if node.get(key) not in (None,''):
                try:finite=math.isfinite(float(node[key]))
                except (TypeError,ValueError):finite=False
                if not finite:raise ValueError('电源树限值必须为有限数值')
        if node.get('current_limit') not in (None,'') and float(node['current_limit'])<0:raise ValueError('电流限值不能为负数')
        if node.get('voltage_mode')=='percentage' and node.get('voltage_limit') not in (None,'') and not 0<=float(node['voltage_limit'])<=100:raise ValueError('电压百分比限值须为0～100')
    if len({n['id'] for n in tree['nodes']})!=len(tree['nodes']):raise ValueError('电源树节点不能重复')
    if not isinstance(result.get('queries'),dict):raise ValueError('数据查询条件无效')
    result.setdefault('units',{q:values[0] for q,values in UNITS.items()})
    if not isinstance(result['units'],dict) or any(result['units'].get(q) not in values for q,values in UNITS.items()):raise ValueError('云图单位无效')
    if legacy and result['matrix_mode']=='all' and result['layers']['mode']=='selected':
        fields=[q for q in result['items'] if q in FIELD_ITEMS and q!='via_current']
        result['matrix']={layer:list(fields) for layer in result['layers']['selected']}
        if 'via_current' in result['items']:result['matrix']['@vias']=['via_current']
        result['matrix_mode']='explicit';result['layers']=dict(mode='conductors',selected=[])
    return result


def export_plan(config, context):
    config=validate_config(config)
    net_mode=config['networks']['mode']
    nets=context['networks']
    if net_mode=='all_results':nets=context.get('result_networks',nets)
    elif net_mode=='selected':nets=config['networks']['selected']
    layers=context['layers'] if config['layers']['mode']=='conductors' else config['layers']['selected']
    missing=[v for v in nets if v not in context.get('result_networks',context['networks'])]+[v for v in layers if v not in context['layers']]
    if config['matrix_mode']=='explicit':missing.extend(v for v in config['matrix'] if v not in context['layers']+['@vias'])
    if 'power_tree_nodes' in context:
        node_ids={n['id'] for n in context['power_tree_nodes']}
        missing.extend(n['id'] for n in config['power_tree']['nodes'] if n['id'] not in node_ids)
    if missing:raise ValueError('当前结果未匹配到，请重新选择：'+'、'.join(missing))
    net_sets=[[v] for v in nets] if config['net_layout']=='separate' else [nets]
    jobs=[]
    for item in CATALOG:
        if item['id'] not in config['items']:continue
        is_field=item['id'] in FIELD_ITEMS
        if is_field:
            eligible=context['layers'] if item['id']!='via_current' else ['@vias']
            eligible=[v for v in eligible if (v in layers or v=='@vias') and (config['matrix_mode']=='all' or item['id'] in config['matrix'].get(v,[]))]
            selected_layers=[[v] for v in eligible] if config['layer_layout']=='separate' else ([eligible] if eligible else [])
            ranges=[(n,l) for n in net_sets for l in selected_layers]
        else:ranges=[([],[])]
        capability=context.get('capabilities',{}).get(item['id'],dict(state='unverified',reason='尚未完成此项原生导出验收'))
        tree_settings=copy.deepcopy(config['power_tree'])
        if item['id']=='power_tree' and capability.get('requires_node_limits'):
            configured={n['id']:copy.deepcopy(n) for n in tree_settings['nodes']}
            tree_settings['nodes']=[];tree_settings['defaulted_fields']=[]
            for original in context.get('power_tree_nodes',[]):
                node=configured.get(original['id'],dict(id=original['id']))
                if node.get('current_limit') in (None,''):
                    node['current_limit']=tree_settings['default_current_limit'];tree_settings['defaulted_fields'].append(node['id']+'：电流限值')
                if node.get('voltage_mode','none')=='none' or node.get('voltage_limit') in (None,''):
                    node.update(voltage_mode='percentage',voltage_limit=tree_settings['default_voltage_tolerance']);tree_settings['defaulted_fields'].append(node['id']+'：电压限值')
                tree_settings['nodes'].append(node)
            if any(n.get('voltage_mode')!='percentage' for n in tree_settings['nodes']):capability=dict(state='unsupported',reason='当前原生限值写入仅验证百分比方式；最低电压方式尚未验收')
            elif capability.get('native_thresholds'):capability=dict(state='available',reason='按已填写的原生百分比限值导出，完成后检查图片')
            else:capability=dict(state='unverified',reason='限值草稿已填写；需正式接入后核对原生写入，不冒称已经执行')
            if tree_settings['defaulted_fields'] and capability['state']=='available':capability['reason']='缺失项采用前端缺省限值，仅用于生成电源树；原生Pass/Fail不是工程合格结论'
        if is_field and config['layer_layout']=='combined' and len(layers)>1:
            capability=dict(state='unsupported',reason='当前原生报告仅验证逐层图片；请选择逐层出图，不能将多张图冒充合层云图')
        scale=config.get('scales',{}).get(item['id'],config['scale'])
        if is_field and (scale['mode']=='fixed' or scale['logarithmic']):
            capability=dict(state='unverified',reason='固定范围或指定对数色标尚未通过原生回读核验；请使用原生自动范围，不能将API成功码作为色标生效证明')
        for n,l in ranges:
            settings=tree_settings if item['id']=='power_tree' else config['queries'].get(item['id'],{})
            jobs.append(dict(id='item-'+str(len(jobs)+1),item=item['id'],label=item['label'],networks=n,layers=l,
                             unit=config['units'].get(item['id'],item.get('unit','')),state='pending',readiness=copy.deepcopy(capability),
                             settings=copy.deepcopy(settings),run_id=context.get('run_id'),
                             output=item.get('output','image' if item['group']=='云图' else 'table' if item['group'] in ('数值表','电阻与电感') else 'file'),
                             scale=copy.deepcopy(config.get('scales',{}).get(item['id'],config['scale'])) if is_field else None))
    return jobs


class _Report(HTMLParser):
    def __init__(self):
        super().__init__();self.body=False;self.content=[];self.images=[];self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag=='body':self.body=True
        if tag in ('style','script'):self.hidden+=1
        if tag=='img':self.images.append(dict(attrs).get('src',''))
    def handle_endtag(self,tag):
        if tag in ('style','script'):self.hidden=max(0,self.hidden-1)
    def handle_data(self,data):
        if self.body and not self.hidden:self.content.append(data.strip())


def validate_html(path):
    path=Path(path)
    if not path.is_file() or path.stat().st_size==0:raise ValueError('报告不存在或为0字节，不能判定导出成功')
    report=_Report();report.feed(path.read_text(encoding='utf8',errors='replace'))
    if not report.body or len(''.join(report.content))<20:raise ValueError('报告缺少有效正文')
    for src in report.images:
        url=urlsplit(src)
        if url.scheme or url.netloc:raise ValueError('报告图片不是本地相对资源')
        image=(path.parent/unquote(url.path).replace('\\','/')).resolve()
        if not image.is_relative_to(path.parent.resolve()):raise ValueError('报告图片超出输出目录')
        validate_image(image,cloud=False)
    return dict(bytes=path.stat().st_size,images=len(report.images))


def validate_image(path,cloud=True):
    from PIL import Image
    with Image.open(path) as image:
        image.verify()
    with Image.open(path) as image:
        if cloud and min(image.size)<64:raise ValueError('图片尺寸不足，不能作为云图')
        if cloud and all(lo==hi for lo,hi in image.convert('RGB').getextrema()):raise ValueError('图片为全空白色块')
        return dict(width=image.width,height=image.height)


def visible_native_field(path):
    """SIwave's default color plot: exclude its left legend, retain even uniform fields."""
    from PIL import Image
    with Image.open(path) as image:
        area=image.convert('RGB').crop((image.width//5,0,image.width,image.height))
        return any(max(color)-min(color)>30 and min(color)<230 for count,color in area.getcolors(area.width*area.height))


# SIwave returns before its HTML renderer runs; pump its own event loop, not the desktop.
NATIVE_REPORT_WAIT = r'''
def wait_report(path, timeout=120):
    import clr, re
    clr.AddReference('System.Windows.Forms')
    from System.Windows.Forms import Application
    deadline=time.time()+timeout
    previous=None;stable=0
    while time.time()<deadline:
        boundary()
        Application.DoEvents()
        if os.path.isfile(path):
            with io.open(path,encoding='utf-8',errors='replace') as stream: text=stream.read()
            resources=[os.path.join(os.path.dirname(path),v.replace('/',os.sep)) for v in re.findall(r'<img\b[^>]*\bsrc=["\']([^"\']+)',text,re.I)]
            if '</html>' in text.lower() and all(os.path.isfile(v) and os.path.getsize(v)>0 for v in resources):
                signature=[os.path.getsize(path)]+[(os.path.getsize(v),os.path.getmtime(v)) for v in resources]
                stable=stable+1 if signature==previous else 0
                previous=signature
                if stable>=3:return
        time.sleep(.2)
    raise RuntimeError('HTML report did not finish rendering: '+path)
'''
