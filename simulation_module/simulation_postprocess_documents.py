"""Portable navigable DCIR deliverables assembled from validated native files."""
import csv
from html import escape
import json
import math
from pathlib import Path
from urllib.parse import quote

from file_io import digest
from simulation_io import atomic_json


def annotate_plot(root,job,context):
    from PIL import Image,ImageChops,ImageDraw,ImageFont
    font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',22)
    previews=[]
    for index,rel in enumerate(job.get('files',[])):
        if Path(rel).suffix.lower()!='.png':continue
        with Image.open(root/rel) as source:
            if job['item']=='power_tree':
                original=source.convert('RGB');original.thumbnail((1920,12000))
                canvas=Image.new('RGB',(max(1920,original.width),original.height+120),'white');canvas.paste(original,(0,120));original.close()
            else:
                original=source.convert('RGB');white=Image.new('RGB',original.size,'white')
                projection=ImageChops.difference(original,white).getprojection()[0];r,g,b=original.split()
                chroma=ImageChops.difference(ImageChops.lighter(r,ImageChops.lighter(g,b)),ImageChops.darker(r,ImageChops.darker(g,b)))
                colored=chroma.point(lambda v:255 if v>30 else 0).getprojection()[0]
                first_field=next((x for x in range(original.width//10,original.width) if colored[x]),None)
                split=next((x+16 for x in range(original.width//6,min(first_field or 0,original.width//2)-32) if not any(projection[x:x+32])),None)
                legend=original.crop((0,0,split,original.height)) if split else None
                field=original.crop((split or 0,0,original.width,original.height))
                # Remove only white margins; retain every non-white field pixel and the complete native legend.
                bounds=ImageChops.difference(field,Image.new('RGB',field.size,'white')).getbbox()
                if bounds:field=field.crop(bounds)
                available=1460 if legend else 1880
                if legend:legend.thumbnail((400,900))
                field.thumbnail((available,860))
                factor=min(available/field.width,860/field.height)
                if factor>1:field=field.resize((round(field.width*factor),round(field.height*factor)),Image.Resampling.LANCZOS)
                canvas=Image.new('RGB',(1920,1040),'white')
                if legend:canvas.paste(legend,(0,120));legend.close()
                canvas.paste(field,((420 if split else 20)+(available-field.width)//2,120+(900-field.height)//2))
                original.close();white.close();r.close();g.close();b.close();chroma.close();field.close()
        draw=ImageDraw.Draw(canvas)
        text=job['label']+' | '+' + '.join(job['networks'])+' | '+' + '.join(job['layers'])+' | '+job['unit']
        draw.text((16,8),text,fill='black',font=font)
        state=context.get('convergence',{}).get('converged')
        warning=('流程测试；不是工程验收。' if context.get('test_only') else '')+('未达到收敛要求。' if state is False else '收敛状态未记录。' if state is None else '')
        if job.get('settings',{}).get('defaulted_fields'):warning+='使用导出缺省限值；图内Pass/Fail不是工程判定。'
        draw.text((16,43),warning,fill='#9c2929',font=font)
        draw.text((16,78),'运行 '+str(context.get('run_id',''))+'；'+context.get('test_note',''),fill='black',font=font)
        target=root/'plots'/'annotated'/(job['id']+'_'+str(index)+'.png');target.parent.mkdir(parents=True,exist_ok=True);canvas.save(target);canvas.close();previews.append(target.relative_to(root).as_posix())
    return previews


def assemble(root,manifest):
    root=Path(root);context=manifest['context'];jobs=manifest['jobs']
    for job in jobs:
        if job['state']=='success' and job['item'] in ('voltage','current_density','power_density','via_current','power_tree'):
            try:job['preview_files']=annotate_plot(root,job,context)
            except Exception as exc:job['preview_error']=str(exc)
    labels=dict(success='成功',failed='失败',needs_input='需要补充参数',no_data='本次无数据',unverified='原生尚未接通',unsupported='尚未支持',cancelled='已取消',pending='未执行',running='处理中')
    warning='该结果仅用于流程测试，不作为工程验收。' if context.get('test_only') else '请核对原运行的收敛状态及告警。'
    css='body{font:15px/1.6 Segoe UI,Microsoft YaHei,sans-serif;max-width:1200px;margin:32px auto;padding:0 24px;color:#1d292c}table{border-collapse:collapse;width:100%}td,th{padding:8px;border:1px solid #ccd6d8;text-align:left}.failed,.needs_input,.unverified,.unsupported{color:#b23939}.warning{color:#8b5b18}img{max-width:100%;height:auto}a{color:#116a63}'
    head='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>'+css+'</style><body>'
    convergence=context.get('convergence',{})
    status='已达到要求' if convergence.get('converged') is True else '未达到要求' if convergence.get('converged') is False else '原运行未记录'
    overview='收敛：'+status+'；迭代 '+str(convergence.get('passes','未记录'))+' 次；最终误差 '+str(convergence.get('final_error_percent','未记录'))+'%；目标 '+str(convergence.get('criterion_percent','未记录'))+'%。'
    lines=[head,'<h1 id="summary">DCIR后处理 Summary</h1>','<h2>'+escape(context['name'])+'</h2>',
           '<p>运行身份：'+escape(manifest['run_id'])+'</p><p class="warning">'+warning+'</p>',
           '<p>'+escape(overview)+'</p><p>'+escape(context.get('test_note',''))+'</p><details><summary>查看原运行告警</summary><ul>'+''.join('<li>'+escape(v)+'</li>' for v in context.get('warnings',[]))+'</ul></details>',
           '<p>展示图整理了原生留白，完整保留图例和全部场图内容；原生原图可通过文件链接打开。电压默认mV，电流密度默认A/mm²。</p>',
           '<p>云图采用SIwave原生自动色标，可能为非线性刻度；请按图例数值阅读，不以不同图片的颜色深浅比较数值。指定固定范围及线性／对数控制尚未完成原生验收。</p>',
           '<p>成功 '+str(sum(j['state']=='success' for j in jobs))+' 项；需处理 '+str(sum(j['state'] in ('failed','needs_input','unverified','unsupported') for j in jobs))+' 项。各项独立，不代表求解验收。</p>',
           '<nav aria-label="成果分级目录"><h2>成果目录：类别 → 网络 → 图层</h2>']
    groups={}
    for j in jobs:groups.setdefault(j['label'],{}).setdefault(' + '.join(j.get('networks',[])) or '运行级成果',[]).append(j)
    for category,networks in groups.items():
        lines.append('<details open><summary>'+escape(category)+'</summary>')
        for network,items in networks.items():
            lines.append('<details><summary>'+escape(network)+' · '+str(len(items))+'项</summary><table><tr><th>图层／输出项</th><th>结果</th><th>说明</th></tr>')
            for j in items:
                lines.append('<tr><td><a href="#'+j['id']+'">'+escape(' + '.join(j.get('layers',[])) or j['label'])+'</a></td><td class="'+j['state']+'">'+labels.get(j['state'],j['state'])+'</td><td>'+escape(j.get('reason',''))+'</td></tr>')
            lines.append('</table></details>')
        lines.append('</details>')
    lines.append('</nav>')
    md=['# DCIR后处理 Summary',context['name'],warning,'运行身份：'+manifest['run_id'],'[打开HTML导航](../Summary.html)','']
    for j in jobs:
        scope=' / '.join(j.get('networks',[])+j.get('layers',[]));state=labels.get(j['state'],j['state'])
        md.extend(['## '+j['label']+' · '+state,scope,j.get('reason','')])
        for rel in j.get('files',[]):md.append('['+Path(rel).name+'](../'+quote(rel)+')')
        for rel in j.get('preview_files',[]):md.append('!['+j['label']+'](../'+quote(rel)+')')
        if j.get('preview_error'):md.append('图片说明整理失败：'+j['preview_error'])
        md.extend(['[返回Summary](../Summary.html#summary)',''])
    for j in jobs:
        lines.append('<section id="'+j['id']+'"><h2>'+escape(j['label']+' · '+' / '.join(j.get('networks',[])+j.get('layers',[])))+' · '+labels.get(j['state'],j['state'])+'</h2><p>'+escape(j.get('reason',''))+'</p>')
        for rel in j.get('files',[]):
            lines.append('<p><a href="'+quote(rel)+'">'+escape(rel)+'</a></p>')
            if j['state']=='success' and Path(rel).suffix.lower()=='.png' and not j.get('preview_files'):lines.append('<img src="'+quote(rel)+'" alt="'+escape(j['label'])+'">')
        if j.get('preview_error'):lines.append('<p class="failed">图片说明整理失败：'+escape(j['preview_error'])+'</p>')
        for rel in j.get('preview_files',[]):lines.append('<img src="'+quote(rel)+'" alt="'+escape(j['label'])+'">')
        lines.append('<p><a href="#summary">返回Summary</a></p></section>')
    lines.append('</body></html>');(root/'Summary.html').write_text('\n'.join(lines),'utf8')
    reports=root/'reports';reports.mkdir(exist_ok=True)
    formats=manifest['config']['formats'];manifest['documents']=[]
    for fmt in formats:
        try:
            if fmt=='md':(reports/'Summary.md').write_text('\n'.join(md),'utf8')
            elif fmt=='docx':
                from docx import Document
                from docx.shared import Inches
                from docx.oxml import OxmlElement
                from docx.oxml.ns import qn
                from docx.opc.constants import RELATIONSHIP_TYPE as RT
                def link(paragraph,text,url):
                    tag=OxmlElement('w:hyperlink');tag.set(qn('r:id'),paragraph.part.relate_to(url,RT.HYPERLINK,is_external=True))
                    run=OxmlElement('w:r');props=OxmlElement('w:rPr');style=OxmlElement('w:rStyle');style.set(qn('w:val'),'Hyperlink');props.append(style);run.append(props)
                    value=OxmlElement('w:t');value.text=text;run.append(value);tag.append(run);paragraph._p.append(tag)
                doc=Document();doc.add_heading(context['name'],0);doc.add_paragraph(warning)
                link(doc.add_paragraph(),'打开Summary导航','../Summary.html');doc.add_paragraph('运行身份：'+manifest['run_id'])
                for j in jobs:
                    doc.add_heading(j['label']+' · '+labels.get(j['state'],j['state']),1);doc.add_paragraph(j.get('reason',''))
                    for rel in j.get('files',[]):
                        link(doc.add_paragraph(),rel,'../'+quote(rel))
                        if j['state']=='success' and Path(rel).suffix.lower()=='.png' and not j.get('preview_files'):doc.add_picture(str(root/rel),width=Inches(6))
                    for rel in j.get('preview_files',[]):doc.add_picture(str(root/rel),width=Inches(6))
                    link(doc.add_paragraph(),'返回Summary','../Summary.html#summary')
                doc.save(reports/'Summary.docx')
            elif fmt=='xlsx':
                from openpyxl import Workbook
                book=Workbook();sheet=book.active;sheet.title='Summary';sheet.append(['输出项','状态','网络','图层','说明','文件'])
                sheet.append([context['name'],warning]);sheet.cell(2,6,'Summary.html').hyperlink='../Summary.html'
                for j in jobs:
                    sheet.append([j['label'],labels.get(j['state'],j['state']),' + '.join(j['networks']),' + '.join(j['layers']),j.get('reason',''),', '.join(j.get('files',[]))])
                    if j.get('files'):sheet.cell(sheet.max_row,6).hyperlink='../'+quote(j['files'][0]);sheet.cell(sheet.max_row,6).style='Hyperlink'
                    if j['state'] in ('failed','needs_input','unverified','unsupported'):
                        from openpyxl.styles import Font
                        sheet.cell(sheet.max_row,2).font=Font(color='B23939')
                    for rel in j.get('files',[]):
                        if Path(rel).suffix not in ('.dc','.csv'):continue
                        data=(root/rel).read_text('utf8').splitlines()
                        rows=list(csv.reader(data[1:] if rel.endswith('.dc') else data,delimiter='\t' if rel.endswith('.dc') else ','))
                        tab=book.create_sheet(j['item'][:24]+'_'+str(len(book.worksheets)))
                        tab.append(['返回Summary']);tab['A1'].hyperlink="#'Summary'!A1"
                        for row in rows:
                            if not any(v.strip() for v in row):continue
                            converted=[]
                            for value in row:
                                try:number=float(value)
                                except ValueError:number=None
                                # Strings from a native design must never become workbook formulas.
                                converted.append(number if number is not None and math.isfinite(number) else ('\''+value if value.startswith(('=','+','-','@')) else value))
                            tab.append(converted)
                book.save(reports/'Summary.xlsx')
            manifest['documents'].append(dict(format=fmt,state='success',file='reports/Summary.'+fmt))
        except Exception as exc:manifest['documents'].append(dict(format=fmt,state='failed',reason=str(exc)))
    docs=['<h2>整理文档</h2><ul>']
    for d in manifest['documents']:
        docs.append('<li class="'+d['state']+'">'+escape(d['format'])+'：'+labels[d['state']]+(' <a href="'+quote(d['file'])+'">打开</a>' if d.get('file') else ' '+escape(d.get('reason','')))+'</li>')
    docs.append('</ul><a href="#summary">返回Summary</a>')
    (root/'Summary.html').write_text('\n'.join(lines[:-1]+docs+lines[-1:]),'utf8')
    manifest['files']=[dict(path=p.relative_to(root).as_posix(),bytes=p.stat().st_size,sha256=digest(p)) for p in root.rglob('*') if p.is_file() and p.name!='manifest.json']
    atomic_json(root/'manifest.json',manifest)
