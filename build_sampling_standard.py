"""Editable internal photography SOP, using existing python-docx and unmodified samples."""
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import zipfile

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image


ROOT=Path(__file__).resolve().parent
OUT=ROOT/'正式发布_v15.5'/'文档'
SAMPLES=ROOT/'PCB切片样本图'/'PCB切片数据_20261019'/'PCB切片数据_20261019'
SCREENSHOTS=ROOT/'数据处理工具'/'用户手册'/'images'
PREFIX='GC202508-2690-GS3303EPB_BIB_V1-ZJY'
TITLE='PCB切片图像拍照取样规范'
DATE='2026-10-28'


def sample(suffix):return SAMPLES/(PREFIX+'-'+suffix+'.jpg')


def picture_stream(path):
    # Some supplied JPEG EXIF resolution fields have zero denominators. PNG embedding
    # avoids changing their originals or recompressing the decoded photographic pixels.
    stream=io.BytesIO()
    with Image.open(path) as image:image.save(stream,format='PNG')
    stream.seek(0);return stream


class SOP:
    def __init__(self):
        self.doc=Document();self.pages=[];self.figures=[]
        section=self.doc.sections[0]
        section.page_width=Cm(21);section.page_height=Cm(29.7)
        section.top_margin=Cm(1.9);section.bottom_margin=Cm(1.8)
        section.left_margin=section.right_margin=Cm(2)
        section.header_distance=Cm(.8);section.footer_distance=Cm(.8)
        for name,size,font in [('Normal',11,'宋体'),('Heading 1',17,'微软雅黑'),
                               ('Heading 2',12,'微软雅黑'),('Caption',9,'宋体')]:
            style=self.doc.styles[name];style.font.name=font;style.font.size=Pt(size)
            style.element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),font)
            style.paragraph_format.space_after=Pt(6)
            style.paragraph_format.line_spacing=1.15
            if name.startswith('Heading'):
                style.font.color.rgb=RGBColor.from_string('1F4E79');style.paragraph_format.keep_with_next=True
        self.doc.styles['Normal'].paragraph_format.widow_control=True
        header=section.header.paragraphs[0]
        header.text='PCB切片图像拍照取样规范  |  v1.0 · 适配v15.5正式版'
        header.runs[0].font.size=Pt(9)
        footer=section.footer.paragraphs[0];footer.alignment=WD_ALIGN_PARAGRAPH.CENTER
        footer.add_run('仅供仿真与PCB设计团队使用  |  第 ')
        self.field(footer,'PAGE');footer.add_run(' / ');self.field(footer,'NUMPAGES');footer.add_run(' 页')
        for run in footer.runs:run.font.size=Pt(8)
        self.doc.core_properties.title=TITLE
        self.doc.core_properties.subject='PCB切片LS/Via显微图像采集、命名与交付要求'
        self.doc.core_properties.author='仿真与PCB设计团队'
        self.doc.core_properties.version='1.0'
        self.doc.core_properties.created=datetime(2026,10,28,tzinfo=timezone.utc)
        self.doc.core_properties.modified=datetime(2026,10,28,tzinfo=timezone.utc)

    @staticmethod
    def field(p,instruction):
        f=OxmlElement('w:fldSimple');f.set(qn('w:instr'),instruction)
        r=OxmlElement('w:r');t=OxmlElement('w:t');t.text='1';r.append(t);f.append(r);p._p.append(f)

    def page(self,title):
        if self.pages:self.doc.add_page_break()
        self.pages.append(title);self.doc.add_heading(title,0 if len(self.pages)==1 else 1)

    def p(self,text,bold=False):
        p=self.doc.add_paragraph();p.add_run(text).bold=bold;return p

    def h(self,text):self.doc.add_heading(text,2)

    def steps(self,items):
        for n,text in enumerate(items,1):self.p(f'{n}. {text}')

    def notice(self,label,text):
        p=self.doc.add_paragraph();p.add_run(label+'  ').bold=True;p.add_run(text)
        shade=OxmlElement('w:shd');shade.set(qn('w:fill'),'EEF3F8');p._p.get_or_add_pPr().append(shade)

    def table(self,head,rows,widths=None):
        table=self.doc.add_table(rows=1,cols=len(head));table.style='Table Grid'
        table.alignment=WD_TABLE_ALIGNMENT.CENTER;table.autofit=False
        if widths:
            for col,width in zip(table.columns,widths):col.width=Cm(width)
        for cell,title in zip(table.rows[0].cells,head):
            cell.text=title
            shade=OxmlElement('w:shd');shade.set(qn('w:fill'),'E8EEF5');cell._tc.get_or_add_tcPr().append(shade)
        repeat=OxmlElement('w:tblHeader');table.rows[0]._tr.get_or_add_trPr().append(repeat)
        for values in rows:
            cells=table.add_row().cells
            for cell,value in zip(cells,values):cell.text=str(value)
        for row in table.rows:
            no_split=OxmlElement('w:cantSplit');row._tr.get_or_add_trPr().append(no_split)
            for index,cell in enumerate(row.cells):
                if widths:cell.width=Cm(widths[index])
                cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
                for paragraph in cell.paragraphs:
                    paragraph.paragraph_format.space_after=Pt(4);paragraph.paragraph_format.space_before=Pt(3)
                    paragraph.paragraph_format.line_spacing=1.08
                    for run in paragraph.runs:run.font.size=Pt(10)
        self.doc.add_paragraph().paragraph_format.space_after=Pt(1)
        return table

    def figure(self,path,caption,width=16.6,max_height=12.4):
        with Image.open(path) as image:w,h=image.size
        actual=min(width,max_height*w/h)
        p=self.doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.keep_with_next=True
        p.add_run().add_picture(picture_stream(path),width=Cm(actual))
        number=len(self.figures)+1
        c=self.doc.add_paragraph(f'图{number}  {caption}',style='Caption');c.alignment=WD_ALIGN_PARAGRAPH.CENTER
        self.figures.append(dict(number=number,source=str(path),file=path.name,caption=caption,
            source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),pixels=[w,h],original_unmodified=True))

    def pair(self,a,b,captions):
        table=self.doc.add_table(rows=1,cols=2);table.autofit=False
        for col in table.columns:col.width=Cm(8.4)
        for cell,path,caption in zip(table.rows[0].cells,(a,b),captions):
            p=cell.paragraphs[0];p.alignment=WD_ALIGN_PARAGRAPH.CENTER
            p.add_run().add_picture(picture_stream(path),width=Cm(8.05))
            p=cell.add_paragraph(f'图{len(self.figures)+1}  '+caption);p.alignment=WD_ALIGN_PARAGRAPH.CENTER
            for r in p.runs:r.font.size=Pt(9)
            with Image.open(path) as im:w,h=im.size
            self.figures.append(dict(number=len(self.figures)+1,source=str(path),file=path.name,
                caption=caption,source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),pixels=[w,h],original_unmodified=True))
        no_split=OxmlElement('w:cantSplit');table.rows[0]._tr.get_or_add_trPr().append(no_split)


def main():
    OUT.mkdir(parents=True,exist_ok=True);s=SOP()
    s.page(TITLE)
    s.p('内部操作规范 · 图文版',True)
    s.p('文档版本：v1.0    适配软件：PCB报告数据处理工具 v15.5正式版')
    s.p('发布日期：'+DATE+'    使用团队：仿真与PCB设计团队')
    s.notice('适用范围','LS叠层、介质、表面阻焊与Via过孔截面图片的拍摄、命名、整理和交付。制样仅给出原则性注意事项。')
    s.notice('重要边界','本文件是针对当前软件与样图的内部采集要求，不是IPC、ISO或制造验收标准。软件正式发布不等于计量认证或跨设备、跨材料的普适精度保证。')
    s.h('发布与修订')
    s.table(['版本','日期','修订说明'],[['v1.0',DATE,'首次发布；与已验收v15.5识别规则一致。']], [2,3,12])
    s.h('取样前先记住')
    s.steps(['首张首个真实金属为Metal-1，连续向下拍至Metal-N；背景不计层。',
        '保留足够重叠纹理，每个待测金属、介质至少有一次完整单图观测。',
        '轮廓贴近照片边缘不等于残缺；轮廓被照片边缘截断则不能测该厚度。',
        '保留原图、完整比例尺与单位；不要修补缺铜、磨平毛刺或拉伸图片。',
        '25μm红字阻焊值是异常替代、非实测，不能作为拍摄合格证明。'])
    s.p('编制依据：现行v15.5程序规则、24张已提供模板图片及该版本真实操作截图。')

    s.page('01 使用方法与采集流程')
    s.table(['标识','含义'],[['必须满足','不满足时应补拍、重新整理，或明确记录无法自动采样。'],
        ['推荐做法','用于提高稳定性，不构成自动识别成功保证。'],['软件当前限制','须保留诊断与人工回溯，不得把默认值或候选当作实测。']], [3.2,13.8])
    s.h('从准备到交付')
    s.steps(['核对SN、PCB编码、物理样品及实际金属层数，确定LS或Via。',
        '检查截面与图像质量，确认标尺可读，确定同组固定倍率和拍摄方向。',
        'LS由上至下连续采集；Via分别保留两侧孔壁与孔腔边界。',
        '逐张检查完整边界与公共重叠纹理，发现遗漏当场补拍。',
        '按命名规则整理，原图与标注副本、不同批次分开，填写交付清单。',
        '导入后检查整组层序与来源；缺层或冲突组暂停统计，纠正后重处理。'])
    s.h('章节导航')
    s.p('02命名；03批次；04制样与拍摄；05标尺；06 LS；07重叠；08截断；09近边完整；10断口；11介质；12阻焊；13 Via；14标注；15判定矩阵；16软件复核；17技术边界；附录A/B检查表；附录C图源。')

    s.page('02 文件命名与字段拆解')
    s.p('必须满足：尾部格式保持不变，不使用拍摄时间或文件修改时间代替序号。')
    s.p(PREFIX+'-LS-L10-A1.jpg',True)
    s.table(['字符段','含义与要求'],[[PREFIX,'对应PCB编码；完整编码优先匹配。'],['GC202508-2690','SN编码，辅助唯一项目关联；多候选时不能猜测归属。'],
        ['LS','PCB叠层横截面图。'],['L10','预期10层金属；不计介质和阻焊。'],['A','图片组字母；不同表现组独立保存。'],['1','组内拍摄顺序，按1、2…10自然排序，不允许同组同序号。']], [7,10])
    s.p('Via示例：'+PREFIX+'-Via-A1.jpg',True)
    s.p('Via文件不使用LS-L10段；同字母Via与LS不自动表示同一拍摄部位，应在交付清单中单独记录关联。')
    s.notice('避免','不要把Metal误拼为Mental；不要把层号写进无规则尾缀；不要以BGA等封装号替代SN；不要随意改变PCB编码段。')
    s.p('材料名称统一为Metal-k、Dielectric-k、SolderMask-Top/Bottom。Dielectric-k指Metal-k与Metal-(k+1)之间的介质。')

    s.page('03 图片组、批次与文件交付')
    s.table(['对象','整理要求'],[['物理样品','记录样品编号、SN、取样部位与朝向。相同SN不自动证明是相同取样位置。'],
        ['图片组','同一连续拍摄序列使用同一组字母；从上至下编号，组内序号唯一。'],
        ['不同表现格式','ABCDE为模板中的五组表现，不是每次拍摄必交五组；同一物理样本多组数据不应被当作多个独立样本。'],
        ['新批次／补拍','独立目录、分批导入；同次导入不混入同名组和同序号。新系列用新组号，另记与旧系列的关系。'],
        ['标注副本','优先保留干净原图；标注版放不同组／目录，记录副本关系，不冒充独立物理样品。']], [3.5,13.5])
    s.h('推荐目录（示意）')
    s.p('交付批次_日期 / SN / LS_A原始序列\n交付批次_日期 / SN / Via_A原始序列\n交付批次_日期 / SN / LS_B标注副本\n交付批次_日期 / 取样交付清单')
    s.p('目录只是人工整理工具，不代替文件名的项目、类别和层数信息。软件导入后会复制原件到受管文件库；不要手工替换库内文件。')
    s.notice('批次注意','不要把两次拍摄的A1、A2混在同一导入批次。完整重复文件会被跳过，但画面相似或数值相同不等于重复文件。')

    s.page('04 制样注意与显微拍摄设置')
    s.h('制样原则，不代替实验室工艺')
    s.steps(['按本团队已有切割、研磨、抛光及安全流程制样；本规范不规定药剂、载荷、砂纸粒度或工艺时间。',
        '检查截面平整、清洁、干燥和清晰度；划痕、污物、拖尾可能遮挡真实材料界面。',
        '保留真实缺铜、孔隙、凹坑和毛刺；不能以图像修补或边界平滑伪造样品完整性。',
        'Via尽量取得合适的过孔截面位置并记录取样方向；偏心截面只说明当前可见尺寸。'])
    s.h('拍摄检查')
    s.table(['必须满足','推荐做法'],[['上下／左右材料边界可分辨，无明显失焦或过曝。','LS金属总体近水平；Via孔壁总体近竖直，样品位于画面中心。'],
        ['保留原始像素尺寸和等比例显示。','同组保持倍率、曝光、白平衡、照明和朝向稳定。'],
        ['目标两侧保留图内材料对比背景。','薄层优先增加有效像素与清晰度，而不是后期放大图片。'],
        ['有可读标尺及单位，或明确记录待人工校准。','采集完成后立即检查，而不是拆除样品后才发现漏层。']], [8.5,8.5])
    s.notice('软件当前限制','当前算法依赖颜色、梯度和纹理。材料颜色改变、树脂与阻焊同色、严重反光或非等比例缩放，都可能使自动结果不可靠。')

    s.page('05 比例尺、单位与图像原件')
    s.figure(sample('Via-C1'),'原始Via-C1：蓝色测量标签与右下比例尺具有不同用途。',max_height=11)
    s.steps(['必须保留比例尺线段、两端及数字单位，避免被裁掉或盖住；倍率350x不能直接代替μm/px校准。',
        '图上某条孔壁的mil测量标签，不是另一位置的像素标尺；无可靠校准时不能编造微米结果。',
        '换倍率或缩放后应重新保存对应的正确标尺。同组不建议混用倍率；必要时另建组并记录。'])
    s.p('精确换算：1mm＝1000μm；1mil＝25.4μm。mil与inch为英制单位，不属于公制。')
    s.p('优先使用设备原始导出文件。已有JPEG保留原件，不通过转PNG宣称恢复细节；不要拉伸、锐化修边或反复压缩。')

    s.page('06 LS叠层：从Metal-1拍至Metal-N')
    s.steps(['首张照片应覆盖顶面及第一个真实金属层，首个金属锚定Metal-1；顶面的黑色背景不计层。',
        '按板厚方向逐步向下移动视野并连续编号；不得把新位置重新命名A1混入原组。',
        '每个需要测量的金属，在至少一张照片中具有完整上下铜面和足够有效横向区域。',
        '每个需要测量的介质，在至少一张照片中同时看到上方铜的下表面、下方铜的上表面。',
        '末张保留Metal-N下方的实际材料背景；若需阻焊，额外确认外侧薄层与外界面可分辨。'])
    s.table(['自上而下位置','名称'],[['顶面阻焊','SolderMask-Top'],['第一金属层','Metal-1'],['第一内部介质','Dielectric-1'],
        ['第二金属层','Metal-2'],['中间层依次向下','…'],['最后金属层','Metal-N'],['底面阻焊','SolderMask-Bottom']], [8.5,8.5])
    s.notice('计数','N只计金属。完整10层板的目标汇总结构为10个Metal、9个Dielectric、2个SolderMask；材料行数量不是金属层数。阻焊替代行也不代表已拍到阻焊。')

    s.page('07 重叠拍摄与后拍优选')
    s.pair(sample('LS-L10-A1'),sample('LS-L10-A2'),['A1：Metal-1至Metal-4','A2：Metal-4至Metal-7'])
    s.notice('可参考做法','A1的第四个金属与A2的第一个金属属于同一个Metal-4，不是新增一层。保留公共铜层及周围介质纹理，才有跨图关联证据。')
    s.steps(['推荐相邻照片保留至少一个完整公共金属层及周围纹理，条件允许时保留两个；不要只重拍一条没有纹理的平行亮线。',
        '后拍照片应同等或更清晰，完整拍到重复层边界；不因“后拍”就允许失焦或截断。',
        '软件优先使用后拍合格观测，质量不足时回退前拍；不会平均前后照片，也不会重复统计同层。'])
    s.p('不规定固定重叠百分比：可匹配的公共层、纹理与清晰边界比面积比例更重要。照片数大于层数不是异常；唯一物理层数必须最终闭合。')
    s.table(['A组实样序列','已核对的金属层'],[['A1','1、2、3、4'],['A2','4、5、6、7'],['A3','6、7、8、9'],['A4','7（截断）、8、9、10']], [5,12])

    s.page('08 反例：照片截断不是完整轮廓')
    s.figure(sample('LS-L10-A4'),'原始A4：最上方铜面被照片顶部截断；下方缺铜是另一种结构。')
    s.notice('需补拍／使用其他完整观测','本图顶部Metal-7缺少完整上轮廓，不能把图边当作铜面测厚；它仍可提供层序关联。A3有完整观测时，可从A3取得该层厚度。')
    s.p('必须分别判断每一层，不因本图某一层被截断就废弃整张照片。Metal-8、Metal-9、Metal-10仍可按自身边界资格采样。')
    s.p('若同组所有照片都缺少同一层的一侧边界，应补拍；不得跨图拼出虚拟边界、补零或强制产生厚度。')

    s.page('09 正例：靠近图边但边界仍完整')
    s.figure(sample('LS-L10-E3'),'原始E3：最下方Metal-9很靠近图边，但铜下方仍有可见对比背景。')
    s.notice('可参考做法','本例最下方薄铜的上下材料界面仍在原图内，可与真正被照片裁断的情况区分。靠近边缘本身不构成拒绝条件。')
    s.p('拍摄时仍推荐留出更充足的背景，避免将“算法可接受极薄背景”当作取样目标；要防止标尺、信息框或标注压住下边界。')
    s.p('软件检查真实材料对比与边界可靠性。只有位置接近图边、没有真实材料对比证据时，不能直接判为完整。')

    s.page('10 真实缺铜、端口与粗糙铜面')
    s.figure(sample('LS-L10-A1'),'原始A1：最上方金属中间存在真实缺铜；下方金属可见粗糙轮廓。',max_height=11.7)
    s.notice('可参考做法','保留缺口两侧真实铜面与树脂背景，缺口不能修补成连续铜。它们仍可属于同一物理金属层，而不是分别增加层数。')
    s.p('软件跳过缺口、端面及邻近不稳定轮廓，在原坐标中联合使用其余可靠边界；不跨缺口生成测点，不平移拼接。')
    s.p('毛刺、凹坑和真实厚度变化应保留。代表厚度不是最薄点或缺陷深度；不能通过修图让轮廓“更直”来追求软件通过。')
    s.p('若剩余铜面太窄、转角占比过大或遮挡严重，应另拍更完整区域，不能要求算法降低门槛。')

    s.page('11 介质层必须具有完整单图观测')
    s.figure(sample('LS-L10-A2'),'原始A2：相邻金属之间的介质必须在同一照片中看到两侧相向铜面。',max_height=11.6)
    s.p('Dielectric-k的上边界是Metal-k的下表面，下边界是Metal-(k+1)的上表面；软件复用真实铜面证据重新测量。')
    s.steps(['两条相向边界在同一张照片中共同可见，才可测该介质。',
        '若本张被图边截断，检查下一张是否完整覆盖；两张各有半段不能拼成厚度。',
        '金属自身另一侧残缺不必然否决介质：只检查介质需要的那一侧边界是否完整。'])
    s.notice('需补拍','全组都没有完整观测时，表格保留空值并可提示“图片样品不合格，需重新拍摄”。算法漏识别或层号冲突应分别复核，不能一概归咎于拍摄。')

    s.page('12 表面阻焊：拍摄要求与替代值')
    s.table(['部位','采集要求'],[['Top','只在Metal-1外侧寻找；保留铜—阻焊、阻焊—外部材料的真实界面。'],
        ['Bottom','只在Metal-N外侧寻找；必须紧贴末层外侧，不能插在内部Dielectric之间。'],
        ['薄层特写','优先作为项目资料附件供人工复核。若另建常规LS高倍率组，必须满足首层、顺序和完整层数约定，不混入旧组。单独的底面特写不能直接作为完整LS组。']], [3.5,13.5])
    s.notice('软件当前限制','目前对明确绿色薄层较保守；非绿色阻焊、同色包埋树脂、边界不清或像素不足时可能无法取得可靠几何值。样本中黑色区域不能仅凭位置认作阻焊。')
    s.figure(SCREENSHOTS/'48.png','实际软件阻焊范围设置窗口；参考范围不是制造验收标准。',width=13.8,max_height=8.2)
    s.p('默认正常范围0＜厚度≤50μm，可由用户设置。整组层序通过后，缺失、不可信或超限的阻焊主值可采用25μm红字异常替代。')
    s.p('25μm必须注明“非实测”；几何值仍为空或保留真实原值。未闭合组不生成新的替代值；统计默认排除替代值，人工与锁定值优先。')

    s.page('13 Via：孔壁铜厚与可见截面孔径')
    s.figure(sample('Via-A1'),'原始Via-A1：两侧孔壁与中间孔腔分别提供厚度和孔径证据。',max_height=11.8)
    s.table(['测量对象','必须保留的边界'],[['左／右孔壁铜厚','同一孔壁的内、外两侧铜面；左右分别测量。'],
        ['可见截面孔径','左壁朝孔腔的内侧界面与右壁朝孔腔的内侧界面；外侧铜面失败不直接否决孔径。']], [4.2,12.8])
    s.p('让有效直壁位于画面中心并占有足够长度，保留对应的左右内壁公共区间；避免整个视野都是转角、焊盘连接或遮挡。')
    s.notice('边界','弯曲、锥形或偏心截面不能强行理解为等距平行孔；孔径和铜厚分开保存、统计，不混入同一分布。')

    s.page('14 标注模板与遮挡控制')
    s.pair(sample('LS-L10-D1'),sample('LS-L10-E1'),['D1：所有材料序号的模板','E1：带尺寸标签的模板'])
    s.steps(['优先交付干净原图；需要标注时保留未标注原件，另给副本与说明。',
        'Metal层号与所有材料序号不能混用。D类标号含非金属时，不得把每个数字直接当金属层。',
        '标签、箭头、比例尺和信息框避开测量边界及重叠纹理，不能盖住薄铜或孔壁。',
        '图中已有尺寸优先保留为标注来源；独立几何值另存，不用OCR读到的数字证明几何精度。'])
    s.notice('需补拍／提供原图','大块标签遮住关键铜面且没有其他完整观测时，应补充干净原图。不能通过擦除标签后伪造其下轮廓。')
    s.p('模板A—E不是材料类别，也不是五个独立物理样品。允许真实任务只使用一种格式，但须保持同组顺序与来源记录。')

    s.page('15 交付判定与返工处理矩阵')
    s.table(['情况','采集／软件处理','人员动作'],[
        ['非重叠区域完整可靠','直接提取，不因没有重叠参照而待审。','正常交付并核对来源。'],
        ['重复拍摄同一层','去重；后拍合格优先，否则回退前拍。','保留公共纹理及全部原图。'],
        ['靠近图边但界面完整','按真实材料对比检查，不直接排除。','推荐留更足背景。'],
        ['一侧界面被图边截断','该厚度不采样；可能仍提供层序证据。','补拍或选择同组完整观测。'],
        ['缺铜断口／端面','跳过缺口及不稳定邻域，不修补。','保留足够真实铜面。'],
        ['整组唯一层数不足','可靠局部值保留，整组红字并暂停统计。','核对遗漏／误检，补拍或人工纠正层号。'],
        ['去重后仍多层／冲突','不强行凑层，暂停整组统计。','检查重复关联、误检与序号。'],
        ['介质全组无完整单图','空值，不跨图拼接推算。','补拍完整相邻铜面。'],
        ['无可靠比例尺','不得编造微米值。','补正确标尺或可靠两点校准。'],
        ['阻焊缺失／超限','符合组准入后可25μm红字替代，非实测。','需要真实阻焊统计时补拍／人工复核。'],
        ['过曝、失焦或标签遮挡','候选或拒绝，不降低质量门槛。','调整设置，补充原始清晰照片。']], [4.1,6.4,6.5])
    s.p('人员应记录原因，不把所有识别失败都归为拍摄不合格，也不以软件输出一个数字作为拍摄全部合格证明。')

    s.page('16 导入后的层序与位置复核')
    s.figure(SCREENSHOTS/'50.png','真实软件全组审查：独立照片列共享纵向位置，同层跨图联动。',max_height=10.5)
    s.steps(['进入图片叠层，打开图片组审查，再进入“全组位置审查”。检查组内Metal-1至Metal-N能否闭合。',
        '点击层序条目，查看相关照片与首选观测；重复层不应新增统计样本。',
        '有误时指定金属层号、关联／解除重复层，或排除误检候选；先编辑草稿，确认后“应用并重处理本组”。',
        '缩放、拖动和显示偏移只改变查看位置，不改变厚度；“还原视图”用于恢复默认视角。',
        '缺层或冲突组需纠正并重新校验，单纯填厚度数字不解除统计阻断；必要时人工修订并锁定。'])
    s.notice('升级提示','旧图片组不会自动重算。使用v15.5正式版时，明确重新识别本组后才应用新规则；保留用户data、library、backups。')

    s.page('17 技术附录：质量门槛与适用边界')
    s.table(['项目','解释'],[['有效轮廓','默认至少40对有效点、覆盖率至少60%，另有残差、方向及真实厚度变化检查；这些是工程初值，不是相机标定或制造公差。'],
        ['代表厚度','稳健拟合或可靠变厚度曲线的代表值，不等于真实最薄处、最厚处或缺陷深度。'],
        ['密集测点','沿同一轮廓的像素点具有相关性，不是大量独立物理样品。'],
        ['配准','依赖公共纹理、顺序及真实边界；相同厚度或两条平行线本身不能证明是同一层。'],
        ['不完整照片','可用于定位但不一定用于测厚；金属、介质和孔径的边界资格分别检查。'],
        ['标注与几何','标注优先口径与独立几何结果分别保留，不能静默平均或互相冒充。'],
        ['软件验证范围','当前24图来自同一物理样本，用于模板与回归；新设备、材料、倍率、斜切与颜色变化需另行验证。'],
        ['文件库与备份','导入原件进入受管库；轻量包可能不含原图。取样交付应保留原始照片，完整备份才能完整追溯。']], [3.7,13.3])
    s.p('拍摄人员不应通过修改图像、篡改层数或要求降低门槛来获得“通过”。无法可靠测量时保留诊断，再补拍、纠错或进行受记录的人工测量。')

    s.page('附录A 取样交付检查表（可编辑）')
    s.table(['记录项目','填写内容'],[['交付批次／日期','________________________________'],['项目名称／物理样品编号','________________________________'],
        ['SN／完整PCB编码','________________________________'],['实际金属层数／LS组号','________________________________'],
        ['Via组号／取样部位／朝向','________________________________'],['倍率／标尺数值及单位','________________________________'],
        ['LS照片数／Via照片数','________________________________'],['原图／标注副本的关系','________________________________'],
        ['拍摄人员／复核人员','________________________________']], [6,11])
    s.table(['检查项','结果／说明'],[['SN、PCB编码、层数与实物核对一致。','□通过  □需处理：____________'],
        ['首图首个金属为Metal-1，末端覆盖Metal-N。','□通过  □需处理：____________'],
        ['序号连续、同组唯一、由上至下；批次不混放。','□通过  □需处理：____________'],
        ['各目标有完整单图边界；重叠具有公共纹理。','□通过  □需处理：____________'],
        ['标尺可读，未裁掉；未进行非等比例拉伸或修边。','□通过  □需处理：____________'],
        ['阻焊／Via需求已记录，无法取得的内容已说明。','□通过  □需处理：____________'],
        ['原图、清单及补拍关系齐全。','□通过  □需处理：____________']], [11,6])

    s.page('附录B 逐张照片覆盖记录（可编辑）')
    s.p('项目／SN：________________  图片组：________  记录人：________')
    s.p('Metal范围填写全局层号；不确定则填写“待定位”，不能把局部位置冒充全局层号。')
    s.table(['序号／文件名','金属范围','完整介质／表面','重叠上一张','标尺／异常说明'],
        [['________','________','________','________','________'] for _ in range(10)], [4.6,2.5,3.5,2.7,3.7])
    s.h('Via补充记录')
    s.table(['文件名／位置','左壁','右壁','孔径内壁','截面／遮挡说明'],
        [['________','□完整','□完整','□完整','________'] for _ in range(3)], [4.6,2.5,2.5,3.2,4.2])
    s.p('需补拍清单：________________________________________________\n\n人工纠正与补拍后复核：________________________________________')
    s.p('本页可复制用于更多照片；Word表格与正文均可直接编辑，勾选符号也可替换为已完成标记。')

    s.page('附录C 图源、规则与使用声明')
    s.p('原始样图均来自本次提供的PCB切片模板材料。文件名前缀：')
    s.p(PREFIX,True)
    s.table(['图号','来源尾缀／实际截图','用于说明'],[
        ['1','Via-C1.jpg','标尺、单位、孔壁标签；并非整图均无识别限制。'],
        ['2—3','LS-L10-A1.jpg / A2.jpg','连续拍摄及Metal-4重叠。'],
        ['4','LS-L10-A4.jpg','顶部真实截断；不能采集该层厚度。'],
        ['5','LS-L10-E3.jpg','最下方薄铜靠近边缘但仍有对比背景。'],
        ['6','LS-L10-A1.jpg','真实缺铜、粗糙铜面，不修图补边。'],
        ['7','LS-L10-A2.jpg','单图相向铜面和介质。'],
        ['8','实际软件截图48.png','阻焊范围设置；25μm非实测。'],
        ['9','Via-A1.jpg','孔壁与孔腔；直壁、转角分别判断。'],
        ['10—11','LS-L10-D1.jpg / E1.jpg','所有材料序号、尺寸标签与遮挡。'],
        ['12','实际软件截图50.png','层序位置与来源复核。']], [2,7,8])
    s.h('解释与修订')
    s.p('照片原件未做修补、缩放重采样或边界重绘，仅按文档版面等比例显示；软件截图保留实际运行显示。图例说明只针对指定区域，不表示整图全部合格。')
    s.p('具体行为以v15.5已验收规则为依据。后续软件改变层序、校准、材料识别或统计规则时，应同步修订本规范，不能继续套用旧版采集保证。')
    s.p('文件中的“必须满足”是本工具的内部采集要求，不替代合同、实验室制度、设备校准或适用行业规范。')
    s.p('此软件及配套资料仅供仿真与PCB设计团队使用。')

    output=OUT/(TITLE+'_v1.0.docx');s.doc.save(output)
    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        assert not any(b'TargetMode="External"' in archive.read(n) for n in archive.namelist() if n.endswith('.rels'))
        media=[n for n in archive.namelist() if n.startswith('word/media/')]
    report=dict(document=str(output),document_version='1.0',software_version='v15.5',release_channel='stable',
        planned_pages=len(s.pages),sections=s.pages,figures=s.figures,embedded_media=len(media),
        editable_tables=len(s.doc.tables),sha256=hashlib.sha256(output.read_bytes()).hexdigest(),
        external_links=False,dependencies_installed=False)
    (OUT/'取样规范_来源与结构校验.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('figures','sections')},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
