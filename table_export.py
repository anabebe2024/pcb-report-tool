"""Dependency-free PDF tables with horizontal and vertical pagination."""
from pathlib import Path
import unicodedata
import html
import zipfile
import xml.etree.ElementTree as ET


def merged_xlsx_headers(path,headers):
    namespace='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    ET.register_namespace('',namespace)
    tag=lambda name:f'{{{namespace}}}{name}'
    with zipfile.ZipFile(path) as archive:files={name:archive.read(name) for name in archive.namelist()}
    root=ET.fromstring(files['xl/worksheets/sheet1.xml']);data=root.find(tag('sheetData'))
    for row in list(data):
        if row.get('r')=='1':data.remove(row);continue
        row.set('r',str(int(row.get('r'))+2))
        for cell in row:cell.set('r',''.join(c for c in cell.get('r') if c.isalpha())+row.get('r'))
    def col(number):
        result=''
        while number:number,rem=divmod(number-1,26);result=chr(65+rem)+result
        return result
    parts=[]
    for header in headers:
        values=header.split(' / ')
        parts.append([values[0],values[1] if len(values)>2 else '',values[-1]])
    merges=ET.SubElement(root,tag('mergeCells'))
    for level in range(3):
        row=ET.Element(tag('row'),r=str(level+1))
        for i,values in enumerate(parts,1):
            cell=ET.SubElement(row,tag('c'),r=f'{col(i)}{level+1}',t='inlineStr')
            ET.SubElement(ET.SubElement(cell,tag('is')),tag('t')).text=values[level]
        data.insert(level,row)
        if level<2:
            start=0
            while start<len(parts):
                end=start+1
                while end<len(parts) and parts[end][:level+1]==parts[start][:level+1]:end+=1
                if end-start>1 and parts[start][level]:ET.SubElement(merges,tag('mergeCell'),ref=f'{col(start+1)}{level+1}:{col(end)}{level+1}')
                start=end
    merges.set('count',str(len(merges)));files['xl/worksheets/sheet1.xml']=ET.tostring(root,encoding='utf-8',xml_declaration=True)
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,contents in files.items():archive.writestr(name,contents)


def write_word_bands(path,headers,rows):
    bands=[list(range(min(2,len(headers))))+list(range(i,min(i+6,len(headers)))) for i in range(min(2,len(headers)),len(headers),6)] or [list(range(len(headers)))]
    content=['<html><head><meta charset="utf-8"><style>table{border-collapse:collapse;font-family:Microsoft YaHei;font-size:9pt;width:100%}td,th{border:1px solid #999;padding:4px;word-break:break-all}section{page-break-after:always}</style></head><body>']
    for number,band in enumerate(bands,1):
        content.append(f'<section><h2>叠层对照表 · 栏目分组 {number}/{len(bands)}</h2><table><thead><tr>'+''.join('<th>'+html.escape(headers[i])+'</th>' for i in band)+'</tr></thead><tbody>')
        identity=['']*min(2,len(headers))
        for row in rows:
            for i in range(len(identity)):
                if row[i]:identity[i]=row[i]
            content.append('<tr>'+''.join('<td>'+html.escape(str(row[i] or (identity[i] if i<len(identity) else '')))+'</td>' for i in band)+'</tr>')
        content.append('</tbody></table></section>')
    path.write_text('\n'.join(content)+ '</body></html>',encoding='utf-8')


def wrap_text(value, width):
    lines=[];line="";used=0
    for char in str(value or "").replace("\r", ""):
        cost=7 if unicodedata.east_asian_width(char) in ("W","F") else 3.8
        if char=="\n" or used+cost>width:
            lines.append(line);line="";used=0
            if char=="\n":continue
        line+=char;used+=cost
    lines.append(line)
    return lines


def write_pdf_table(path: Path, headers, rows):
    # Repeat PCB identity in each column band, rather than dropping later columns.
    fixed=min(2,len(headers))
    rest=list(range(fixed,len(headers)))
    bands=[list(range(fixed))+rest[i:i+5] for i in range(0,len(rest),5)] or [list(range(fixed))]
    pages=[]
    for band_no,indices in enumerate(bands,1):
        widths=[160 if c==0 else 100 if c==1 else (786-260)/max(1,len(indices)-fixed) for c in indices]
        commands=[];y=548
        def text(x,base,value):
            encoded=str(value).encode('utf-16-be').hex().upper()
            commands.append(f'BT /F1 7 Tf 1 0 0 1 {x:.2f} {base:.2f} Tm <{encoded}> Tj ET')
        def new_page():
            nonlocal commands,y
            if commands:pages.append('\n'.join(commands).encode('ascii'))
            commands=[];y=548
            text(28,574,f'PCB 数据表 / 列分区 {band_no}/{len(bands)}')
            draw([headers[c] for c in indices],header=True)
        def draw(values,header=False):
            nonlocal y
            wrapped=[wrap_text(v,w-8) for v,w in zip(values,widths)]
            total=max(map(len,wrapped),default=1);offset=0
            while offset<total:
                capacity=int((y-30)/11)-1
                if capacity<1:
                    new_page();capacity=int((y-30)/11)-1
                count=min(total-offset,capacity);height=count*11+6
                x=28
                for width,lines in zip(widths,wrapped):
                    commands.append(f'0.75 G {x:.2f} {y-height:.2f} {width:.2f} {height:.2f} re S')
                    for line_no,line in enumerate(lines[offset:offset+count]):text(x+4,y-11-line_no*11,line)
                    x+=width
                y-=height;offset+=count
                if offset<total:new_page()
        new_page()
        parent=['']*fixed
        for row in rows:
            for i in range(fixed):
                if i<len(row) and row[i]:parent[i]=row[i]
            draw([parent[c] if c<fixed else row[c] if c<len(row) else '' for c in indices])
        if commands:pages.append('\n'.join(commands).encode('ascii'))
    count=len(pages);font_id=3+count*2
    objects=[b'<< /Type /Catalog /Pages 2 0 R >>',
             f'<< /Type /Pages /Kids [{" ".join(str(3+i*2)+" 0 R" for i in range(count))}] /Count {count} >>'.encode('ascii')]
    for i,content in enumerate(pages):
        objects.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {4+i*2} 0 R >>'.encode('ascii'))
        objects.append(f'<< /Length {len(content)} >>\nstream\n'.encode('ascii')+content+b'\nendstream')
    objects.append(b'<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light /Encoding /UniGB-UCS2-H /DescendantFonts [<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light /CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 2 >> >>] >>')
    data=bytearray(b'%PDF-1.4\n');offsets=[]
    for i,obj in enumerate(objects,1):
        offsets.append(len(data));data.extend(f'{i} 0 obj\n'.encode('ascii')+obj+b'\nendobj\n')
    xref=len(data);data.extend(f'xref\n0 {len(objects)+1}\n0000000000 65535 f \n'.encode('ascii'))
    for offset in offsets:data.extend(f'{offset:010d} 00000 n \n'.encode('ascii'))
    data.extend(f'trailer << /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF'.encode('ascii'))
    path.write_bytes(data)
