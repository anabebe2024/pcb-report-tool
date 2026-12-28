"""Offline parameter guidance and bounded AEDT target catalog, never native certification."""
import json

VERSIONS=[f'{year}.{release}' for year in range(2020,2027) for release in (1,2)]
ENGINE_REFERENCE=[
    ('siwave_dcir','SIwave DCIR','dcir','直流供电网络压降；本模块配置入口'),
    ('hfss_3d_layout','HFSS 3D Layout','si','PCB全波S参数；本模块配置入口'),
    ('siwave_syz','SIwave SYZ','reference','频域S/Y/Z提取；本模块未接入'),
    ('siwave_psi','SIwave PSI','reference','高精度PCB频域分析；版本能力需核对，本模块未接入'),
    ('hfss','HFSS 3D','reference','三维高频电磁；本模块未接入'),
    ('q3d','Q3D Extractor','reference','三维寄生参数；本模块未接入'),
    ('q2d','2D Extractor','reference','二维截面寄生参数；本模块未接入'),
    ('maxwell2d','Maxwell 2D','reference','二维低频电磁；本模块未接入'),
    ('maxwell3d','Maxwell 3D','reference','三维低频电磁；本模块未接入'),
    ('icepak','Icepak','reference','电子散热；本模块未接入'),
    ('circuit','Circuit / Nexxim','reference','电路级分析；本模块未接入'),
    ('twin_builder','Twin Builder','reference','系统级建模；本模块未接入'),
    ('rmxprt','RMxprt','reference','电机设计；本模块未接入'),
    ('emit','EMIT','reference','射频干扰分析；本模块未接入'),
]
OUTPUTS=[('project_copy','工程副本','all'),('configuration_report','参数配置清单','all'),
         ('dcir_report','DCIR压降报告','dcir'),('voltage_drop','节点电压／压降数据','dcir'),
         ('current_density','电流密度数据','dcir'),('power_loss','导体功耗数据','dcir'),
         ('touchstone','Touchstone S参数文件','si'),('sparameter_report','S参数报告','si')]

# Meaning, engineering consequence, syntax-only example. Never production defaults.
DETAILS={
 'project.name':('当前任务的识别名称；与原PCB工程名称分开。','用于保存、查找和区分配置任务。','GS3303_DCIReview'),
 'project.version':('准备调用的AEDT版本；2025.2表示2025 R2。','决定后续API及默认参数的解析路径；不是授权或安装检查。','从列表选择2025 R2'),
 'project.engine':('执行本任务的分析引擎，不是用户命名。','DCIR使用SIwave直流路径；SI当前使用HFSS 3D Layout。','DCIR选择SIwave DCIR'),
 'project.output_name':('生成工程副本时使用的名称。','区分原设计与配置后的工程，避免覆盖原件。','GS3303_DCIReview_Copy'),
 'project.design_step':('ODB++中的板件／设计单元名称。','同一资料包可能有多个板件，必须对应实际清单。','PCB（以读取到的列表为准）'),
 'execution.directory':('工程副本、日志和后续求解资料的存放目录。','决定文件写入位置；不是PCB输入路径。',r'E:\SimulationTasks\Run01'),
 'execution.existing':('目标输出已存在时的处理策略。','new_run创建独立运行；stop停止并提示，不覆盖。','new_run'),
 'execution.cores':('允许后续工作进程使用的最大CPU核数。','限制本地资源；实际可用核数还依赖目标求解器。','4'),
 'execution.memory_gb':('期望的本地内存预算。','只有目标适配器支持时才可执行此限制，当前仅记录。','8'),
 'execution.timeout_s':('任务允许等待的时长。','超时进入受控停止和诊断，不代表强杀其他软件。','3600'),
 'execution.cancel':('收到取消请求时的处理方式。','safe_boundary等待安全点；stop_owned_worker只停止本模块工作进程。','safe_boundary'),
 'execution.outputs':('期望后续生成的工程、配置或结果资料。','控制交付目标；勾选结果不表示本轮已经求解或导出。','勾选工程副本、DCIR压降报告'),
 'setup.name':('分析配置的自定义名称；不是求解器。','后续在工程Analysis树中标识这套设置，不用于选择API。','DCIR_Setup1 或 SI_Setup1'),
 'setup.precision':('直流求解的精度策略。','影响网格和计算成本；版本预设尚须目标环境解析。','balanced'),
 'setup.adaptive':('是否逐轮细化直流网格。','开启后需要收敛阈值和迭代上下限。','on'),
 'setup.energy_error':('相邻自适应轮次允许的能量误差百分比。','阈值越小通常计算更多；不是压降容差。','1（表示1%）'),
 'setup.min_passes':('自适应网格至少执行的轮数。','不能大于最大迭代次数。','2'),
 'setup.max_passes':('自适应网格允许的最大轮数。','达到上限不必然意味着收敛。','10'),
 'setup.via_mesh':('是否启用过孔网格细分设置。','影响过孔区域直流求解精度与耗时。','on'),
 'setup.bondwire_mesh':('是否启用键合线网格设置。','仅对存在键合线的模型有意义。','off'),
 'setup.via_sides':('过孔横截面的离散边数。','影响圆形近似的网格质量。','8'),
 'setup.bondwire_sides':('键合线横截面的离散边数。','边数增多通常增加网格量。','8'),
 'setup.refinement':('每轮自适应网格的细化比例。','用于控制网格增长；不是层厚比例。','20（表示20%）'),
 'setup.temperature_c':('计算材料电导率时使用的固定温度。','仅在材料及适配器支持时影响温度修正；不是热耦合结果。','25'),
 'boundaries.extent':('选择全板或裁剪区域。','裁剪可能改变回流路径，必须核对区域。','full_board'),
 'boundaries.cutout':('被裁剪区域的设计对象ID或已定义范围。','必须来自真实设计，不能仅凭文本声明已验证。','从实际区域清单选择'),
 'boundaries.dielectric':('模型中介质区域的外形生成方式。','bounding_box为包围盒；conformal跟随设计轮廓。','conformal'),
 'boundaries.region':('模型外部采用开放还是封闭区域。','决定外部场的处理方式；不是PCB层类型。','open'),
 'boundaries.open_type':('开放区域的边界表达。','radiation/PML的实际支持须目标版本与适配器确认。','radiation'),
 'boundaries.horizontal_um':('模型边缘到空气盒侧面的扩展距离。','影响开放区域尺寸与网格，不改变原板尺寸。','1000'),
 'boundaries.above_um':('板顶到空气盒顶面的扩展距离。','影响板上方外部场计算区域。','1000'),
 'boundaries.below_um':('板底到空气盒底面的扩展距离。','影响板下方外部场计算区域。','1000'),
 'boundaries.ground_truncate':('是否按目标接口规则截断参考地范围。','可能改变回流路径，需工程审核。','off'),
 'setup.adaptive_mode':('单频或多频自适应网格。','用于建网格，不等同于结果扫频。','single'),
 'setup.adaptive_hz':('建立自适应网格所用的频率。','决定网格需要解析的电磁尺度。','1e9（1 GHz）'),
 'setup.adaptive_frequencies':('多频自适应所用的不同频率列表。','至少两项且不得重复；不是扫频区间。','1e9,5e9'),
 'setup.delta_s':('相邻自适应轮次的S参数变化阈值。','用于收敛判定；0.02不是2 dB。','0.02'),
 'setup.sweep_type':('S参数频率采样策略。','discrete逐点；interpolating插值；fast快速扫频，能力需确认。','discrete'),
 'setup.spacing':('扫频点按线性或对数分布。','对数扫频起始频率必须大于零。','linear'),
 'setup.start_hz':('结果扫频的起始频率。','必须小于终止频率。','1e6'),
 'setup.stop_hz':('结果扫频的终止频率。','决定结果覆盖的最高频率，不替代自适应频率。','1e9'),
 'setup.points':('结果扫频的采样点数。','至少两个点，结合扫频间隔使用。','101'),
 'setup.interpolation_error':('插值扫频允许的误差百分比。','仅适用于插值扫频；不是自适应Delta S。','0.5'),
 'setup.save_fields':('是否要求保存后续求解的场数据。','场数据便于后处理，但会增加磁盘占用。','on'),
 'setup.model_check':('是否在求解前要求执行模型检查。','用于发现几何、端口或材料问题；不是自动修复。','on'),
}

FIELD_HELP={
 'name':('名称','记录的可读名称；激励名称在同一任务内应唯一。','Source_U1'),
 'category':('材料类别','区分导体、板内介质与阻焊，影响可选材料和层序校验。','metal / dielectric / solder_mask'),
 'thickness':('层厚','当前层的厚度，按当前显示单位输入；不用于反推材料性能。','0.035 mm（仅格式示例）'),
 'material':('材料模板','选择有来源的导电率、介电常数、损耗等材料定义。','从本机材料库选择并核对参数'),
 'kind':('激励类型','电压源提供电位差，电流负载表示取电／注入，探针只测量电位差。','voltage / current / probe'),
 'value':('激励数值','电压单位V；电流为A的幅值，方向另选。批量值分别应用于每条激励。','1.2 V 或 0.5 A（不是工程建议）'),
 'unit':('单位','决定数值的物理含义，必须与目标参数一致。','厚度mm／um；源电压V／电流A'),
 'net':('正端网络','从真实设计清单选择信号或电源网络，文本相似不能证明连接。','选择已核对的VDD网络'),
 'component':('正端器件','连接所在的真实器件位号，须与所选引脚和网络一致。','U1（以实际清单为准）'),
 'pins':('正端引脚','源文件中的稳定引脚ID；标签可能重名。多引脚是同一激励的引脚组。','T:0,T:1；CSV单元格用引号包围'),
 'reference_net':('参考网络','负端／回流所连接的网络；不自动等同于理想零电位。','选择已确认的GND网络'),
 'reference_component':('参考器件','参考端引脚所在的器件；可与正端不同。','J1（以实际清单为准）'),
 'reference_pins':('参考引脚','负端／回流端的真实引脚ID，不允许与正端完全相同。','T:2；多个ID用逗号分隔'),
 'distribution':('电流分配','total为本激励引脚组总电流；distributed为每个所选引脚的电流。','total：0.5 A由该组承担'),
 'current_direction':('电流方向','draw从板抽取，inject向板注入；数值填写幅值。','draw'),
 'ground_terminal':('理想零电位端','明确指定源的正端或负端为零电位；探针不能指定。','negative；none表示该源不指定'),
 'contact_radius_um':('接触半径','连接接触区域的半径，单位微米；可空，若填须为有限正数。','10'),
 'notes':('说明','补充来源、约定或人工判断，不替代必须填写的工程参数。','按供电需求表修订'),
 'impedance_ohm':('参考阻抗','单端物理端口的参考阻抗，单位欧姆；须为正数。','50（仅格式示例）'),
 'deembed':('去嵌','将端口参考面移到其他位置；当前Circuit端口仅支持off。','off'),
 'renormalize':('重归一化','将S参数转换到指定参考阻抗；开启须明确新阻抗。','on并填写renormalize_ohm'),
 'port_number':('物理端口号','S参数矩阵中的端口索引，必须从1连续且不重复。','1,2,…,N'),
 'conductivity_s_m':('导电率','材料导电能力，单位S/m；需材料来源，不由厚度推导。','从材料定义读取'),
 'permittivity':('相对介电常数','介质的相对介电性能，可能随频率变化；不是绝对介电率。','从材料数据表填写'),
 'loss_tangent':('损耗正切','介质损耗参数，无量纲；须与频率和材料来源一致。','0.01（格式示例）'),
 'R':('电阻参数','单位与数值必须一起提供。R模型为主值；L模型为DCR；C模型为ESR。零欧姆须显式确认。','20 mohms应填写20并选择mohm'),
 'L':('电感参数','L模型为主电感；R/C模型中为寄生电感。DCIR电感还必须明确DCR。','10并选择nH'),
 'C':('电容参数','C模型为主电容；R/L模型中为寄生电容。未提供值不能补为零。','100并选择nF'),
 'rlc_kind':('RLC模型类型','改变参数在主值与寄生值之间的含义；切换模型需明确重建，不能静默解释旧值。','R / L / C'),
 'positive_pins':('器件端子A','RLC器件端子A的一组源引脚ID；与端子B不能重叠。','T:0'),
 'negative_pins':('器件端子B','RLC器件端子B的一组源引脚ID；与端子A不能重叠。','T:1'),
 'renormalize_ohm':('重归一化阻抗','重归一化开启后的新参考阻抗，必须为有限正数，单位欧姆。','50（格式示例）'),
 'port_type':('端口实现','区分引脚绑定Circuit、同轴或边缘端口；本轮仅配置Circuit。','circuit'),
 'positive_port':('差分正端口','引用已建立的单端物理端口；不能把差分对当作一个物理端口。','选择实际端口P1'),
 'negative_port':('差分负端口','引用另一条单端物理端口，不能与正端口相同或被其他差分对占用。','选择实际端口P2'),
 'differential_ohm':('差模参考阻抗','混模S参数的差模参考阻抗，必须由用户明确指定。','100（格式示例）'),
 'common_ohm':('共模参考阻抗','混模S参数的共模参考阻抗，与差模阻抗分开指定。','25（格式示例）'),
 'model':('材料模型','常数、Debye或频率表模型；不能将复杂原模型静默简化为常数。','constant / debye / table'),
 'reference_hz':('材料参考频率','材料参数对应的参考频率，单位Hz；不是结果扫频设置。','1e9'),
 'epsilon_static':('静态介电常数','Debye模型低频极限的相对介电常数，须有材料依据。','从材料模型填写'),
 'epsilon_infinite':('高频介电常数','Debye模型高频极限的相对介电常数。','从材料模型填写'),
 'relaxation_s':('弛豫时间','Debye材料模型的时间常数，单位秒。','从材料模型填写'),
 'temperature_coefficient':('温度系数','材料随温度变化的系数，单位1/°C；不等于当前温度。','从材料数据表填写'),
 'reference_temperature_c':('参考温度','材料温度相关参数的基准温度，单位°C。','25（格式示例）'),
 'factor':('蚀刻因子','描述导体截面蚀刻的有符号参数；目标版本含义和支持尚需核对。','以目标接口定义为准，不推测默认值'),
 'radius_um':('粗糙度尺度','Huray球半径或Groisse RMS尺度，单位微米；含义依模型而定。','从铜箔粗糙度模型填写'),
 'surface_ratio':('Huray表面积比','粗糙表面积与参考面积的比值，不能用RMS替代。','从材料模型填写'),
 'fill_material':('导体填充材料','导体未覆盖区域所用的介质材料；独立于导体材料。','从已定义介质模板中选择'),
 'source-path':('ODB++设计路径','本机D/E盘的ODB++目录或归档，不是输出目录。','E:\\Designs\\board.zip'),
 'source-encoding':('源文件文字编码','默认严格检测UTF-8，失败后检测GB18030；不会丢弃或替换无法解码的字符。解析后请核对中文网络名，异常时手动指定。','自动检测、UTF-8或GB18030'),
 'source-step':('设计单元','从包内读取的板件清单中选择，不能默认猜测多个单元中的目标。','PCB'),
 'layer-filter':('表格显示范围','按材料类别筛选显示；不删除仿真层，也不影响真实厚度。','仅导体'),
 'stack-unit':('统一显示单位','转换厚度和高度的显示单位；不改变物理尺寸。','mm / um / mil / inch'),
 'native_display':('SIwave运行方式','前台显示SIwave窗口，后台隐藏窗口；两种模式均由程序自动配置、求解、导出和重开核对。后台不是手工操作，也不是另一套计算模型。','选择后台运行，或前台查看原生过程'),
 'via_plating_um':('孔壁镀铜厚度','过孔内壁的铜镀层厚度，单位微米。它影响通孔导电电阻，不能用叠层铜厚代替；本案例25μm仅流程测试。','填写实际工艺厚度，例如25（仅格式／测试示例）'),
 'capacitor_policy':('异常电容处理','遇到源资料中不合理的电容值时停止核对，或明确采用100nF测试值。测试替代不会被当作真实BOM。','工程使用应停止核对，本案例已批准100nF测试'),
 'material_policy':('原设计材料','没有选择模板的层沿用原设计；已选择的常数材料模板在工程副本中写入，并在关闭重开后核对。','沿用原设计材料'),
 'reference_binding':('参考端绑定','使用明确选择的真实引脚，或同一器件在参考网络上的真实引脚组；不会按相似名称虚构端子。','同器件参考网络上的全部真实引脚'),
 'current_parallel_ohm':('电流源并联电阻','SIwave电流源模型的内部并联电阻，单位Ω；不是板上器件电阻。50MΩ为本机原生默认模型值。','50000000'),
 'native-ground':('理想0V参考','将所选电压源的参考端设为0V，消除直流网络电位基准的不确定性。','选择已绑定B1真实GND引脚的电压源'),
 'acceptance':('流程验收范围','分别报告自动化流程是否完成和数值是否收敛。本案例仅验证流程，不能用测试参数结果作工程结论。','流程测试'),
 'mapping':('层映射','将稳定源层ID绑定到目标设计层；须一对一、类别与方向一致。','从真实目标层清单选择'),
}


def parameter_help(key,label,unit,kind,scope,minimum):
    meaning,effect,example=DETAILS[key]
    stage='01 · 导入PCB设计' if key.startswith('project.') else '05 · 边界与求解设置'
    rule=('从内置选项选择：'+kind.replace('|',' / ')) if '|' in kind else ('整数' if kind=='integer' else '有限数值' if kind=='number' else '文本')
    if key=='setup.name':rule='以英文字母开头，后接字母、数字或下划线，最多64字符；不是引擎名称'
    if key=='execution.outputs':rule='按任务类型勾选资料；JSON沿用逗号分隔的稳定标识，不填写自然语言结果说明'
    if minimum is not None:rule+='；下限'+str(minimum)+'，还须通过页面交叉校验'
    return dict(title=label,meaning=meaning,effect=effect,stage=stage,format=rule+('；单位'+unit if unit else ''),example=example,
                requirements='示例只说明格式，不是工程默认值。修改后需重新审核；原生写入及求解尚未接通。')


def guidance_catalog():
    return dict(versions=VERSIONS,engines=[dict(id=i,label=l,scope=s,description=d,native_verified=False) for i,l,s,d in ENGINE_REFERENCE],outputs=[dict(id=i,label=l,scope=s) for i,l,s in OUTPUTS],fields=FIELD_HELP,
                sources=['https://aedt.docs.pyansys.com/version/stable/Getting_started/Installation.html','https://ansyshelp.ansys.com/public/Views/Secured/Electronics/v252/en/Subsystems/Circuit/Content/3DLayout/ComputingDCIRsimulationsInHFSS3DLayout.htm'])


SCRIPT=r'''
const Guidance=@@DATA@@;
function openEngineReference(){modal('AEDT引擎参考目录', '<p>当前目标：'+esc(task.project.version||'未选版本')+'。这里只登记产品／分析引擎族，不宣称完整列出每个版本的全部求解类型。非当前任务入口不参与执行；原生版本能力均待验证。</p><div class="table-scroll"><table><thead><tr><th>引擎</th><th>用途与接入范围</th><th>状态</th></tr></thead><tbody>'+Guidance.engines.map(e=>'<tr><td>'+esc(e.label)+'</td><td>'+esc(e.description)+'</td><td>'+ (e.scope==='reference'?'未接入':'配置入口；原生未验收')+'</td></tr>').join('')+'</tbody></table></div><p>2020–2021需旧版接口适配；2022及以后也必须逐版本原生验证，不能复用安装版本号作为通过证据。SIwave PSI等类型的版本引入差异尚未完整核验。</p>');}
function helpDescription(key,label,control){const parameter=catalog.find(p=>p.key===key);if(parameter)return parameter.help;
 const clean=String(key||'').replace(/^.*\./,''),record=Guidance.fields[clean],choices=control?.tagName==='SELECT'?[...control.options].map(o=>o.textContent).filter(Boolean):[];
 return {title:label||record?.[0]||'填写说明',meaning:record?.[1]||'此项用于当前页面所示的选择、参数或资料输入；仅作用于任务草稿。',effect:record?'参与对应连接、层序或材料校验；不会自动建立未经确认的设计绑定。':'改变显示范围的控件只影响显示；工程参数的修改会要求重新审核。',stage:(typeof page==='number'?String(page+1).padStart(2,'0')+' · '+titles[page]:'当前工作台')+'；后续在任务审核中检查',format:choices.length?'从当前选项选择：'+choices.slice(0,16).join(' / ')+(choices.length>16?'；完整选项见原控件':''):control?.type==='number'?'按标题单位填写有限数值，空白不代表零。':'按当前字段标签填写；多项数据按标准模板分列，不能用自由文本冒充真实对象。',example:record?.[2]||'以当前页面可选项或标准模板为准',requirements:'示例仅说明格式。实际执行以第6页参数检查及原生回执为准；未接通的功能不会返回假成功。'};
}
function openParameterHelp(data){let dialog=document.querySelector('#parameter-help');if(!dialog){dialog=document.createElement('dialog');dialog.id='parameter-help';dialog.setAttribute('aria-labelledby','parameter-help-title');document.body.append(dialog);}
 dialog.innerHTML='<div class="dialog-head"><h2 id="parameter-help-title">'+esc(data.title)+'</h2><button type="button" id="close-parameter-help" class="button" aria-label="关闭填写说明">关闭</button></div><div class="dialog-body">'+[['参数含义','meaning'],['仿真中的作用','effect'],['流程位置','stage'],['填写格式与规范','format'],['格式示例／模板','example'],['注意事项','requirements']].map(([label,key])=>'<h3>'+label+'</h3><p>'+esc(data[key])+'</p>').join('')+'</div>';
 dialog.querySelector('#close-parameter-help').onclick=()=>dialog.close();dialog.showModal();
}
function installParameterHelp(root=document){
 root.querySelectorAll('input:not([type=hidden]),select,textarea').forEach(control=>{if(control.closest('#parameter-help,.dcir-host'))return;
  const cell=control.closest('td'),header=cell?.closest('table')?.querySelector('thead tr:last-child')?.children[cell.cellIndex];
  const host=cell?header:control.closest('.param')?.querySelector('label')||control.closest('label')||control.parentElement;if(!host||host.querySelector('[data-parameter-help]'))return;
  const title=(header?.textContent.trim())||control.getAttribute('aria-label')||[...host.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent).join(' ').trim()||control.closest('td')?.closest('table')?.querySelectorAll('th')[control.closest('td').cellIndex]?.textContent||control.id||'填写说明';
  const key=control.dataset.native||control.dataset.param||control.dataset.mode||(control.dataset.output?'execution.outputs':'')||control.dataset.field||control.dataset.piEdit||control.dataset.piValue||control.dataset.piFieldOn||control.dataset.materialField||control.dataset.modelValue||(control.dataset.modelUnit?'unit':'')||control.dataset.piPins||control.dataset.terminal||control.dataset.layerPath||(control.id==='batch-kind'?'rlc_kind':control.hasAttribute('data-map')?'mapping':control.hasAttribute('data-display-thickness')?'thickness':control.id);
  const button=document.createElement('button');button.type='button';button.className='parameter-help-button';button.dataset.parameterHelp=key||title;button.textContent='?';button.setAttribute('aria-label',title+'：填写说明');button.title='查看含义、作用与填写示例';
  button.onclick=e=>{e.preventDefault();e.stopPropagation();openParameterHelp(helpDescription(key,title,control));};host.insertBefore(button,control.parentElement===host?control:null);
 });
}
'''.replace('@@DATA@@',json.dumps(guidance_catalog(),ensure_ascii=False))
