"""Structural boundary contracts, not measurement admission or source-selection policy.

Physical values are canonical µm, uncalibrated values explicitly px. Evidence uses
original-image coordinates; unknown fields survive because validation never copies
or normalizes a record. Legacy reads allow absent fields, never malformed ones.
"""
import math
from typing import TypedDict,NotRequired


class ContractIssue(TypedDict):
    field: str
    code: str


class MeasurementValue(TypedDict):
    value: float | str | None
    cell: NotRequired[str]


class Observation(TypedDict):
    item_id: str
    category: str
    center: NotRequired[list[float]]
    measured: NotRequired[float | None]
    geometry_um: NotRequired[float | None]


class ImageResult(TypedDict):
    images: list[dict]
    kind: NotRequired[str]


class ReportRecord(TypedDict):
    row_id: str
    stackup_table: NotRequired[list[dict]]


class CustomMeasurement(TypedDict):
    target: str
    category: str
    mode: str
    pixels: float
    roi: list[float]
    scale: NotRequired[float | None]


def _object(value,field,issues):
    if not isinstance(value,dict):
        issues.append(dict(field=field,code='expected_object'));return False
    return True


def _number(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


def _vector(value,length):
    return isinstance(value,(list,tuple)) and len(value)==length and all(_number(v) for v in value)


def report_issues(row,*,legacy=False):
    issues=[]
    if not _object(row,'report',issues):return issues
    if not legacy or 'row_id' in row:
        if not isinstance(row.get('row_id'),str) or not row['row_id']:issues.append(dict(field='row_id',code='expected_identity'))
    for field in ('stackup_table','hole_copper_tables','solder_mask_tables','image_stack_tables','image_via_tables'):
        if field in row and (not isinstance(row[field],list) or not all(isinstance(r,dict) for r in row[field])):
            issues.append(dict(field=field,code='expected_record_list'))
    return issues


def image_result_issues(result):
    issues=[]
    if not _object(result,'result',issues):return issues
    if not isinstance(result.get('images'),list):return [dict(field='images',code='expected_list')]
    for index,image in enumerate(result['images']):
        prefix=f'images[{index}]'
        if not _object(image,prefix,issues):continue
        for key in ('image_id','file_name'):
            if not isinstance(image.get(key),str) or not image[key]:issues.append(dict(field=prefix+'.'+key,code='expected_identity'))
        if not isinstance(image.get('items'),list):issues.append(dict(field=prefix+'.items',code='expected_list'));continue
        for n,item in enumerate(image['items']):
            path=f'{prefix}.items[{n}]'
            if not _object(item,path,issues):continue
            for key in ('item_id','category'):
                if not isinstance(item.get(key),str):issues.append(dict(field=path+'.'+key,code='expected_string'))
            for key in ('measured','geometry_um'):
                # Existing decision logic retains nonfinite observations as invalid candidates.
                if item.get(key) is not None and (not isinstance(item[key],(int,float)) or isinstance(item[key],bool)):issues.append(dict(field=path+'.'+key,code='expected_number'))
            if 'center' in item and not _vector(item['center'],2):issues.append(dict(field=path+'.center',code='expected_point'))
    return issues


def candidate_rows_issues(rows):
    if not isinstance(rows,list):return [dict(field='rows',code='expected_list')]
    issues=[]
    for index,row in enumerate(rows):
        field=f'rows[{index}]'
        if not _object(row,field,issues):continue
        if not isinstance(row.get('item_id'),str):issues.append(dict(field=field+'.item_id',code='expected_identity'))
        if not _object(row.get('values'),field+'.values',issues):continue
        for key,value in row['values'].items():_object(value,field+'.values.'+key,issues)
    return issues


def custom_issues(payload):
    issues=[]
    if not _object(payload,'measurement',issues):return issues
    for key in ('target','category','mode'):
        if not isinstance(payload.get(key),str):issues.append(dict(field=key,code='expected_string'))
    if payload.get('mode') not in ('auto','points','parallel'):issues.append(dict(field='mode',code='unknown_mode'))
    if not _number(payload.get('pixels')):issues.append(dict(field='pixels',code='expected_finite_number'))
    if not _vector(payload.get('roi'),4):issues.append(dict(field='roi',code='expected_rectangle'))
    return issues


def require(issues):
    if issues:raise ValueError('数据结构无效：'+'；'.join(i['field']+':'+i['code'] for i in issues))
