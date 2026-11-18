"""Pixel-level and visual audit artifacts for the actual Word-rendered PDF."""
import hashlib
import io
import json
from pathlib import Path
import zipfile

import fitz
from PIL import Image,ImageDraw


ROOT=Path(__file__).resolve().parent
OUT=ROOT/'正式发布_v15.5'/'文档'
WORK=Path(r'E:\AI_TempFile\pcb_v155_sampling_word')


def pixels(image):
    return hashlib.sha256(image.convert('RGB').tobytes()).hexdigest()


def main():
    docx=OUT/'PCB切片图像拍照取样规范_v1.0.docx'
    source=json.loads((OUT/'取样规范_来源与结构校验.json').read_text(encoding='utf-8'))
    expected={}
    for fig in source['figures']:
        with Image.open(fig['source']) as im:expected[fig['file']]=pixels(im)
    with zipfile.ZipFile(docx) as archive:
        embedded=[]
        for name in archive.namelist():
            if name.startswith('word/media/'):
                with Image.open(io.BytesIO(archive.read(name))) as im:embedded.append(pixels(im))
    assert set(embedded)==set(expected.values()),'嵌入图片像素与原图不一致'
    doc=fitz.open(WORK/'排版检查.pdf');assert len(doc)==source['planned_pages']
    findings=[]
    for index,page in enumerate(doc):
        boxes=page.get_text('blocks')
        bad=[dict(box=list(b[:4]),text=b[4]) for b in boxes if b[0]<-1 or b[1]<-1 or b[2]>page.rect.width+1 or b[3]>page.rect.height+1]
        assert page.get_text().strip(),index+1
        findings.append(dict(page=index+1,text_characters=len(page.get_text()),blocks=len(boxes),bounds_ok=not bad,issues=bad))
        if index in (0,1,2,7,8,9,12,15,18,19):
            page.get_pixmap(matrix=fitz.Matrix(1.5,1.5)).save(WORK/f'page_{index+1:02d}.png')
    for start in range(0,len(doc),9):
        sheet=Image.new('RGB',(1080,1575),'#DDE2E8');draw=ImageDraw.Draw(sheet)
        for offset in range(min(9,len(doc)-start)):
            page=doc[start+offset];pix=page.get_pixmap(matrix=fitz.Matrix(.59,.59))
            im=Image.frombytes('RGB',(pix.width,pix.height),pix.samples);im.thumbnail((350,496))
            x=offset%3*360+5;y=offset//3*525+24
            sheet.paste(im,(x,y));draw.text((x,y-18),str(start+offset+1),fill='black')
        sheet.save(WORK/f'contact_{start+1:02d}.png')
    report=dict(actual_word_pages=len(doc),embedded_images_match_original_decoded_pixels=True,
                unique_images=len(embedded),editable_tables=source['editable_tables'],pages=findings,
                visual_previews=str(WORK),pdf_generated_by='local Word, original DOCX unchanged')
    (OUT/'图像与分页结构核验.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    assert all(page['bounds_ok'] for page in findings),'存在越界文字，详见结构核验JSON及排版预览'
    print(json.dumps({k:v for k,v in report.items() if k!='pages'},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
