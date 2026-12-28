"""Version-two review parameters. Native application is deliberately unavailable."""
import copy
from simulation_guidance import VERSIONS,parameter_help

CURRENT_SOURCE_DEFAULT = dict(value='50000000',source='模块模型默认值：50 MΩ（2025 R2已验证，非PCB器件电阻）')
EXECUTION_DEFAULTS = {
    'current_parallel_ohm':CURRENT_SOURCE_DEFAULT,
    'timeout_s':dict(value='3600',source='模块运行策略默认值：3600秒，可修改'),
    'cancel':dict(value='safe_boundary',source='模块运行策略默认值：在安全边界停止'),
    'existing':dict(value='new_run',source='模块运行策略默认值：每次新建目录，不覆盖已有工程'),
}

# key, label, unit, input type/options, scope, advanced, minimum
PARAMETERS = [
    ('project.name','任务名称','','text','all',False,None),
    ('project.version','目标AEDT版本','','|'.join(VERSIONS),'all',False,None),
    ('project.engine','分析引擎（内置标识）','','siwave_dcir|hfss_3d_layout','all',False,None),
    ('project.output_name','输出工程名称','','text','all',False,None),
    ('project.design_step','ODB++设计步骤','','text','all',True,None),
    ('execution.directory','工程副本及结果目录','','text','all',False,None),
    ('execution.existing','已有输出处理','','new_run|stop','all',False,None),
    ('execution.cores','最大本地核数','核','integer','all',True,1),
    ('execution.memory_gb','内存上限','GB','number','all',True,1),
    ('execution.timeout_s','任务超时','s','number','all',True,1),
    ('execution.cancel','取消策略','','safe_boundary|stop_owned_worker','all',True,None),
    ('execution.outputs','期望生成的资料（后续执行目标）','','output_set','all',False,None),
    ('setup.name','分析配置名称（自定义）','','text','all',False,None),
    ('setup.precision','直流精度模式','','custom|balanced|accuracy','dcir',False,None),
    ('setup.adaptive','自适应网格','','on|off','dcir',False,None),
    ('setup.energy_error','能量误差','%','number','dcir',False,0),
    ('setup.min_passes','最小迭代次数','','integer','all',False,1),
    ('setup.max_passes','最大迭代次数','','integer','all',False,1),
    ('setup.via_mesh','过孔网格','','on|off','dcir',True,None),
    ('setup.bondwire_mesh','键合线网格','','on|off','dcir',True,None),
    ('setup.via_sides','过孔离散边数','','integer','dcir',True,3),
    ('setup.bondwire_sides','键合线离散边数','','integer','dcir',True,3),
    ('setup.refinement','网格细化比例','%','number','all',True,0),
    ('setup.temperature_c','固定温度','°C','number','dcir',True,-273.15),
    ('boundaries.extent','模型范围','','full_board|cutout','si',False,None),
    ('boundaries.cutout','裁剪范围或区域对象ID','','text','si',False,None),
    ('boundaries.dielectric','介质范围','','bounding_box|conformal','si',False,None),
    ('boundaries.region','区域类型','','open|closed','si',False,None),
    ('boundaries.open_type','开放边界','','radiation|pml','si',False,None),
    ('boundaries.horizontal_um','空气盒水平扩展','μm','number','si',False,0),
    ('boundaries.above_um','空气盒上方扩展','μm','number','si',False,0),
    ('boundaries.below_um','空气盒下方扩展','μm','number','si',False,0),
    ('boundaries.ground_truncate','参考地截断','','on|off','si',True,None),
    ('setup.adaptive_mode','自适应模式','','single|multi','si',False,None),
    ('setup.adaptive_hz','自适应频率','Hz','number','si',False,0),
    ('setup.adaptive_frequencies','多频自适应频率','Hz，逗号分隔','text','si',True,None),
    ('setup.delta_s','S参数收敛阈值','','number','si',False,0),
    ('setup.sweep_type','扫频类型','','discrete|interpolating|fast','si',False,None),
    ('setup.spacing','扫频间隔','','linear|log','si',False,None),
    ('setup.start_hz','扫频起始频率','Hz','number','si',False,0),
    ('setup.stop_hz','扫频终止频率','Hz','number','si',False,0),
    ('setup.points','扫频点数','','integer','si',False,2),
    ('setup.interpolation_error','插值误差','%','number','si',True,0),
    ('setup.save_fields','保存场','','on|off','si',True,None),
    ('setup.model_check','模型检查','','on|off','si',False,None),
]


def parameter_catalog():
    """Shared page/protocol capability inventory, not a promise of native support."""
    return [dict(key=k,label=label,unit=unit,type=kind,scope=scope,advanced=advanced,
                 allow_default=(k.startswith(('setup.','boundaries.')) and k!='setup.name') or k in ('execution.cores','execution.memory_gb','execution.timeout_s'),
                 minimum=minimum,native='unimplemented',versions='2020 R1–2026 R2 configuration targets; native capability unverified',
                 help=parameter_help(k,label,unit,kind,scope,minimum))
            for k,label,unit,kind,scope,advanced,minimum in PARAMETERS]


def upgrade_task(task):
    result=copy.deepcopy(task)
    if result.get('schema_version') not in (1,2):raise ValueError('不支持的仿真任务版本')
    if result['schema_version']==1:
        result['confirmations']={}
        result['migration']={'from_version':1,'review_required':True}
    result['schema_version']=2
    for key in ('project','boundaries','execution','parameter_modes','parameter_sources'):
        result.setdefault(key,{})
        if not isinstance(result[key],dict):raise ValueError('任务对象无效：'+key)
    if result.get('task_type','dcir')=='dcir':
        if 'output_name' not in result['project']:
            result['project']['output_name']='simulation'
            result['parameter_sources']['project.output_name']='模块文件名默认值：simulation，可修改'
        for key,default in EXECUTION_DEFAULTS.items():
            if key not in result['execution']:
                result['execution'][key]=default['value']
                result['parameter_sources']['execution.'+key]=default['source']
    result.setdefault('component_rules',[])
    result.setdefault('si_pairs',[])
    return result


def review_issues(task):
    """Backend guards against exporting v2 as if its extra settings were applied."""
    return ['v2仅供配置审核：边界、求解与执行参数尚未通过原生适配验收'] if task.get('schema_version')==2 else []
