"""Copy already effective UI records into an independent simulation draft."""
import copy
import re
import uuid
from measurement_decision import pending


def from_report(parent):
    result=[];metal_count=parent.get('metal_layer_count')
    for item in parent.get('stackup_table',[]):
        category=item.get('layer_type','');label=str(item.get('row_label',''))
        if label.lower()=='top':name='Metal-1'
        elif label.lower() in ('bom','bottom'):name=f'Metal-{metal_count}' if metal_count else label
        else:
            match=re.fullmatch(r'L(\d+)(?:-L(\d+))?',label,re.I)
            name=('Dielectric-' if match[2] else 'Metal-')+match[1] if match else label
        result.append(dict(id=uuid.uuid4().hex,name=name,category=category,thickness=item.get('measured',''),unit=item.get('unit',''),
                           material='',status='valid' if item.get('measured') and not item.get('diagnostic') else 'missing',
                           source=dict(kind='report',parent_id=parent['row_id'],record_id=item.get('item_id'),
                                       source_id=item.get('source_id'),sheet=item.get('sheet'),cell=item.get('source_cell'),raw=copy.deepcopy(item))))
    return result


def from_image(parent,table):
    result=[]
    for item in table.get('rows',[]):
        value=item.get('values',{}).get('measured',{}).get('value','')
        status='candidate' if pending(item) or not item.get('acquisition_eligible',True) or not item.get('statistics_allowed',True) else 'valid'
        if item.get('is_placeholder') or value in ('',None):status='missing'
        if item.get('is_substitute') or '非实测' in str(item.get('method','')) or '异常替代' in str(item.get('remark','')):status='substitute'
        result.append(dict(id=uuid.uuid4().hex,name=item.get('layer',''),category=item.get('category',''),
                           thickness=value,unit=item.get('unit','um'),material='',status=status,
                           source=dict(kind='image',parent_id=parent['row_id'],group_id=table['table_id'],record_id=item.get('item_id'),
                                       image_id=item.get('image_id'),source_selection=copy.deepcopy(item.get('source_selection',{})),
                                       raw={k:copy.deepcopy(item.get(k)) for k in ('layer','unit','method','remark','acquisition_status','decision','statistics_allowed')})))
    return result
