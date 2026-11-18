"""Render the same chart primitives to portable raster formats, without screen capture."""
import os
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


FORMATS={'.png':'PNG','.jpg':'JPEG','.jpeg':'JPEG','.tif':'TIFF','.tiff':'TIFF','.bmp':'BMP','.ps':'EPS'}


def font_for(size=14, bold=False):
    root=Path(os.environ.get('WINDIR',r'C:\Windows'))/'Fonts'
    names=['msyhbd.ttc','msyh.ttc','simhei.ttf'] if bold else ['msyh.ttc','simhei.ttf','simsun.ttc']
    for name in names:
        if (root/name).is_file():return ImageFont.truetype(str(root/name),size=max(1,int(size)))
    raise RuntimeError('未找到支持中文的系统字体，请检查 Windows 字体配置。')


def wrap_lines(text,font,width):
    lines=[]
    for paragraph in str(text).split('\n'):
        line=''
        for char in paragraph:
            if line and font.getlength(line+char)>width:
                lines.append(line);line=''
            line+=char
        lines.append(line)
    return lines


class RasterCanvas:
    def __init__(self,width=1200,height=900,scale=2,bg='white'):
        self.width=width;self.height=height;self.scale=scale
        self.image=Image.new('RGB',(round(width*scale),round(height*scale)),bg)
        self.draw=ImageDraw.Draw(self.image);self.bounds={};self.next_id=0

    def winfo_width(self):return self.width
    def winfo_height(self):return self.height
    def update_idletasks(self):pass
    def delete(self,*args):pass
    def tag_bind(self,*args):pass
    def configure(self,**kwargs):
        region=kwargs.get('scrollregion')
        if region and region[3]>self.height:
            image=Image.new('RGB',(self.image.width,round(region[3]*self.scale)),'white')
            image.paste(self.image,(0,0));self.image=image;self.draw=ImageDraw.Draw(image);self.height=region[3]

    def _id(self,bounds):
        self.next_id+=1;self.bounds[self.next_id]=bounds;return self.next_id

    def bbox(self,item):return self.bounds[item]

    def create_text(self,x,y,**options):
        spec=options.get('font',('',9));size=abs(spec[1])*(1 if spec[1]<0 else 4/3)*self.scale
        font=font_for(size,'bold' in spec)
        lines=wrap_lines(options.get('text',''),font,options.get('width',self.width)*self.scale)
        text='\n'.join(lines);spacing=round(3*self.scale)
        box=self.draw.multiline_textbbox((0,0),text,font=font,spacing=spacing)
        w=max(1,box[2]-box[0]);h=max(1,box[3]-box[1])
        tile=Image.new('RGBA',(w+4,h+4))
        ImageDraw.Draw(tile).multiline_text((2-box[0],2-box[1]),text,font=font,fill=options.get('fill','#1d2835'),spacing=spacing)
        if options.get('angle'):tile=tile.rotate(options['angle'],expand=True)
        w,h=tile.size;x*=self.scale;y*=self.scale
        anchor=options.get('anchor','center')
        left=x if 'w' in anchor else x-w if 'e' in anchor else x-w/2
        top=y if 'n' in anchor else y-h if 's' in anchor else y-h/2
        self.image.paste(tile,(round(left),round(top)),tile)
        return self._id((left/self.scale,top/self.scale,(left+w)/self.scale,(top+h)/self.scale))

    def create_line(self,*coords,**options):
        if len(coords)==1:coords=coords[0]
        points=[(coords[i]*self.scale,coords[i+1]*self.scale) for i in range(0,len(coords),2)]
        self.draw.line(points,fill=options.get('fill','black'),width=max(1,round(options.get('width',1)*self.scale)))

    def create_rectangle(self,x0,y0,x1,y1,**options):
        self.draw.rectangle((x0*self.scale,min(y0,y1)*self.scale,max(x0,x1)*self.scale,max(y0,y1)*self.scale),
                            fill=options.get('fill'),outline=options.get('outline'),width=max(1,round(options.get('width',1)*self.scale)))


def save_chart(app,path,samples,skipped,description):
    path=Path(path);fmt=FORMATS.get(path.suffix.lower())
    if not fmt:raise ValueError('请选择 PNG、JPEG、TIFF、BMP 或 PS 扩展名。')
    font=font_for(24,True)
    lines=wrap_lines(description,font,2160)
    height=900+max(0,len(lines)-2)*22
    surface=RasterCanvas(1200,height,2)
    class Result:
        def set(self,value):pass
    from ui_design_system import LIGHT
    app._draw_statistics_chart(surface,samples,skipped,Result(),filter_description=description,chart_palette=LIGHT)
    surface.image.save(path,format=fmt,**({'quality':95} if fmt=='JPEG' else {}))
    return surface.image.size
