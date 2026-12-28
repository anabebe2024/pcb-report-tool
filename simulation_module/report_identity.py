"""Pure report SN identity; independent of Excel parsing, Tk and storage."""
import re
import unicodedata

SN_PATTERN = r'(?<![A-Z0-9])GC((?!0000)[0-9]{4}(?:0[1-9]|1[0-2]))-((?:[A-Z]{1,4})?[0-9]+)(?![A-Z0-9])'


def sn_candidates(source):
    text = ''.join('-' if unicodedata.category(char) == 'Pd' or char == '\u2212' else char
                   for char in str(source or '')).upper()
    text = re.sub(r'GC\s*(\d{6})\s*-\s*', r'GC\1-', text)
    return {'GC'+month+'-'+number for month,number in re.findall(SN_PATTERN, text)}


def extract_sn_code(pcb_code, *sources):
    """Prefer one PCB identifier; ambiguous primary identity never falls back."""
    primary = sn_candidates(pcb_code)
    if primary:
        return next(iter(primary)) if len(primary) == 1 else ''
    fallback = set().union(*(sn_candidates(source) for source in sources))
    return next(iter(fallback)) if len(fallback) == 1 else ''


def row_sn_code(row):
    """An explicit blank is a user value, not a request for automatic extraction."""
    return row['sn_code'] if 'sn_code' in row else extract_sn_code(row.get('pcb_code', ''))
