"""A report ID, not an SN, owns sampling overrides; image values inherit explicitly."""
import copy
import math


def final_fraction(value):
    value=float(value)
    if not math.isfinite(value) or not .01<=value<=1:
        raise ValueError('第三轮最低保留比例须为1%至100%')
    return value


def image_guides(guides,name):
    result=dict(guides.get(name,{}))
    result['measurement_parameters']={**guides.get('measurement_parameters',{}),**result.get('measurement_parameters',{})}
    parent=guides.get('parent_sampling',{})
    value=result.get('third_round_fraction',parent.get('third_round_fraction',.2))
    result['measurement_parameters']['third_round_fraction']=final_fraction(value)
    result['sampling_source']='当前图片' if 'third_round_fraction' in result else '当前父级工程' if 'third_round_fraction' in parent else '默认'
    return result


def with_parent(store,rid,guides=None):
    result=copy.deepcopy(guides or {})
    result['parent_sampling']=store.get_state('image_sampling',{}).get(rid,{})
    return result
