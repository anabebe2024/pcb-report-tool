"""Exact length conversions at the display/input boundary, never in stored results."""
from decimal import Decimal,InvalidOperation,localcontext
import math
import re
from functools import lru_cache

FACTORS={'nm':Decimal('.001'),'m':Decimal(1000000),'um':Decimal(1),'mm':Decimal(1000),'cm':Decimal(10000),'mil':Decimal('25.4'),'inch':Decimal(25400)}
LABELS={'um':'微米 μm','mm':'毫米 mm','cm':'厘米 cm','mil':'mil','inch':'英寸 inch'}
SYMBOLS={'um':'μm','mm':'mm','cm':'cm','mil':'mil','inch':'inch'}
DIGITS={'nm':3,'m':9,'um':3,'mm':6,'cm':7,'mil':4,'inch':7}
ALIASES={'纳米':'nm','米':'m','公尺':'m','公分':'cm','公厘':'mm','微公尺':'um','µm':'um','μm':'um','微米':'um','毫米':'mm','厘米':'cm','in':'inch','英寸':'inch'}
NUMBER=r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?'
PATTERN=re.compile(rf'\s*(?P<prefix>(?:[<>≥≤≧≦≈~＞＜]=?)?\s*)(?P<a>{NUMBER})(?P<range>\s*(?:[-~～–—]|至)\s*(?P<b>{NUMBER}))?\s*(?P<unit>μm|µm|um|nm|mm|cm|mil|inch|in|m|纳米|微米|毫米|厘米|英寸|微公尺|公尺|公分|公厘|米)?\s*',re.I)


def normalize(unit):
    text=str(unit or '').strip().lower()
    return ALIASES.get(text,text) if ALIASES.get(text,text) in FACTORS else None


def convert(value,source='um',target='um'):
    a,b=normalize(source),normalize(target)
    if not a or not b:raise ValueError('未知长度单位，不能猜测换算')
    with localcontext() as ctx:
        ctx.prec=32
        result=Decimal(str(value))*FACTORS[a]/FACTORS[b]
        if not result.is_finite():raise ValueError('长度必须为有限数值')
        return result


def format_value(value,unit='um',storage=False):
    number=Decimal(str(value))
    if not number.is_finite():raise ValueError('长度必须为有限数值')
    if storage:text=format(number,'f')
    else:
        text=f'{number:.{DIGITS[unit]}f}'
        if number and not Decimal(text):text=f'{number:.6g}'
    if '.' in text and 'e' not in text.lower():text=text.rstrip('0').rstrip('.')
    return '0' if not number else text


def length_text(value,source='um',target='um',storage=False):
    return _length_text(str(value if value is not None else ''),str(source),str(target),storage)


@lru_cache(maxsize=8192)
def _length_text(text,source,target,storage):
    match=PATTERN.fullmatch(text)
    target=normalize(target)
    if not match or not target:return text
    source=normalize(match['unit']) if match['unit'] else normalize(source)
    if not source:return text
    try:
        first=format_value(convert(match['a'],source,target),target,storage)
        second=format_value(convert(match['b'],source,target),target,storage) if match['b'] is not None else None
    except (InvalidOperation,ValueError):return text
    prefix=match['prefix'].strip()
    return prefix+first+(' – '+second if second is not None else '')


def scalar_um(value,source='um'):
    match=PATTERN.fullmatch(str(value))
    if not match or match['b'] is not None or match['prefix'].strip():return None
    source=normalize(match['unit']) if match['unit'] else normalize(source)
    if not source:return None
    try:
        value=float(convert(match['a'],source,'um'))
        return value if math.isfinite(value) else None
    except (InvalidOperation,ValueError,OverflowError):return None


def display_um(value,unit='um'):
    return format_value(convert(value,'um',unit),unit)


def dimension_field(key):
    field=key.split('.')[-1]
    return field in ('measured','geometry_um','minimum','maximum','requirement') or (key.startswith('hole.') and field.startswith('c') and field[1:].isdigit())
