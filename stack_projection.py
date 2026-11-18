"""Read-only layer alignment and reusable image-group display channels."""
import re
from collections import defaultdict


def natural(value):
    return tuple((0,int(p)) if p.isdigit() else (1,p.casefold()) for p in re.split(r'(\d+)',str(value)))


def group_channels(rows):
    bindings={};labels={}
    for row in rows:
        counts=defaultdict(int);mapping={}
        tables=sorted(row.get('image_stack_tables',[]),key=lambda t:(natural(t.get('title','')),str(t.get('batch_id',t.get('created_at',''))),t['table_id']))
        for table in tables:
            title=str(table.get('title') or '未分组');counts[title]+=1
            channel=table.get('display_channel') or f'{title}:{counts[title]}'
            mapping[channel]=table
            labels[channel]=f'{title}组·第{counts[title]}批'
        bindings[row['row_id']]=mapping
    return sorted(labels,key=natural),labels,bindings


def layer_key(item,metal_count=0):
    if item.get('display_layer_key'):return item['display_layer_key']
    name=str(item.get('layer',item.get('row_label',''))).strip()
    compact=re.sub(r'[\s（）()]','',name).lower()
    category=item.get('category',item.get('layer_type',''))
    if 'soldermask' in compact or category=='solder_mask':
        if 'top' in compact:return 'SolderMask-Top'
        if 'bottom' in compact or 'bom' in compact:return 'SolderMask-Bottom'
        return None
    if compact in ('top','toplayer'):return 'Metal-1'
    if compact in ('bom','bottom','bottomlayer') and metal_count:return f'Metal-{metal_count}'
    match=re.fullmatch(r'(?:l|metal-?)(\d+)(?:层)?',compact)
    if match:return f'Metal-{int(match[1])}'
    match=re.fullmatch(r'(?:dielectric-?)(\d+)',compact)
    if match:return f'Dielectric-{int(match[1])}'
    match=re.fullmatch(r'l(\d+)[-~至]l?(\d+)',compact)
    if match and int(match[2])==int(match[1])+1:return f'Dielectric-{int(match[1])}'
    number=item.get('layer_number')
    if category in ('metal','dielectric') and isinstance(number,int) and number>0:
        return ('Metal-' if category=='metal' else 'Dielectric-')+str(number)
    return None


def layer_sort(key):
    if key=='SolderMask-Top':return 0
    if key=='SolderMask-Bottom':return float('inf')
    return int(key.split('-')[1])*2+(key.startswith('Dielectric'))


def aligned_rows(row,report_items,channels):
    counts=[int(v) for v in re.findall(r'\d+',str(row.get('metal_layer_count') or row.get('layer_count_category','')))[:1]]
    for table in channels.values():
        n=table.get('result',{}).get('expected_layers')
        if isinstance(n,int) and n>0:counts.append(n)
    count=max(counts,default=0)
    sources={'stack':report_items,**{f'image_stack@{c}':t.get('rows',[]) for c,t in channels.items()}}
    mapped={};unknown=[];keys=set()
    for source,items in sources.items():
        by_layer=defaultdict(list)
        for idx,item in enumerate(items):
            key=layer_key(item,count)
            if key is None and source=='stack' and item.get('layer_type')=='dielectric' and 0<idx<len(items)-1:
                above=layer_key(items[idx-1],count);below=layer_key(items[idx+1],count)
                if above and below and above.startswith('Metal-') and below.startswith('Metal-') and int(below.split('-')[1])==int(above.split('-')[1])+1:
                    key='Dielectric-'+above.split('-')[1]
            if key:by_layer[key].append(item);keys.add(key)
            else:unknown.append((source,item))
        mapped[source]=by_layer
    if count:
        keys.update(f'Metal-{n}' for n in range(1,count+1))
        keys.update(f'Dielectric-{n}' for n in range(1,count))
    if keys:keys.update(('SolderMask-Top','SolderMask-Bottom'))
    result=[]
    for key in sorted(keys,key=layer_sort):
        size=max([len(v.get(key,[])) for v in mapped.values()]+[1])
        for n in range(size):
            result.append((key,n,{s:v[key][n] if n<len(v.get(key,[])) else None for s,v in mapped.items()}))
    for n,(source,item) in enumerate(unknown):result.append(('未定位记录',n,{source:item}))
    return result,len(set(counts))>1
