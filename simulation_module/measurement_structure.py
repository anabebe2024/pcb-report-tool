"""Validate editable layer metadata without rewriting image identities or source observations."""
import re


def layer_fields(text):
    match=re.fullmatch(r'(Metal|Dielectric)-(\d+)',str(text).strip(),re.I)
    if match:
        category='metal' if match[1].lower()=='metal' else 'dielectric';n=int(match[2])
        if n<1:raise ValueError('层号必须大于零')
        return dict(layer=('Metal-' if category=='metal' else 'Dielectric-')+str(n),category=category,layer_number=n)
    match=re.fullmatch(r'SolderMask-(Top|Bottom)',str(text).strip(),re.I)
    if match:return dict(layer='SolderMask-'+match[1].title(),category='solder_mask',surface=match[1].title())
    raise ValueError('请使用Metal-数字、Dielectric-数字或SolderMask-Top/Bottom。')


def effective_item(item,rid,kind,cells):
    values={key:cells[f"{rid}|{kind}|{item['item_id']}|{kind}.{key}"]['value'] for key in ('layer','category','layer_number','surface') if f"{rid}|{kind}|{item['item_id']}|{kind}.{key}" in cells}
    return {**item,**values} if values else item


def conflicts(items,expected=None):
    seen=set();errors=[]
    for item in items:
        text=item.get('layer','')
        if not text or '未定位' in text:continue
        try:fields=layer_fields(text)
        except ValueError:continue
        if fields['category']!=item.get('category'):errors.append('层名称与材料类别不一致')
        identity=(fields['category'],fields.get('layer_number',fields.get('surface')))
        if identity in seen:errors.append('同组存在重复的层号或表面阻焊位置')
        seen.add(identity)
        n=fields.get('layer_number')
        if expected and n and n>int(expected)-(fields['category']=='dielectric'):errors.append('层号超出预期板层范围')
    return list(dict.fromkeys(errors))


def layer_order(row):
    return -1 if row.get('surface')=='Top' else 100000 if row.get('surface')=='Bottom' else (row.get('layer_number') or 10000)*2+(row.get('category')=='dielectric')
